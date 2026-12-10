"""Локальная нейросеть «на подхвате» у мастера — только то, где её ошибка ничего не ломает.

1) Болтовня игроков со второстепенными NPC между ходами. Отвечает модель строго по карточке,
   которую дал мастер (npc Имя card="..."): характер и то, что NPC может сказать вслух. Секретов в
   карточке нет — выдавать нечего. Каждая реплика уходит мастеру в turn.md («Разговоры с NPC»).
2) Пересказ старых ответов мастера в 2–3 предложения для turn.md вместо обрезки «начало … конец».
   Нет нейросети — остаётся обрезка, ничего не ломается.

Сюжет, бой, броски, сюжетные NPC и решения «получилось или нет» — только мастер (Claude) и движок.
"""
import queue
import re
import threading
import time

from . import llm

TALK_KEY = "npc_talk"       # kv: [{id, npc, who, q, a, ts, round, shown, seen}]
SUM_KEY = "gm_sum"          # kv: {id ответа мастера: пересказ}
TALK_KEEP = 200
SUM_KEEP = 80
HISTORY = 6                 # сколько прошлых реплик с этим NPC помнит модель
COOLDOWN = 3.0

_busy = {"on": False}
_last = {}                  # id игрока → время последней реплики
_q = queue.Queue()
_queued = set()
_worker = {"t": None}
_worker_lock = threading.Lock()
_stopping = threading.Event()


# ---------- карточки ----------
def cards(party):
    """NPC, с которыми можно поговорить: [{n, icon, c, card}]."""
    out = []
    for n in (party or {}).get("npc") or []:
        if isinstance(n, dict) and n.get("card") and n.get("n"):
            out.append({"n": n["n"], "icon": n.get("icon", ""), "c": n.get("c", ""), "card": n["card"]})
    return out


def find_card(party, name):
    name = (name or "").strip().lower()
    return next((c for c in cards(party) if c["n"].lower() == name), None)


TALK_SYSTEM = (
    "Ты озвучиваешь второстепенного персонажа в настольной ролевой игре по-русски. "
    "Отвечай ТОЛЬКО репликой этого персонажа: 1–3 коротких предложения, живо, в его манере; можно короткую "
    "ремарку в *звёздочках*. Персонаж знает только то, что написано в его карточке и видно в сцене. "
    "Обо всём остальном он не знает, сомневается или уходит от ответа — НЕ выдумывай факты о сюжете, людях, "
    "местах, тайнах, ценах и наградах, которых нет в карточке. Не описывай действия героев и не решай за них, "
    "не меняй сцену, без бросков, чисел и правил игры. Если герой нападает, крадёт, угрожает, колдует или "
    "уговаривает на что-то серьёзное — персонаж отвечает одной фразой-реакцией, а чем кончится, решит мастер. "
    "Не пиши служебных пометок, HTML и блоков кода.")


def _clean_reply(text, name):
    t = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    t = re.sub(r"```.*?(```|$)", "", t, flags=re.S)
    t = re.sub(r"^\s*(\**%s\**\s*:)\s*" % re.escape(name), "", t.strip(), flags=re.I)
    t = t.strip().strip('"«»').strip()
    if len(t) > 600:
        t = t[:600].rsplit(" ", 1)[0] + "…"
    return t


def build_messages(card, who, line, history, scene=""):
    msgs = [{"role": "system", "content": TALK_SYSTEM + f"\n\nПерсонаж: {card['n']}.\nКарточка от мастера: {card['card']}"}]
    first = ("Сцена сейчас (конец последнего описания ведущего): " + scene[-700:] + "\n\n") if scene else ""
    for h in history[-HISTORY:]:
        msgs.append({"role": "user", "content": first + f"{h['who']}: {h['q']}"})
        msgs.append({"role": "assistant", "content": h["a"]})
        first = ""
    msgs.append({"role": "user", "content": first + f"{who}: {line}"})
    return msgs


def talk(store, camp, party, me_id, who, npc, line, scene="", llm_url=None, chat=None):
    """Одна реплика игрока и ответ NPC. Вызывать вне общего замка игры. → запись разговора."""
    line = re.sub(r"\s+", " ", str(line or "")).strip()[:400]
    if len(line) < 2:
        raise ValueError("Что сказать NPC?")
    card = find_card(party, npc)
    if not card:
        raise ValueError("С этим NPC пока нельзя поговорить — мастер не дал ему карточку")
    now = time.time()
    if now - _last.get(me_id, 0) < COOLDOWN:
        raise ValueError("Не так быстро — NPC ещё не договорил")
    if _busy["on"]:
        raise ValueError("Нейросеть отвечает другому игроку — пару секунд")
    _busy["on"] = True
    _last[me_id] = now
    try:
        log = store.get(camp, TALK_KEY) or []
        hist = [x for x in log if x.get("npc") == card["n"]]
        msgs = build_messages(card, who, line, hist, scene)
        text, ms, model = (chat or llm.chat)(msgs, url=llm_url, max_tokens=180, temperature=0.7, timeout=90)
    finally:
        _busy["on"] = False
    answer = _clean_reply(text, card["n"])
    if not answer:
        raise ValueError(f"{card['n']} промолчал(а) — попробуйте сказать иначе")
    entry = {"id": int(now * 1000), "npc": card["n"], "who": who, "q": line, "a": answer,
             "ts": int(now), "ms": ms, "model": model}
    log = (store.get(camp, TALK_KEY) or []) + [entry]
    store.put(camp, TALK_KEY, log[-TALK_KEEP:])
    return dict(entry, icon=card["icon"], c=card["c"])


def talk_lines(store, camp, mark=False):
    """Раздел turn.md: разговоры, которых мастер ещё не видел. mark=True — пометить показанными
    (ход ушёл мастеру); видеными они станут, когда мастер опубликует ответ на этот ход."""
    log = store.get(camp, TALK_KEY) or []
    fresh = [x for x in log if not x.get("seen")]
    if not fresh:
        return []
    out = ["## Разговоры игроков со второстепенными NPC (с прошлого ответа)", "",
           "(отвечала локальная нейросеть по твоим карточкам — за столом это уже прозвучало; если NPC сказал "
           "лишнее или не то — поправь в ответе, это твой мир)", ""]
    for x in fresh:
        out.append(f"- {x['who']} → {x['npc']}: «{x['q']}» — {x['npc']}: «{x['a']}»")
    out.append("")
    if mark:
        for x in fresh:
            x["shown"] = True
        store.put(camp, TALK_KEY, log)
    return out


def talk_seen(store, camp):
    log = store.get(camp, TALK_KEY) or []
    changed = False
    for x in log:
        if x.get("shown") and not x.get("seen"):
            x["seen"] = True
            changed = True
    if changed:
        store.put(camp, TALK_KEY, log)


# ---------- пересказы ответов мастера ----------
SUM_SYSTEM = (
    "Ты сжимаешь текст ведущего настольной ролевой игры для его собственной памяти. По-русски, 2–3 предложения, "
    "до 60 слов: кто из героев что сделал, чем кончилось, что узнали или получили, где и в каком положении "
    "остановилась сцена (кто ранен, кто рядом, что угрожает). Только факты из текста — ничего не добавляй и не "
    "оценивай. Имена и названия сохраняй точно. Без вступлений, списков и кавычек.")


def _prep(text):
    keep = [ln for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(("<!--", "🎲"))]
    return "\n".join(keep)[:7000]


def summarize(text, llm_url=None, chat=None):
    """Пересказ одного ответа или None (нет нейросети/ответ подозрительный)."""
    body = _prep(text)
    if len(body) < 350:          # короткий ответ и так помещается
        return None
    s, _, _ = (chat or llm.chat)([{"role": "system", "content": SUM_SYSTEM},
                                  {"role": "user", "content": body}],
                                 url=llm_url, max_tokens=220, temperature=0.1, timeout=120)
    s = re.sub(r"\s+", " ", s).strip().strip('"«»')
    if len(s) < 40 or len(s) > 900 or len(s) > len(body) * 0.8:
        return None
    return s


def summaries(store, camp):
    return store.get(camp, SUM_KEY) or {}


class _HelperHealth:
    def __init__(self):
        self.retry_at = 0
        self.notified = False
        self.errors = {}

    def failed(self, game, label, error):
        now = time.monotonic()
        key = " ".join(str(error).split())
        last, count = self.errors.get(key, (None, 0))
        if last is None:
            print(f"{label}: {key}")
            self.errors[key] = (now, 0)
        elif now - last >= 600:
            print(f"{label}: {key} (повторилось {count + 1} раз)")
            self.errors[key] = (now, 0)
        else:
            self.errors[key] = (last, count + 1)
        unavailable = isinstance(error, llm.LLMUnavailable) or (
            isinstance(error, llm.LLMError) and "no models loaded" in key.casefold())
        if unavailable:
            self.retry_at = now + 300
            if not self.notified:
                with game.lock:
                    game.notify_host("нейросеть-помощник (Claude Haiku / LM Studio) не отвечает: пересказы и хроника на паузе, мастер работает",
                                     log=False)
                self.notified = True
        return unavailable

    def succeeded(self):
        if self.retry_at:
            self.retry_at = 0
            print("нейросеть-помощник снова доступна")


def _process_job(game, health, mid, text, camp, chron):
    if _stopping.is_set() or time.monotonic() < health.retry_at:
        return

    def chat(*args, **kwargs):
        result = llm.chat(*args, **kwargs)
        health.succeeded()
        return result

    try:
        url, _ = llm.find(game.config.get("llm_url") or None)
        if not url and not llm.available()[0]:
            raise llm.LLMUnavailable("нет связи ни с Claude Haiku, ни с локальной нейросетью")
        if chron:
            try:
                _run_chronicle(game, mid, text, camp, url, chat=chat)
            except Exception as e:
                if health.failed(game, "Хроникёр не справился", e):
                    return
        if not _stopping.is_set() and str(mid) not in summaries(game.store, camp):
            s = summarize(text, llm_url=url, chat=chat) or ""
            sums = summaries(game.store, camp)
            sums[str(mid)] = s
            if len(sums) > SUM_KEEP:
                for k in sorted(sums, key=lambda k: int(k) if k.isdigit() else 0)[:-SUM_KEEP]:
                    sums.pop(k, None)
            game.store.put(camp, SUM_KEY, sums)
    except Exception as e:
        health.failed(game, "Пересказ ответа мастера не получился", e)


def _work():
    from . import game
    health = _HelperHealth()
    while True:
        job = _q.get()
        if job is None:
            return
        mid, text, camp, chron = job
        try:
            _process_job(game, health, mid, text, camp, chron)
        finally:
            _queued.discard((camp, mid))


def resume():
    _stopping.clear()


def stop():
    with _worker_lock:
        _stopping.set()
        worker = _worker["t"]
        if worker is not None and worker.is_alive():
            _q.put(None)
    if worker is not None:
        worker.join()
    with _worker_lock:
        _worker["t"] = None


def summarize_later(msgs, camp, chron=False):
    """Поставить ответы мастера в очередь на пересказ (фоновый поток, по одному); chron — ещё и хроникёр."""
    with _worker_lock:
        if _stopping.is_set():
            return
        if _worker["t"] is None or not _worker["t"].is_alive():
            _worker["t"] = threading.Thread(target=_work, daemon=True, name="sidekick")
            _worker["t"].start()
        for m in msgs:
            key = (camp, m["id"])
            if key in _queued:
                continue
            _queued.add(key)
            _q.put((m["id"], m["text"], camp, chron))


# ---------- хроникёр: место сам, задания/вещи/улики — черновиком мастеру ----------
CHRON_KEY = "chron"
SCENES = ("dungeon", "forest", "jungle", "plain", "mountains", "sea", "shore", "desert", "frost", "cursed",
          "town", "castle")

CHRON_SYSTEM = (
    "Ты — летописец настольной ролевой игры. Тебе дают новый текст ведущего и то, что сейчас записано "
    "(место, задания, вещи героев). Найди в тексте ведущего ТОЛЬКО явные перемены и верни один JSON без пояснений:\n"
    '{"moved": true/false, "place": "Место · область", "scene": "forest", '
    '"quests": [{"t": "точное название задания", "change": "done|fail|new|step", "note": "коротко"}], '
    '"items": [{"who": "имя героя", "item": "вещь", "change": "+|-", "qty": 1}], '
    '"money": [{"who": "имя героя", "gold": 150}], '
    '"clues": [{"t": "заголовок", "text": "что узнали"}]}\n'
    "Правила: moved=true только если отряд в тексте явно пришёл/переместился в другое место; иначе place пустой. "
    "scene — одно из: " + ", ".join(SCENES) + ". "
    "Задания — только из списка «Задания» (для done/fail/step название как в списке) или явно новое поручение (new). "
    "Вещи — только явно полученные, отданные, потерянные или потраченные героями (не деньги). "
    "Деньги — отдельно в money: gold в золотых, плюс получили, минус потратили/отдали. Улики — только важные новые факты. "
    "Ничего не выдумывай; нет перемен — пустые списки.")


def _json_obj(text):
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    import json
    try:
        v = json.loads(m.group(0))
        return v if isinstance(v, dict) else None
    except ValueError:
        return None


def _qs(s):
    return '"' + str(s).replace('"', "'").strip()[:200] + '"'


def chronicle(text, ctx, llm_url=None, chat=None):
    """→ {"place": (место, фон) | None, "lines": [готовые строки движка для мастера]} или None."""
    body = _prep(text)
    if len(body) < 200:
        return None
    info = (f"Сейчас записано — место: {ctx.get('place') or '—'} (фон {ctx.get('scene') or '—'})\n"
            f"Задания: {'; '.join(ctx.get('quests') or []) or 'нет'}\n"
            + "\n".join(f"Вещи {h}: {', '.join(it) or 'нет'}" for h, it in (ctx.get("items") or {}).items()))
    out, _, _ = (chat or llm.chat)([{"role": "system", "content": CHRON_SYSTEM},
                                    {"role": "user", "content": info + "\n\nНовый текст ведущего:\n" + body}],
                                   url=llm_url, max_tokens=600, temperature=0.1, timeout=150)
    v = _json_obj(out)
    if v is None:
        return None
    res = {"place": None, "lines": []}
    pl = str(v.get("place") or "").strip()[:120]
    sc = str(v.get("scene") or "").strip().lower()
    if v.get("moved") is True and len(pl) >= 3 and pl.lower() != str(ctx.get("place") or "").lower():
        res["place"] = (pl, sc if sc in SCENES else None)
    known = ctx.get("quests_raw") or []
    from . import journal as jr
    for q in v.get("quests") or []:
        if not isinstance(q, dict) or not q.get("t"):
            continue
        ch, note = str(q.get("change") or ""), str(q.get("note") or "")[:200]
        hit = jr.find_quest({"quests": known}, q["t"])
        if ch == "new" and not hit:
            res["lines"].append(f"quest {_qs(q['t'])} new" + (f" terms={_qs(note)}" if note else ""))
        elif hit and ch in ("done", "fail"):
            res["lines"].append(f"quest {_qs(hit['t'])} {ch}={_qs(note or ('выполнено' if ch == 'done' else 'провалено'))}")
        elif hit and ch == "step" and note:
            res["lines"].append(f"quest {_qs(hit['t'])} step={_qs(note)} state=done")
    heroes = {h.lower(): h for h in (ctx.get("items") or {})}
    for it in v.get("items") or []:
        if not isinstance(it, dict) or not it.get("item"):
            continue
        who = next((h for k, h in heroes.items() if str(it.get("who", "")).lower() in k or k.split()[0] in str(it.get("who", "")).lower()), None)
        if not who:
            continue
        sign = "-" if str(it.get("change")) == "-" else "+"
        qty = it.get("qty") if isinstance(it.get("qty"), int) and it.get("qty") > 1 else None
        res["lines"].append(f"item {who.split()[0]} {sign}{_qs(it['item'])}" + (f" x{qty}" if qty else ""))
    for mo in v.get("money") or []:
        if not isinstance(mo, dict):
            continue
        who = next((h for k, h in heroes.items() if str(mo.get("who", "")).lower() in k or k.split()[0] in str(mo.get("who", "")).lower()), None)
        try:
            g = int(round(float(mo.get("gold") or 0)))
        except (TypeError, ValueError):
            g = 0
        if who and g:
            res["lines"].append(f"money {who.split()[0]} {g:+d}")
    for c in (v.get("clues") or [])[:3]:
        if isinstance(c, dict) and c.get("t") and c.get("text"):
            res["lines"].append(f"clue {_qs(c['t'])} text={_qs(c['text'])}")
    res["lines"] = res["lines"][:12]
    return res


def chron_lines(store, camp, last_gm_id):
    """turn.md: что хроникёр сделал и предлагает по последнему ответу мастера."""
    c = store.get(camp, CHRON_KEY) or {}
    if not c or c.get("reply") != last_gm_id or not (c.get("lines") or c.get("place")):
        return []
    out = ["## Хроникёр (локальная нейросеть) по твоему прошлому ответу", ""]
    if c.get("place"):
        out.append(f"Сам поставил место: {c['place']}" + (f" · фон {c['scene']}" if c.get("scene") else "")
                   + " — не так, поправь командой place.")
    if c.get("lines"):
        out += ["Предлагает (проверь! что верно — скопируй в блок <!--engine-->, остальное игнорируй):"]
        out += ["  " + ln for ln in c["lines"]]
    out.append("")
    return out


def _run_chronicle(game, mid, text, camp, url, chat=None):
    from . import journal as jr
    with game.lock:
        if game.config["campaign"] != camp:
            return
        party = game.load_party() or {}
        jdata = jr.load(game.world_root())
    ctx = {"place": party.get("place"), "scene": party.get("scene"), "quests": jr.brief(jdata),
           "quests_raw": jdata.get("quests") or [],
           "items": {m.get("name", "?"): [str(i.get("name", i) if isinstance(i, dict) else i) for i in m.get("items") or []]
                     for m in party.get("members") or [] if isinstance(m, dict)}}
    res = chronicle(text, ctx, llm_url=url, chat=chat)
    if res is None:
        return
    rec = {"reply": mid, "lines": res["lines"]}
    with game.lock:
        if game.config["campaign"] != camp:
            return
        if res["place"]:
            p = game.load_party() or {}
            if p.get("place") == ctx["place"]:          # мастер сам не поменял за это время
                p["place"] = res["place"][0]
                if res["place"][1]:
                    p["scene"] = res["place"][1]
                game._write_party(p)
                game.send_all("party", game.public_party())
                rec.update(place=p["place"], scene=p.get("scene"))
        game.store.put(camp, CHRON_KEY, rec)
