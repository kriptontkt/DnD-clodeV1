"""Compact master tools for bringing generated worlds to life."""
import json
import os
from pathlib import Path
import tempfile


class WorldError(ValueError):
    pass


def _load(path, fallback):
    try:
        with open(path, encoding="utf-8") as f:
            value = json.load(f)
        return value if isinstance(value, (dict, list)) else fallback
    except (OSError, ValueError):
        return fallback


def _save(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".world-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _paths(root):
    root = Path(root).resolve()
    public = root / "world.json"
    private_dir = root / "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ"
    private = private_dir / "world_gm.json"
    if public.is_symlink() or private_dir.is_symlink() or private.is_symlink():
        raise WorldError("Файл мира через ссылку не разрешён")
    return root, public, private


def _objects(world):
    """Yield (public id, object, owning country id, type)."""
    for country in world.get("countries", []):
        owner = country.get("id")
        cid = country.get("world_id", f"country-{owner}")
        yield cid, country, owner, "country"
        capital = country.get("capital")
        if isinstance(capital, dict):
            yield capital.get("world_id", f"capital-{owner}"), capital, owner, "capital"
        for index, city in enumerate(country.get("cities", []), 1):
            yield city.get("world_id", f"city-{owner}-{index}"), city, owner, "city"
    for kind in ("pois", "rivers", "lakes", "mountains", "seas"):
        for index, item in enumerate(world.get(kind, []), 1):
            fallback = item.get("id") or f"{kind[:-1] if kind.endswith('s') else kind}-{index}"
            owner = item.get("country")
            if owner is None and isinstance(item.get("x"), (int, float)) and isinstance(item.get("y"), (int, float)):
                x, y = round(item["x"]), round(item["y"])
                w, h = world.get("width", 0), world.get("height", 0)
                if 0 <= x < w and 0 <= y < h:
                    owner = world["cells"][y * w + x][3]
            yield item.get("world_id", fallback), item, owner, kind.rstrip("s")


def _data(root):
    root, public, private = _paths(root)
    world = _load(public, None)
    if not isinstance(world, dict) or not world.get("countries"):
        raise WorldError("world.json не найден или повреждён")
    hidden = _load(private, {})
    party = _load(root / "party.json", {})
    party_map = party.get("map", {}) if isinstance(party, dict) else {}
    discovered = set(world.get("discovered", []))
    if isinstance(party_map, dict):
        discovered.update(party_map.get("discovered", []))
    objects = list(_objects(world))
    index = {str(item[0]): item for item in objects}
    return root, public, private, world, hidden, party_map, discovered, index, objects


def _exposed(world, item, owner, discovered):
    if owner is not None:
        return owner in discovered
    if isinstance(item.get("x"), (int, float)) and isinstance(item.get("y"), (int, float)):
        x, y = round(item["x"]), round(item["y"])
        w, h = world["width"], world["height"]
        if 0 <= x < w and 0 <= y < h:
            return world["cells"][y * w + x][3] in discovered
    return False


def _gm_entry(hidden, object_id):
    return (hidden.get("objects", {}).get(object_id)
            or hidden.get("pois", {}).get(object_id) or {})


def secret_ids(root):
    """Return IDs only; never expose secret text to map clients."""
    _, _, private = _paths(root)
    hidden = _load(private, {})
    result = set()
    for bucket in (hidden.get("objects", {}), hidden.get("pois", {})):
        if isinstance(bucket, dict):
            result.update(str(key) for key, value in bucket.items()
                          if isinstance(value, dict) and any(value.get(k) for k in ("secrets", "enemies", "allies", "treasures")))
    return sorted(result)


def brief(root, *, ahead_limit=3):
    _, _, _, world, hidden, party_map, discovered, index, objects = _data(root)
    enlivened = [obj_id for obj_id, item, *_ in objects if item.get("desc_source") == "gm"]
    opened = [obj_id for obj_id, item, owner, _ in objects if _exposed(world, item, owner, discovered)]
    x, y = party_map.get("x"), party_map.get("y")
    upcoming = []
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        for obj_id, item, owner, kind in objects:
            if item.get("desc_source") == "gm" or not isinstance(item.get("x"), (int, float)):
                continue
            distance = abs(item["x"] - x) + abs(item["y"] - y)
            if distance <= 12:
                upcoming.append((distance, obj_id, item, kind))
    upcoming.sort(key=lambda row: (row[0], row[1]))
    lines = [f"Объектов оживлено: {len(enlivened)}/{len(objects)}",
             "Открыто игрокам: " + (", ".join(opened[:40]) or "пока ничего"),
             "Уже оживлено: " + (", ".join(enlivened[:40]) or "пока ничего"), "Страны:"]
    for c in world["countries"]:
        cid = c.get("world_id", f"country-{c['id']}")
        cap = c["capital"]
        capid = cap.get("world_id", f"capital-{c['id']}")
        city_rows = []
        for i, p in enumerate(c.get("cities", []), 1):
            city_id = p.get("world_id", f"city-{c['id']}-{i}")
            city_rows.append(f"{city_id}: {p['name']}")
        cities = ", ".join(city_rows)
        lines.append(f"- [{cid}] {c['name']} / [{capid}] {cap['name']} · {c.get('biome', '?')} · {c.get('desc_source', 'template')}" +
                     (f" · города: {cities}" if cities else ""))
    if upcoming:
        lines += [f"Рядом (до {ahead_limit} объектов):"]
        lines += [f"- [{obj_id}] {item.get('name', '?')} ({kind}), {distance} клеток"
                  for distance, obj_id, item, kind in upcoming[:ahead_limit]]
    else:
        lines.append("Рядом не найдено объектов для оживления.")
    return "\n".join(lines)


def show(root, object_id):
    _, _, _, _, hidden, _, _, index, _ = _data(root)
    found = index.get(str(object_id))
    if not found:
        raise WorldError(f"ID не найден: {object_id}")
    obj_id, item, owner, kind = found
    gm = _gm_entry(hidden, obj_id)
    return {"id": obj_id, "type": kind, "public": item,
            "gm": gm if gm else {"has_secret": False}}


def set_object(root, object_id, fields):
    root, public, _, world, _, _, discovered, index, _ = _data(root)
    found = index.get(str(object_id))
    if not found:
        raise WorldError(f"ID не найден: {object_id}")
    obj_id, item, owner, _ = found
    if "name" in fields and _exposed(world, item, owner, discovered):
        raise WorldError(f"Нельзя переименовать открытый игрокам объект: {obj_id}")
    allowed = {"name", "desc", "ruler", "character", "resources"}
    if not fields or set(fields) - allowed:
        raise WorldError("Поля: name, desc, ruler, character, resources")
    limits = {"name": 160, "desc": 3000, "ruler": 160, "character": 800, "resources": 500}
    for key, value in fields.items():
        if not isinstance(value, (str, list)) or (isinstance(value, str) and len(value) > limits[key]):
            raise WorldError(f"Недопустимое значение поля {key}")
        item[key] = value
    item["desc_source"] = "gm"
    _save(public, world)
    return {"ok": True, "id": obj_id, "updated": sorted(fields)}


def add_secret(root, object_id, text):
    _, _, private, _, hidden, _, _, index, _ = _data(root)
    if str(object_id) not in index:
        raise WorldError(f"ID не найден: {object_id}")
    text = str(text).strip()
    if not text or len(text) > 3000:
        raise WorldError("Тайна должна содержать от 1 до 3000 символов")
    entry = hidden.setdefault("objects", {}).setdefault(str(object_id), {"secrets": []})
    secrets = entry.setdefault("secrets", [])
    if text not in secrets:
        secrets.append(text)
    _save(private, hidden)
    return {"ok": True, "id": str(object_id), "has_secret": True}


def world_command(root, args, out=print):
    if not args or args[0] == "brief":
        out(brief(root))
        return
    if args[0] == "show" and len(args) == 2:
        out(json.dumps(show(root, args[1]), ensure_ascii=False, indent=2))
        return
    if args[0] == "set" and len(args) >= 3:
        fields = {}
        for part in args[2:]:
            if "=" not in part:
                raise WorldError(f"Ожидалось поле=значение: {part}")
            key, value = part.split("=", 1)
            fields[key] = value
        out(json.dumps(set_object(root, args[1], fields), ensure_ascii=False))
        return
    if args[0] == "secret" and len(args) >= 3:
        out(json.dumps(add_secret(root, args[1], " ".join(args[2:])), ensure_ascii=False))
        return
    raise WorldError('Использование: gm.py world brief | show <id> | set <id> key="value" | secret <id> "текст"')
