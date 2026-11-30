"""Карта мира кампании: найти HTML-карту в папке мира и вытащить из неё места (имя → координаты).

Карты делает мастер (одна SVG-страница, данные в `const D = {...}`; фигурка отряда — D.party,
живое обновление — сообщение 'dnd-party'). Схемы у карт разные, поэтому места ищутся обобщённо:
любые списки объектов с именем (n/name) и числами x, y — pois, poi, zones…
Масштаб (км на единицу карты) — D.geo.km или D.km, если мастер его указал.
"""
import json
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
