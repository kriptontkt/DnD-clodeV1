#!/usr/bin/env python3
"""Боевой счётчик мастера DnD Local.

Хранит всех участников боя в скрытом JSON кампании, бросает кубики по-настоящему,
сам применяет броню (−N к урону), реакции (Звёздный щит), провалы спасбросков от
смерти и печатает готовые строки 🎲 для ответа. `sync` обновляет party.json.

Примеры:
  combat.py new
  combat.py add "Алгебра" --member "Алгебра Пацци" --hp 93 --ac 14 --mana 49 --mana-max 50 --side us \
            --shield 2:2d10:5:10
  combat.py add "Латник" --count 20 --hp 22 --ac 16 --side them
  combat.py set Алгебра ac=17 reduce=3 note="гравиброня, ускорение"
  combat.py mana Алгебра -7
  combat.py atk "Баллиста №1" Алгебра --bonus 7 --dmg 3d10
  combat.py atk Алгебра "Латник 3" --bonus 8 --dmg 1d8+3+2d10 --label "удар с «Тоннами в кулак»" --cost 2
  combat.py area "Латник 1-9" "Печатник 1" --dc 16 --mod 1 --dmg 4d10 --half --label "Звезда-кулак" --by Алгебра --cost 6
  combat.py death Алгебра
  combat.py round          # новый раунд: реакции снова доступны
  combat.py show
  combat.py sync           # HP/мана героев и трекер боя → party.json
"""
import argparse, json, os, random, re, sys

if __package__:
    from ._paths import data_dir
else:
    from _paths import data_dir

RNG = random.SystemRandom()
ROOT = data_dir()


def campaign_dir():
    cfg = json.load(open(os.path.join(ROOT, "config.json"), encoding="utf-8"))
    return os.path.join(ROOT, "campaigns", cfg["campaign"])


def state_path():
    d = os.path.join(campaign_dir(), "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "combat.json")


def load():
    p = state_path()
    if os.path.exists(p):
        return json.load(open(p, encoding="utf-8"))
    return {"round": 1, "units": {}}


def save(st):
    p = state_path()
    tmp = p + ".tmp"
    json.dump(st, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, p)


# ---------- кубики ----------
TERM = re.compile(r"([+-]?)\s*(?:(\d*)d(\d+)|(\d+))")


def roll_expr(expr, crit=False):
    """'2d6+4+1d10' → (итог, текст «6+1+4»). На крите кубики удваиваются (бросаются вдвое)."""
    total, parts = 0, []
    for sign, n, sides, flat in TERM.findall(expr.replace(" ", "")):
        k = -1 if sign == "-" else 1
        if sides:
            cnt = int(n or 1) * (2 if crit else 1)
            for _ in range(cnt):
                v = RNG.randint(1, int(sides))
                total += k * v
                parts.append(str(v) if k > 0 else f"−{v}")
        else:
            total += k * int(flat)
            parts.append(flat if k > 0 else f"−{flat}")
    return max(total, 0), "+".join(parts).replace("+−", "−")


def d20(adv=False, dis=False):
    a = RNG.randint(1, 20)
    if adv == dis:
        return a, f"{a}"
    b = RNG.randint(1, 20)
    pick = max(a, b) if adv else min(a, b)
    return pick, f"{a} и {b} → {pick}"


# ---------- участники ----------
def expand(st, names):
    """'Латник 1-9' → Латник 1 … Латник 9; точное имя или единственное совпадение по началу."""
    out = []
    for nm in names:
        m = re.match(r"^(.*?)\s*(\d+)-(\d+)$", nm)
        if m:
            out += [f"{m.group(1)} {i}" for i in range(int(m.group(2)), int(m.group(3)) + 1)]
            continue
        if nm in st["units"]:
            out.append(nm)
            continue
        hits = [k for k in st["units"] if k.lower().startswith(nm.lower())]
        if len(hits) == 1:
            out.append(hits[0])
        else:
            sys.exit(f"Не понял, кто это: «{nm}». Варианты: {', '.join(hits) or 'нет'}")
    return [n for n in out if n in st["units"]] if out else out


def unit(st, name, must=True):
    n = expand(st, [name])[0] if must else name
    return n, st["units"][n]


def alive_tag(u):
    if u["hp"] > 0:
        return ""
    if u.get("member"):
        return " · без сознания" + (f" · провалы {u.get('fails', 0)}/3" if u.get("fails") else "")
    return " · повержен"


def apply_damage(st, name, dmg, crit=False, label=""):
    """Броня, реакция-щит, 0 HP. Возвращает строки 🎲/пояснения."""
    u = st["units"][name]
    lines = []
    red = int(u.get("reduce", 0))
    final = dmg
    if red and final > 0:
        final = max(final - red, 0)
        lines.append(f"броня −{red} · итого {final}")
    sh = u.get("shield")
    if sh and final >= sh.get("min_dmg", 10) and not u.get("shield_used") \
            and u.get("mana", 0) >= sh.get("min_mana", 5) and u["hp"] > 0:
        cost = sh.get("cost", 2)
        val, txt = roll_expr(sh.get("dice", "2d10"))
        u["mana"] -= cost
        u["shield_used"] = True
        final = max(final - val, 0)
        lines.append(f"🎲 {sh.get('name', 'Звёздный щит')} (реакция, {cost} маны): {sh.get('dice', '2d10')}: {txt} · итого {val} · урон {final}")
    if u["hp"] <= 0 and u.get("member") and final > 0:
        u["fails"] = u.get("fails", 0) + (2 if crit else 1)
        u["stable"] = False
        lines.append(f"удар по лежащему без сознания: провал спасброска от смерти · {min(u['fails'], 3)} из 3"
                     + (" · ПОГИБ" if u["fails"] >= 3 else ""))
        return lines, final
    before = u["hp"]
    u["hp"] = max(u["hp"] - final, 0)
    if before > 0 and u["hp"] == 0:
        over = final - before
        if u.get("member"):
            if over >= u.get("max", 0):
                u["fails"] = 3
                lines.append("мгновенная смерть: остаток урона не меньше максимума HP")
            else:
                lines.append("0 HP — без сознания")
        else:
            lines.append("повержен")
    return lines, final


def fmt_mod(m):
    return f"+{m}" if m >= 0 else f"−{-m}"


# ---------- команды ----------
def cmd_new(a):
    save({"round": 1, "units": {}})
    print("Новый бой: участников нет.")


def cmd_add(a):
    st = load()
    names = [f"{a.name} {i}" for i in range(1, a.count + 1)] if a.count > 1 else [a.name]
    for n in names:
        u = {"hp": a.hp, "max": a.max or a.hp, "ac": a.ac, "side": a.side}
        if a.member:
            u["member"] = a.member
        if a.mana is not None:
            u["mana"] = a.mana
            u["mana_max"] = a.mana_max or a.mana
        if a.reduce:
            u["reduce"] = a.reduce
        if a.shield:
            cost, dice, min_mana, min_dmg = (a.shield.split(":") + ["2", "2d10", "5", "10"])[:4]
            u["shield"] = {"name": "Звёздный щит", "cost": int(cost), "dice": dice,
                           "min_mana": int(min_mana), "min_dmg": int(min_dmg)}
        if a.note:
            u["note"] = a.note
        st["units"][n] = u
    save(st)
    print(f"Добавлено: {', '.join(names)}")


def cmd_set(a):
    st = load()
    for n in expand(st, [a.name]):
        u = st["units"][n]
        for kv in a.pairs:
            k, v = kv.split("=", 1)
            if v.lstrip("-").isdigit():
                v = int(v)
            elif v in ("", "none", "null"):
                u.pop(k, None)
                continue
            u[k] = v
    save(st)
    cmd_show(a)


def cmd_rm(a):
    st = load()
    for n in expand(st, a.names):
        st["units"].pop(n, None)
    save(st)
    print("Убрано.")


def cmd_mana(a):
    st = load()
    n, u = unit(st, a.name)
    u["mana"] = max(min(u.get("mana", 0) + a.delta, u.get("mana_max", 10 ** 6)), 0)
    save(st)
    print(f"{n}: мана {u['mana']}/{u.get('mana_max', '?')}")


def cmd_heal(a):
    st = load()
    n, u = unit(st, a.name)
    if a.amount_expr:
        val, txt = roll_expr(a.amount_expr)
        print(f"🎲 {a.label or 'Лечение'}: {a.amount_expr}: {txt} · итого {val}")
    else:
        val = a.amount
    if u["hp"] <= 0:
        u["fails"] = 0
        u["stable"] = True
    u["hp"] = min(u["hp"] + val, u["max"])
    save(st)
    print(f"{n}: HP {u['hp']}/{u['max']}")


def cmd_dmg(a):
    st = load()
    for n in expand(st, a.names):
        lines, final = apply_damage(st, n, a.amount, crit=a.crit) if not a.raw else ([], a.amount)
        if a.raw:
            st["units"][n]["hp"] = max(st["units"][n]["hp"] - a.amount, 0)
        for l in lines:
            print(f"  {n}: {l}")
        u = st["units"][n]
        print(f"{n}: HP {u['hp']}/{u['max']}{alive_tag(u)}")
    save(st)


def cmd_atk(a):
    st = load()
    att = a.attacker
    if att in st["units"] or any(k.lower().startswith(att.lower()) for k in st["units"]):
        try:
            att = expand(st, [att])[0]
        except SystemExit:
            pass
    if a.cost:
        st["units"][att]["mana"] = st["units"][att].get("mana", 0) - a.cost
    for tname in expand(st, a.targets):
        t = st["units"][tname]
        ac = a.ac if a.ac is not None else t["ac"]
        r, rtxt = d20(a.adv, a.dis)
        tot = r + a.bonus
        lab = a.label or f"{att} по {tname}"
        if a.adv or a.dis:
            lab += " (с преимуществом)" if a.adv else " (с помехой)"
        if r == 20:
            res, hit, crit = "критическое попадание", True, True
        elif r == 1:
            res, hit, crit = "критический промах", False, False
        else:
            hit, crit = tot >= ac, False
            res = "попадание" if hit else "промах"
        print(f"🎲 {lab}: d20: {rtxt} · модификатор {fmt_mod(a.bonus)} · итого {tot} · КД {ac} · {res}")
        if hit:
            dmg, dtxt = roll_expr(a.dmg, crit)
            print(f"🎲 Урон: {a.dmg}{' (крит)' if crit else ''}: {dtxt} · итого {dmg}")
            lines, _ = apply_damage(st, tname, dmg, crit=crit)
            for l in lines:
                print(("" if l.startswith("🎲") else "   ") + l)
        u = st["units"][tname]
        print(f"   → {tname}: HP {u['hp']}/{u['max']}{alive_tag(u)}")
    save(st)
    if a.cost:
        print(f"   ({att}: мана {st['units'][att].get('mana')})")


def cmd_area(a):
    st = load()
    if a.by and a.cost:
        n, u = unit(st, a.by)
        u["mana"] = u.get("mana", 0) - a.cost
    mods = {}
    for part in (a.mods or "").split(","):
        if "=" in part:
            k, v = part.rsplit("=", 1)
            mods[k.strip()] = int(v)
    dmg, dtxt = roll_expr(a.dmg)
    lab = a.label or "Урон по площади"
    print(f"🎲 {lab}: {a.dmg}: {dtxt} · итого {dmg}" + (f" · спасбросок DC {a.dc} — половина" if a.half else ""))
    for tname in expand(st, a.targets):
        mod = mods.get(tname, a.mod)
        r, rtxt = d20(a.adv, a.dis)
        ok = (r + mod) >= a.dc and r != 1
        got = (dmg // 2 if a.half else 0) if ok else dmg
        print(f"🎲 {tname}, спасбросок: d20: {rtxt} · модификатор {fmt_mod(mod)} · итого {r + mod} · DC {a.dc} · "
              f"{'спасся' if ok else 'провал'} · урон {got}")
        if got:
            lines, _ = apply_damage(st, tname, got)
            for l in lines:
                print(("" if l.startswith("🎲") else "   ") + l)
        u = st["units"][tname]
        print(f"   → {tname}: HP {u['hp']}/{u['max']}{alive_tag(u)}")
    save(st)


def cmd_check(a):
    r, rtxt = d20(a.adv, a.dis)
    tot = r + a.mod
    res = "критический успех" if r == 20 else "критический провал" if r == 1 else ("успех" if tot >= a.dc else "провал")
    print(f"🎲 {a.label}: d20: {rtxt} · модификатор {fmt_mod(a.mod)} · итого {tot} · DC {a.dc} · {res}")


def cmd_roll(a):
    tot, txt = roll_expr(a.expr)
    print(f"🎲 {a.label}: {a.expr}: {txt} · итого {tot}")


def cmd_contest(a):
    ra, ta = d20(a.a_adv, a.a_dis)
    rb, tb = d20(a.b_adv, a.b_dis)
    A, B = ra + a.a_mod, rb + a.b_mod
    win = a.a_label if A > B else a.b_label + " (ничья — держится защитник)" if A == B else a.b_label
    print(f"🎲 {a.a_label}: d20: {ta} · модификатор {fmt_mod(a.a_mod)} · итого {A}")
    print(f"🎲 {a.b_label}: d20: {tb} · модификатор {fmt_mod(a.b_mod)} · итого {B} · верх: {win}")


PARSER = None


def cmd_batch(a):
    """Все броски хода одним вызовом: по команде на строку (как в командной строке, без «combat.py»).
    Пустые строки и строки с # пропускаются; строка «## текст» печатается как заголовок."""
    import shlex
    src = open(a.file, encoding="utf-8") if a.file else sys.stdin
    for line in src:
        line = line.strip()
        if not line:
            continue
        if line.startswith("##"):
            print("\n" + line); continue
        if line.startswith("#"):
            continue
        try:
            sub = PARSER.parse_args(shlex.split(line))
        except SystemExit:
            print(f"!! не понял строку: {line}"); continue
        if sub.f is cmd_batch:
            continue
        sub.f(sub)


def cmd_death(a):
    st = load()
    n, u = unit(st, a.name)
    r = RNG.randint(1, 20)
    if r == 20:
        u["hp"], u["fails"], u["succ"] = 1, 0, 0
        res = "20 — встаёт с 1 HP"
    elif r == 1:
        u["fails"] = u.get("fails", 0) + 2
        res = "критический провал — два провала"
    elif r >= 10:
        u["succ"] = u.get("succ", 0) + 1
        res = "успех"
        if u["succ"] >= 3:
            u["stable"] = True
            res += " · стабилен"
    else:
        u["fails"] = u.get("fails", 0) + 1
        res = "провал"
    tail = f" · провалы {min(u.get('fails', 0), 3)}/3 · успехи {u.get('succ', 0)}/3"
    if u.get("fails", 0) >= 3:
        tail += " · ПОГИБ"
    print(f"🎲 {n}, спасбросок от смерти: d20: {r} · {res}{tail}")
    save(st)


def cmd_round(a):
    st = load()
    st["round"] = st.get("round", 1) + 1
    for u in st["units"].values():
        u.pop("shield_used", None)
    save(st)
    print(f"Раунд {st['round']}: реакции снова доступны.")


def cmd_show(a=None):
    st = load()
    print(f"Раунд {st.get('round', 1)}")
    for side in ("us", "them", "other"):
        rows = [(n, u) for n, u in st["units"].items() if u.get("side", "other") == side]
        if not rows:
            continue
        print({"us": "— наши", "them": "— враги", "other": "— прочие"}[side])
        for n, u in rows:
            extra = []
            if "mana" in u:
                extra.append(f"мана {u['mana']}/{u.get('mana_max')}")
            extra.append(f"КД {u['ac']}")
            if u.get("reduce"):
                extra.append(f"−{u['reduce']} урона")
            if u.get("shield"):
                extra.append("щит " + ("потрачен" if u.get("shield_used") else "готов"))
            if u.get("note"):
                extra.append(u["note"])
            print(f"  {n}: HP {u['hp']}/{u['max']} · " + " · ".join(extra) + alive_tag(u))


def cmd_sync(a):
    st = load()
    pp = os.path.join(campaign_dir(), "party.json")
    p = json.load(open(pp, encoding="utf-8"))
    for m in p.get("members", []):
        for n, u in st["units"].items():
            if u.get("member") == m.get("name"):
                for b in m.get("bars", []):
                    if b.get("label") == "HP":
                        b["cur"] = u["hp"]
                    elif b.get("label") == "Мана" and "mana" in u:
                        b["cur"] = max(u["mana"], 0)
    if not a.no_tracker:
        groups = {}
        for n, u in st["units"].items():
            base = re.sub(r"\s+\d+$", "", n)
            g = groups.setdefault((base, u.get("side", "them")), {"alive": 0, "hurt": 0, "all": 0})
            g["all"] += 1
            if u["hp"] > 0:
                g["alive"] += 1
                if u["hp"] < u["max"]:
                    g["hurt"] += 1
        order = []
        for (base, side), g in groups.items():
            if g["alive"] == 0 and side == "them":
                continue
            nm = base if g["all"] == 1 else f"{base} ×{g['alive']}"
            stt = "ранены: %d" % g["hurt"] if g["all"] > 1 and g["hurt"] else ("ранен" if g["hurt"] else "")
            if g["alive"] == 0:
                stt = "без сознания"
            row = {"name": nm, "side": side}
            if stt:
                row["state"] = stt
            order.append(row)
        p["combat"] = {"round": st.get("round", 1), "order": order}
    tmp = pp + ".tmp"
    json.dump(p, open(tmp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.replace(tmp, pp)
    print("party.json обновлён.")


def cmd_end(a):
    pp = os.path.join(campaign_dir(), "party.json")
    p = json.load(open(pp, encoding="utf-8"))
    p.pop("combat", None)
    json.dump(p, open(pp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("Трекер боя убран из party.json (combat.json остаётся до команды new).")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("new").set_defaults(f=cmd_new)
    s = sp.add_parser("add"); s.add_argument("name"); s.add_argument("--hp", type=int, required=True)
    s.add_argument("--max", type=int); s.add_argument("--ac", type=int, required=True)
    s.add_argument("--side", default="them", choices=["us", "them", "other"]); s.add_argument("--count", type=int, default=1)
    s.add_argument("--member"); s.add_argument("--mana", type=int); s.add_argument("--mana-max", type=int)
    s.add_argument("--reduce", type=int, default=0); s.add_argument("--shield"); s.add_argument("--note")
    s.set_defaults(f=cmd_add)
    s = sp.add_parser("set"); s.add_argument("name"); s.add_argument("pairs", nargs="+"); s.set_defaults(f=cmd_set)
    s = sp.add_parser("rm"); s.add_argument("names", nargs="+"); s.set_defaults(f=cmd_rm)
    s = sp.add_parser("mana"); s.add_argument("name"); s.add_argument("delta", type=int); s.set_defaults(f=cmd_mana)
    s = sp.add_parser("heal"); s.add_argument("name"); s.add_argument("amount", type=int, nargs="?", default=0)
    s.add_argument("--roll", dest="amount_expr"); s.add_argument("--label"); s.set_defaults(f=cmd_heal)
    s = sp.add_parser("dmg"); s.add_argument("names", nargs="+"); s.add_argument("--amount", type=int, required=True)
    s.add_argument("--crit", action="store_true"); s.add_argument("--raw", action="store_true"); s.set_defaults(f=cmd_dmg)
    s = sp.add_parser("atk"); s.add_argument("attacker"); s.add_argument("targets", nargs="+")
    s.add_argument("--bonus", type=int, required=True); s.add_argument("--dmg", required=True)
    s.add_argument("--adv", action="store_true"); s.add_argument("--dis", action="store_true")
    s.add_argument("--ac", type=int); s.add_argument("--label"); s.add_argument("--cost", type=int, default=0)
    s.set_defaults(f=cmd_atk)
    s = sp.add_parser("area"); s.add_argument("targets", nargs="+"); s.add_argument("--dc", type=int, required=True)
    s.add_argument("--mod", type=int, default=0); s.add_argument("--dmg", required=True)
    s.add_argument("--half", action="store_true"); s.add_argument("--adv", action="store_true")
    s.add_argument("--dis", action="store_true"); s.add_argument("--label"); s.add_argument("--by")
    s.add_argument("--cost", type=int, default=0)
    s.add_argument("--mods", help='свои модификаторы спаса: "Печатник 1=3,Магистр=2" (урон всё равно один бросок)')
    s.set_defaults(f=cmd_area)
    s = sp.add_parser("roll"); s.add_argument("label"); s.add_argument("expr"); s.set_defaults(f=cmd_roll)
    s = sp.add_parser("contest"); s.add_argument("a_label"); s.add_argument("a_mod", type=int)
    s.add_argument("b_label"); s.add_argument("b_mod", type=int)
    s.add_argument("--a-adv", action="store_true"); s.add_argument("--b-adv", action="store_true")
    s.add_argument("--a-dis", action="store_true"); s.add_argument("--b-dis", action="store_true"); s.set_defaults(f=cmd_contest)
    s = sp.add_parser("batch"); s.add_argument("file", nargs="?"); s.set_defaults(f=cmd_batch)
    s = sp.add_parser("check"); s.add_argument("label"); s.add_argument("--mod", type=int, default=0)
    s.add_argument("--dc", type=int, required=True); s.add_argument("--adv", action="store_true")
    s.add_argument("--dis", action="store_true"); s.set_defaults(f=cmd_check)
    s = sp.add_parser("death"); s.add_argument("name"); s.set_defaults(f=cmd_death)
    sp.add_parser("round").set_defaults(f=cmd_round)
    sp.add_parser("show").set_defaults(f=cmd_show)
    s = sp.add_parser("sync"); s.add_argument("--no-tracker", action="store_true"); s.set_defaults(f=cmd_sync)
    sp.add_parser("end").set_defaults(f=cmd_end)
    global PARSER
    PARSER = ap
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
