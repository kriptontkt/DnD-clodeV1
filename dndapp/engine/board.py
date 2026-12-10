"""Движок боя: поле, фишки, юниты, команды мастера.

Герои живут в party.json (как и раньше — его читают панель отряда, combat.py, журнал).
Враги, NPC и призванные — юниты поля боя (хранятся в базе).

Команды (одна на строку; # — комментарий). Имена с пробелами — в кавычках или по началу имени:
  board forest 24x16 [seed=5] [feature=hall,lake]   новое поле по местности (герои встают слева)
                                   особенности: hall (круглый зал/полость), lake, clearing, pass (ущелье),
                                   bridge (река с мостом), square (площадь), ring (кольцо камней)
  paint вода circle M8 3           перекрасить клетки: cell F5 | rect A1-D5 | circle M8 3 | line A5-H5
                                   (вода, мелководье, стена, скала, пол, трава, земля, песок, грязь, снег, лёд, доски, дорога, топь, лава)
  prop валун F5 G6 | prop дерево A1-D4 density=0.3 | prop none F5   декорации: поставить / убрать
  prop сундук F5 lock=2 [trap="игла с ядом"] [loot="40 зм, кольцо"]   предмет: замок 0–3, ловушка и добыча (видит только мастер)
  obj F5 open|closed|jammed|searched [lock=N] [trap=…|trap=none] [loot=…]   состояние предмета
                                   предметы: сундук, шкаф (замок → мини-игра «отмычки»), телега, мешки, ящик, стойка (обыскать)
  board plain feature=road | board road   тракт: дорога, телеги, мешки, указатель
  board off | board on             убрать / вернуть поле
  add them "Латник" x3 hp=22 ac=16 speed=9 init=+1 icon=🛡 [at=F5] [hidden] [save=ЛОВ+2,ТЕЛ+3]
  del "Латник 2"                   убрать юнита
  show "Латник 1"                  открыть скрытого
  hp Алгебра -12 | +5 | =30        урон / лечение / задать
  res Алгебра Мана -3              ресурс героя (полоса в party.json)
  cond "Латник 1" +сбит 1          состояние на N раундов (0 — пока не снимут); -сбит — снять
  move "Латник 1" F7               передвинуть фишку
  atk Алгебра "Латник 1" +9 1d8+3 [adv|dis] [label=удар] [reduce=3]
  save "Латник 1-3" ЛОВ 16 4d10 [half] [label=Звезда] [by=Алгебра] [mods=Латник 1=3]
  check Игорян МДР+5 16 [adv|dis] [label=приживить кисть]
  roll "Урон огня" 2d6+2
  fog on | fog off | light 9       туман войны: игроки видят только то, что видят герои (свет — радиус в метрах)
  weather rain|snow|fog|ash|embers|none   погода на поле
  item Алгебра +"Зелье лечения" x2 [note="2d4+2 HP"] | item Алгебра -"Зелье лечения" | item Алгебра ="Стрелы" x20
                                   инвентарь героя (party.json items); минус — потратить, нет столько — ошибка
  give Алгебра Игорян "Зелье лечения" [x1]   передать предмет
  take F5 Алгебра                  забрать добычу предмета на поле (loot="40 зм, кольцо") в инвентарь героя
  clock "Орден ищет Магистра" +1 [max=6] [note=…] | clock "…" =3 | clock "…" del   часы угроз (видны всем)
  npc Йенна icon=🦊 c=#e2702f d="лиса-оборотень"   значок и цвет имени NPC в тексте мастера (у всех); npc Йенна del
  travel "Рысья Падь" [when="18 Листопада, утро"] [via="Брод, Мыс"] [place="подпись"]   отряд на карте мира:
                                   фигурка переезжает, след дорисовывается (у игроков — анимацией); travel 812,455 place="…"
  plans                            поставить фишки героев по их планам хода сейчас (иначе — при публикации ответа)
  init                             бросить инициативу всем на поле
  next                             следующий в очереди (с новым раундом — тик состояний)
Каждая команда возвращает строки для ответа (🎲 …) и сразу меняет состояние.
"""
import re
import shlex
import sys

from . import dice, mapgen

CELL_M = 1.5
STATS = ("СИЛ", "ЛОВ", "ТЕЛ", "ИНТ", "МДР", "ХАР")
COVER_AC = {1: 2, 2: 5}
COVER_N = {1: "½ укрытия (+2 КД)", 2: "¾ укрытия (+5 КД)", 3: "полное укрытие"}


SCENE_ALIAS = {"ship": "sea", "boat": "sea", "beach": "shore", "coast": "shore", "river": "forest",
               "night": "plain", "field": "plain", "road": "plain", "tavern": "town", "city": "town",
               "village": "town", "street": "town", "snow": "frost", "winter": "frost", "ice": "frost",
               "temple": "castle", "palace": "castle", "fortress": "castle", "ruins": "desert", "tomb": "crypt",
               "graveyard": "cursed", "marsh": "swamp", "bog": "swamp", "cavern": "cave", "mine": "cave",
               "hell": "cursed", "volcano": "mountains"}



def _clock_key(name):
    return re.sub(r"[^\w ]+", "", str(name).lower().replace("ё", "е")).split()


def _same_clock(a, b):
    """«Десять услышали» и «Десять услышали о Гордыне» — одни часы (одно имя начинается с другого)."""
    ka, kb = _clock_key(a), _clock_key(b)
    if not ka or not kb:
        return False
    short, long_ = (ka, kb) if len(ka) <= len(kb) else (kb, ka)
    enough = len(short) >= 2 or len(short[0]) >= 5   # одно короткое слово («Тени») — не повод склеивать
    return ka == kb or (long_[:len(short)] == short and enough)


def _find_clock(clocks, name):
    exact = next((c for c in clocks if str(c.get("name", "")).lower() == name.lower()), None)
    if exact:
        return exact
    similar = [c for c in clocks if _same_clock(c.get("name", ""), name)]
    return similar[0] if len(similar) == 1 else None


def merge_clock_dupes(party):
    """Дубли часов, заведённые мастером под чуть другим именем, сливаем: деления складываются."""
    clocks = party.get("clocks") or []
    merged = False
    i = 0
    while i < len(clocks):
        j = i + 1
        while j < len(clocks):
            if _same_clock(clocks[i].get("name", ""), clocks[j].get("name", "")):
                a, b = clocks[i], clocks[j]
                if len(str(b.get("name", ""))) > len(str(a.get("name", ""))):
                    a["name"] = b["name"]
                a["max"] = max(int(a.get("max") or 1), int(b.get("max") or 1))
                a["cur"] = min(a["max"], int(a.get("cur") or 0) + int(b.get("cur") or 0))
                if b.get("note") and not a.get("note"):
                    a["note"] = b["note"]
                clocks.pop(j)
                merged = True
            else:
                j += 1
        i += 1
    return merged

AGENDA_FIELDS = ("want", "offer", "threat", "truth", "mood", "state")

class EngineError(ValueError):
    pass


# ---------- координаты ----------
def col_name(x):
    s = ""
    x += 1
    while x:
        x, r = divmod(x - 1, 26)
        s = chr(65 + r) + s
    return s


def cell_name(x, y):
    return f"{col_name(x)}{y + 1}"


CELL_RE = re.compile(r"^([A-Za-zА-Яа-я]{1,2})(\d{1,2})$")
CYR = {"А": "A", "В": "B", "С": "C", "Е": "E", "Н": "H", "К": "K", "М": "M", "О": "O", "Р": "P", "Т": "T", "Х": "X"}


def parse_cell(s):
    m = CELL_RE.match(s.strip())
    if not m:
        raise EngineError(f"не понял клетку «{s}» (пример: F7)")
    letters = "".join(CYR.get(c, c) for c in m.group(1).upper())
    x = 0
    for c in letters:
        if not "A" <= c <= "Z":
            raise EngineError(f"не понял клетку «{s}»")
        x = x * 26 + (ord(c) - 64)
    return x - 1, int(m.group(2)) - 1


def dist_cells(a, b):
    """Расстояние по правилам 5e (диагональ = 1 клетка)."""
    return max(abs(a[0] - b[0]), abs(a[1] - b[1]))


def line_cells(a, b):
    """Клетки между a и b (Брезенхэм), без концов."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err, out = dx + dy, []
    while (x0, y0) != (x1, y1):
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy
        if (x0, y0) != (x1, y1):
            out.append((x0, y0))
    return out


# ---------- герои из party.json ----------
_BAD_PARTY_SHAPES = set()


def _bad_party_shape(field):
    if field not in _BAD_PARTY_SHAPES:
        _BAD_PARTY_SHAPES.add(field)
        print(f"party.json: пропущены записи неподдерживаемого формата ({field})", file=sys.stderr)


def _kv_rows(value):
    if isinstance(value, dict):
        if "k" in value and "v" in value:
            return [(value["k"], value["v"])]
        if "name" in value and "value" in value:
            return [(value["name"], value["value"])]
        return list(value.items())
    if not isinstance(value, list):
        _bad_party_shape("sheet.kv")
        return []
    rows = []
    for row in value:
        if isinstance(row, (list, tuple)) and len(row) >= 2:
            rows.append((row[0], row[1]))
        elif isinstance(row, dict):
            if "k" in row and "v" in row:
                rows.append((row["k"], row["v"]))
            elif "name" in row and "value" in row:
                rows.append((row["name"], row["value"]))
            elif "ключ" in row:
                rows.extend(row.items())
            elif len(row) == 1:
                rows.extend(row.items())
            else:
                _bad_party_shape("sheet.kv")
        else:
            _bad_party_shape("sheet.kv")
    return rows


def _kv(member, key):
    sheet = member.get("sheet")
    if not isinstance(sheet, dict):
        if sheet is not None:
            _bad_party_shape("sheet")
        return None
    for k, v in _kv_rows(sheet.get("kv", [])):
        if str(k).lower().startswith(key.lower()):
            return v
    return None


def _num(v, default=0):
    m = re.search(r"[-+]?\d+", str(v or ""))
    return int(m.group(0)) if m else default


def hero_view(m):
    """Что движку нужно знать о герое из party.json."""
    if not isinstance(m, dict):
        _bad_party_shape("members")
        m = {}
    bars = m.get("bars") or []
    if not isinstance(bars, list):
        _bad_party_shape("bars")
        bars = []
    bars = [b for b in bars if isinstance(b, dict)]
    hp = next((b for b in bars if str(b.get("label", "")).upper() in ("HP", "ХП", "ЗДОРОВЬЕ")), None)
    stats = {}
    sheet = m.get("sheet") if isinstance(m.get("sheet"), dict) else {}
    raw_stats = sheet.get("stats", [])
    # мастер пишет по-разному: [["СИЛ",18]], {"СИЛ":18}, ["СИЛ 18"], "СИЛ 18, ЛОВ 12"
    if isinstance(raw_stats, dict):
        raw_stats = list(raw_stats.items())
    elif isinstance(raw_stats, str):
        raw_stats = re.split(r"[,;\n]", raw_stats)
    elif not isinstance(raw_stats, list):
        _bad_party_shape("sheet.stats")
        raw_stats = []
    for pair in raw_stats:
        if isinstance(pair, dict) and len(pair) == 1:
            pair = next(iter(pair.items()))
        if isinstance(pair, str):
            mm = re.match(r"\s*([А-ЯЁA-Z]{3})\s*[:=]?\s*(\d+)", pair.upper())
            pair = (mm.group(1), mm.group(2)) if mm else ()
        if isinstance(pair, (list, tuple)) and len(pair) >= 2 and str(pair[0]).upper().strip() in STATS:
            stats[str(pair[0]).upper().strip()] = _num(pair[1], 10)
    text = m.get("text", "")
    ac = _kv(m, "КД") or (re.search(r"КД\s*(\d+)", text) or [None, None])[1]
    speed = _kv(m, "Скорость")
    return {
        "key": "h:" + str(m.get("name") or "?"), "name": str(m.get("name") or "?"), "side": "us", "hero": True,
        "hp": hp.get("cur") if hp else None, "max": hp.get("max") if hp else None,
        "ac": _num(ac, 10), "speed": _num(speed, 9) if speed else 9,
        "init": _num(_kv(m, "Инициатива"), dice.mod_of(stats.get("ЛОВ", 10))),
        "stats": stats, "cond": m.get("cond") if isinstance(m.get("cond"), dict) else {},
        "res": [b for b in bars if b is not hp], "icon": m.get("icon") or "", "color": m.get("color") or "",
    }


# ---------- юниты ----------
def new_board():
    return {"on": False, "id": 0, "biome": "plain", "w": 0, "h": 0, "seed": 0, "tiles": "", "props": [],
            "units": {}, "tokens": {}, "order": [], "turn": 0, "round": 0, "marks": {}, "next_uid": 1,
            "fog": False, "light": 8, "seen": "", "weather": "none"}


DARK_BIOMES = {"cave", "dungeon", "crypt"}
WEATHER = {"none": "ясно", "rain": "дождь", "snow": "снег", "fog": "туман", "ash": "пепел", "embers": "искры"}
AUTO_WEATHER = {"frost": "snow", "cursed": "ash", "swamp": "fog", "cave": "embers", "crypt": "fog"}


WOUND_THRESHOLDS = ((1.0, "невредим"), (0.75, "задет"), (0.5, "ранен"),
                    (0.25, "тяжело ранен"), (0.0, "еле стоит"))


def wound_word(hp, max_hp):
    if hp is None or not max_hp:
        return ""
    if hp <= 0:
        return "повержен"
    fraction = hp / max_hp
    return next(word for threshold, word in WOUND_THRESHOLDS if fraction >= threshold)


def unit_state(u):
    """Как видят врага игроки: словами, без точных HP."""
    if u.get("dead") or (u.get("hp") is not None and u["hp"] <= 0):
        return "повержен"
    return wound_word(u.get("hp"), u.get("max"))


class Engine:
    """Состояние поля одной кампании. party — словарь party.json (меняется на месте)."""

    def __init__(self, board, party):
        self.b = board
        self.fresh_units = set()   # юниты, добавленные в этом прогоне (переживают новое поле)
        self.party = party if isinstance(party, dict) else {}
        if not isinstance(party, dict):
            _bad_party_shape("root")
        members = self.party.get("members", [])
        if not isinstance(members, list):
            _bad_party_shape("members")
            self.party["members"] = []
        for member in self.party.get("members", []):
            if not isinstance(member, dict):
                _bad_party_shape("members")
                continue
            for field in ("bars", "items"):
                value = member.get(field, [])
                if value is not None and not isinstance(value, list):
                    _bad_party_shape(field)
                    member[field] = []
                elif isinstance(value, list):
                    valid = ([x for x in value if isinstance(x, dict)] if field == "bars" else
                             [x for x in value if isinstance(x, (dict, str, int, float))])
                    if len(valid) != len(value):
                        _bad_party_shape(field)
                        member[field] = valid
            if member.get("cond") is not None and not isinstance(member.get("cond"), dict):
                _bad_party_shape("cond")
                member["cond"] = {}
        self.party_changed = merge_clock_dupes(self.party)   # дубли часов сливаем сразу
        self.out = []
        self.public_records = []
        self.world = None       # места с карты мира кампании (game.world_map_data) — для travel

    # --- поиск ---
    def heroes(self):
        return [m for m in self.party.get("members", []) if isinstance(m, dict) and m.get("name")]

    def entities(self):
        """Все участники: герои + юниты, в виде словарей с ключом key."""
        out = [hero_view(m) for m in self.heroes()]
        for u in self.b["units"].values():
            out.append({**u, "key": "u:" + u["id"]})
        return out

    def find(self, name, many=False):
        name = name.strip()
        ents = self.entities()
        rng = re.match(r"^(.*?)\s*(\d+)\s*-\s*(\d+)$", name)
        if many and rng:
            base, a, b = rng.group(1), int(rng.group(2)), int(rng.group(3))
            got = [e for i in range(a, b + 1) for e in ents if e["name"].lower() == f"{base} {i}".lower()]
            if got:
                return got
        if many and "," in name:
            return [x for part in name.split(",") for x in self.find(part, many=True)]
        low = name.lower()
        exact = [e for e in ents if e["name"].lower() == low]
        if exact:
            return exact if many else exact[0]
        pref = [e for e in ents if e["name"].lower().startswith(low)]
        if len(pref) == 1 or (many and pref):
            return pref if many else pref[0]
        if not pref:
            raise EngineError(f"нет такого участника: «{name}»")
        raise EngineError(f"«{name}» — неоднозначно: {', '.join(e['name'] for e in pref[:6])}")

    def _hero_member(self, name):
        return next(m for m in self.heroes() if m["name"] == name)

    # --- изменения ---
    def set_hp(self, e, new):
        new = int(new)
        if e.get("hero"):
            m = self._hero_member(e["name"])
            for b in m.get("bars", []):
                if str(b.get("label", "")).upper() in ("HP", "ХП", "ЗДОРОВЬЕ"):
                    b["cur"] = max(0, min(int(b.get("max") or new), new)) if b.get("max") else max(0, new)
                    self.party_changed = True
                    return b["cur"]
            raise EngineError(f"у героя {e['name']} нет полосы HP в party.json")
        u = self.b["units"][e["key"][2:]]
        mx = u.get("max") or new
        u["hp"] = max(0, min(mx, new))
        if u["hp"] <= 0:
            u["dead"] = True
        elif u.get("dead"):
            u["dead"] = False
        return u["hp"]

    def damage(self, e, amount, reduce=0):
        amount = max(0, int(amount) - int(reduce or 0))
        before = e.get("hp") if e.get("hp") is not None else 0
        after = self.set_hp(e, before - amount)
        e["hp"] = after
        return before, after, amount

    def place(self, key, x, y, check=True):
        b = self.b
        if not (0 <= x < b["w"] and 0 <= y < b["h"]):
            raise EngineError("клетка за краем поля")
        if check:
            tile = b["tiles"][y * b["w"] + x]
            if mapgen.TILES.get(tile, {}).get("block"):
                raise EngineError(f"{cell_name(x, y)}: {mapgen.TILES[tile]['n']} — туда не встать")
            for p in b["props"]:
                if p["x"] == x and p["y"] == y and mapgen.PROPS.get(p["t"], {}).get("block"):
                    raise EngineError(f"{cell_name(x, y)}: {mapgen.PROPS[p['t']]['n']} — туда не встать")
            for k, t in b["tokens"].items():
                if k != key and t.get("x") == x and t.get("y") == y and not self._is_down(k):
                    raise EngineError(f"{cell_name(x, y)} занята")
        t = b["tokens"].setdefault(key, {})
        if "fx" not in t:          # откуда начал ход — чтобы видеть пройденное
            t["fx"], t["fy"] = x, y
        t["x"], t["y"] = x, y

    def _is_down(self, key):
        if key.startswith("u:"):
            u = self.b["units"].get(key[2:])
            return not u or u.get("dead")
        return False

    # --- справки ---
    def cover_between(self, a, b):
        """Лучшее укрытие цели b от a по линии между ними; 3 — нет прямой видимости."""
        props = {(p["x"], p["y"]): p["t"] for p in self.b["props"]}
        best = 0
        for c in line_cells(a, b):
            tile = self.b["tiles"][c[1] * self.b["w"] + c[0]]
            if mapgen.TILES.get(tile, {}).get("sight"):
                return 3
            k = props.get(c)
            if k:
                best = max(best, mapgen.PROPS[k].get("cover", 0))
        k = props.get(tuple(b))
        if k:
            best = max(best, mapgen.PROPS[k].get("cover", 0))
        return best

    def pos(self, e):
        t = self.b["tokens"].get(e["key"])
        return (t["x"], t["y"]) if t and t.get("x") is not None else None

    # --- выполнение команд ---
    def emit(self, private, public, target):
        self.out.append(private)
        self.public_records.append({"private": private, "public": public, "target": target["name"],
                                    "index": len(self.out) - 1})

    def public_output(self):
        replacements = {r["index"]: r["public"] for r in self.public_records}
        return [replacements.get(i, line) for i, line in enumerate(self.out)]

    def run(self, text, keep_going=False):
        """keep_going — ошибочная строка не останавливает остальные (блок из ответа мастера);
        ошибки копятся в self.errors."""
        self.out, self.errors = [], []
        self.public_records = []
        for raw in str(text).splitlines():
            if keep_going:
                try:
                    self._run_line(raw)
                except EngineError as e:
                    self.errors.append(str(e))
            else:
                self._run_line(raw)
        if self.party_changed:
            self.sync_party_combat()
        return self.out

    def _run_line(self, raw):
        for _ in (0,):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("##"):
                self.out.append(line[2:].strip())
                continue
            try:
                args = shlex.split(line, posix=True)
            except ValueError as e:
                raise EngineError(f"«{line}»: {e}")
            cmd, rest = args[0].lower(), args[1:]
            fn = getattr(self, "c_" + cmd, None)
            if not fn:
                raise EngineError(f"неизвестная команда «{cmd}»")
            try:
                fn(rest)
            except EngineError as e:
                raise EngineError(f"«{line}»: {e}")
            except (IndexError, ValueError, dice.DiceError) as e:
                raise EngineError(f"«{line}»: {e or 'не хватает параметров'}")

    @staticmethod
    def _opts(rest):
        pos, kw, flags = [], {}, set()
        for a in rest:
            if "=" in a and not a.startswith(("+", "-")) and re.match(r"^[a-zа-яё_]+=", a, re.I):
                k, v = a.split("=", 1)
                kw[k.lower()] = v
            elif a.lower() in ("adv", "dis", "half", "hidden", "преим", "помеха", "половина"):
                flags.add({"преим": "adv", "помеха": "dis", "половина": "half"}.get(a.lower(), a.lower()))
            else:
                pos.append(a)
        return pos, kw, flags

    def c_board(self, rest):
        pos, kw, flags = self._opts(rest)
        if pos and pos[0].lower() in ("off", "выкл"):
            self.b["on"] = False
            self._clear_units()   # бой кончился — фишки прошлого боя не тащим в следующий
            self.party.pop("combat", None)
            self.party_changed = True
            self.out.append("(поле боя убрано)")
            return
        if pos and pos[0].lower() in ("clear", "очистить"):
            n = len(self.b["units"])
            self._clear_units()
            self.out.append(f"(с поля убрано фишек: {n})")
            return
        if pos and pos[0].lower() in ("on", "вкл"):
            if not self.b["w"]:
                raise EngineError("поля ещё нет — board <местность>")
            self.b["on"] = True
            return
        size_re = r"^\d+[xх×]\d+$"
        size = next((p for p in pos if re.match(size_re, p)), None)
        pos = [p for p in pos if not re.match(size_re, p) and p.lower() != "keep"]   # «по сцене» шлёт только размер
        biome = (pos[0] if pos else self.party.get("scene") or "plain").lower()
        road = biome in ("road", "тракт", "дорога")
        if road and pos:
            biome = "plain"
        arena = biome in ("arena", "арена")
        if arena:
            biome = "desert"
        if not pos:   # «по сцене»: сцена из party.json может называться иначе
            biome = SCENE_ALIAS.get(biome, biome if biome in mapgen.RECIPES else "plain")
        w, h = 24, 16
        if size:
            w, h = map(int, re.split(r"[xх×]", size))
        feats = [f.strip() for f in (kw.get("feature") or kw.get("features") or "").split(",") if f.strip()]
        if road and "road" not in feats:
            feats.append("road")
        if arena and "arena" not in feats:
            feats.append("arena")
            if not size:
                w, h = 26, 18
        bad = [f for f in feats if f not in mapgen.FEATURES]
        if bad:
            raise EngineError(f"нет такой особенности: {', '.join(bad)} (есть: {', '.join(mapgen.FEATURES)})")
        if biome not in mapgen.RECIPES:
            raise EngineError(f"нет такой местности «{biome}» (есть: {', '.join(mapgen.BIOMES)})")
        g = mapgen.generate(biome, w, h, kw.get("seed"), features=feats)
        keep_all = "keep" in flags or "keep" in kw
        keep_units = {k: v for k, v in self.b["units"].items() if keep_all or k in self.fresh_units}
        self.b.update(g, on=True, id=self.b.get("id", 0) + 1, tokens={}, order=[], turn=0, round=0, marks={}, plans={},
                      seen="", fog=g["biome"] in DARK_BIOMES, light=8 if g["biome"] not in DARK_BIOMES else 6,
                      weather=AUTO_WEATHER.get(g["biome"], "none"))
        self.b["units"] = keep_units
        heroes = [hero_view(m) for m in self.heroes()]
        for e, (x, y) in zip(heroes, mapgen.spawn_cells(self.b, "us", len(heroes))):
            self.place(e["key"], x, y, check=False)
        alive = [u for u in self.b["units"].values() if not u.get("dead")]
        for side in ("us", "them"):
            group = [u for u in alive if (u.get("side") == "us") == (side == "us")]
            for u, (x, y) in zip(group, mapgen.spawn_cells(self.b, side, len(group))):
                self.place("u:" + u["id"], x, y, check=False)
        self.out.append(f"(поле: {mapgen.BIOMES.get(g['biome'], g['biome'])}"
                        + (f" + {', '.join(feats)}" if feats else "") + f", {g['w']}×{g['h']} клеток по 1,5 м, seed {g['seed']})")

    TILE_ALIAS = {"вода": "w", "water": "w", "мелководье": "h", "shallow": "h", "стена": "x", "wall": "x",
                  "скала": "k", "rock": "k", "пол": "s", "floor": "s", "камень": "s", "щебень": "S", "трава": "g",
                  "grass": "g", "земля": "d", "dirt": "d", "песок": "a", "sand": "a", "грязь": "m", "mud": "m",
                  "снег": "n", "snow": "n", "лёд": "i", "лед": "i", "ice": "i", "доски": "f", "planks": "f",
                  "дорога": "r", "road": "r", "топь": "p", "swamp": "p", "лава": "l", "lava": "l",
                  "густая": "G", "дюна": "A"}
    PROP_ALIAS = {"дерево": "tree", "ель": "pine", "пальма": "palm", "сухое": "deadtree", "куст": "bush",
                  "кусты": "bush", "камыш": "reeds", "камень": "rock", "валун": "boulder", "скала": "cliff",
                  "бревно": "log", "пень": "stump", "кактус": "cactus", "ящик": "crate", "бочка": "barrel",
                  "колонна": "pillar", "статуя": "statue", "руины": "ruin", "надгробие": "grave", "шатёр": "tent",
                  "шатер": "tent", "костёр": "fire", "костер": "fire", "колодец": "well", "стол": "table",
                  "мачта": "mast", "лодка": "boat", "кости": "bones", "глыба": "icerock", "сталагмит": "stalag",
                  "грибы": "shroom", "сундук": "chest", "шкаф": "cabinet", "телега": "cart", "повозка": "cart",
                  "мешки": "sacks", "мешок": "sacks", "стойка": "rack", "стог": "haybale", "сено": "haybale",
                  "указатель": "signpost", "забор": "fence", "нет": "none", "убрать": "none"}

    def _shape_cells(self, args):
        """cell F5 | rect A1-D5 | circle M8 3 | line A5-H5 | просто F5 / A1-D5 / несколько клеток."""
        if not self.b.get("w"):
            raise EngineError("поля ещё нет — board <местность>")
        kind = args[0].lower() if args and args[0].lower() in ("cell", "rect", "circle", "line") else None
        rest = args[1:] if kind else args
        cells = set()
        if kind == "circle":
            cx, cy = parse_cell(rest[0])
            r = float(rest[1]) if len(rest) > 1 else 2
            cells = {(x, y) for x in range(self.b["w"]) for y in range(self.b["h"]) if (x - cx) ** 2 + (y - cy) ** 2 <= r * r + r * 0.5}
        elif kind == "line":
            a, b = (parse_cell(c) for c in rest[0].split("-"))
            cells = {a, b, *line_cells(a, b)}
        else:
            for part in rest:
                if "-" in part:
                    (x0, y0), (x1, y1) = (parse_cell(c) for c in part.split("-"))
                    cells |= {(x, y) for x in range(min(x0, x1), max(x0, x1) + 1) for y in range(min(y0, y1), max(y0, y1) + 1)}
                else:
                    cells.add(parse_cell(part))
        return {(x, y) for x, y in cells if 0 <= x < self.b["w"] and 0 <= y < self.b["h"]}

    def c_paint(self, rest):
        pos, kw, _ = self._opts(rest)
        code = self.TILE_ALIAS.get(pos[0].lower(), pos[0] if pos[0] in mapgen.TILES else None)
        if not code:
            raise EngineError(f"не знаю местность «{pos[0]}» (есть: {', '.join(sorted(set(self.TILE_ALIAS) - set('abc')))})")
        cells = self._shape_cells(pos[1:])
        t = list(self.b["tiles"])
        for x, y in cells:
            t[y * self.b["w"] + x] = code
        self.b["tiles"] = "".join(t)
        if mapgen.TILES[code].get("block"):     # в стене/воде декорации не стоят
            self.b["props"] = [p for p in self.b["props"] if (p["x"], p["y"]) not in cells]
        self.out.append(f"(поле: {mapgen.TILES[code]['n']} — {len(cells)} клеток)")

    def c_prop(self, rest):
        pos, kw, _ = self._opts(rest)
        kind = self.PROP_ALIAS.get(pos[0].lower(), pos[0].lower())
        if kind != "none" and kind not in mapgen.PROPS:
            raise EngineError(f"не знаю декорацию «{pos[0]}» (есть: {', '.join(k for k in self.PROP_ALIAS if k not in ('нет', 'убрать'))})")
        cells = self._shape_cells(pos[1:])
        density = float(kw.get("density", 1))
        rnd = __import__("random").Random(self.b.get("seed", 0) + len(self.b["props"]))
        keep = [p for p in self.b["props"] if (p["x"], p["y"]) not in cells]
        if kind == "none":
            self.b["props"] = keep
            return
        occupied = {(t["x"], t["y"]) for t in self.b["tokens"].values() if t.get("x") is not None}
        old = {(p["x"], p["y"]): p for p in self.b["props"] if (p["x"], p["y"]) in cells}
        for (x, y) in sorted(cells, key=lambda c: (c[1], c[0])):
            if density < 1 and rnd.random() > density:
                if (x, y) in old:
                    keep.append(old[(x, y)])
                continue
            if mapgen.PROPS[kind].get("block") and (x, y) in occupied:
                continue
            p = mapgen.loot_fields({"t": kind, "x": x, "y": y}, rnd, lock=kw.get("lock"))
            self._obj_extra(p, kw)
            keep.append(p)
        keep.sort(key=lambda p: (p["y"], p["x"]))
        self.b["props"] = keep

    @staticmethod
    def _obj_extra(p, kw):
        for k in ("trap", "loot"):
            if k in kw:
                v = kw[k].strip()
                if v.lower() in ("", "none", "нет"):
                    p.pop(k, None)
                else:
                    p[k] = v[:300]

    def _prop_at(self, x, y):
        return next((p for p in self.b["props"] if p["x"] == x and p["y"] == y), None)

    def c_obj(self, rest):
        """obj F5 open|closed|jammed|searched|broken [lock=N] [trap=…] [loot=…]"""
        pos, kw, _ = self._opts(rest)
        x, y = parse_cell(pos[0])
        p = self._prop_at(x, y)
        if not p or p["t"] not in mapgen.USE:
            raise EngineError(f"на {cell_name(x, y)} нет предмета (сундук, шкаф, телега, мешки, ящик, стойка)")
        mapgen.loot_fields(p, lock=kw.get("lock", p.get("lock")))
        for a in pos[1:]:
            st = {"открыт": "open", "закрыт": "closed", "заклинило": "jammed", "обыскан": "searched",
                  "взломан": "broken"}.get(a.lower(), a.lower())
            if st not in mapgen.STATES:
                raise EngineError(f"нет состояния «{a}» (есть: {', '.join(mapgen.STATES)})")
            p["st"] = st
            p.pop("try", None)
        self._obj_extra(p, kw)
        self.out.append(f"({mapgen.PROPS[p['t']]['n']} {cell_name(x, y)}: {describe_obj(p, gm=True)})")

    c_предмет = c_obj

    def interact(self, key, x, y, act, res=None):
        """Игрок у предмета: open / pick (итог мини-игры) / force / search. Возвращает строку заявки для хода."""
        res = res if isinstance(res, dict) else {}
        e = next((e for e in self.entities() if e["key"] == key), None)
        if not e or not self.b.get("on"):
            raise EngineError("Вашего героя нет на поле")
        pe = self.pos(e)
        if not pe:
            raise EngineError("Ваш герой не стоит на поле")
        if self._is_down(key):
            raise EngineError("Герой без сознания")
        p = self._prop_at(x, y)
        if not p or p["t"] not in mapgen.USE:
            raise EngineError("Тут нечего открывать")
        if max(abs(pe[0] - x), abs(pe[1] - y)) > 1:
            raise EngineError("Подойдите вплотную — встаньте на соседнюю клетку")
        mapgen.loot_fields(p)
        use, st, name = mapgen.USE[p["t"]], p.get("st", "closed"), mapgen.PROPS[p["t"]]["n"]
        where = f"{name} на {cell_name(x, y)}"
        lock = int(p.get("lock") or 0)
        if act == "search":
            if use != "search" or st == "searched":
                raise EngineError("Здесь уже нечего обыскивать" if st == "searched" else "Это не обыскивают — открывают")
            p["st"] = "searched"
            return f"🔎 Обыскиваю: {where}."
        if use != "lock":
            raise EngineError("Это можно только обыскать")
        if st in ("open", "broken"):
            raise EngineError("Уже открыто")
        if act == "open":
            if lock and st != "open":
                raise EngineError("Заперто — нужны отмычки или сила")
            p["st"] = "open"
            return f"📦 Открываю: {where}."
        if act == "force":
            return f"💪 Пытаюсь выломать {where} силой ({mapgen.LOCKS.get(lock, '')})."
        if act == "pick":
            if not lock:
                p["st"] = "open"
                return f"📦 Открываю: {where}."
            if st == "jammed":
                raise EngineError("Замок заклинило — остаётся только сила")
            if p.get("try"):
                raise EngineError(f"Замок уже пробует {p['try']} — ждём мастера")
            p["try"] = e["name"]
            dc = {1: 12, 2: 15, 3: 18}.get(lock, 15)
            if res.get("skip"):
                return f"🗝 Вскрываю {where} ({mapgen.LOCKS[lock]}) воровскими инструментами — бросок Ловкости рук, СЛ {dc}."
            pins, total = int(res.get("pins") or 0), lock + 1
            pins = max(0, min(total, pins))
            if res.get("ok") and pins >= total:
                return (f"🗝 Вскрываю {where} ({mapgen.LOCKS[lock]}): руки нашли все {total} штифта — "
                        f"бросок Ловкости рук С ПРЕИМУЩЕСТВОМ, СЛ {dc}.")
            return (f"🗝 Вскрываю {where} ({mapgen.LOCKS[lock]}): штифтов {pins} из {total}, отмычки ломаются — "
                    f"бросок Ловкости рук С ПОМЕХОЙ, СЛ {dc}.")
        raise EngineError("Неизвестное действие")

    def c_fog(self, rest):
        on = (rest[0].lower() if rest else "on") in ("on", "вкл", "1", "да")
        self.b["fog"] = on
        if not on:
            self.b["seen"] = ""
        self.out.append("(туман войны " + ("включён" if on else "выключен") + ")")

    def c_light(self, rest):
        m = float(rest[0].replace(",", "."))
        self.b["light"] = max(1, min(40, round(m / CELL_M)))
        self.out.append(f"(видно на {self.b['light'] * CELL_M:g} м)")

    def c_weather(self, rest):
        w = (rest[0] if rest else "none").lower()
        w = {"дождь": "rain", "снег": "snow", "туман": "fog", "пепел": "ash", "искры": "embers", "ясно": "none"}.get(w, w)
        if w not in WEATHER:
            raise EngineError(f"нет такой погоды «{w}» (есть: {', '.join(WEATHER)})")
        self.b["weather"] = w

    def _sight_blockers(self):
        b = self.b
        blk = {i for i, c in enumerate(b["tiles"]) if mapgen.TILES.get(c, {}).get("sight")}
        for p in b["props"]:
            if mapgen.PROPS.get(p["t"], {}).get("sight"):
                blk.add(p["y"] * b["w"] + p["x"])
        return blk

    def visible(self):
        """Клетки, которые видит хотя бы один герой (линия обзора + радиус света). None — тумана нет."""
        b = self.b
        if not b.get("fog") or not b.get("w"):
            return None
        w, h, r = b["w"], b["h"], int(b.get("light") or 8)
        blk = self._sight_blockers()
        vis = set()
        for e in self.entities():
            if e["side"] != "us" or self._is_down(e["key"]):
                continue
            p = self.pos(e)
            if not p:
                continue
            for y in range(max(0, p[1] - r), min(h, p[1] + r + 1)):
                for x in range(max(0, p[0] - r), min(w, p[0] + r + 1)):
                    if (x - p[0]) ** 2 + (y - p[1]) ** 2 > r * r + r:
                        continue
                    if all(c[1] * w + c[0] not in blk for c in line_cells(p, (x, y))):
                        vis.add(y * w + x)
        return vis

    def c_add(self, rest):
        pos, kw, flags = self._opts(rest)
        side = "them"
        if pos and pos[0].lower() in ("us", "them", "npc", "свои", "враг", "враги"):
            side = {"свои": "us", "враг": "them", "враги": "them"}.get(pos[0].lower(), pos[0].lower())
            pos = pos[1:]
        if not pos:
            raise EngineError("нужно имя")
        name = pos[0]
        count = 1
        for p in pos[1:]:
            if re.match(r"^[xх×]\d+$", p, re.I):
                count = int(p[1:])
        count = max(1, min(40, count))
        hp = _num(kw.get("hp"), 10)
        saves = {}
        for part in (kw.get("save") or "").split(","):
            mm = re.match(r"^\s*([А-ЯЁA-Z]{3})\s*([+-]\d+)\s*$", part.upper())
            if mm:
                saves[mm.group(1)] = int(mm.group(2))
        made = []
        existing = {u["name"] for u in self.b["units"].values()}
        start = 1
        while count > 1 and f"{name} {start}" in existing:
            start += 1
        for i in range(count):
            nm = f"{name} {start + i}" if count > 1 else name
            uid = str(self.b["next_uid"])
            self.b["next_uid"] += 1
            u = {"id": uid, "name": nm, "side": side, "hp": hp, "max": hp, "ac": _num(kw.get("ac"), 10),
                 "speed": _num(kw.get("speed"), 9), "init": _num(kw.get("init"), 0),
                 "icon": kw.get("icon", ""), "color": kw.get("color", ""), "cond": {},
                 "saves": saves, "hidden": "hidden" in flags, "dead": False, "note": kw.get("note", "")}
            self.b["units"][uid] = u
            self.fresh_units.add(uid)
            made.append(u)
        if self.b.get("w"):
            if kw.get("at"):
                x0, y0 = parse_cell(kw["at"])
                spots = [(x0 + dx, y0 + dy) for dy in range(-2, 3) for dx in range(-2, 3)]
                spots.sort(key=lambda c: dist_cells(c, (x0, y0)))
                for u in made:
                    for (x, y) in spots:
                        try:
                            self.place("u:" + u["id"], x, y)
                            break
                        except EngineError:
                            continue
            else:
                for u, (x, y) in zip(made, mapgen.spawn_cells(self.b, "us" if side == "us" else "them", len(made))):
                    self.place("u:" + u["id"], x, y, check=False)
        self.out.append(f"(на поле: {', '.join(u['name'] for u in made)})")

    def _clear_units(self):
        for uid in list(self.b["units"]):
            self.b["tokens"].pop("u:" + uid, None)
        self.b["units"] = {}
        self.b["order"] = [k for k in self.b.get("order", []) if not k.startswith("u:")]
        self.b["turn"] = 0

    def c_del(self, rest):
        for e in self.find(" ".join(rest), many=True):
            if e.get("hero"):
                raise EngineError("героя убрать нельзя — только юнитов")
            self.b["units"].pop(e["key"][2:], None)
            self.b["tokens"].pop(e["key"], None)
            if e["key"] in self.b["order"]:
                self.b["order"].remove(e["key"])

    def c_show(self, rest):
        for e in self.find(" ".join(rest), many=True):
            if not e.get("hero"):
                self.b["units"][e["key"][2:]]["hidden"] = False

    def c_hp(self, rest):
        who, val = " ".join(rest[:-1]), rest[-1]
        for e in self.find(who, many=True):
            cur = e.get("hp") or 0
            new = int(val[1:]) if val.startswith("=") else cur + int(val)
            after = self.set_hp(e, new)
            private = f"({e['name']}: HP {cur} → {after})"
            change = f"урон {cur - after}" if after < cur else f"лечение {after - cur}"
            self.emit(private, private if e.get("hero") else
                      f"({e['name']}: {change} · {wound_word(after, e.get('max'))})", e)

    def c_res(self, rest):
        e = self.find(rest[0])
        label, val = rest[1], rest[2]
        if not e.get("hero"):
            raise EngineError("ресурсы есть только у героев")
        m = self._hero_member(e["name"])
        bar = next((b for b in m.get("bars", []) if str(b.get("label", "")).lower() == label.lower()), None)
        if not bar:
            raise EngineError(f"у {e['name']} нет полосы «{label}»")
        cur = int(bar.get("cur") or 0)
        new = int(val[1:]) if val.startswith("=") else cur + int(val)
        if new < 0:
            raise EngineError(f"{label}: есть {cur}, нужно {-int(val)} — не хватает")
        bar["cur"] = min(int(bar.get("max") or new), new) if bar.get("max") else new
        self.party_changed = True
        self.out.append(f"({e['name']}: {label} {cur} → {bar['cur']})")

    # --- инвентарь и часы угроз (party.json) ---
    GOLD_RE = re.compile(r"^(зм|зол\.?|золот\w*|монет\w*|gp)$", re.I)

    def _hero_by(self, name):
        e = self.find(name)
        if not e.get("hero"):
            raise EngineError("инвентарь есть только у героев")
        return e, self._hero_member(e["name"])

    @staticmethod
    def _qty(rest, default=1):
        for a in rest:
            m = re.match(r"^[xх×](\d+)$", a, re.I)
            if m:
                return int(m.group(1))
        return default

    @staticmethod
    def _item_get(items, name):
        low = name.lower().strip()
        for i, it in enumerate(items):
            n = it.get("name", "") if isinstance(it, dict) else str(it)
            if n.lower().strip() == low:
                return i, it
        for i, it in enumerate(items):      # по началу имени: «зелье» → «Зелье лечения»
            n = it.get("name", "") if isinstance(it, dict) else str(it)
            if n.lower().startswith(low) and len(low) >= 4:
                return i, it
        return None, None

    def _item_add(self, m, name, n=1, note=None, set_to=None):
        items = m.setdefault("items", [])
        i, it = self._item_get(items, name)
        have = 0 if it is None else int(it.get("qty", 1)) if isinstance(it, dict) else 1
        new = set_to if set_to is not None else have + n
        if new < 0:
            raise EngineError(f"«{name}»: есть {have}, нужно {-n}")
        if new == 0:
            if i is not None:
                items.pop(i)
            m["_items_touched"] = True
            self.party_changed = True
            return have, 0, name
        real = (it.get("name") if isinstance(it, dict) else it) if it is not None else name
        entry = {"name": real, "qty": new} if new != 1 or note or isinstance(it, dict) and it.get("note") else real
        if isinstance(entry, dict):
            if note:
                entry["note"] = note
            elif isinstance(it, dict) and it.get("note"):
                entry["note"] = it["note"]
            if entry.get("qty") == 1:
                entry.pop("qty")
        if i is None:
            items.append(entry)
        else:
            items[i] = entry
        m["_items_touched"] = True       # при переносе в party.json берём инвентарь только тронутых героев
        self.party_changed = True
        return have, new, real

    # ---- деньги: один кошелёк на героя, в том виде, как он уже записан ----
    MONEY_NAMES = ("деньги", "золото", "монеты", "кошелёк", "кошелек")
    COIN = {"зол": 100, "зм": 100, "з": 100, "сер": 10, "см": 10, "с": 10, "мед": 1, "мм": 1, "м": 1}

    @staticmethod
    def _coins(text):
        """«73 зол. 9 сер. 1 мед.» → медь (7391). Нет монет — None."""
        found = re.findall(r"(\d+)\s*(зол|зм|сер|см|мед|мм)", str(text).lower())
        if not found:
            return None
        return sum(int(n) * Engine.COIN[u] for n, u in found)

    @staticmethod
    def _coins_text(cu):
        g, rest = divmod(cu, 100)
        s, c = divmod(rest, 10)
        return " ".join(x for x in (f"{g} зол." if g else "", f"{s} сер." if s else "", f"{c} мед." if c else "")
                        if x) or "0 зол."

    def _money(self, m, delta_cu):
        """Изменить деньги героя. Хранится там же, где было: «Деньги» с припиской или «Золото» ×N."""
        items = m.setdefault("items", [])
        it = next((i for i in items if isinstance(i, dict) and str(i.get("name", "")).lower() in self.MONEY_NAMES), None)
        if it is None:
            it = {"name": "Деньги", "note": "0 зол."}
            items.insert(0, it)
        if str(it.get("name", "")).lower() == "золото" and self._coins(it.get("note", "")) is None:
            have = int(it.get("qty", 1)) * 100
        else:
            have = self._coins(it.get("note", "")) or 0
        new = have + delta_cu
        if new < 0:
            raise EngineError(f"денег не хватает: есть {self._coins_text(have)}, нужно {self._coins_text(-delta_cu)}")
        it["name"] = "Деньги"
        it.pop("qty", None)
        it["note"] = self._coins_text(new)
        m["_items_touched"] = True
        self.party_changed = True
        return self._coins_text(have), it["note"]

    def c_money(self, rest):
        """money Алгебра +150 [зол|сер|мед]  ·  money Игорян -5 сер  ·  money Алгебра =200"""
        if len(rest) < 2:
            raise EngineError("money Герой +150 [зол|сер|мед]")
        e, m = self._hero_by(rest[0])
        a = rest[1]
        unit = (rest[2] if len(rest) > 2 else "зол").lower().rstrip(".")[:3]
        k = self.COIN.get(unit) or self.COIN.get(unit[:1], 100)
        mm = re.match(r"^([+\-=]?)(\d+)$", a)
        if not mm:
            raise EngineError("сумма: +150, -5 или =200")
        if mm.group(1) == "=":
            items = m.get("items", [])
            cur = next((i for i in items if isinstance(i, dict) and str(i.get("name", "")).lower() in self.MONEY_NAMES), None)
            have = (self._coins(cur.get("note", "")) or int(cur.get("qty", 0)) * 100) if cur else 0
            delta = int(mm.group(2)) * k - have
        else:
            delta = int(mm.group(2)) * k * (-1 if mm.group(1) == "-" else 1)
        was, now = self._money(m, delta)
        self.out.append(f"({e['name']}: деньги {was} → {now})")

    def c_item(self, rest):
        pos, kw, _ = self._opts(rest)
        e, m = self._hero_by(pos[0])
        n = self._qty(pos[1:])
        for a in pos[1:]:
            if re.match(r"^[xх×]\d+$", a, re.I):
                continue
            if a[:1] not in "+-=" or len(a) < 2:
                raise EngineError(f"«{a}»: нужно +Предмет, -Предмет или =Предмет")
            sign, name = a[0], a[1:].strip()
            if self.GOLD_RE.match(name) or name.lower() in self.MONEY_NAMES:     # монеты — в кошелёк героя
                if sign == "=":
                    self.c_money([pos[0], f"={n}"])
                else:
                    self.c_money([pos[0], f"{sign}{n}"])
                continue
            have, new, real = self._item_add(m, name, n if sign == "+" else -n, kw.get("note"),
                                             set_to=n if sign == "=" else None)
            self.party_changed = True
            self.out.append(f"({e['name']}: {real} {have} → {new})")

    def c_give(self, rest):
        pos, _, _ = self._opts(rest)
        a, ma = self._hero_by(pos[0])
        b, mb = self._hero_by(pos[1])
        n = self._qty(pos[3:])
        _, src = self._item_get(ma.get("items", []), pos[2])
        note = src.get("note") if isinstance(src, dict) else None
        _, _, real = self._item_add(ma, pos[2], -n)
        self._item_add(mb, real, n, note)
        self.out.append(f"({a['name']} → {b['name']}: {real} ×{n})")

    def c_take(self, rest):
        x, y = parse_cell(rest[0])
        p = self._prop_at(x, y)
        if not p or not p.get("loot"):
            raise EngineError(f"на {cell_name(x, y)} нет добычи (задать: obj {cell_name(x, y)} loot=\"…\")")
        e, m = self._hero_by(" ".join(rest[1:]))
        got = []
        for part in re.split(r"[,;]", p["loot"]):
            part = part.strip()
            if not part:
                continue
            a = re.match(r"^(\d+)\s*(.+)$", part)
            b = re.match(r"^(.+?)\s*[xх×](\d+)$", part)
            n, name = (int(a.group(1)), a.group(2)) if a else (int(b.group(2)), b.group(1)) if b else (1, part)
            name = name.strip()
            name = name[:1].upper() + name[1:]
            if self.GOLD_RE.match(name.strip()):
                self._money(m, n * 100)
                got.append(f"{n} зол.")
                continue
            _, new, real = self._item_add(m, name.strip(), n)
            got.append(f"{real} ×{n}" if n != 1 else real)
        p.pop("loot", None)
        if p["t"] in mapgen.USE:
            p["st"] = "searched" if mapgen.USE[p["t"]] == "search" else ("open" if p.get("st") != "broken" else "broken")
        self.party_changed = True
        self.out.append(f"({e['name']} забирает: {', '.join(got)})")

    def c_clock(self, rest):
        pos, kw, _ = self._opts(rest)
        name = pos[0]
        clocks = self.party.setdefault("clocks", [])
        self.party["_clocks_touched"] = True
        c = _find_clock(clocks, name)
        op = pos[1] if len(pos) > 1 else ""
        if op.lower() in ("del", "убрать", "снять"):
            if c:
                clocks.remove(c)
            self.party_changed = True
            self.out.append(f"(часы «{name}» сняты)")
            return
        if c is None:
            c = {"name": name, "cur": 0, "max": int(kw.get("max", 4))}
            clocks.append(c)
        if "max" in kw:
            c["max"] = max(1, int(kw["max"]))
        if "note" in kw:
            c["note"] = kw["note"]
        old = int(c.get("cur") or 0)
        if op.startswith("="):
            c["cur"] = int(op[1:])
        elif op[:1] in "+-" and op[1:].isdigit():
            c["cur"] = old + int(op)
        c["cur"] = max(0, min(int(c["max"]), int(c["cur"])))
        self.party_changed = True
        full = " — ЧАСЫ ЗАПОЛНЕНЫ, угроза наступает" if c["cur"] >= c["max"] and old < c["max"] else ""
        self.out.append(f"(часы «{c['name']}»: {old} → {c['cur']}/{c['max']}{full})")

    NPC_COLORS = ["#e2702f", "#5fb3d9", "#b48ce0", "#7fc97a", "#e0c15a", "#e07a9a", "#59c2b0", "#c9a27a"]

    @staticmethod
    def _npc_re(name):
        """«Карн Узда» → «Карн[а-яё]* Узд[а-яё]*»: имя в любом падеже."""
        parts = []
        for w in name.split():
            base = w[:-1] if len(w) > 3 and w[-1].lower() in "аяоеыиуюь" else w
            parts.append(re.escape(base) + "[а-яёА-ЯЁ]*")
        return r"\s+".join(parts)

    def c_npc(self, rest):
        pos, kw, _ = self._opts(rest)
        name = pos[0]
        lst = self.party.setdefault("npc", [])
        self.party["_npc_touched"] = True
        self.party_changed = True
        cur = next((x for x in lst if str(x.get("n", "")).lower() == name.lower()), None)
        if len(pos) > 1 and pos[1].lower() in ("del", "убрать"):
            if cur:
                lst.remove(cur)
            self.out.append(f"(NPC «{name}» убран)")
            return
        if cur is None:
            cur = {"n": name, "re": self._npc_re(name), "c": self.NPC_COLORS[len(lst) % len(self.NPC_COLORS)]}
            lst.append(cur)
        for k, key in (("icon", "icon"), ("c", "c"), ("color", "c"), ("d", "d"), ("re", "re")):
            if k in kw:
                cur[key] = kw[k][:200]
        if "card" in kw:      # карточка для болтовни игроков с NPC через локальную нейросеть (без секретов!)
            if kw["card"].strip():
                cur["card"] = kw["card"].strip()[:900]
            else:
                cur.pop("card", None)
        self.out.append(f"(NPC «{name}»: {cur.get('icon', '')} {cur['c']}"
                        + (" · можно поговорить 💬" if cur.get("card") else "") + ")")

    SCENES = ("dungeon", "forest", "jungle", "plain", "mountains", "sea", "shore", "desert", "frost", "cursed",
              "town", "castle")

    def c_place(self, rest):
        """place "Место · регион" [scene=forest] [title="День 18 · утро · …"] — где отряд сейчас:
        плашка при входе, заголовок и фон у игроков. Сменилась локация — обязательно."""
        pos, kw, _ = self._opts(rest)
        if not pos and not kw:
            raise EngineError('place "Место · регион" [scene=…] [title="…"]')
        if pos:
            self.party["place"] = " ".join(pos)[:120]
        if "scene" in kw:
            sc = kw["scene"].lower()
            sc = {"cave": "dungeon", "crypt": "dungeon", "пещера": "dungeon", "склеп": "dungeon",
                  "swamp": "forest", "болото": "forest", "road": "plain", "arena": "desert", "арена": "desert",
                  "city": "town", "village": "town", "fortress": "castle", "snow": "frost", "hills": "mountains",
                  "ship": "sea", "deck": "sea"}.get(sc, sc)
            if sc not in self.SCENES:
                raise EngineError("фон scene= один из: " + ", ".join(self.SCENES))
            self.party["scene"] = sc
        if "title" in kw:
            self.party["title"] = kw["title"][:200]
        self.party["_place_touched"] = True
        self.party_changed = True
        self.out.append(f"(место: {self.party.get('place', '?')} · фон {self.party.get('scene', '—')})")

    # ---- журнал отряда (journal.json применяется при публикации; см. dndapp/journal.py) ----
    def _jop(self, op, msg):
        self.party.setdefault("_journal_ops", []).append(op)
        self.party_changed = True
        self.out.append(msg)

    def c_quest(self, rest):
        pos, kw, flags = self._opts(rest)
        if not pos:
            raise EngineError('quest "Название" [new] [done="итог"|fail="почему"] [step="…" state=now] [tag=…]')
        new = any(a.lower() in ("new", "новое") for a in pos)
        pos = [a for a in pos if a.lower() not in ("new", "новое")]
        if not pos:
            raise EngineError('quest "Название" new …')
        op = {"op": "quest", "t": " ".join(pos)[:120], "new": new,
              "set": {k: kw[k][:200] for k in ("kind", "tag", "giver", "reward", "terms", "due") if k in kw}}
        if "title" in kw:
            op["set"]["t"] = kw["title"][:120]
        if "step" in kw:
            st = kw.get("state", "now")
            if st not in ("done", "now", "next"):
                raise EngineError("state= done / now / next")
            op.update(step=kw["step"][:300], state=st)
        if "done" in kw:
            op["done"] = kw["done"][:300]
        if "fail" in kw:
            op["fail"] = kw["fail"][:300]
        self._jop(op, f"(журнал: задание «{op['t']}» — при публикации)")

    def c_clue(self, rest):
        pos, kw, _ = self._opts(rest)
        if not pos:
            raise EngineError('clue "Заголовок" text="что узнали" [src="Ход 118"]')
        self._jop({"op": "clue", "t": " ".join(pos)[:120], "text": kw.get("text", "")[:500],
                   "src": kw.get("src", "")[:80]}, f"(журнал: улика «{' '.join(pos)}» — при публикации)")

    def c_when(self, rest):
        if not rest:
            raise EngineError('when "День 19 · 21 Листопада · утро"')
        self._jop({"op": "when", "text": " ".join(rest)[:120]}, "(журнал: «когда мы» — при публикации)")

    def c_level(self, rest):
        """level "Тока" 12 — поднять героя до уровня: HP по кости хитов (среднее за уровень) + ТЕЛ×уровень,
        «Ур. N» в строке героя, бонус мастерства в листе. level all 12 — весь отряд."""
        pos, kw, _ = self._opts(rest)
        if len(pos) < 2 or not pos[-1].isdigit():
            raise EngineError('level "Имя героя" 12   (или level all 12)')
        lvl = max(1, min(20, int(pos[-1])))
        who = " ".join(pos[:-1]).lower()
        members = [m for m in self.party.get("members", []) if isinstance(m, dict)]
        hit = members if who in ("all", "все", "всех") else \
            [m for m in members if str(m.get("name", "")).lower().startswith(who.split()[0])]
        if not hit:
            raise EngineError(f"Нет героя «{who}» на листе отряда")
        done = []
        for m in hit:
            view = hero_view(m)
            sheet = m.setdefault("sheet", {})
            kv = sheet.setdefault("kv", [])
            pairs = [(x[0], x[1]) for x in kv if isinstance(x, (list, tuple)) and len(x) >= 2]
            die_txt = next((str(v) for k, v in pairs if str(k).lower().startswith("кость")), "d8")
            die = int(re.sub(r"\D", "", die_txt) or 8)
            con = (view["stats"].get("ТЕЛ", 10) - 10) // 2
            hp_max = max(1, die + (lvl - 1) * (die // 2 + 1) + lvl * con)
            bars = m.setdefault("bars", [])
            hp = next((b for b in bars if str(b.get("label", "")).upper() in ("HP", "ХП")), None)
            if hp is None:
                hp = {"label": "HP", "cur": hp_max, "max": hp_max, "color": "red"}
                bars.insert(0, hp)
            else:
                hp["cur"], hp["max"] = hp_max, hp_max
            text = str(m.get("text", ""))
            m["text"] = re.sub(r"Ур\.?\s*\d+", f"Ур. {lvl}", text) if re.search(r"Ур\.?\s*\d+", text) \
                else f"Ур. {lvl}" + (f" · {text}" if text else "")
            from .. import chargen
            cls = next((str(v) for k, v in pairs if str(k).lower() == "класс"), "") or str(m.get("text", ""))
            chargen.set_class_resource(m, cls, lvl)
            prof = 2 + (lvl - 1) // 4
            kv[:] = [x for x in kv if not str(x[0]).lower().startswith("мастерств")] + [["Мастерство", f"+{prof}"]]
            m["_sheet_touched"] = True
            done.append(f"{m.get('name')}: ур. {lvl}, HP {hp_max}")
        self.party_changed = True
        self.out.append("(" + "; ".join(done) + ")")

    def c_at(self, rest):
        """at "Тока" "у склада" — где сейчас герой (отряд разделился); at all "где" — все вместе."""
        pos, kw, _ = self._opts(rest)
        if len(pos) < 2:
            raise EngineError('at "Имя героя" "где он сейчас"   (или at all "где" — весь отряд вместе)')
        who, where = pos[0], " ".join(pos[1:])[:80]
        members = [m for m in self.party.get("members", []) if isinstance(m, dict)]
        if who.lower() in ("all", "все", "всех"):
            hit = members
        else:
            low = who.lower()
            hit = [m for m in members if str(m.get("name", "")).lower().startswith(low.split()[0])]
        if not hit:
            raise EngineError(f"Нет героя «{who}» на листе отряда")
        for m in hit:
            m["at"] = where
        self.party_changed = True
        self.out.append(f"({', '.join(str(m.get('name')) for m in hit)} — {where})")

    def c_agenda(self, rest):
        """agenda Мирра want="…" offer="…" threat="…" truth="…" said="…" — СКРЫТАЯ карточка целей NPC
        (99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ/npc_agenda.json, игрокам не видна). said= дописывается, остальное заменяется."""
        pos, kw, _ = self._opts(rest)
        if not pos:
            raise EngineError('agenda "Имя" want="чего хочет" offer="что даёт" threat="чем грозит отказ" '
                              'truth="настоящая цель" said="что сказал/пообещал" [del]')
        drop = any(a.lower() in ("del", "убрать") for a in pos)
        name = " ".join(a for a in pos if a.lower() not in ("del", "убрать"))[:80]
        op = {"n": name, "del": drop, "set": {k: kw[k][:400] for k in AGENDA_FIELDS if k in kw}}
        if "said" in kw:
            op["said"] = kw["said"][:300]
        self.party.setdefault("_agenda_ops", []).append(op)
        self.party_changed = True
        self.out.append(f"(цели NPC «{name}» — в скрытые записи)")

    def c_travel(self, rest):
        from .. import worldmap
        pos, kw, _ = self._opts(rest)
        places = (self.world or {}).get("places") or []
        generated = (self.world or {}).get("generated")
        mp = self.party.get("map") if isinstance(self.party.get("map"), dict) else None
        if generated:
            mp = worldmap.generated_party(generated, mp)
        elif mp is None:
            mp = dict((self.world or {}).get("party") or {"x": 0, "y": 0, "place": "", "trail": []})
        mp.setdefault("trail", [])

        def target(name):
            xy = re.match(r"^\s*(-?\d+(?:\.\d+)?)\s*[,;]\s*(-?\d+(?:\.\d+)?)\s*$", name)
            if xy:
                return {"n": kw.get("place", ""), "x": float(xy.group(1)), "y": float(xy.group(2))}
            p = worldmap.find_place(places, name)
            if not p:
                hint = ", ".join(x["n"] for x in places[:12]) if places else "на карте нет списка мест — дайте координаты x,y"
                raise EngineError(f"на карте нет места «{name}» (есть: {hint}…)")
            return p
        if not pos:
            raise EngineError("куда? travel \"Место\" или travel x,y")
        stops = [target(v.strip()) for v in (kw.get("via") or "").split(",") if v.strip()] + [target(pos[0])]
        if generated and any(not (0 <= p["x"] <= generated["width"]-1
                                  and 0 <= p["y"] <= generated["height"]-1) for p in stops):
            raise EngineError("Координаты выходят за границы карты мира")
        if not mp["trail"] and mp.get("x") is not None:
            mp["trail"].append([mp["x"], mp["y"]])
        dist, (px, py) = 0.0, (mp.get("x") or 0, mp.get("y") or 0)
        for st in stops:
            x, y = round(st["x"], 1), round(st["y"], 1)
            dist += ((x - px) ** 2 + (y - py) ** 2) ** 0.5
            mp["trail"].append([x, y])
            px, py = x, y
        mp["trail"] = mp["trail"][-200:]
        last = stops[-1]
        mp.update(x=px, y=py, place=kw.get("place") or last.get("n") or mp.get("place", ""))
        if "when" in kw:
            mp["when"] = kw["when"]
        if generated:
            worldmap.discover(generated, mp, stops)
        self.party["map"] = mp
        self.party["_map_touched"] = True
        self.party_changed = True
        km = (self.world or {}).get("km")
        far = f" · ~{dist * km:.0f} км" if km else ""
        self.out.append(f"(карта мира: отряд → {mp['place']}{far})")

    def c_cond(self, rest):
        who = " ".join(a for a in rest if not a.startswith(("+", "-")) and not a.isdigit())
        changes = [a for a in rest if a.startswith(("+", "-"))]
        rounds = next((int(a) for a in rest if a.isdigit()), 0)
        for e in self.find(who, many=True):
            if e.get("hero"):
                conds = self._hero_member(e["name"]).setdefault("cond", {})
                self.party_changed = True
            else:
                conds = self.b["units"][e["key"][2:]].setdefault("cond", {})
            for c in changes:
                if c.startswith("+"):
                    conds[c[1:]] = rounds
                else:
                    conds.pop(c[1:], None)

    def c_move(self, rest):
        e = self.find(" ".join(rest[:-1]))
        x, y = parse_cell(rest[-1])
        self.place(e["key"], x, y)
        if (self.b.get("plans") or {}).pop(e["key"], None):      # мастер решил, где герой, — план снят
            self.out.append(f"(план {e['name']} отменён — встал на {cell_name(x, y)})")

    def c_plans(self, rest):
        """Поставить фишки по планам игроков сейчас (в черновике — чтобы укрытия считались с новых мест)."""
        lines = self.apply_plans()
        self.out += lines or ["(планов нет)"]

    def end_turn_cleanup(self):
        for p in self.b.get("props", []):
            p.pop("try", None)

    def _target_ac(self, att, tgt):
        ac, note = int(tgt.get("ac") or 10), ""
        pa, pt = self.pos(att), self.pos(tgt)
        if pa and pt and self.b.get("on"):
            cv = self.cover_between(pa, pt)
            if cv == 3:
                note = " · нет прямой видимости"
            elif cv:
                ac += COVER_AC[cv]
                note = f" · {COVER_N[cv]}"
        return ac, note

    def c_atk(self, rest):
        pos, kw, flags = self._opts(rest)
        att, tgts = self.find(pos[0]), self.find(pos[1], many=True)
        bonus, dmg = int(pos[2]), pos[3] if len(pos) > 3 else None
        label = kw.get("label", "атака")
        for tgt in tgts:
            ac, note = self._target_ac(att, tgt)
            nat, tot, txt = dice.d20(bonus, "adv" in flags, "dis" in flags)
            crit, fumble = nat == 20, nat == 1
            hit = crit or (not fumble and tot >= ac)
            res = "критическое попадание" if crit else "провал" if fumble else "попадание" if hit else "промах"
            private = f"🎲 {att['name']} → {tgt['name']}, {label}: {txt} · КД {ac}{note} · {res}"
            self.emit(private, private if tgt.get("hero") else
                      f"🎲 {att['name']} → {tgt['name']}, {label}: {txt}{note} · {res}", tgt)
            if hit and dmg:
                total, det = dice.roll(dmg, crit=crit)
                before, after, dealt = self.damage(tgt, total, kw.get("reduce", 0))
                red = f", броня −{kw['reduce']} → {dealt}" if kw.get("reduce") else ""
                private = f"🎲 Урон: {dmg}{' (крит)' if crit else ''} = {det} = {total}{red} · HP {before} → {after}"
                self.emit(private, private if tgt.get("hero") else
                          # кости урона игроки видят всегда — скрываются только HP цели
                          f"🎲 Урон: {dmg}{' (крит)' if crit else ''} = {det} = {total}{red} → "
                          f"{tgt['name']}: урон {dealt} · {wound_word(after, tgt.get('max'))}", tgt)

    def _save_mod(self, e, stat, extra):
        if e["name"] in extra:
            return extra[e["name"]]
        if e.get("hero"):
            return dice.mod_of(e.get("stats", {}).get(stat, 10))
        return int((e.get("saves") or {}).get(stat, 0))

    def c_save(self, rest):
        pos, kw, flags = self._opts(rest)
        tgts = self.find(pos[0], many=True)
        stat, dc = pos[1].upper(), int(pos[2])
        dmg = pos[3] if len(pos) > 3 else None
        extra = {}
        for part in (kw.get("mods") or "").split(","):
            if "=" in part:
                k, v = part.rsplit("=", 1)
                extra[k.strip()] = int(v)
        label = kw.get("label", "")
        total = det = None
        if dmg:
            total, det = dice.roll(dmg)
            by = f"{kw['by']}, " if kw.get("by") else ""
            self.out.append(f"🎲 {by}{label or 'урон по площади'}: {dmg} = {det} = {total} · спасбросок {stat} DC {dc}"
                            + (", половина" if "half" in flags else ""))
        for t in tgts:
            mod = self._save_mod(t, stat, extra)
            nat, tot, txt = dice.d20(mod, "adv" in flags, "dis" in flags)
            ok = tot >= dc
            line = f"🎲 {t['name']}, спасбросок {stat}: {txt} · DC {dc} · {'успех' if ok else 'провал'}"
            if total is not None:
                dealt = (total // 2 if "half" in flags else 0) if ok else total
                if dealt:
                    before, after, _ = self.damage(t, dealt)
                    line += f" · урон {dealt} · HP {before} → {after}"
                else:
                    line += " · без урона"
            public = line
            if not t.get("hero"):
                public = re.sub(r" · HP \d+ → \d+", "", line)
                public += " · " + unit_state(self.find(t["name"]))
            self.emit(line, public, t)

    def c_check(self, rest):
        pos, kw, flags = self._opts(rest)
        e = self.find(pos[0])
        spec = pos[1]
        mm = re.match(r"^([А-ЯЁA-Z]{3})([+-]\d+)?$", spec.upper())
        if mm and mm.group(1) in STATS:
            mod = int(mm.group(2)) if mm.group(2) else dice.mod_of(e.get("stats", {}).get(mm.group(1), 10))
            what = mm.group(1)
        else:
            mod, what = int(spec), "проверка"
        dc = int(pos[2]) if len(pos) > 2 else None
        nat, tot, txt = dice.d20(mod, "adv" in flags, "dis" in flags)
        label = kw.get("label", what)
        res = "" if dc is None else f" · DC {dc} · {'успех' if tot >= dc else 'провал'}"
        if nat == 20 and dc is not None:
            res = f" · DC {dc} · критический успех"
        self.out.append(f"🎲 {e['name']}, {label}: {txt}{res}")

    def c_roll(self, rest):
        label, expr = " ".join(rest[:-1]) or "Бросок", rest[-1]
        total, det = dice.roll(expr)
        self.out.append(f"🎲 {label}: {expr} = {det} = {total}")

    def c_init(self, rest):
        ents = [e for e in self.entities() if e["key"] in self.b["tokens"] and not self._is_down(e["key"])]
        rolls = []
        for e in ents:
            nat, tot, _ = dice.d20(int(e.get("init") or 0))
            rolls.append((tot, int(e.get("init") or 0), e))
        rolls.sort(key=lambda r: (-r[0], -r[1]))
        self.b["order"] = [r[2]["key"] for r in rolls]
        self.b["turn"], self.b["round"] = 0, 1
        shown = [r for r in rolls if r[2].get("hero") or not r[2].get("hidden")]   # засаду не выдаём
        self.out.append("🎲 Инициатива: " + " · ".join(f"{r[2]['name']} {r[0]}" for r in shown))
        self._turn_start()
        self.sync_party_combat()

    # --- планы хода игроков («призрак»): путь, скорость, атаки по возможности ---
    def _cell_cost(self, x, y):
        b = self.b
        t = mapgen.TILES.get(b["tiles"][y * b["w"] + x], {})
        if t.get("block"):
            return None
        c = 2 if t.get("diff") else 1
        for p in b["props"]:
            if p["x"] == x and p["y"] == y:
                pr = mapgen.PROPS.get(p["t"], {})
                if pr.get("block"):
                    return None
                if pr.get("diff"):
                    c = 2
        return c

    def path_to(self, key, goal):
        """Кратчайший путь (8 направлений; труднопроходимое ×2; сквозь врагов нельзя, сквозь своих можно)."""
        import heapq
        e = next(x for x in self.entities() if x["key"] == key)
        start = self.pos(e)
        b = self.b
        foes = {self.pos(x) for x in self.entities() if x["side"] != e["side"] and self.pos(x)
                and not self._is_down(x["key"])}
        # стоимость — (метры, «кривизна»): при равной длине — путь ровнее и ближе к прямой
        gx, gy = goal
        dist, prev, q = {start: (0, 0)}, {}, [((0, 0), start)]
        while q:
            d, c = heapq.heappop(q)
            if c == goal:
                break
            if d > dist.get(c, (1e9, 0)):
                continue
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    n = (c[0] + dx, c[1] + dy)
                    if n == c or not (0 <= n[0] < b["w"] and 0 <= n[1] < b["h"]) or n in foes:
                        continue
                    k = self._cell_cost(*n)
                    if k is None:
                        continue
                    nd = (d[0] + k, d[1] + (1 if dx and dy else 0) + abs((n[0] - gx) * (start[1] - gy) - (n[1] - gy) * (start[0] - gx)) * 0.001)
                    if nd < dist.get(n, (1e9, 0)):
                        dist[n], prev[n] = nd, c
                        heapq.heappush(q, (nd, n))
        if goal not in dist:
            return None, None
        path, c = [goal], goal
        while c != start:
            c = prev[c]
            path.append(c)
        return path[::-1], dist[goal][0]

    def plan(self, key, x, y, disengage=False):
        """Заявка перемещения героя до ответа мастера. Возвращает план или None (план снят)."""
        e = next((x_ for x_ in self.entities() if x_["key"] == key), None)
        if not e or not self.pos(e):
            raise EngineError("фишки нет на поле")
        plans = self.b.setdefault("plans", {})
        if (x, y) == self.pos(e):
            plans.pop(key, None)
            return None
        if not (0 <= x < self.b["w"] and 0 <= y < self.b["h"]):
            raise EngineError("клетка за краем поля")
        if self._is_down(key):
            raise EngineError("герой без сознания")
        for k, t in self.b["tokens"].items():
            if k != key and t.get("x") == x and t.get("y") == y and not self._is_down(k):
                raise EngineError(f"{cell_name(x, y)} занята")
        path, cost = self.path_to(key, (x, y))
        if path is None:
            raise EngineError(f"до {cell_name(x, y)} не пройти")
        speed = max(1, round(float(e.get("speed") or 9) / CELL_M))
        if cost > speed * 2:
            raise EngineError(f"слишком далеко: {cost * CELL_M:g} м, даже рывком можно {speed * 2 * CELL_M:g} м")
        vis = self.visible()
        oa = []
        if not disengage:
            for f in self.entities():
                if f["side"] == e["side"] or self._is_down(f["key"]) or (not f.get("hero") and f.get("hidden")):
                    continue
                fp = self.pos(f)
                if not fp or (vis is not None and fp[1] * self.b["w"] + fp[0] not in vis):
                    continue        # кого игроки не видят — о том и не предупреждаем
                for a, c in zip(path, path[1:]):
                    if dist_cells(a, fp) <= 1 < dist_cells(c, fp):
                        oa.append({"n": f["name"], "at": list(a)})
                        break
        pl = {"x": x, "y": y, "path": [list(c) for c in path], "m": cost * CELL_M, "dash": cost > speed,
              "dis": bool(disengage), "oa": oa}
        plans[key] = pl
        return pl

    def describe_plan(self, key, pl):
        e = next((x for x in self.entities() if x["key"] == key), None)
        name = e["name"] if e else key
        start = pl["path"][0]
        s = f"{name}: {cell_name(*start)} → {cell_name(pl['x'], pl['y'])}, {pl['m']:g} м"
        if pl.get("dash"):
            s += " (РЫВОК — тратит действие)"
        if pl.get("dis"):
            s += " (Отход — тратит действие, без атак по возможности)"
        if pl.get("oa"):
            s += " · ⚠ выходит из ближнего боя: " + ", ".join(o["n"] for o in pl["oa"]) + " — атака по возможности (реакция врага)"
        return s

    def apply_plans(self):
        """Ход передан мастеру: фишки встают по планам. Строки — для хода мастеру."""
        plans = self.b.pop("plans", {}) or {}
        lines = []
        for key, pl in plans.items():
            try:
                self.place(key, pl["x"], pl["y"])
                lines.append("— " + self.describe_plan(key, pl))
            except EngineError as er:
                lines.append(f"— {key}: план не выполнен ({er})")
        return lines

    def _turn_start(self):
        for t in self.b["tokens"].values():
            if t.get("x") is not None:
                t["fx"], t["fy"] = t["x"], t["y"]

    def c_next(self, rest):
        if not self.b["order"]:
            raise EngineError("инициативы нет — сначала init")
        n = len(self.b["order"])
        for _ in range(n):
            self.b["turn"] += 1
            if self.b["turn"] >= n:
                self.c_round([])
            if not self._is_down(self.b["order"][self.b["turn"]]):
                break
        self.sync_party_combat()

    def c_round(self, rest):
        self.b["turn"] = 0
        self.b["round"] = self.b.get("round", 0) + 1
        expired = []
        for e in self.entities():
            conds = (self._hero_member(e["name"]).get("cond") if e.get("hero")
                     else self.b["units"][e["key"][2:]].get("cond")) or {}
            for c in list(conds):
                if conds[c] > 0:
                    conds[c] -= 1
                    if conds[c] == 0:
                        del conds[c]
                        expired.append(f"{e['name']}: {c}")
            if e.get("hero") and conds is not None:
                self.party_changed = True
        self._turn_start()
        self.b["marks"] = {}
        if expired:
            self.out.append("(закончилось: " + "; ".join(expired) + ")")

    # --- party.json: трекер боя для старой панели ---
    def sync_party_combat(self):
        if not self.b.get("on") or not self.b.get("order"):
            self.party_changed = True
            return
        order = []
        for i, k in enumerate(self.b["order"]):
            e = next((x for x in self.entities() if x["key"] == k), None)
            if not e or (not e.get("hero") and e.get("hidden")):
                continue
            item = {"name": e["name"], "side": "us" if e["side"] == "us" else "them"}
            if not e.get("hero"):
                item["state"] = unit_state(e)
            if i == self.b["turn"]:
                item["now"] = True
            order.append(item)
        self.party["combat"] = {"round": self.b.get("round", 1), "order": order}
        self.party_changed = True

    # --- вид для игроков и сводка для мастера ---
    def public(self):
        """Поле для клиентов: без скрытых юнитов и без точных HP врагов."""
        b = self.b
        vis = self.visible()
        if vis is not None:   # разведанное запоминается
            seen = list(b.get("seen") or "0" * (b["w"] * b["h"]))
            if len(seen) != b["w"] * b["h"]:
                seen = ["0"] * (b["w"] * b["h"])
            for i in vis:
                seen[i] = "1"
            b["seen"] = "".join(seen)
        ents = []
        for e in self.entities():
            if not e.get("hero") and e.get("hidden"):
                continue
            if vis is not None and e["side"] != "us":
                p = self.pos(e)
                if p and p[1] * b["w"] + p[0] not in vis:
                    continue          # враг в темноте — игрокам о нём ничего не уходит
            t = b["tokens"].get(e["key"])
            item = {"key": e["key"], "name": e["name"], "side": e["side"], "hero": bool(e.get("hero")),
                    "icon": e.get("icon", ""), "color": e.get("color", ""), "speed": e.get("speed", 9),
                    "cond": e.get("cond") or {}, "pos": [t["x"], t["y"]] if t and t.get("x") is not None else None,
                    "from": [t.get("fx"), t.get("fy")] if t and t.get("fx") is not None else None}
            if e.get("hero"):
                item.update(hp=e.get("hp"), max=e.get("max"), ac=e.get("ac"))
            else:
                item["state"] = unit_state(e)
            ents.append(item)
        visible = {e["key"] for e in ents}
        return {"on": b.get("on", False), "id": b.get("id", 0), "biome": b.get("biome"), "w": b.get("w", 0),
                "h": b.get("h", 0), "tiles": b.get("tiles", ""),
                "props": [{k: v for k, v in p.items() if k not in ("trap", "loot")} for p in b.get("props", [])],
                "ents": ents,
                "order": [k for k in b.get("order", []) if k in visible],
                "now": b["order"][b["turn"]] if b.get("order") and b["turn"] < len(b["order"]) else None,
                "round": b.get("round", 0), "marks": b.get("marks", {}), "weather": b.get("weather", "none"),
                "plans": {k: v for k, v in (b.get("plans") or {}).items() if k in visible},
                "fog": bool(vis is not None),
                "vis": "".join("1" if i in vis else "0" for i in range(b["w"] * b["h"])) if vis is not None else "",
                "seen": b.get("seen", "") if vis is not None else ""}

    def summary(self):
        """Для turn.md: позиции, местность, укрытия и расстояния (мастер видит всё)."""
        b = self.b
        if not b.get("on") or not b.get("w"):
            return []
        props = {(p["x"], p["y"]): p["t"] for p in b["props"]}
        lines = [f"## Поле боя — {mapgen.BIOMES.get(b['biome'], b['biome'])}, {b['w']}×{b['h']} клеток по 1,5 м"
                 + (f", раунд {b['round']}" if b.get("round") else ""), ""]
        ents = [e for e in self.entities() if e["key"] in b["tokens"]]
        order = {k: i for i, k in enumerate(b.get("order", []))}
        ents.sort(key=lambda e: order.get(e["key"], 99))
        for e in ents:
            p = self.pos(e)
            if not p:
                continue
            tile = mapgen.TILES.get(b["tiles"][p[1] * b["w"] + p[0]], {}).get("n", "?")
            under = props.get(p)
            where = tile + (f", {mapgen.PROPS[under]['n']}" if under else "")
            t = b["tokens"][e["key"]]
            moved = dist_cells((t.get("fx", p[0]), t.get("fy", p[1])), p)
            st = ("ПОВЕРЖЕН" if self._is_down(e["key"]) else f"HP {e.get('hp')}/{e.get('max')}") + f" · КД {e.get('ac')}"
            cond = ", ".join(f"{c}" + (f" ({r})" if r else "") for c, r in (e.get("cond") or {}).items())
            flag = " · СКРЫТ" if e.get("hidden") else ""
            now = " ◀ ходит" if b.get("order") and order.get(e["key"]) == b.get("turn") else ""
            mv = f" · прошёл {moved * CELL_M:g} м из {e.get('speed', 9)}" if moved else ""
            lines.append(f"- {e['name']} [{'свои' if e['side'] == 'us' else 'враг' if e['side'] == 'them' else 'NPC'}] "
                         f"{cell_name(*p)} ({where}) · {st}{(' · ' + cond) if cond else ''}{mv}{flag}{now}")
        us = [e for e in ents if e["side"] == "us" and self.pos(e) and not self._is_down(e["key"])]
        them = [e for e in ents if e["side"] != "us" and self.pos(e) and not self._is_down(e["key"])]
        if us and them:
            lines += ["", "Расстояния и укрытия (от героя до врага):"]
            for h in us:
                parts = []
                for f in them[:12]:
                    d = dist_cells(self.pos(h), self.pos(f)) * CELL_M
                    cv = self.cover_between(self.pos(h), self.pos(f))
                    parts.append(f"{f['name']} {d:g} м" + ({1: " (½)", 2: " (¾)", 3: " (не видно)"}.get(cv, "")))
                lines.append(f"- {h['name']}: " + "; ".join(parts))
        if b.get("marks"):
            lines += ["", "Метки игроков на поле (что они наметили):"]
            for who, m in b["marks"].items():
                lines.append(f"- {who}: {describe_mark(self, m)}")
        if b.get("plans"):
            lines += ["", "Планы перемещения игроков (встанут на поле с публикацией ответа; move героя — отменяет план):"]
            for k, pl in b["plans"].items():
                lines.append("- " + self.describe_plan(k, pl))
        objs = [p for p in b["props"] if p["t"] in mapgen.USE and p["t"] != "crate" or p.get("trap") or p.get("loot")]
        if objs:
            lines += ["", "Предметы на поле (игрок может подойти и открыть/обыскать — итог придёт заявкой):"]
            for p in objs[:30]:
                lines.append(f"- {mapgen.PROPS[p['t']]['n']} {cell_name(p['x'], p['y'])}: {describe_obj(p, gm=True)}")
        if b.get("fog"):
            vis = self.visible() or set()
            unseen = [e["name"] for e in ents if e["side"] != "us" and self.pos(e)
                      and self.pos(e)[1] * b["w"] + self.pos(e)[0] not in vis and not self._is_down(e["key"])]
            lines += ["", f"Туман войны: видно на {b.get('light', 8) * CELL_M:g} м от героев."
                      + (f" Игроки НЕ видят: {', '.join(unseen)}." if unseen else " Все враги на виду.")]
        if b.get("weather", "none") != "none":
            lines += [f"Погода на поле: {WEATHER.get(b['weather'], b['weather'])}."]
        lines += ["", "Команды поля — в конце reply.md блоком <!--engine … --> (см. МАСТЕРУ.md).", ""]
        return lines


def describe_obj(p, gm=False):
    st = p.get("st", "closed")
    parts = ["не обыскан" if st == "closed" and mapgen.USE.get(p["t"]) == "search" else mapgen.STATES.get(st, st)]
    if mapgen.USE.get(p["t"]) == "lock":
        parts.append(mapgen.LOCKS.get(int(p.get("lock") or 0), ""))
    if gm and p.get("trap"):
        parts.append(f"ловушка: {p['trap']}")
    if gm and p.get("loot"):
        parts.append(f"внутри: {p['loot']}")
    return ", ".join(x for x in parts if x)


def mark_cells(b, m):
    """Клетки, которые накрывает метка игрока: круг (радиус в клетках), линия, конус."""
    x0, y0, r = int(m.get("x", 0)), int(m.get("y", 0)), max(0, int(m.get("r", 0)))
    kind = m.get("kind", "point")
    if kind == "circle":
        return {(x, y) for x in range(x0 - r, x0 + r + 1) for y in range(y0 - r, y0 + r + 1)
                if (x - x0) ** 2 + (y - y0) ** 2 <= r * r + r}
    return {(x0, y0)}


def describe_mark(eng, m):
    b = eng.b
    cells = mark_cells(b, m)
    hit = [e["name"] for e in eng.entities()
           if eng.pos(e) in cells and not (e.get("hidden") and not e.get("hero"))]
    what = {"circle": f"круг радиусом {m.get('r', 0) * CELL_M:g} м", "point": "цель"}.get(m.get("kind"), m.get("kind"))
    return f"{what} в {cell_name(m.get('x', 0), m.get('y', 0))}" + (f" — накрывает: {', '.join(hit)}" if hit else " — пусто")


ENGINE_BLOCK_RE = re.compile(r"<!--\s*engine\b(.*?)-->", re.S | re.I)
