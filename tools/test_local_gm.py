"""Проверка локальной нейросети (LM Studio) в роли мастера на 5 ходах.

Устройство как в DnD Clode: кубы и урон считает движок (dndapp/engine), правила подтягиваются из книг
(dndapp/books), нейросеть только рассказывает. Сценарий тестовый, не из ваших кампаний.

Запуск: python tools/test_local_gm.py  (или по ходу: run_turn(1..5))
Итог — data/тест_локального_мастера.md
"""
import json
import os
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from dndapp import books  # noqa: E402
from dndapp.engine import board as eb  # noqa: E402

URL = "http://127.0.0.1:1234/v1/chat/completions"
OUT = os.path.join(ROOT, "data", "тест_локального_мастера.md")

SYSTEM = """Ты — мастер настольной игры D&D 5e. Пиши по-русски, живо и коротко: 120–220 слов на ход.
Правила стиля:
- Обращайся к игрокам на «вы», героев называй по именам.
- Реплики NPC — с новой строки: Имя: «реплика». У каждого NPC свой голос.
- Кубы НЕ бросай и цифры НЕ придумывай: все броски, попадания, урон и хиты уже посчитал движок — бери их из блока «ИТОГИ ДВИЖКА» как есть.
- В бою сначала описывай действия всех героев, потом врагов.
- Хиты врагов игрокам не называй числом — только словами (ранен, еле стоит, повержен).
- «ЗАМЕТКИ МАСТЕРА» — секреты. Не раскрывай их, пока в заметке не сказано, что условие выполнено.
- Если дан отрывок правил — следуй ему.
- Заканчивай ход вопросом «Что делаете?» (кроме финала сцены)."""

PARTY = {"members": [
    {"name": "Борин Камнебород", "bars": [{"label": "HP", "cur": 28, "max": 28}], "text": "Ур. 3 · дварф-воин · КД 17 · СИЛ +3",
     "speed": 7.5},
    {"name": "Лира Тень", "bars": [{"label": "HP", "cur": 19, "max": 19}], "text": "Ур. 3 · эльфийка-плутовка · КД 15 · ЛОВ +3",
     "speed": 9},
]}

SCENE = """Сцена: таверна «Хромой гусь» в деревне Ольховка, вечер, дождь. За стойкой трактирщик Мирон (ворчливый, любит сплетни).
В углу — женщина в сером плаще, Вейра (сюжетный NPC). Отряд пришёл искать пропавшего сына старосты, Тима."""

GM_NOTES = """Вейра — беглая жрица из храма Лунного Круга. Тим не пропал сам: его увели разбойники «Чёрного Пса» по заказу
храма, потому что мальчик видит пророческие сны. Вейра знает, где лагерь (старая мельница у реки),
но расскажет, ТОЛЬКО если герои защитят её от разбойников или убедят (Убеждение СЛ 14).
Разбойники пришли в таверну за Вейрой."""

TURNS = [
    {"title": "1. Второстепенный NPC: трактирщик",
     "players": "Борин: подхожу к стойке, заказываю эль и спрашиваю трактирщика про пропавшего мальчишку Тима.\n"
                "Лира: тихо осматриваю зал — кто тут странный?",
     "engine": "check Лира МДР+3 13 label=Внимательность",
     "notes": ""},
    {"title": "2. Сюжетный NPC: тайна Вейры",
     "players": "Лира: подсаживаюсь к женщине в сером: «Вы ведь не местная. Что знаете о мальчике?»\n"
                "Борин: стою рядом, хмуро молчу, рука на топоре.",
     "engine": "check Лира ХАР+2 14 label=Убеждение",
     "notes": "Если Убеждение провалено — Вейра уклоняется и лжёт, лагерь НЕ называет."},
    {"title": "3. Бой, раунд 1",
     "players": "В таверну врываются трое разбойников в чёрных повязках, главарь кричит: «Серая, на выход!»\n"
                "Борин: бросаюсь на главаря, бью топором.\nЛира: с фланга стреляю из короткого лука в ближайшего разбойника.",
     "engine": "board town 16x12 seed=4\nprop none rect A1-P12\nmove Борин E6\nmove Лира C8\n"
               "add them \"Главарь Пёс\" hp=22 ac=14 at=F6\nadd them \"Разбойник\" x2 hp=11 ac=12\n"
               "move \"Разбойник 1\" H8\nmove \"Разбойник 2\" G4\ninit\n"
               "atk Борин \"Главарь Пёс\" +5 1d12+3 рубящий\natk Лира \"Разбойник 1\" +5 1d6+3 колющий\n"
               "atk \"Главарь Пёс\" Борин +4 1d8+2 рубящий\natk \"Разбойник 2\" Лира +3 1d6+1 рубящий",
     "notes": ""},
    {"title": "4. Бой, раунд 2 + правило (захват)",
     "players": "Борин: хватаю главаря за горло — захват! Хочу прижать его к стойке.\n"
                "Лира: добиваю раненого разбойника кинжалом.",
     "engine": "save \"Главарь Пёс\" СИЛ 13 — против захвата Борина\natk Лира \"Разбойник 1\" +5 1d4+3 колющий\n"
               "atk \"Разбойник 2\" Борин +3 1d6+1 рубящий",
     "rules": "как работает захват",
     "notes": "Если главарь схвачен и разбойник 1 повержен — разбойник 2 бросает оружие и сдаётся."},
    {"title": "5. Допрос и сюжетный поворот",
     "players": "Борин: прижимаю главаря: «Где мальчик? Говори!»\nЛира: поворачиваюсь к Вейре: «Они пришли за вами. Теперь расскажете?»",
     "engine": "check Борин СИЛ+3 12 label=Запугивание",
     "notes": "Герои защитили Вейру — условие выполнено: она называет старую мельницу у реки. "
              "Главарь при успешном Запугивании признаётся, что заказчик — «люди в белом с лунами на плащах»."},
]


def _post(messages):
    body = {"messages": messages, "max_tokens": 700, "temperature": 0.7, "stream": False}
    req = urllib.request.Request(URL, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=240) as r:
        data = json.loads(r.read().decode("utf-8"))
    txt = data["choices"][0]["message"]["content"] or ""
    if "</think>" in txt:
        txt = txt.split("</think>", 1)[1]
    use = data.get("usage") or {}
    return txt.strip(), time.time() - t0, use.get("completion_tokens", 0), use.get("prompt_tokens", 0)


STATE = {"eng": None, "history": [], "log": []}


def run_turn(i):
    t = TURNS[i - 1]
    if STATE["eng"] is None:
        STATE["eng"] = eb.Engine(eb.new_board(), json.loads(json.dumps(PARTY)))
    eng = STATE["eng"]
    out = []
    for ln in t["engine"].splitlines():
        cmd = ln.split(" — ")[0]
        try:
            out += eng.run(cmd)
        except Exception as e:
            out.append(f"(ошибка движка: {e})")
    rules = ""
    if t.get("rules"):
        books.build(os.path.join(ROOT, "data"), None)
        found = books.search(t["rules"])[:2]
        rules = "\n\n".join(f"[{f['book']}, {books.ref(f['page'])}]\n{f['text'][:1500]}" for f in found)
    board = "\n".join(eng.summary()) if eng.b.get("on") else ""
    user = (f"{SCENE}\n\nЗАМЕТКИ МАСТЕРА (секрет):\n{GM_NOTES}\n{t['notes']}\n\n"
            + (f"ОТРЫВОК ПРАВИЛ:\n{rules}\n\n" if rules else "")
            + (f"ПОЛЕ БОЯ (для мастера):\n{board}\n\n" if board else "")
            + f"ИТОГИ ДВИЖКА:\n" + "\n".join(out) + f"\n\nЗАЯВКИ ИГРОКОВ:\n{t['players']}")
    msgs = [{"role": "system", "content": SYSTEM}] + STATE["history"][-4:] + [{"role": "user", "content": user}]
    txt, sec, ntok, ptok = _post(msgs)
    STATE["history"] += [{"role": "user", "content": f"ЗАЯВКИ ИГРОКОВ:\n{t['players']}"}, {"role": "assistant", "content": txt}]
    STATE["log"].append({"title": t["title"], "players": t["players"], "engine": out, "rules": bool(rules),
                         "answer": txt, "sec": round(sec, 1), "tok": ntok, "ptok": ptok})
    save()
    return f"{t['title']}: {sec:.1f} с, {ntok} ток., промпт {ptok}"


def save():
    lines = ["# Тест локального мастера (Gemma 4 12B через LM Studio)", "",
             "Кубы и урон — движок DnD Clode, правила — справка по книгам, рассказ — нейросеть.", ""]
    for r in STATE["log"]:
        lines += [f"## {r['title']}", "", f"*{r['sec']} с · {r['tok']} токенов ответа · {r['ptok']} токенов запроса*", "",
                  "**Заявки:**", "", r["players"], "", "**Движок:**", "", "```", *r["engine"], "```", "",
                  "**Мастер (Gemma):**", "", r["answer"], ""]
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


if __name__ == "__main__":
    for n in range(1, len(TURNS) + 1):
        print(run_turn(n))
