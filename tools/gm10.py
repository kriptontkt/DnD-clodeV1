#!/usr/bin/env python3
"""gm10.py — быстрые правки мастера для DnD Local одной командой.

Работает с копией папки кампании (или прямо с ней). Одна команда меняет и панель
отряда (party.json), и Журнал отряда (journal.json) — цифры не расходятся.

  gm10.py [DIR] turn                        текущий ход и строка-заголовок ответа
  gm10.py DIR header                        только строка-заголовок для reply.md (первая строка ответа)
  gm10.py DIR reply FILE                    проверить, что у готового reply.md верный заголовок
  gm10.py DIR roll "Алгебра, секира" 1d20+9 [--dc 15] [--adv|--dis] [--t 6]
                                            честный бросок: строка 🎲 + запись в журнал бросков
  gm10.py DIR dmg "Алгебра, урон" 1d12+5+1d10 [--t 6]   бросок урона с разбором кубов
  gm10.py DIR hero Алгебра hp=-12 Заряды=+1 Пыл=-2 text="…" item+="Факел|2 шт" item-=Факел
                                            hp/mana/любая полоса: =N, =+N, =-N, =max
  gm10.py DIR title "30 Листопада 1047 ОЗ · ~00:30 · Палата Колокола" [place=…] [scene=…]
  gm10.py DIR note "текст"                  дописать в скрытый файл ведущего (ДО бросков)
  gm10.py DIR show                          коротко: все герои и полосы
"""
import json, os, re, sys, glob, random
from datetime import datetime

if __package__:
    from ._paths import data_dir
else:
    from _paths import data_dir

R = random.SystemRandom()


def jload(p):
    return json.load(open(p, encoding="utf-8"))


def jsave(p, d):
    json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def find_member(members, name):
    name = name.lower()
    for m in members:
        if m["name"].lower().startswith(name) or name in m["name"].lower():
            return m
    sys.exit(f"Нет героя «{name}»")


def apply_val(cur, mx, expr):
    if expr == "max":
        return mx
    if expr[:1] in "+-":
        v = cur + int(expr)
    else:
        v = int(expr)
    return max(0, min(mx, v)) if mx is not None else max(0, v)


def hidden_file(d):
    for f in glob.glob(os.path.join(d, "99_*", "Скрыт*.txt")):
        return f
    return os.path.join(d, "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ", "Скрытое_Ведущего.txt")


def rolls_file(d):
    return os.path.join(d, "03_ЖУРНАЛ_БРОСКОВ.txt")


def log_roll(d, t, line):
    with open(rolls_file(d), "a", encoding="utf-8") as f:
        f.write((f"Ход {t} · " if t else "") + line + "\n")


def roll_expr(expr):
    """1d20+5, 2d6+1d10+3 → (итог, разбор)."""
    total, parts, dice = 0, [], []
    for sign, term in re.findall(r"([+-]?)\s*(\d*d\d+|\d+)", expr.replace(" ", "")):
        k = -1 if sign == "-" else 1
        if "d" in term:
            n, s = term.split("d")
            rs = [R.randint(1, int(s)) for _ in range(int(n or 1))]
            dice += rs
            total += k * sum(rs)
            parts += [str(x) for x in rs]
        else:
            total += k * int(term)
            parts.append(("−" if k < 0 else "") + term)
    return total, parts, dice


def main():
    commands = {"turn", "header", "reply", "roll", "dmg", "hero", "title", "note", "show"}
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help"):
        sys.exit(__doc__)
    root = data_dir()
    if argv[0] in commands or os.environ.get("DND_AUTOGM_DATA"):
        if argv[0] not in commands:
            argv = argv[1:]  # Old DIR syntax must not bypass the active data override.
        if not argv:
            sys.exit(__doc__)
        cmd, *args = argv
        d = os.path.join(root, "campaigns", jload(os.path.join(root, "config.json"))["campaign"])
        tm = os.path.join(root, "turn.md")
    else:
        if len(argv) < 2:
            sys.exit(__doc__)
        d, cmd, *args = argv
        tm = os.path.join(d, "..", "..", "turn.md")
    opts = {}
    rest = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--adv", "--dis"):
            opts[a] = True
        elif a in ("--dc", "--t"):
            opts[a] = args[i + 1]; i += 1
        else:
            rest.append(a)
        i += 1
    t = opts.get("--t")

    if cmd in ("turn", "header", "reply"):
        s = open(tm, encoding="utf-8").read()
        hm = re.search(r"<!-- dnd-reply [^>]*?round=\"\d+\"(?! kind)[^>]*-->", s)
        hdr = hm.group(0) if hm else None
        if cmd == "turn":
            print(s[s.rfind("## Текущий ход"):] if "## Текущий ход" in s else s[-3000:])
            print("\nЗаголовок ответа (первая строка reply.md):\n" + (hdr or "(ход не ждёт ответа)"))
        elif cmd == "header":
            print(hdr or "(ход не ждёт ответа — см. turn.md)")
        else:
            first = open(rest[0], encoding="utf-8-sig").readline().strip()
            print("ок: заголовок совпадает" if hdr and first == hdr else
                  f"НЕ СОВПАДАЕТ.\n  в файле: {first[:120]}\n  нужно:   {hdr}")

    elif cmd == "roll":
        label, expr = rest[0], rest[1]
        m = re.match(r"1?d20([+-]\d+)?$", expr.replace(" ", ""))
        mod = int(m.group(1) or 0) if m else 0
        a, b = R.randint(1, 20), R.randint(1, 20)
        if "--adv" in opts:
            k = max(a, b); face = f"d20: {a} и {b} → {k}"
        elif "--dis" in opts:
            k = min(a, b); face = f"d20: {a} и {b} → {k}"
        else:
            k = a; face = f"d20: {a}"
        tot = k + mod
        line = f"{label}: {face} · модификатор {mod:+d} · итого {tot}"
        if "--dc" in opts:
            dc = int(opts["--dc"])
            res = "КРИТ" if k == 20 else "провал" if k == 1 else ("успех" if tot >= dc else "провал")
            line += f" · DC {dc} · {res}"
        elif k in (1, 20):
            line += " · " + ("КРИТ" if k == 20 else "единица")
        print("🎲 " + line)
        log_roll(d, t, line)

    elif cmd == "dmg":
        label, expr = rest[0], rest[1]
        tot, parts, _ = roll_expr(expr)
        line = f"{label}: {expr} = {' + '.join(parts)} = {tot}"
        print(line)
        log_roll(d, t, line)

    elif cmd == "hero":
        pj, jj = os.path.join(d, "party.json"), os.path.join(d, "journal.json")
        p = jload(pj)
        j = jload(jj) if os.path.exists(jj) else None
        m = find_member(p["members"], rest[0])
        h = None
        if j:
            for x in j.get("heroes", []):
                if x["name"] == m["name"]:
                    h = x
        for kv in rest[1:]:
            if kv.startswith("item+="):
                nm, _, note = kv[6:].partition("|")
                it = {"name": nm, "note": note} if note else nm
                m.setdefault("items", []).append(it)
                if h is not None: h.setdefault("items", []).append(it)
                continue
            if kv.startswith("item-="):
                nm = kv[6:]
                f = lambda it: (it["name"] if isinstance(it, dict) else it) != nm
                m["items"] = [it for it in m.get("items", []) if f(it)]
                if h is not None: h["items"] = [it for it in h.get("items", []) if f(it)]
                continue
            key, _, val = kv.partition("=")
            if key == "text":
                m["text"] = val; continue
            lab = {"hp": "HP", "mana": "Мана"}.get(key.lower(), key)
            bar = next((b for b in m["bars"] if b["label"].lower() == lab.lower()), None)
            if not bar:
                sys.exit(f"У {m['name']} нет полосы «{lab}»")
            bar["cur"] = apply_val(bar["cur"], bar.get("max"), val)
            if h is not None:
                if lab == "HP": h["hp"] = [bar["cur"], bar["max"]]
                elif lab == "Мана": h["mana"] = [bar["cur"], bar["max"]]
        jsave(pj, p)
        if j: jsave(jj, j)
        print(m["name"] + ": " + " · ".join(f"{b['label']} {b['cur']}/{b.get('max','')}" for b in m["bars"]))

    elif cmd == "title":
        pj = os.path.join(d, "party.json")
        p = jload(pj)
        p["title"] = rest[0]
        for kv in rest[1:]:
            k, _, v = kv.partition("=")
            p[k] = v
        jsave(pj, p)
        jj = os.path.join(d, "journal.json")
        if os.path.exists(jj):
            j = jload(jj); j["when"] = rest[0]; jsave(jj, j)
        print("ok")

    elif cmd == "note":
        with open(hidden_file(d), "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%d.%m.%Y, %H:%M}] {rest[0]}\n")
        print("записано")

    elif cmd == "show":
        p = jload(os.path.join(d, "party.json"))
        print(p.get("title", ""))
        for m in p["members"]:
            print(" ", m["name"] + ": " + " · ".join(f"{b['label']} {b['cur']}/{b.get('max','')}" for b in m["bars"]))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
