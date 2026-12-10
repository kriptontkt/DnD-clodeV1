"""Создание героя: характеристики (бросок 4d6 без меньшего на сервере или стандартный набор),
кость хитов и КД по классу. Из анкеты с характеристиками сервер сам собирает лист героя."""
import random
import re

STATS = ("СИЛ", "ЛОВ", "ТЕЛ", "ИНТ", "МДР", "ХАР")
STANDARD = [15, 14, 13, 12, 10, 8]

# (слова в названии класса, кость хитов, как считать КД)
CLASSES = [
    (("варвар", "barbarian"), 12, "unarmored_con"),
    (("воин", "боец", "fighter", "рыцарь", "паладин", "paladin"), 10, "heavy16"),
    (("следопыт", "ranger", "охотник"), 10, "medium13"),
    (("монах", "monk"), 8, "unarmored_wis"),
    (("жрец", "клирик", "cleric"), 8, "medium13_shield"),
    (("друид", "druid"), 8, "light11_shield"),
    (("плут", "вор", "rogue", "ассасин"), 8, "light11"),
    (("бард", "bard"), 8, "light11"),
    (("колдун", "warlock"), 8, "light11"),
    (("маг", "волшеб", "wizard", "чародей", "sorcerer", "некромант"), 6, "none"),
]


def mod(v):
    return (int(v) - 10) // 2


def class_rules(cls):
    low = (cls or "").lower()
    for words, die, ac in CLASSES:
        if any(w in low for w in words):
            return die, ac
    return 8, "light11"


def armor_class(kind, stats):
    dex, con, wis = mod(stats["ЛОВ"]), mod(stats["ТЕЛ"]), mod(stats["МДР"])
    return {
        "unarmored_con": 10 + dex + con,
        "unarmored_wis": 10 + dex + wis,
        "heavy16": 16,
        "medium13": 13 + min(dex, 2),
        "medium13_shield": 15 + min(dex, 2),
        "light11_shield": 13 + dex,
        "light11": 11 + dex,
        "none": 10 + dex,
    }[kind]


def roll_set(rng=random):
    """Шесть бросков 4d6, меньший кубик отбрасывается."""
    out = []
    for _ in range(6):
        dice = [rng.randint(1, 6) for _ in range(4)]
        out.append({"dice": dice, "total": sum(dice) - min(dice)})
    return out


def check_stats(stats, method, rolls):
    """Проверка, что игрок разложил именно то, что выпало (или стандартный набор)."""
    if not isinstance(stats, dict) or set(stats) != set(STATS):
        raise ValueError("Нужны все шесть характеристик")
    try:
        vals = sorted(int(stats[k]) for k in STATS)
    except (TypeError, ValueError):
        raise ValueError("Характеристики — числа")
    if method == "array":
        if vals != sorted(STANDARD):
            raise ValueError("Стандартный набор: 15, 14, 13, 12, 10, 8 — каждое число один раз")
    elif method == "roll":
        if not rolls or vals != sorted(r["total"] for r in rolls):
            raise ValueError("Разложи ровно те числа, что выпали на кубиках")
    else:
        raise ValueError("Способ: бросок или стандартный набор")
    return {k: int(stats[k]) for k in STATS}


def build_member(form):
    m = _build_member(form)
    set_class_resource(m, form.get("cls", ""), 1)
    return m


def _build_member(form):
    """Лист героя 1 уровня для party.json из анкеты с характеристиками."""
    stats = form["stats"]
    die, ac_kind = class_rules(form.get("cls", ""))
    hp = max(1, die + mod(stats["ТЕЛ"]))
    ac = armor_class(ac_kind, stats)
    who = " ".join(x for x in (form.get("race", ""), form.get("cls", "")) if x).strip()
    gear = [g.strip(" -•·") for g in re.split(r"[\n,;]+", form.get("gear", "")) if g.strip(" -•·")][:12]
    return {
        "name": form["name"],
        "bars": [{"label": "HP", "cur": hp, "max": hp, "color": "red"}],
        "text": "Ур. 1" + (f" · {who[:60]}" if who else ""),
        "items": gear,
        "sheet": {"stats": [[k, stats[k]] for k in STATS],
                  "kv": [["КД", str(ac)], ["Кость хитов", f"d{die}"], ["Инициатива", f"{mod(stats['ЛОВ']):+d}"]]
                  + ([["Класс", form["cls"][:40]]] if form.get("cls") else [])},
    }


# ---- ресурс класса по уровню: что сервер ставит на лист сам (мастер может дописать своё поверх) ----
FULL_SLOTS = [0, 2, 3, 6, 7, 9, 10, 11, 12, 14, 15, 16, 16, 17, 17, 18, 18, 19, 20, 21, 22]   # сумма ячеек полного заклинателя


def class_resource(cls, lvl):
    """(название, максимум, цвет) или None. Числа — по правилам D&D 5e, ячейки суммой."""
    low = (cls or "").lower()
    lvl = max(1, min(20, int(lvl)))
    has = lambda *ws: any(w in low for w in ws)
    if has("колдун", "warlock"):
        return ("Ячейки (колдун)", 1 if lvl == 1 else 2 if lvl <= 10 else 3 if lvl <= 16 else 4, "blue")
    if has("маг", "волшеб", "wizard", "чародей", "sorcerer", "некромант", "жрец", "клирик", "cleric",
           "друид", "druid", "бард", "bard"):
        return ("Ячейки", FULL_SLOTS[lvl], "blue")
    if has("паладин", "paladin", "следопыт", "ranger", "охотник"):
        return ("Ячейки", FULL_SLOTS[(lvl + 1) // 2], "blue") if lvl >= 2 else None
    if has("варвар", "barbarian"):
        return ("Ярость", 2 if lvl <= 2 else 3 if lvl <= 5 else 4 if lvl <= 11 else 5 if lvl <= 16 else 6, "orange")
    if has("монах", "monk"):
        return ("Ки", lvl, "gold") if lvl >= 2 else None
    if has("воин", "боец", "fighter", "рыцарь"):
        return ("Приёмы (d8)", 0 if lvl < 3 else 4 if lvl < 7 else 5 if lvl < 15 else 6, "gold") if lvl >= 3 else None
    return None


def set_class_resource(member, cls, lvl):
    """Ставит/обновляет авто-полоску ресурса класса. Полоски мастера (без auto) не трогает."""
    res = class_resource(cls, lvl)
    bars = member.setdefault("bars", [])
    auto = next((b for b in bars if isinstance(b, dict) and b.get("auto")), None)
    if res is None:
        if auto:
            bars.remove(auto)
        return
    label, mx, color = res
    if any(isinstance(b, dict) and not b.get("auto") and str(b.get("label", "")).split()[0].lower() ==
           label.split()[0].lower() for b in bars):
        return    # мастер уже ведёт такой ресурс сам
    if auto:
        auto.update({"label": label, "cur": mx, "max": mx, "color": color})
    else:
        bars.append({"label": label, "cur": mx, "max": mx, "color": color, "auto": True})
