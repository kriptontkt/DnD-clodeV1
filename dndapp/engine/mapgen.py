"""Генератор поля боя по местности.

generate(biome, w, h, seed) → {"biome", "w", "h", "seed", "tiles": строка w*h, "props": [{t, x, y}]}.
Одинаковый seed — одинаковое поле (можно пересоздать и получить то же).

Клетка = 1,5 м (5 футов). Местность и декорации несут механику (TILES, PROPS):
  block — не пройти; cover — укрытие 1 (½, +2 КД), 2 (¾, +5 КД), 3 (полное);
  diff — труднопроходимо (×2 движения); sight — закрывает обзор.
Слева — зона героев, справа — зона врагов; между ними всегда есть проход.
"""
import math
import random
from collections import deque

# код клетки → свойства
TILES = {
    "g": {"n": "трава"}, "G": {"n": "густая трава", "diff": True},
    "d": {"n": "земля"}, "m": {"n": "грязь", "diff": True},
    "s": {"n": "камень"}, "S": {"n": "щебень", "diff": True},
    "a": {"n": "песок"}, "A": {"n": "дюна", "diff": True},
    "n": {"n": "снег"}, "N": {"n": "глубокий снег", "diff": True}, "i": {"n": "лёд", "diff": True},
    "h": {"n": "мелководье", "diff": True}, "w": {"n": "глубокая вода", "block": True, "swim": True},
    "f": {"n": "доски"}, "r": {"n": "дорога"}, "c": {"n": "мёртвая земля"}, "p": {"n": "топь", "diff": True},
    "x": {"n": "стена", "block": True, "sight": True}, "l": {"n": "лава", "block": True},
    "k": {"n": "скала", "block": True, "sight": True},
}
WALLS = "xk"

# тип декорации → механика
PROPS = {
    "tree":    {"n": "дерево", "block": True, "cover": 2, "sight": True},
    "pine":    {"n": "ель", "block": True, "cover": 2, "sight": True},
    "palm":    {"n": "пальма", "block": True, "cover": 1},
    "deadtree": {"n": "сухое дерево", "block": True, "cover": 1},
    "bush":    {"n": "кусты", "diff": True, "cover": 1, "sight": True},
    "reeds":   {"n": "камыш", "diff": True, "cover": 1, "sight": True},
    "rock":    {"n": "камень", "cover": 1, "diff": True},
    "boulder": {"n": "валун", "block": True, "cover": 2, "sight": True},
    "cliff":   {"n": "скала", "block": True, "cover": 3, "sight": True},
    "log":     {"n": "бревно", "cover": 1, "diff": True},
    "stump":   {"n": "пень", "cover": 1, "diff": True},
    "cactus":  {"n": "кактус", "block": True, "cover": 1},
    "crate":   {"n": "ящик", "block": True, "cover": 2},
    "barrel":  {"n": "бочка", "block": True, "cover": 1},
    "pillar":  {"n": "колонна", "block": True, "cover": 3, "sight": True},
    "statue":  {"n": "статуя", "block": True, "cover": 2, "sight": True},
    "ruin":    {"n": "руины", "cover": 2, "diff": True},
    "grave":   {"n": "надгробие", "cover": 1},
    "tent":    {"n": "шатёр", "block": True, "cover": 3, "sight": True},
    "fire":    {"n": "костёр", "diff": True, "hazard": "1d10 огнём"},
    "well":    {"n": "колодец", "block": True, "cover": 2},
    "table":   {"n": "стол", "cover": 1, "diff": True},
    "mast":    {"n": "мачта", "block": True, "cover": 2},
    "boat":    {"n": "лодка", "cover": 1, "diff": True},
    "bones":   {"n": "кости", "diff": True},
    "icerock": {"n": "ледяная глыба", "block": True, "cover": 2, "sight": True},
    "stalag":  {"n": "сталагмит", "block": True, "cover": 2, "sight": True},
    "shroom":  {"n": "светящиеся грибы", "diff": True},
    # интерактивные: use=lock — замок (мини-игра «отмычки»), use=search — обыскать
    "chest":   {"n": "сундук", "block": True, "cover": 1, "use": "lock"},
    "cabinet": {"n": "шкаф", "block": True, "cover": 2, "sight": True, "use": "lock"},
    "cart":    {"n": "телега", "block": True, "cover": 2, "use": "search"},
    "sacks":   {"n": "мешки", "cover": 1, "diff": True, "use": "search"},
    "rack":    {"n": "стойка с оружием", "block": True, "cover": 1, "use": "search"},
    "haybale": {"n": "стог сена", "block": True, "cover": 2, "sight": True},
    "signpost": {"n": "указатель"},
    "fence":   {"n": "забор", "cover": 1, "diff": True},
}
USE = {k: v["use"] for k, v in PROPS.items() if v.get("use")}
USE["crate"] = "search"
LOCKS = {0: "без замка", 1: "простой замок", 2: "хороший замок", 3: "мастерский замок"}
STATES = {"closed": "закрыт", "open": "открыт", "jammed": "замок заклинило", "searched": "обыскан", "broken": "взломан"}

BIOMES = {
    "forest": "лес", "jungle": "джунгли", "plain": "равнина", "mountains": "горы", "sea": "море (палуба)",
    "shore": "берег", "desert": "пустыня", "frost": "снега", "cursed": "проклятые земли",
    "town": "город", "castle": "замок", "dungeon": "подземелье",
    "cave": "пещера", "swamp": "болото", "crypt": "склеп",
}
FEATURES = {
    "hall": "большая круглая полость / зал в центре", "lake": "озеро в центре", "clearing": "поляна в центре",
    "pass": "узкий проход / ущелье через поле", "bridge": "река с мостом посередине",
    "road": "тракт через поле: телеги, мешки, указатель",
    "square": "площадь в центре", "ring": "кольцо камней/колонн в центре",
    "arena": "арена: песчаный овал за стенами трибун, ворота слева и справа, колонны, стойки с оружием",
}
SPAWN = 3   # ширина зон расстановки слева/справа


# ---------- шум ----------
class Noise:
    def __init__(self, rnd, scale):
        self.rnd, self.scale, self.g = rnd, scale, {}

    def _v(self, ix, iy):
        k = (ix, iy)
        if k not in self.g:
            self.g[k] = self.rnd.random()
        return self.g[k]

    def __call__(self, x, y):
        fx, fy = x / self.scale, y / self.scale
        ix, iy = math.floor(fx), math.floor(fy)
        tx, ty = fx - ix, fy - iy
        sx, sy = tx * tx * (3 - 2 * tx), ty * ty * (3 - 2 * ty)
        a = self._v(ix, iy) + (self._v(ix + 1, iy) - self._v(ix, iy)) * sx
        b = self._v(ix, iy + 1) + (self._v(ix + 1, iy + 1) - self._v(ix, iy + 1)) * sx
        return a + (b - a) * sy


def fbm(rnd, scale):
    n1, n2 = Noise(rnd, scale), Noise(rnd, scale / 2)
    return lambda x, y: n1(x, y) * 0.7 + n2(x, y) * 0.3


class Grid:
    def __init__(self, w, h, base):
        self.w, self.h = w, h
        self.t = [[base] * w for _ in range(h)]
        self.p = {}

    def inb(self, x, y):
        return 0 <= x < self.w and 0 <= y < self.h

    def spawn(self, x):
        return x < SPAWN or x >= self.w - SPAWN

    def put(self, x, y, kind, force=False):
        if not self.inb(x, y) or (x, y) in self.p:
            return False
        if not force and (self.spawn(x) and PROPS[kind].get("block")):
            return False
        if TILES[self.t[y][x]].get("block") or self.t[y][x] in "hw":
            if kind not in ("reeds", "boat", "rock"):
                return False
        self.p[(x, y)] = kind
        return True

    def scatter(self, rnd, kind, density, ok=None, cluster=None):
        for y in range(self.h):
            for x in range(self.w):
                c = cluster(x, y) if cluster else 1.0
                if rnd.random() < density * c and (ok is None or ok(x, y)):
                    self.put(x, y, kind)

    def passable(self, x, y):
        if TILES[self.t[y][x]].get("block"):
            return False
        k = self.p.get((x, y))
        return not (k and PROPS[k].get("block"))


def _river(g, rnd, wide=1, shallow_edges=True, horizontal=None):
    """Ручей/река поперёк поля (вертикально — между зонами), с бродом посередине."""
    vertical = not horizontal
    if vertical:
        x = rnd.randint(g.w // 3, 2 * g.w // 3)
        for y in range(g.h):
            for dx in range(-wide, wide + 1):
                xx = x + dx
                if g.inb(xx, y):
                    g.t[y][xx] = "w" if abs(dx) < wide else "h"
            x = max(SPAWN + 2, min(g.w - SPAWN - 3, x + rnd.choice((-1, 0, 0, 1))))
        ford = rnd.randint(2, g.h - 3)
        for y in range(ford - 1, ford + 2):
            for xx in range(g.w):
                if g.t[y][xx] == "w":
                    g.t[y][xx] = "h"


def _road(g, rnd, tile="r"):
    y = rnd.randint(2, g.h - 3)
    for x in range(g.w):
        g.t[y][x] = tile
        if rnd.random() < 0.3:
            y = max(1, min(g.h - 2, y + rnd.choice((-1, 1))))
            g.t[y][x] = tile


def _rect_room(g, x0, y0, x1, y1, floor="f", door=True, rnd=None):
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            if not g.inb(x, y):
                continue
            edge = x in (x0, x1) or y in (y0, y1)
            g.t[y][x] = "x" if edge else floor
            g.p.pop((x, y), None)
    if door and rnd:
        sides = [(rnd.randint(x0 + 1, x1 - 1), y0), (rnd.randint(x0 + 1, x1 - 1), y1),
                 (x0, rnd.randint(y0 + 1, y1 - 1)), (x1, rnd.randint(y0 + 1, y1 - 1))]
        for (dx, dy) in rnd.sample(sides, 2):
            if g.inb(dx, dy):
                g.t[dy][dx] = floor


# ---------- рецепты местностей ----------
def _forest(g, rnd, jungle=False):
    n, cl = fbm(rnd, 6), fbm(rnd, 4)
    for y in range(g.h):
        for x in range(g.w):
            v = n(x, y)
            g.t[y][x] = ("m" if v > 0.72 else "G" if v > 0.6 else "g") if jungle else ("d" if v > 0.68 else "G" if v < 0.25 else "g")
    if rnd.random() < (0.7 if jungle else 0.45):
        _river(g, rnd, wide=1 if not jungle else 2)
    dens = lambda x, y: max(0.0, cl(x, y) - 0.35) * 2.6   # деревья — рощами
    g.scatter(rnd, "palm" if jungle else rnd.choice(("tree", "tree", "pine")), 0.26 if jungle else 0.22, cluster=dens)
    g.scatter(rnd, "bush", 0.08 if jungle else 0.05)
    g.scatter(rnd, "rock", 0.015)
    g.scatter(rnd, "log", 0.012)
    g.scatter(rnd, "stump", 0.01)
    g.scatter(rnd, "reeds", 0.5, ok=lambda x, y: g.t[y][x] == "h")


def _plain(g, rnd):
    n = fbm(rnd, 7)
    for y in range(g.h):
        for x in range(g.w):
            g.t[y][x] = "G" if n(x, y) > 0.66 else "g"
    _road(g, rnd, "d")
    g.scatter(rnd, "bush", 0.03)
    g.scatter(rnd, "rock", 0.015)
    g.scatter(rnd, "tree", 0.015)
    if rnd.random() < 0.5:   # стоянка
        cx, cy = rnd.randint(g.w // 3, 2 * g.w // 3), rnd.randint(2, g.h - 3)
        g.put(cx, cy, "fire")
        for dx, dy in rnd.sample([(-2, -1), (2, 1), (-2, 1), (2, -1), (0, 2), (0, -2)], 3):
            g.put(cx + dx, cy + dy, rnd.choice(("tent", "log", "crate", "barrel")))


def _mountains(g, rnd):
    n, c = fbm(rnd, 5), fbm(rnd, 3)
    for y in range(g.h):
        for x in range(g.w):
            v = n(x, y)
            g.t[y][x] = "S" if v > 0.62 else "s" if v > 0.38 else "d"
    g.scatter(rnd, "cliff", 0.2, cluster=lambda x, y: max(0, c(x, y) - 0.55) * 4)
    g.scatter(rnd, "boulder", 0.035)
    g.scatter(rnd, "rock", 0.05)
    g.scatter(rnd, "pine", 0.025)


def _sea(g, rnd):
    for y in range(g.h):
        for x in range(g.w):
            g.t[y][x] = "w"
    # палуба корабля во всю длину, вторая лодка/корабль врагов — если поле широкое
    top, bot = 2, g.h - 3
    for y in range(top, bot + 1):
        inset = max(0, abs(y - (top + bot) / 2) - (bot - top) / 2 + 2)
        for x in range(int(1 + inset), int(g.w - 1 - inset)):
            g.t[y][x] = "f"
    mid = g.h // 2
    for x in (g.w // 3, 2 * g.w // 3):
        g.put(x, mid, "mast", force=True)
    g.scatter(rnd, "barrel", 0.04, ok=lambda x, y: g.t[y][x] == "f")
    g.scatter(rnd, "crate", 0.03, ok=lambda x, y: g.t[y][x] == "f")


def _shore(g, rnd):
    n = fbm(rnd, 6)
    water_side = rnd.choice(("top", "bottom"))
    for y in range(g.h):
        for x in range(g.w):
            depth = (y / g.h if water_side == "bottom" else 1 - y / g.h) + (n(x, y) - 0.5) * 0.35
            g.t[y][x] = "w" if depth > 0.8 else "h" if depth > 0.66 else "a" if depth > 0.45 else "g"
    g.scatter(rnd, "reeds", 0.25, ok=lambda x, y: g.t[y][x] == "h")
    g.scatter(rnd, "rock", 0.03, ok=lambda x, y: g.t[y][x] in "ah")
    g.scatter(rnd, "palm" if rnd.random() < 0.4 else "tree", 0.06, ok=lambda x, y: g.t[y][x] == "g")
    g.scatter(rnd, "bush", 0.04, ok=lambda x, y: g.t[y][x] == "g")
    for _ in range(rnd.randint(1, 2)):
        for _try in range(30):
            x, y = rnd.randint(SPAWN, g.w - SPAWN - 1), rnd.randint(0, g.h - 1)
            if g.t[y][x] == "h" and g.put(x, y, "boat"):
                break


def _desert(g, rnd):
    n, c = fbm(rnd, 6), fbm(rnd, 4)
    for y in range(g.h):
        for x in range(g.w):
            g.t[y][x] = "A" if n(x, y) > 0.64 else "s" if n(x, y) < 0.2 else "a"
    g.scatter(rnd, "cactus", 0.025)
    g.scatter(rnd, "rock", 0.03)
    g.scatter(rnd, "boulder", 0.02)
    g.scatter(rnd, "bones", 0.012)
    if rnd.random() < 0.6:
        g.scatter(rnd, "ruin", 0.3, cluster=lambda x, y: max(0, c(x, y) - 0.66) * 4)
        g.scatter(rnd, "pillar", 0.12, cluster=lambda x, y: max(0, c(x, y) - 0.62) * 4)


def _frost(g, rnd):
    n = fbm(rnd, 6)
    for y in range(g.h):
        for x in range(g.w):
            v = n(x, y)
            g.t[y][x] = "i" if v > 0.7 else "N" if v > 0.55 else "n"
    g.scatter(rnd, "pine", 0.09, cluster=lambda x, y: 1.6 - n(x, y) * 1.4)
    g.scatter(rnd, "icerock", 0.025)
    g.scatter(rnd, "boulder", 0.015)


def _cursed(g, rnd):
    n = fbm(rnd, 5)
    for y in range(g.h):
        for x in range(g.w):
            g.t[y][x] = "p" if n(x, y) > 0.68 else "c"
    g.scatter(rnd, "deadtree", 0.06)
    g.scatter(rnd, "grave", 0.04, cluster=lambda x, y: 1.5 if n(x, y) < 0.4 else 0.4)
    g.scatter(rnd, "bones", 0.03)
    g.scatter(rnd, "statue", 0.006)
    g.scatter(rnd, "reeds", 0.15, ok=lambda x, y: g.t[y][x] == "p")


def _town(g, rnd):
    for y in range(g.h):
        for x in range(g.w):
            g.t[y][x] = "r"
    # дома — прямоугольники вдоль улиц, между ними переулки
    x = SPAWN + 1
    while x < g.w - SPAWN - 4:
        y = rnd.randint(0, 1)
        while y < g.h - 4:
            hw, hh = rnd.randint(4, 6), rnd.randint(3, 5)
            if x + hw < g.w - SPAWN and y + hh < g.h and rnd.random() < 0.8:
                _rect_room(g, x, y, x + hw - 1, y + hh - 1, floor="f", door=True, rnd=rnd)
                if rnd.random() < 0.5:
                    g.put(x + hw // 2, y + hh // 2, "table")
            y += hh + rnd.randint(2, 3)
        x += rnd.randint(6, 8)
    g.scatter(rnd, "barrel", 0.025, ok=lambda x, y: g.t[y][x] == "r")
    g.scatter(rnd, "crate", 0.02, ok=lambda x, y: g.t[y][x] == "r")
    for _ in range(20):
        x, y = rnd.randint(SPAWN, g.w - SPAWN - 1), rnd.randint(0, g.h - 1)
        if g.t[y][x] == "r" and g.put(x, y, "well"):
            break


def _castle(g, rnd):
    for y in range(g.h):
        for x in range(g.w):
            g.t[y][x] = "s"
    # двор: стены по краям сверху/снизу, ряды колонн, статуи, ящики у стен
    for x in range(g.w):
        g.t[0][x] = g.t[g.h - 1][x] = "x"
    for x in range(SPAWN + 2, g.w - SPAWN - 2, 4):
        for y in (3, g.h - 4):
            g.put(x, y, "pillar")
    for _ in range(2):
        g.put(rnd.randint(SPAWN + 3, g.w - SPAWN - 4), rnd.randint(4, g.h - 5), "statue")
    g.scatter(rnd, "crate", 0.12, ok=lambda x, y: y in (1, g.h - 2))
    g.scatter(rnd, "barrel", 0.08, ok=lambda x, y: y in (1, g.h - 2))
    if rnd.random() < 0.5:
        _rect_room(g, g.w // 2 - 3, g.h // 2 - 2, g.w // 2 + 3, g.h // 2 + 2, floor="s", door=True, rnd=rnd)


def _dungeon(g, rnd):
    for y in range(g.h):
        for x in range(g.w):
            g.t[y][x] = "x"
    rooms = []
    for _ in range(40):
        rw, rh = rnd.randint(4, 8), rnd.randint(3, 6)
        x, y = rnd.randint(1, g.w - rw - 2), rnd.randint(1, g.h - rh - 2)
        if any(x < r[0] + r[2] + 1 and r[0] < x + rw + 1 and y < r[1] + r[3] + 1 and r[1] < y + rh + 1 for r in rooms):
            continue
        rooms.append((x, y, rw, rh))
    rooms.append((0, g.h // 2 - 2, SPAWN, 5))                # зоны расстановки — тоже комнаты
    rooms.append((g.w - SPAWN, g.h // 2 - 2, SPAWN, 5))
    for x, y, rw, rh in rooms:
        for yy in range(y, y + rh):
            for xx in range(x, x + rw):
                if g.inb(xx, yy):
                    g.t[yy][xx] = "s"
    rooms.sort(key=lambda r: r[0])
    for a, b in zip(rooms, rooms[1:]):                        # коридоры по порядку слева направо
        ax, ay = a[0] + a[2] // 2, a[1] + a[3] // 2
        bx, by = b[0] + b[2] // 2, b[1] + b[3] // 2
        for xx in range(min(ax, bx), max(ax, bx) + 1):
            g.t[ay][xx] = "s"
        for yy in range(min(ay, by), max(ay, by) + 1):
            g.t[yy][bx] = "s"
    floor = lambda x, y: g.t[y][x] == "s"
    g.scatter(rnd, "pillar", 0.02, ok=floor)
    g.scatter(rnd, "crate", 0.02, ok=floor)
    g.scatter(rnd, "barrel", 0.015, ok=floor)
    g.scatter(rnd, "bones", 0.02, ok=floor)
    g.scatter(rnd, "rock", 0.015, ok=floor)


def _cave(g, rnd):
    """Пещера: клеточный автомат — неровные стены, лужи, сталагмиты, грибы."""
    for y in range(g.h):
        for x in range(g.w):
            edge = x in (0, g.w - 1) or y in (0, g.h - 1)
            g.t[y][x] = "k" if edge or rnd.random() < 0.44 else "s"
    for _ in range(4):
        nxt = [row[:] for row in g.t]
        for y in range(1, g.h - 1):
            for x in range(1, g.w - 1):
                walls = sum(g.t[y + dy][x + dx] == "k" for dy in (-1, 0, 1) for dx in (-1, 0, 1))
                nxt[y][x] = "k" if walls >= 5 else "s"
        g.t = nxt
    n = fbm(rnd, 4)
    for y in range(g.h):
        for x in range(g.w):
            if g.t[y][x] == "s":
                v = n(x, y)
                g.t[y][x] = "h" if v > 0.74 else "S" if v < 0.22 else "s"
    floor = lambda x, y: g.t[y][x] in "sS"
    g.scatter(rnd, "stalag", 0.04, ok=floor)
    g.scatter(rnd, "rock", 0.04, ok=floor)
    g.scatter(rnd, "shroom", 0.03, ok=floor)
    g.scatter(rnd, "bones", 0.01, ok=floor)


def _swamp(g, rnd):
    n, c = fbm(rnd, 5), fbm(rnd, 3)
    for y in range(g.h):
        for x in range(g.w):
            v = n(x, y)
            g.t[y][x] = "w" if v > 0.78 else "h" if v > 0.62 else "p" if v > 0.4 else "m" if v > 0.3 else "G"
    g.scatter(rnd, "reeds", 0.3, ok=lambda x, y: g.t[y][x] in "hp")
    g.scatter(rnd, "deadtree", 0.05, ok=lambda x, y: g.t[y][x] in "GmP")
    g.scatter(rnd, "tree", 0.05, ok=lambda x, y: g.t[y][x] == "G", cluster=lambda x, y: c(x, y) * 2)
    g.scatter(rnd, "log", 0.02, ok=lambda x, y: g.t[y][x] in "pm")
    g.scatter(rnd, "shroom", 0.015, ok=lambda x, y: g.t[y][x] in "Gm")


def _crypt(g, rnd):
    _dungeon(g, rnd)
    floor = lambda x, y: g.t[y][x] == "s"
    g.scatter(rnd, "grave", 0.06, ok=floor)
    g.scatter(rnd, "statue", 0.01, ok=floor)
    g.scatter(rnd, "bones", 0.03, ok=floor)


# ---------- особенности: мастер подгоняет поле под описание сцены ----------
def _floor_of(g):
    """Чем «застилать» вырезанное место: самой частой проходимой клеткой поля."""
    counts = {}
    for row in g.t:
        for c in row:
            if not TILES[c].get("block") and c not in "hw":
                counts[c] = counts.get(c, 0) + 1
    return max(counts, key=counts.get) if counts else "s"


def _circle(g, cx, cy, r, rnd=None, wobble=0.0):
    out = []
    for y in range(g.h):
        for x in range(g.w):
            rr = r + (rnd.uniform(-wobble, wobble) if rnd else 0)
            if (x - cx) ** 2 + (y - cy) ** 2 <= rr * rr:
                out.append((x, y))
    return out


def _tract(g, rnd):
    """Тракт поперёк поля: дорога, телеги (обоз), мешки, указатель, кусок забора."""
    y = g.h // 2 + rnd.randint(-1, 1)
    road = []
    for x in range(g.w):
        for dy in (0, 1):
            if g.inb(x, y + dy):
                g.t[y + dy][x] = "d"
                g.p.pop((x, y + dy), None)
                road.append((x, y + dy))
        if rnd.random() < 0.25 and SPAWN + 1 < x < g.w - SPAWN - 2:
            y = max(2, min(g.h - 4, y + rnd.choice((-1, 1))))
    mid = [c for c in road if SPAWN + 1 <= c[0] < g.w - SPAWN - 1]
    rnd.shuffle(mid)
    for (x, y0) in mid[:rnd.randint(2, 3)]:
        g.put(x, y0, "cart")
        for dx, dy in ((0, -1), (0, 1), (1, -1), (-1, 1)):
            if rnd.random() < 0.35:
                g.put(x + dx, y0 + dy, rnd.choice(("sacks", "barrel", "crate")))
    side = [(x, yy) for (x, yy) in mid for yy in (yy - 1, yy + 2) if g.inb(x, yy) and (x, yy) not in road]
    if side:
        g.put(*rnd.choice(side), "signpost")
    if rnd.random() < 0.6:
        fy = max(0, min(g.h - 1, (y - 3) if rnd.random() < 0.5 else (y + 4)))
        x0 = rnd.randint(SPAWN + 1, max(SPAWN + 2, g.w - SPAWN - 6))
        for x in range(x0, min(g.w - SPAWN, x0 + rnd.randint(3, 5))):
            g.put(x, fy, "fence")
    g.scatter(rnd, "haybale", 0.01, ok=lambda x, yy: g.t[yy][x] in "gG")


# что лежит по местностям: (декорация, сколько штук, где можно)
DRESS = {
    "dungeon": [("chest", (1, 2)), ("cabinet", (0, 1)), ("rack", (0, 1)), ("sacks", (0, 2))],
    "crypt":   [("chest", (1, 2))],
    "cave":    [("chest", (0, 1)), ("sacks", (0, 1))],
    "castle":  [("chest", (0, 1)), ("rack", (1, 2)), ("cabinet", (0, 1)), ("sacks", (0, 2))],
    "town":    [("cart", (1, 2)), ("sacks", (1, 3)), ("cabinet", (0, 2)), ("chest", (0, 1)), ("haybale", (0, 2))],
    "plain":   [("cart", (0, 1)), ("haybale", (0, 2)), ("sacks", (0, 1))],
    "ruins":   [("chest", (0, 1))],
    "shore":   [("chest", (0, 1)), ("sacks", (0, 1))],
    "sea":     [("chest", (0, 1)), ("sacks", (1, 2))],
    "desert":  [("chest", (0, 1))],
    "forest":  [("cart", (0, 1))],
}


def _dress(g, rnd, biome):
    floor = _floor_of(g)
    for kind, (a, b) in DRESS.get(biome, []):
        n = rnd.randint(a, b)
        for _ in range(n * 40):
            if n <= 0:
                break
            x, y = rnd.randint(SPAWN, g.w - SPAWN - 1), rnd.randint(0, g.h - 1)
            t = g.t[y][x]
            if TILES[t].get("block") or t in "hw" or (x, y) in g.p:
                continue
            if kind in ("cabinet", "rack", "chest") and biome in ("dungeon", "castle", "crypt", "town"):
                near_wall = any(g.inb(x + dx, y + dy) and g.t[y + dy][x + dx] in WALLS
                                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
                if not near_wall and rnd.random() < 0.8:
                    continue          # шкафы и сундуки — к стенам
            if kind == "cart" and biome == "plain" and t != "d" and rnd.random() < 0.9:
                continue              # телега — на дороге
            if g.put(x, y, kind):
                n -= 1
    _ = floor


def _arena(g, rnd):
    """Овал песка, вокруг — трибуны (стена), ворота на линии зон расстановки, симметричные укрытия."""
    cx, cy = (g.w - 1) / 2, (g.h - 1) / 2
    rx, ry = g.w / 2 - 0.6, g.h / 2 - 1.1
    gate = range(int(cy) - 1, int(cy) + 3)
    for y in range(g.h):
        for x in range(g.w):
            inside = ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0
            g.p.pop((x, y), None)
            g.t[y][x] = "a" if inside or (y in gate and (x < SPAWN + 2 or x >= g.w - SPAWN - 2)) else "x"
    # укрытия зеркально: колонны по кругу, в центре — постамент со статуей и кости павших
    k = rnd.choice((4, 6))
    import math
    for i in range(k):
        ang = math.pi / k + i * 2 * math.pi / k
        x, y = round(cx + rx * 0.55 * math.cos(ang)), round(cy + ry * 0.55 * math.sin(ang))
        g.put(x, y, "pillar")
    g.put(round(cx), round(cy), "statue")
    for _ in range(rnd.randint(3, 5)):
        x, y = rnd.randint(SPAWN + 2, g.w - SPAWN - 3), rnd.randint(2, g.h - 3)
        if g.t[y][x] == "a" and abs(x - cx) > 1.5:
            g.put(x, y, rnd.choice(("bones", "rock", "bones")))
    # у ворот — стойки с оружием (можно обыскать), по одной на сторону
    for side in (SPAWN + 2, g.w - SPAWN - 3):
        for dy in (-3, 3, -4, 4):
            y = int(cy) + dy
            if 0 <= y < g.h and g.t[y][side] == "a":
                g.put(side, y, "rack")
                break


def apply_feature(g, rnd, name):
    if name == "arena":
        _arena(g, rnd)
        return
    if name == "road":
        _tract(g, rnd)
        return
    cx, cy, m = g.w // 2, g.h // 2, min(g.w, g.h)
    floor = _floor_of(g)
    if name == "hall":
        for x, y in _circle(g, cx, cy, m * 0.42, rnd, 0.8):
            g.t[y][x] = floor if g.t[y][x] in WALLS or TILES[g.t[y][x]].get("block") else g.t[y][x]
            g.p.pop((x, y), None)
        for x, y in rnd.sample(_circle(g, cx, cy, m * 0.36), k=min(4, len(_circle(g, cx, cy, m * 0.36)))):
            if abs(x - cx) + abs(y - cy) > 2:
                g.put(x, y, "stalag" if floor in "sS" else "boulder")
    elif name == "lake":
        r = m * 0.22
        for x, y in _circle(g, cx, cy, r + 1.2, rnd, 0.6):
            g.t[y][x] = "h"
            g.p.pop((x, y), None)
        for x, y in _circle(g, cx, cy, r, rnd, 0.5):
            g.t[y][x] = "w"
        g.scatter(rnd, "reeds", 0.35, ok=lambda x, y: g.t[y][x] == "h")
    elif name == "clearing":
        for x, y in _circle(g, cx, cy, m * 0.33, rnd, 0.8):
            if not TILES[g.t[y][x]].get("block") or g.t[y][x] in WALLS:
                g.t[y][x] = "g" if floor in "gGd" else floor
            g.p.pop((x, y), None)
    elif name == "pass":
        top = cy - 1 - rnd.randint(0, 1)
        for x in range(g.w):
            band = (top + rnd.choice((-1, 0, 0, 1)), top + 3 + rnd.choice((0, 0, 1)))
            for y in range(g.h):
                if band[0] <= y <= band[1]:
                    if g.t[y][x] in WALLS or TILES[g.t[y][x]].get("block"):
                        g.t[y][x] = floor
                    k = g.p.get((x, y))
                    if k and PROPS[k].get("block"):
                        del g.p[(x, y)]
                elif x >= SPAWN and x < g.w - SPAWN or abs(y - cy) > 3:
                    g.t[y][x] = "k"
                    g.p.pop((x, y), None)
    elif name == "bridge":
        for y in range(g.h):
            for dx in (-2, -1, 0, 1, 2):
                g.t[y][cx + dx] = "w" if abs(dx) < 2 else "h"
                g.p.pop((cx + dx, y), None)
        for y in (cy - 1, cy):
            for dx in range(-3, 4):
                g.t[y][cx + dx] = "f"
    elif name == "square":
        for y in range(cy - m // 4, cy + m // 4 + 1):
            for x in range(cx - m // 3, cx + m // 3 + 1):
                if g.inb(x, y):
                    g.t[y][x] = "r"
                    g.p.pop((x, y), None)
        g.put(cx, cy, "well", force=True)
    elif name == "ring":
        r = m * 0.3
        kind = "pillar" if floor in "sS" else "boulder"
        for i in range(10):
            a = i / 10 * 6.283
            g.p.pop((int(cx + math.cos(a) * r), int(cy + math.sin(a) * r)), None)
            g.put(int(round(cx + math.cos(a) * r)), int(round(cy + math.sin(a) * r)), kind, force=True)


RECIPES = {
    "forest": _forest, "jungle": lambda g, r: _forest(g, r, jungle=True), "plain": _plain,
    "mountains": _mountains, "sea": _sea, "shore": _shore, "desert": _desert, "frost": _frost,
    "cursed": _cursed, "town": _town, "castle": _castle, "dungeon": _dungeon,
    "cave": _cave, "swamp": _swamp, "crypt": _crypt,
}
BASE_TILE = {"sea": "w", "dungeon": "x", "crypt": "x", "cave": "k"}


def _clear_spawns(g):
    """Зоны расстановки: без преград, на твёрдой земле (кроме моря — там палуба).
    В пещере/подземелье у краёв вырубается «карман», чтобы было где встать."""
    floor = _floor_of(g)
    for y in range(max(0, g.h // 2 - 3), min(g.h, g.h // 2 + 4)):
        for x in list(range(SPAWN)) + list(range(g.w - SPAWN, g.w)):
            if g.t[y][x] in WALLS:
                g.t[y][x] = floor
    for y in range(g.h):
        for x in list(range(SPAWN)) + list(range(g.w - SPAWN, g.w)):
            k = g.p.get((x, y))
            if k and (PROPS[k].get("block") or k == "fire"):
                del g.p[(x, y)]


def _connect(g, rnd):
    """Есть ли путь из левой зоны в правую; если нет — прорубить проход."""
    def bfs():
        seen, q = set(), deque()
        for y in range(g.h):
            for x in range(SPAWN):
                if g.passable(x, y):
                    seen.add((x, y))
                    q.append((x, y))
        while q:
            x, y = q.popleft()
            if x >= g.w - SPAWN:
                return True
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, ny = x + dx, y + dy
                if g.inb(nx, ny) and (nx, ny) not in seen and g.passable(nx, ny):
                    seen.add((nx, ny))
                    q.append((nx, ny))
        return False
    if bfs():
        return
    y = g.h // 2
    for x in range(g.w):
        if TILES[g.t[y][x]].get("block"):
            g.t[y][x] = "s" if g.t[y][x] in WALLS else "h"
        k = g.p.get((x, y))
        if k and PROPS[k].get("block"):
            del g.p[(x, y)]
        if rnd.random() < 0.3:
            y = max(1, min(g.h - 2, y + rnd.choice((-1, 1))))
            if TILES[g.t[y][x]].get("block"):
                g.t[y][x] = "s" if g.t[y][x] in WALLS else "h"
            g.p.pop((x, y), None)


def loot_fields(p, rnd=None, lock=None):
    """Интерактивной декорации — состояние и замок (у сундуков чаще, у шкафов реже)."""
    use = USE.get(p["t"])
    if not use:
        return p
    p.setdefault("st", "closed")
    if use == "lock":
        if lock is None and "lock" in p:
            return p
        if lock is None:
            r = (rnd or random).random()
            w = (0.2, 0.6, 0.9) if p["t"] == "chest" else (0.5, 0.85, 1.0)
            lock = 0 if r < w[0] else 1 if r < w[1] else 2 if r < w[2] else 3
        p["lock"] = max(0, min(3, int(lock)))
    return p


def generate(biome="forest", w=24, h=16, seed=None, features=()):
    biome = biome if biome in RECIPES else "plain"
    w, h = max(12, min(60, int(w))), max(8, min(40, int(h)))
    seed = int(seed) if seed is not None else random.SystemRandom().randint(1, 999999)
    rnd = random.Random(f"{biome}:{seed}")
    g = Grid(w, h, BASE_TILE.get(biome, "g"))
    RECIPES[biome](g, rnd)
    for f in features:
        if f in FEATURES and f != "arena":
            apply_feature(g, rnd, f)
    if "arena" in features:                     # арена — своя застройка, без лесов и сундуков
        apply_feature(g, rnd, "arena")
    else:
        _dress(g, rnd, biome)
    _clear_spawns(g)
    _connect(g, rnd)
    props = [loot_fields({"t": k, "x": x, "y": y}, rnd) for (x, y), k in sorted(g.p.items(), key=lambda i: (i[0][1], i[0][0]))]
    return {"biome": biome, "w": w, "h": h, "seed": seed, "features": [f for f in features if f in FEATURES],
            "tiles": "".join("".join(row) for row in g.t), "props": props}


def spawn_cells(board, side, n):
    """n свободных клеток в зоне стороны: us — слева, them — справа. Сначала середина зоны."""
    w, h = board["w"], board["h"]
    occupied = {(p["x"], p["y"]) for p in board["props"] if PROPS.get(p["t"], {}).get("block")}
    occupied |= {(t["x"], t["y"]) for t in board.get("tokens", {}).values() if t.get("x") is not None}
    xs = range(SPAWN - 1, -1, -1) if side == "us" else range(w - SPAWN, w)
    order = sorted(range(h), key=lambda y: abs(y - h // 2))
    out = []
    for x in xs:
        for y in order:
            tile = board["tiles"][y * w + x]
            if (x, y) in occupied or TILES.get(tile, {}).get("block"):
                continue
            out.append((x, y))
            occupied.add((x, y))
            if len(out) == n:
                return out
    return out
