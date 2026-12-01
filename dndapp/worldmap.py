"""Карта мира кампании: найти HTML-карту в папке мира и вытащить из неё места (имя → координаты).

Карты делает мастер (одна SVG-страница, данные в `const D = {...}`; фигурка отряда — D.party,
живое обновление — сообщение 'dnd-party'). Схемы у карт разные, поэтому места ищутся обобщённо:
любые списки объектов с именем (n/name) и числами x, y — pois, poi, zones…
Масштаб (км на единицу карты) — D.geo.km или D.km, если мастер его указал.
"""
import json
import hashlib
import os
import re

_cache = {}


def find_map(root):
    """Путь к HTML-карте мира в папке кампании (с поддержкой фигурки отряда) или None."""
    best = None
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if not d.startswith(".") and not re.search(r"ВЕДУЩ|скрыт|hidden|scenes", d, re.I)]
        for fn in fns:
            if not fn.lower().endswith(".html"):
                continue
            full = os.path.join(dp, fn)
            score = 2 if re.search(r"карт|map", fn, re.I) else 0
            try:
                with open(full, "r", encoding="utf-8", errors="replace") as f:
                    head = f.read()
            except OSError:
                continue
            if "dnd-party" not in head:
                continue
            score += 1
            if best is None or score > best[0]:
                best = (score, full)
    return best[1] if best else None


def _json_after(s, i):
    depth, start = 0, None
    for j in range(i, len(s)):
        ch = s[j]
        if ch == "{":
            depth += 1
            start = j if start is None else start
        elif ch == "}":
            depth -= 1
            if depth == 0 and start is not None:
                return s[start:j + 1]
    return None


def load(path):
    """{'places': [{'n','x','y','id'}], 'km': float|None, 'party': {...}} — с кэшем по времени изменения."""
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return None
    hit = _cache.get(path)
    if hit and hit[0] == mt:
        return hit[1]
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        s = f.read()
    m = re.search(r"(?:const|let|var)\s+D\s*=\s*", s)
    data = None
    if m:
        raw = _json_after(s, m.end())
        try:
            data = json.loads(raw) if raw else None
        except ValueError:
            data = None
    places, km = [], None
    if isinstance(data, dict):
        def walk(v):
            if isinstance(v, list):
                for it in v:
                    if isinstance(it, dict) and isinstance(it.get("x"), (int, float)) and isinstance(it.get("y"), (int, float)) \
                            and isinstance(it.get("n") or it.get("name"), str):
                        places.append({"n": (it.get("n") or it.get("name")).strip(), "x": it["x"], "y": it["y"],
                                       "id": it.get("id", "")})
                    else:
                        walk(it)
            elif isinstance(v, dict):
                for k, x in v.items():
                    if k != "party":
                        walk(x)
        walk(data)
        geo = data.get("geo") if isinstance(data.get("geo"), dict) else {}
        for cand in (geo.get("km"), data.get("km")):
            if isinstance(cand, (int, float)) and cand > 0:
                km = float(cand)
                break
    out = {"places": places, "km": km, "party": (data or {}).get("party") if isinstance(data, dict) else None}
    _cache[path] = (mt, out)
    return out


def _norm(t):
    return re.sub(r"[^a-zа-я0-9]+", " ", t.lower().replace("ё", "е")).strip()


def find_place(places, name):
    """Место по имени: точно → по началу → по корням слов («Рысью Падь» → «Рысья Падь»)."""
    q = _norm(name)
    if not q:
        return None
    for p in places:
        if _norm(p["n"]) == q or _norm(str(p.get("id", ""))) == q:
            return p
    for p in places:
        if _norm(p["n"]).startswith(q):
            return p
    qs = [w[:4] for w in q.split() if len(w) >= 3]
    best = None
    for p in places:
        ws = [w[:4] for w in _norm(p["n"]).split()]
        hit = sum(1 for w in qs if w in ws)
        if qs and hit == len(qs) and (best is None or len(p["n"]) < len(best["n"])):
            best = p
    return best

# Generated worlds use the same place and party interface as legacy HTML maps.
_generated_cache = {}


def load_generated(path):
    try:
        st = os.stat(path)
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        cached = _generated_cache.get(path)
        if cached and cached[0] == stamp:
            return cached[1]
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if (not isinstance(data, dict) or data.get("schema") not in (1, 2)
                or not data.get("countries")
                or data["width"] * data["height"] != len(data["cells"])):
            return None
    except (OSError, ValueError, TypeError, KeyError):
        return None
    _generated_cache[path] = (stamp, data)
    return data


def generated_id(world):
    parts = [world["size"], world["seed"]]
    if "parameters" in world:
        parts.append(world["parameters"])
    if world.get("schema") != 1:
        parts.append(world["schema"])
    identity = json.dumps(parts, ensure_ascii=False, sort_keys=True).encode()
    return hashlib.sha256(identity).hexdigest()[:24]


def generated_party(world, party):
    if isinstance(party, dict) and party.get("world_id") == generated_id(world):
        return party
    capital = world["countries"][0]["capital"]
    return {"x": capital["x"], "y": capital["y"], "place": capital["name"], "trail": [],
            "world_id": generated_id(world), "discovered": list(world["discovered"])}


def generated_engine(world):
    places = [p for c in world["countries"] for p in [c["capital"], *c["cities"]]]
    places.extend(world["pois"])
    return {"places": [dict(p, n=p["name"]) for p in places],
            "km": world["km"], "party": generated_party(world, None), "generated": world}


def secret_ids(root):
    """IDs with master-only material, suitable for a host-only presence marker."""
    base = os.path.realpath(root)
    path = os.path.join(base, "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ", "world_gm.json")
    if os.path.islink(path) or not os.path.realpath(path).startswith(base + os.sep):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            hidden = json.load(f)
    except (OSError, ValueError):
        return []
    ids = set()
    if isinstance(hidden, dict):
        for bucket in (hidden.get("objects", {}), hidden.get("pois", {})):
            if isinstance(bucket, dict):
                for object_id, entry in bucket.items():
                    if isinstance(entry, dict) and any(entry.get(k) for k in ("secrets", "enemies", "allies", "treasures")):
                        ids.add(str(object_id))
    return sorted(ids)


def discover(world, party, stops):
    known = set(party.get("discovered", world["discovered"]))
    w, h = world["width"], world["height"]
    for point in stops:
        x, y = round(point["x"]), round(point["y"])
        for yy in range(max(0, y-3), min(h, y+4)):
            for xx in range(max(0, x-3), min(w, x+4)):
                owner = world["cells"][yy*w+xx][3]
                if owner is not None and abs(xx-x)+abs(yy-y) <= 3:
                    known.add(owner)
    party["discovered"] = sorted(known)


def project_generated(world, party, host=False):
    """Only expose visible geometry; seed and the remaining geography stay on the server."""
    result = {k: world[k] for k in ("schema", "width", "height", "km", "size")}
    position = generated_party(world, party)
    result["party"] = position
    if host:
        return dict(world, party=position)
    known = set(position.get("discovered", world["discovered"]))
    w, h = world["width"], world["height"]
    cells = world["cells"]
    visible = {i for i, c in enumerate(cells) if c[3] in known}
    shore = set(visible)
    for _ in range(2):
        shore.update(j for i in sorted(shore) for j in (
            i-w if i>=w else -1, i+w if i+w<w*h else -1,
            i-1 if i%w else -1, i+1 if i%w+1<w else -1) if j>=0 and cells[j][1]=="sea")
    def shown(p):
        x, y = p
        return 0<=x<w and 0<=y<h and y*w+x in shore
    def segments(path):
        chunks, chunk = [], []
        for point in path:
            if shown(point):
                chunk.append(point)
            else:
                if len(chunk)>1:
                    chunks.append(chunk)
                chunk=[]
        if len(chunk)>1:
            chunks.append(chunk)
        return chunks
    result["cells"] = [c if i in shore else None for i,c in enumerate(cells)]
    result["countries"] = [dict(c,relations=[r for r in c["relations"] if r["country"] in known])
                           for c in world["countries"] if c["id"] in known]
    result["roads"] = [segment for road in world["roads"] for segment in segments(road)]
    result["rivers"] = [dict(r,path=segment) for r in world["rivers"] for segment in segments(r["path"])]
    for kind in ("pois", "mountains", "lakes", "seas"):
        result[kind] = [p for p in world[kind] if shown((p["x"],p["y"]))]
    result["discovered"] = sorted(known)
    result["party"] = {k:v for k,v in position.items() if k!="world_id"}
    return result
