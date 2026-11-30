"""📜 «Что мы знаем» — память отряда для игроков: локальная нейросеть отвечает на вопросы о сюжете
(«где мы оставили мать?», «кто такой Шаррах?») ТОЛЬКО по тому, что игроки уже слышали:

  • опубликованные ответы мастера из чата (то, что прочитано вслух за столом);
  • летопись chronicle.json (её и так видно в журнале);
  • «Ранее в…», место и описание NPC из party.json (без карточек NPC).

Папки мира (03_МИР, 99_ВЕДУЩИЙ…, 01_ТЕКУЩЕЕ), сейвы, конспект и скрытые записи мастера сюда НЕ попадают
никогда — там могут быть секреты. Нет в чате — нейросеть отвечает «не нашёл», а не угадывает.
"""
import json
import math
import os
import re
import threading

from . import llm
from .recall import _blocks, stem

WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё\-]{2,}")
STOP = set("""
как что это где когда какой какая какие какое ли или и в во на по за из у к ко от до для при про над под
мы вы они он она оно его её их нам нас вам вас мне меня тебя себя был была были было есть будет
кто кого кому чем чего зачем почему откуда куда сейчас тогда теперь ещё уже всё все весь вся также
наш наша наши наше ваш ваша там тут здесь этот эта эти этого того тот та те такой так очень бы же ведь
помню помнишь напомни скажи расскажи знаем знает забыли забыл говорил говорили сказал сказала было
""".split())
# одно понятие — разные слова; основы (stem) у «мать» и «матери» разные, поэтому список
FAMILY = [
    ("мать", "матер", "мама", "мамы", "маме", "маму", "мамой", "матуш", "матуш"),
    ("отец", "отца", "отцу", "отцом", "папа", "папы", "батюш", "батя", "бати"),
    ("брат", "брата", "брату", "братом", "братц"),
    ("сестр", "сестра"),
    ("сын", "сына", "сыну", "сыном", "сынок"),
    ("дочь", "дочер", "дочка", "дочки", "дочку"),
    ("жена", "жены", "жене", "жену", "женой", "супру"),
    ("муж", "мужа", "мужу", "мужем"),
]
BUDGET = 5200
TOP = 9

_cache = {"key": None, "items": [], "df": {}}
_lock = threading.Lock()


def _stems(text):
    return {stem(w) for w in WORD_RE.findall(text) if w.lower() not in STOP}


def _expand(terms):
    out = set(terms)
    for group in FAMILY:
        g = {stem(w) for w in group} | {w[:5] for w in group}   # «матуш» у длинных слов — первые 5 букв
        if out & g:
            out |= g
    return out


def _clean(text):
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"\[\[img:[^\]]*\]\]", "", text)
    return text.strip()


def collect(messages, party=None, chronicle=None):
    """Источники → [(метка, порядок, текст)]. Только то, что видели игроки."""
    out = []
    for m in messages or []:
        if m.get("kind") != "gm" or not m.get("text"):
            continue
        lab = f"Ход {m.get('round') or '?'}"
        for _line, body in _blocks(_clean(m["text"])) or [(0, _clean(m["text"]))]:
            out.append((lab, m.get("id", 0), body))
    for ch in chronicle or []:
        if not isinstance(ch, dict):
            continue
        for it in ch.get("items") or []:
            if isinstance(it, dict) and it.get("t"):
                out.append((f"Летопись · {ch.get('ch', '')} · {it.get('d', '')}".strip(" ·"),
                            (it.get("r") or 0) * 1000, str(it["t"])))
    p = party or {}
    rc = p.get("recap") or {}
    if isinstance(rc, dict) and rc.get("text"):
        out.append(("Ранее в…", 10 ** 12, str(rc["text"])))
    if p.get("place") or p.get("title"):
        out.append(("Сейчас", 10 ** 12 + 1, f"Где отряд сейчас: {p.get('place', '')}. {p.get('title', '')}"))
    for n in p.get("npc") or []:
        if isinstance(n, dict) and n.get("n") and n.get("d"):
            out.append(("NPC", 10 ** 12 - 1, f"{n['n']} — {n['d']}"))
    return out


def build(key, sources):
    with _lock:
        if key == _cache["key"]:
            return
        items, df = [], {}
        for lab, order, text in sources:
            st = _stems(text)
            items.append((lab, order, text, st))
            for s in st:
                df[s] = df.get(s, 0) + 1
        _cache.update(key=key, items=items, df=df)


def search(question, top=TOP, budget=BUDGET):
    terms = _expand(_stems(question))
    items, df = _cache["items"], _cache["df"]
    n = max(1, len(items))
    idf = {t: math.log(1 + n / (1 + df[t])) for t in terms if df.get(t)}
    if not idf:
        return []
    last = max((o for _l, o, _t, _s in items if o < 10 ** 11), default=1) or 1
    scored = []
    for lab, order, text, st in items:
        hit = [t for t in idf if t in st]
        if not hit:
            continue
        s = sum(idf[t] for t in hit) * (1 + 0.4 * (len(hit) - 1))
        s *= 1 + 0.25 * min(1.0, order / last)          # свежее чуть важнее: сведения могли измениться
        scored.append((s, lab, order, text))
    scored.sort(key=lambda x: -x[0])
    out, used = [], 0
    for s, lab, order, text in scored:
        if len(out) >= top or used + len(text) > budget:
            continue
        out.append({"label": lab, "order": order, "text": text})
        used += len(text)
    out.sort(key=lambda f: f["order"])                  # в промпт — по порядку событий
    return out


SYSTEM = (
    "Ты — память отряда в настольной ролевой игре. Тебе дают отрывки из того, что ведущий УЖЕ рассказал игрокам. "
    "Ответь на вопрос игрока по-русски, коротко (2–5 предложений), ТОЛЬКО по этим отрывкам, и после каждого факта "
    "ставь метку отрывка в квадратных скобках, например [Ход 41]. Отрывки идут по порядку событий: если сведения "
    "менялись, верь самым поздним и скажи, что раньше было иначе. Если ответа в отрывках нет — скажи «В записях "
    "не нашёл» и ничего не придумывай: никаких догадок о тайнах, планах злодеев и о том, что будет дальше.")


def ask(question, messages, party, chronicle, key, llm_url=None, chat=None):
    question = (question or "").strip()[:500]
    if len(question) < 3:
        raise ValueError("Задайте вопрос")
    build(key, collect(messages, party, chronicle))
    found = search(question)
    if not found:
        return {"answer": "В записях не нашёл ничего по этим словам — попробуйте спросить иначе (имя, место).",
                "sources": [], "ms": 0, "model": ""}
    ctx = "\n\n".join(f"--- [{f['label']}]\n{f['text']}" for f in found)
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Отрывки (по порядку событий):\n{ctx}\n\nВопрос игрока: {question}"}]
    text, ms, model = (chat or llm.chat)(msgs, url=llm_url, max_tokens=400, temperature=0.2, timeout=120)
    labs = []
    for f in found:
        if f["label"] not in labs:
            labs.append(f["label"])
    return {"answer": text.strip(), "sources": [{"book": lab, "page": ""} for lab in labs], "ms": ms,
            "model": model or ""}


def load_chronicle(world_root):
    try:
        with open(os.path.join(world_root, "chronicle.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []
