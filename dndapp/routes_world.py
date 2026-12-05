"""Host-only world generation. The caller holds game.lock."""
from datetime import datetime
import json
from pathlib import Path
import secrets
import shutil

from . import game, locgen, worldgen


def summary(world):
    return {
        "parameters": world.get("parameters", {}),
        "countries": [{"id": c.get("world_id", f"country-{c['id']}"), "name": c["name"],
                       "capital": {"id": c["capital"].get("world_id", f"capital-{c['id']}"),
                                   "name": c["capital"]["name"]},
                       "cities": [{"id": p.get("world_id", f"city-{c['id']}-{i}"), "name": p["name"]}
                                  for i, p in enumerate(c["cities"], 1)], "biome": c["biome"],
                       "government": c["government"]} for c in world["countries"]],
        "biomes": sorted({cell[1] for cell in world["cells"] if cell[1] not in ("sea", "lake")}),
        "major_pois": [{"id": p.get("world_id", p.get("id")), **{k: p[k] for k in ("name", "kind", "country", "danger")}}
                       for p in sorted(world["pois"], key=lambda p: -p["danger"])[:8]],
    }


def generate_world(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    if d.get("summary") is True:
        world = game.generated_world()
        if not world:
            raise game.ApiError("Карты мира ещё нет", 404)
        return {"ok": True, "seed": world["seed"], "size": world["size"], "summary": summary(world)}
    size = d.get("size", "medium")
    if not isinstance(size, str) or size not in worldgen.SIZES:
        raise game.ApiError("Размер карты: small, medium или large")
    seed = d.get("seed")
    if seed is None:
        seed = secrets.randbits(64)
    if type(seed) not in (int, str) or not str(seed) or len(str(seed)) > 128:
        raise game.ApiError("Seed должен быть числом или непустой строкой до 128 символов")

    root = Path(game.cdir()).resolve()
    target = root / "world.json"
    private = root / "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ"
    secret_file = private / "world_gm.json"
    meta_file = root / "campaign.json"
    if any(p.is_symlink() or not p.resolve().is_relative_to(root)
           for p in (target, private, secret_file, meta_file)):
        raise game.ApiError("Нельзя записать карту через ссылку за пределы кампании", 409)
    if target.exists() and d.get("force") is not True:
        raise game.ApiError("Карта уже есть. Для замены укажите force=true", 409)
    try:
        world = worldgen.generate(seed, size, countries=d.get("countries"), sea=d.get("sea", "normal"),
                                  climate=d.get("climate", "normal"), danger=d.get("danger", "normal"))
    except ValueError as e:
        raise game.ApiError(str(e)) from e
    hidden = {"schema": 1, "seed": seed, "pois": {
        item["id"]: {"secrets": [], "enemies": [], "allies": [], "treasures": []}
        for item in world["pois"]}, "relations": []}
    try:
        private.mkdir(parents=True, exist_ok=True)
        if target.exists():
            stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
            backup = private / ("world_backup_" + stamp)
            backup.mkdir()
            for file in (target, secret_file, meta_file):
                if file.is_file():
                    shutil.copy2(file, backup / file.name)
        meta = game.campaign_meta()
        meta["seed"] = seed
        game.write_json(str(secret_file), hidden)
        game.write_json(str(meta_file), meta)
        game.write_text(str(target), json.dumps(world, ensure_ascii=False, separators=(",", ":")) + "\n")
    except OSError:
        raise game.ApiError("Не удалось сохранить карту мира", 500)
    # Планы всех городов, деревень и подземелий — сразу, чтобы они были готовы к первому входу.
    old_locations = root / "locations"
    if old_locations.is_dir() and not old_locations.is_symlink():
        shutil.rmtree(old_locations, ignore_errors=True)
    locgen.generate_all(str(root), world, game.write_text)
    game.check_world_changes()
    return {"ok": True, "seed": seed, "size": size, "summary": summary(world)}


ROUTES = {"worldgen": generate_world}
game.ROUTES.update(ROUTES)
