"""Облик фишки героя: цвет, рамка, аура, лицо, эмблема. Открывается уровнем и ачивками.

Уровень берётся из party.json (поле level или «Ур. 9» в тексте героя), ачивки — party.json achievements,
где who — этот герой (или «все»/«отряд»/«оба»). Выбор игрока хранится в базе (kv «skins»).
Клиент рисует фишку по этим id (web/board.js, skinDraw).
"""
import re

# (id, название, условие) — условие: None (сразу), {"lvl": N} или {"ach": N}
CATALOG = {
    "color": [
        ("blue", "Синий", None), ("red", "Алый", None), ("green", "Лесной", None), ("violet", "Фиолет", None),
        ("teal", "Бирюза", None), ("orange", "Медь", None),
        ("silver", "Серебро", {"lvl": 3}), ("gold", "Золото", {"lvl": 5}), ("blood", "Кровь", {"lvl": 7}),
        ("prism", "Призма", {"lvl": 9}), ("void", "Бездна", {"ach": 5}),
    ],
    "frame": [
        ("plain", "Простая", None), ("double", "Двойная", {"lvl": 3}), ("thorns", "Шипы", {"ach": 2}),
        ("runes", "Руны", {"lvl": 5}), ("crown", "Корона", {"lvl": 7}), ("flame", "Пламя", {"lvl": 9}),
    ],
    "aura": [
        ("none", "Без ауры", None), ("glow", "Сияние", {"lvl": 4}), ("sparks", "Искры", {"ach": 1}),
        ("smoke", "Дым", {"ach": 3}), ("storm", "Молнии", {"ach": 5}), ("halo", "Ореол", {"lvl": 10}),
    ],
    "face": [
        ("initials", "Буквы", None),
        ("knight", "Рыцарь", {"lvl": 2}), ("mage", "Маг", {"lvl": 2}), ("priest", "Жрец", {"lvl": 2}),
        ("archer", "Лучник", {"lvl": 2}), ("beast", "Зверь", {"lvl": 2}), ("wolf", "Волк", {"lvl": 2}),
        ("soldier", "Латник", {"lvl": 4}), ("cultist", "Культист", {"lvl": 4}), ("ghost", "Призрак", {"lvl": 4}),
        ("goblin", "Гоблин", {"lvl": 4}), ("skeleton", "Скелет", {"lvl": 6}), ("zombie", "Мертвец", {"lvl": 6}),
        ("ogre", "Огр", {"lvl": 8}), ("dragon", "Дракон", {"lvl": 10}),
    ],
}
DEFAULT = {"color": "blue", "frame": "plain", "aura": "none", "face": "initials", "emblem": ""}
ALL_WORDS = ("все", "всем", "отряд", "оба", "обоим", "party", "all")


def hero_level(m):
    if isinstance(m.get("level"), int):
        return m["level"]
    for src in (m.get("text", ""), str(m.get("sheet", ""))):
        r = re.search(r"(?:Ур\.?|уровень|level|lvl)\s*(\d{1,2})", src, re.I)
        if r:
            return int(r.group(1))
    return 1


def hero_achs(party, name):
    first = name.split()[0].lower() if name else ""
    out = []
    for a in party.get("achievements") or []:
        if not isinstance(a, dict):
            continue
        who = str(a.get("who", "")).lower()
        if not who or any(w in who for w in ALL_WORDS) or (first and first in who):
            out.append(a)
    return out


def _ok(req, lvl, nach):
    return req is None or lvl >= req.get("lvl", 0) and nach >= req.get("ach", 0)


def options(party, name):
    """Каталог с отметкой «открыто» для героя + текущие уровень и ачивки."""
    m = next((x for x in party.get("members", []) if isinstance(x, dict) and x.get("name") == name), {})
    lvl, achs = hero_level(m), hero_achs(party, name)
    cats = {}
    for cat, items in CATALOG.items():
        cats[cat] = [{"id": i, "n": n, "req": req, "open": _ok(req, lvl, len(achs))} for i, n, req in items]
    seen, emb = set(), [{"id": "", "n": "Без эмблемы", "req": None, "open": True}]
    for a in achs:
        ic = str(a.get("icon") or "").strip()
        if ic and ic not in seen:
            seen.add(ic)
            emb.append({"id": ic, "n": a.get("t") or ic, "req": None, "open": True})
    cats["emblem"] = emb
    return {"level": lvl, "ach": len(achs), "cats": cats}


def valid(party, name, choice):
    """Оставить в выборе только открытое (старый выбор, который «закрылся», — сбросить на обычный)."""
    opt = options(party, name)["cats"]
    out = {}
    for cat, default in DEFAULT.items():
        v = str((choice or {}).get(cat, default))
        out[cat] = v if any(o["id"] == v and o["open"] for o in opt[cat]) else default
    return out


def unlocked_ids(party, name):
    return sorted(f"{c}:{o['id']}" for c, items in options(party, name)["cats"].items() for o in items
                  if o["open"] and o["id"] and o["req"])
