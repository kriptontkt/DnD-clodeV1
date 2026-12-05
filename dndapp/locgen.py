"""Карты локаций: города, деревни, подземелья и прочие места мира.

Каждая локация генерируется детерминированно из сида мира и world_id места —
одинаковый мир всегда даёт одинаковые города. Готовая локация сохраняется в папку
кампании (`locations/<world_id>.json`), чтобы мастер мог дописывать её (NPC, пометки),
а игроки видели тот же план при каждом входе.

Координаты — метры, (0, 0) — левый верхний угол, ось Y вниз (как на карте мира).
"""
import json
import math
import os
import random
import re

SCHEMA = 1
SETTLEMENT_SIZE = {"capital": 360, "city": 260, "деревня": 170}
SETTLEMENT_BUILDINGS = {"capital": (30, 40), "city": (18, 26), "деревня": (8, 13)}
# Обязательные заведения: (тип, сколько) — сначала они, потом жилые дома.
REQUIRED = {
    "capital": [("ратуша", 1), ("храм", 1), ("рынок", 1), ("таверна", 2), ("кузня", 2), ("казармы", 1),
                ("алхимик", 1), ("лавка", 2), ("конюшня", 1), ("гильдия", 1), ("библиотека", 1)],
    "city": [("ратуша", 1), ("храм", 1), ("рынок", 1), ("таверна", 1), ("кузня", 1), ("казармы", 1),
             ("алхимик", 1), ("лавка", 1), ("конюшня", 1)],
    "деревня": [("таверна", 1), ("кузня", 1), ("святилище", 1), ("мельница", 1), ("лавка", 1)],
}
BUILDING_NAMES = {
    "ратуша": "Ратуша", "храм": "Храм", "рынок": "Рыночная площадь", "казармы": "Казармы стражи",
    "алхимик": "Лавка алхимика", "конюшня": "Конюшня", "гильдия": "Дом гильдий", "библиотека": "Библиотека",
    "святилище": "Святилище", "мельница": "Мельница", "дом": "Жилой дом", "склад": "Склад",
}
BUILDING_SIZE = {"ратуша": (26, 20), "храм": (24, 30), "рынок": (34, 28), "казармы": (28, 18),
                 "таверна": (18, 14), "кузня": (14, 12), "алхимик": (12, 10), "лавка": (12, 10),
                 "конюшня": (20, 12), "гильдия": (20, 16), "библиотека": (18, 16), "святилище": (12, 12),
                 "мельница": (12, 12), "дом": (10, 9), "склад": (16, 12)}
ADJ = ("Пьяный", "Золотой", "Ржавый", "Хромой", "Сонный", "Весёлый", "Чёрный", "Старый", "Рыжий", "Кривой")
NOUN = ("гусь", "кабан", "дракон", "котёл", "гном", "ворон", "рыцарь", "бочонок", "лис", "якорь")
SMITH = ("Молот и наковальня", "Горн Брана", "Искра", "Калёное железо", "Тяжёлая рука")
SHOP = ("Всё для дороги", "Полезные мелочи", "Лавка старьёвщика", "Ткани и кожи", "Свечи и масло")
OWNERS = ("Брана", "Ульфа", "Греты", "Освина", "Матея", "Иды", "Корвина", "Ханны", "Тиля", "Мирны")

SITE_SIZE = {"подземелье": 120, "руины": 140, "башня": 90, "святилище": 90, "логово": 110}
ROOM_NAMES = ("Зал", "Склеп", "Кладовая", "Колодец", "Кордегардия", "Алтарная", "Темница",
              "Библиотека", "Оружейная", "Сокровищница", "Логово", "Затопленный зал")


def _rng(seed, world_id):
    return random.Random(f"{seed}|{world_id}")


def places(world):
    """Все места мира, у которых бывает план: столицы, города, точки интереса."""
    out = []
    for c in world.get("countries", []):
        for p in [c["capital"], *c.get("cities", [])]:
            out.append(p)
    out.extend(world.get("pois", []))
    return out


def _overlaps(rect, rects, pad=3):
    x, y, w, h = rect
    for a, b, c, d in rects:
        if x < a + c + pad and a < x + w + pad and y < b + d + pad and b < y + h + pad:
            return True
    return False


def _settlement(rng, place, kind):
    size = SETTLEMENT_SIZE[kind]
    c = size / 2
    walled = kind in ("capital", "city")
    # Улицы: две главные (через центр) и несколько боковых.
    jitter = lambda: rng.uniform(-size * .06, size * .06)
    streets = [[[0, c + jitter()], [c, c], [size, c + jitter()]],
               [[c + jitter(), 0], [c, c], [c + jitter(), size]]]
    for _ in range({"capital": 4, "city": 3, "деревня": 1}[kind]):
        if rng.random() < .5:
            y = rng.uniform(size * .2, size * .8)
            streets.append([[size * rng.uniform(.1, .3), y], [size * rng.uniform(.7, .9), y + jitter()]])
        else:
            x = rng.uniform(size * .2, size * .8)
            streets.append([[x, size * rng.uniform(.1, .3)], [x + jitter(), size * rng.uniform(.7, .9)]])
    lo, hi = SETTLEMENT_BUILDINGS[kind]
    target = rng.randint(lo, hi)
    order = [t for t, n in REQUIRED[kind] for _ in range(n)]
    order += ["дом"] * max(0, target - len(order))
    order += ["склад"] if kind != "деревня" else []
    rects, buildings, used_names = [], [], set()
    margin = 14 if walled else 6
    # Площадь в центре остаётся свободной (кроме рынка, который встаёт рядом с ней).
    rects.append((c - 14, c - 14, 28, 28))
    for n, btype in enumerate(order):
        bw, bh = BUILDING_SIZE[btype]
        if rng.random() < .5:
            bw, bh = bh, bw
        placed = None
        # Важные здания ближе к центру, дома — где получится вдоль улиц.
        tries = 260
        for attempt in range(tries):
            street = streets[rng.randrange(len(streets))] if btype == "дом" or attempt > 60 else streets[n % 2]
            seg = rng.randrange(len(street) - 1)
            (x1, y1), (x2, y2) = street[seg], street[seg + 1]
            t = rng.random() if btype == "дом" else rng.uniform(.25, .75) * (1 if attempt < 120 else 1.3)
            t = min(1.0, t)
            px, py = x1 + (x2 - x1) * t, y1 + (y2 - y1) * t
            length = math.hypot(x2 - x1, y2 - y1) or 1
            nx, ny = -(y2 - y1) / length, (x2 - x1) / length
            side = rng.choice((-1, 1))
            off = 7 + max(bw, bh) / 2
            cx, cy = px + nx * off * side, py + ny * off * side
            rect = (cx - bw / 2, cy - bh / 2, bw, bh)
            if rect[0] < margin or rect[1] < margin or rect[0] + bw > size - margin or rect[1] + bh > size - margin:
                continue
            if _overlaps(rect, rects):
                continue
            placed = rect
            break
        if not placed:
            continue
        rects.append(placed)
        name = BUILDING_NAMES.get(btype, btype)
        for _ in range(12):
            if btype == "таверна":
                name = f"Таверна «{rng.choice(ADJ)} {rng.choice(NOUN)}»"
            elif btype == "кузня":
                name = f"Кузня «{rng.choice(SMITH)}»"
            elif btype == "лавка":
                name = f"Лавка «{rng.choice(SHOP)}»"
            elif btype == "дом":
                name = f"Дом {rng.choice(OWNERS)}"
            if name not in used_names:
                break
        base, k = name, 2
        while name in used_names:
            name = f"{base} ({k})"
            k += 1
        used_names.add(name)
        x, y, w, h = placed
        buildings.append({"id": f"b{len(buildings) + 1}", "type": btype, "name": name,
                          "x": round(x, 1), "y": round(y, 1), "w": round(w, 1), "h": round(h, 1)})
    gates = []
    if walled:
        gates = [{"name": "Северные ворота", "x": round(streets[1][0][0], 1), "y": 6},
                 {"name": "Южные ворота", "x": round(streets[1][-1][0], 1), "y": size - 6},
                 {"name": "Западные ворота", "x": 6, "y": round(streets[0][0][1], 1)},
                 {"name": "Восточные ворота", "x": size - 6, "y": round(streets[0][-1][1], 1)}]
    entry = gates[2] if gates else {"x": round(streets[0][0][0] + 8, 1), "y": round(streets[0][0][1], 1)}
    return {"style": "settlement", "size": size, "walled": walled,
            "streets": [[[round(a, 1), round(b, 1)] for a, b in s] for s in streets],
            "square": {"name": "Центральная площадь", "x": c, "y": c, "r": 14},
            "buildings": buildings, "gates": gates,
            "spawn": {"x": entry["x"], "y": entry["y"]}}


def _site(rng, place, kind):
    size = SITE_SIZE.get(kind, 110)
    if kind in ("подземелье", "логово", "руины"):
        # Комнаты на сетке 4×4, связанные деревом коридоров.
        grid, cell = 4, size / 4
        nodes = [(gx, gy) for gx in range(grid) for gy in range(grid)]
        count = rng.randint(6, 10) if kind == "подземелье" else rng.randint(4, 7)
        start = (rng.randrange(grid), grid - 1)
        chosen, frontier = [start], [start]
        while len(chosen) < count and frontier:
            gx, gy = rng.choice(frontier)
            nb = [(gx + dx, gy + dy) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                  if 0 <= gx + dx < grid and 0 <= gy + dy < grid and (gx + dx, gy + dy) not in chosen]
            if not nb:
                frontier.remove((gx, gy))
                continue
            nxt = rng.choice(nb)
            chosen.append(nxt)
            frontier.append(nxt)
        rooms, links, index = [], [], {}
        names = list(ROOM_NAMES)
        rng.shuffle(names)
        for n, (gx, gy) in enumerate(chosen):
            w, h = rng.uniform(cell * .45, cell * .75), rng.uniform(cell * .45, cell * .75)
            x = gx * cell + (cell - w) / 2
            y = gy * cell + (cell - h) / 2
            name = "Вход" if n == 0 else names[(n - 1) % len(names)]
            index[(gx, gy)] = len(rooms)
            rooms.append({"id": f"r{n + 1}", "type": "комната", "name": name,
                          "x": round(x, 1), "y": round(y, 1), "w": round(w, 1), "h": round(h, 1)})
        for a in chosen:
            for b in chosen:
                if a < b and abs(a[0] - b[0]) + abs(a[1] - b[1]) == 1 and (rng.random() < .8 or len(links) < len(chosen) - 1):
                    ra, rb = rooms[index[a]], rooms[index[b]]
                    links.append([[round(ra["x"] + ra["w"] / 2, 1), round(ra["y"] + ra["h"] / 2, 1)],
                                  [round(rb["x"] + rb["w"] / 2, 1), round(rb["y"] + rb["h"] / 2, 1)]])
        first = rooms[0]
        return {"style": "dungeon", "size": size, "walled": False, "streets": links, "square": None,
                "buildings": rooms, "gates": [],
                "spawn": {"x": round(first["x"] + first["w"] / 2, 1), "y": round(first["y"] + first["h"] / 2, 1)}}
    # Башня / святилище: одно главное строение и пара мелочей вокруг.
    c = size / 2
    main = {"башня": ("Башня", 16, 16), "святилище": ("Святилище", 18, 14)}.get(kind, (kind.capitalize(), 16, 16))
    buildings = [{"id": "b1", "type": kind, "name": main[0], "x": c - main[1] / 2, "y": c - main[2] / 2,
                  "w": main[1], "h": main[2]}]
    extras = ("Колодец", "Старый сарай", "Каменный круг", "Могилы", "Костровище")
    for n in range(rng.randint(2, 3)):
        a = rng.uniform(0, math.tau)
        r = rng.uniform(22, 36)
        buildings.append({"id": f"b{n + 2}", "type": "мелочь", "name": extras[(n + rng.randrange(5)) % 5],
                          "x": round(c + math.cos(a) * r - 4, 1), "y": round(c + math.sin(a) * r - 4, 1), "w": 8, "h": 8})
    path = [[[c, size - 4], [c, c + main[2] / 2]]]
    return {"style": "site", "size": size, "walled": False, "streets": path, "square": None,
            "buildings": buildings, "gates": [], "spawn": {"x": c, "y": size - 10}}


def generate(world, place):
    """План одного места мира (детерминированно)."""
    world_id = place.get("world_id") or place.get("id") or place.get("name")
    rng = _rng(world.get("seed"), world_id)
    kind = place.get("kind", "city")
    if kind in SETTLEMENT_SIZE:
        body = _settlement(rng, place, kind)
    else:
        body = _site(rng, place, kind)
    return {"schema": SCHEMA, "world_id": world_id, "name": place.get("name", "?"), "kind": kind,
            "seed": f"{world.get('seed')}/{world_id}", **body}


def _safe(world_id):
    return re.sub(r"[^\w\-]", "_", str(world_id))[:80]


def path_for(root, world_id):
    return os.path.join(root, "locations", _safe(world_id) + ".json")


def get(root, world, place, write=None):
    """Сохранённая локация или новая (сразу сохраняется). write(path, text) — запись через game."""
    world_id = place.get("world_id") or place.get("id") or place.get("name")
    path = path_for(root, world_id)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and data.get("schema") == SCHEMA and data.get("world_id") == world_id:
            return data
    except (OSError, ValueError):
        pass
    data = generate(world, place)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n"
        if write:
            write(path, text)
        else:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
    except OSError:
        pass
    return data


def generate_all(root, world, write=None):
    """Заранее сгенерировать и сохранить планы всех мест мира."""
    return [get(root, world, p, write)["world_id"] for p in places(world)]


def nearest(world, x, y):
    """Место мира, где сейчас отряд: ближайшее к точке (в пределах ~1.5 клетки)."""
    best = None
    for p in places(world):
        d = math.hypot(p["x"] - x, p["y"] - y)
        if best is None or d < best[0]:
            best = (d, p)
    return best[1] if best and best[0] <= 1.5 else None
