"""Журнал отряда как данные: journal.json в корне мира. Его читает страница журнала (общий шаблон
web/journal.html или своя страница мира через /world/journal.json), а мастер меняет командами движка:

  quest "Держать небо" tag="Отложено"            — поправить поля задания (tag, kind, giver, reward, terms, due)
  quest "Держать небо" step="Луна сдвинута" state=done   — шаг задания (state: done / now / next)
  quest "Держать небо" done="луну толкнули"       — выполнено → в «Выполнено и брошено»
  quest "Держать небо" fail="не успели"           — провалено
  quest "Найти мать" new kind=personal tag="Личное" giver="Игорян"   — новое задание
  clue "Ошейник" text="Знак на ошейнике тот же, что у культа" src="Ход 118"   — улика
  when "День 19 · 21 Листопада · утро"           — «когда мы» в шапке журнала

Сам движок файл не трогает: команды копятся в party["_journal_ops"] и применяются при публикации ответа
(вместе со всем черновиком мастера).
"""
import json
import os
import re

FILE = "journal.json"
QUEST_FIELDS = ("kind", "tag", "giver", "reward", "terms", "t")
STEP_STATES = ("done", "now", "next")


def path(root):
    return os.path.join(root, FILE)


def load(root):
    try:
        with open(path(root), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(root, data):
    p = path(root)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _norm(s):
    return re.sub(r"[^a-zа-я0-9]+", " ", str(s).lower().replace("ё", "е")).strip()


def find_quest(data, name):
    qs = data.get("quests") or []
    n = _norm(name)
    exact = [q for q in qs if _norm(q.get("t", "")) == n]
    if exact:
        return exact[0]
    part = [q for q in qs if n and (n in _norm(q.get("t", "")) or _norm(q.get("t", "")) in n)]
    if len(part) > 1:                                   # «мать» — целым словом, а не внутри «сломать»
        words = set(n.split())
        part = [q for q in part if words <= set(_norm(q.get("t", "")).split())] or part
    return part[0] if len(part) == 1 else None


def _done_key(data):
    return "doneQuests" if "doneQuests" in data else "done"


def apply(data, ops):
    """Применить команды к журналу. → (изменён ли, [строки отчёта мастеру])."""
    out, changed = [], False
    for op in ops or []:
        kind = op.get("op")
        if kind == "when":
            data["when"] = op["text"]
            out.append(f"(журнал: когда — {op['text']})")
            changed = True
        elif kind == "clue":
            clues = data.setdefault("clues", [])
            cid = "c" + str(len(clues) + 1)
            while any(c.get("id") == cid for c in clues):
                cid += "x"
            i = len(clues)
            clues.append({"id": cid, "t": op["t"], "d": op.get("text", ""), "text": op.get("text", ""),
                          "src": op.get("src", ""), "x": 3 + (i % 5) * 18, "y": 2 + (i // 5) * 16})
            out.append(f"(журнал: улика «{op['t']}»)")
            changed = True
        elif kind == "quest":
            q = find_quest(data, op["t"])
            if op.get("new"):
                if q:
                    out.append(f"(журнал: задание «{q['t']}» уже есть — правлю его)")
                else:
                    q = {"id": "q" + str(len(data.get("quests") or []) + 1), "t": op["t"], "kind": "side"}
                    data.setdefault("quests", []).append(q)
                    out.append(f"(журнал: новое задание «{op['t']}»)")
            if not q:
                names = ", ".join(f"«{x.get('t')}»" for x in data.get("quests") or [])
                out.append(f"(журнал: задания «{op['t']}» нет; есть: {names or 'никаких'})")
                continue
            for k in QUEST_FIELDS:
                if k in op.get("set", {}):
                    q[k] = op["set"][k]
            if "due" in op.get("set", {}):
                q["due"] = {"n": op["set"]["due"], "what": ""} if op["set"]["due"] else None
            if op.get("step"):
                q.setdefault("steps", []).append([op.get("state") or "now", op["step"]])
            if op.get("done") is not None or op.get("fail") is not None:
                res = op.get("done") if op.get("done") is not None else "провалено: " + (op.get("fail") or "")
                data["quests"] = [x for x in data["quests"] if x is not q]
                data.setdefault(_done_key(data), []).append([q.get("t", ""), q.get("giver", ""), res])
                out.append(f"(журнал: «{q.get('t')}» → {'выполнено' if op.get('done') is not None else 'провалено'})")
            else:
                out.append(f"(журнал: «{q.get('t')}» обновлено)")
            changed = True
    return changed, out


def brief(data):
    """Коротко для хроникёра и мастера: открытые задания с метками."""
    return [f"{q.get('t')}" + (f" [{q['tag']}]" if q.get("tag") else "") for q in data.get("quests") or []]
