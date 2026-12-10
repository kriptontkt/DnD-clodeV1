"""API handlers. The caller holds game.lock."""
from . import chargen, game


# своя анкета героя в этой кампании
def form_get(d, token, me):
    rolls = (game.store.get(game.config["campaign"], "chargen_rolls") or {}).get(me["id"])
    return {"fields": [{"key": k, "label": l, "multi": m, "hint": h} for k, l, m, h in game.FORM_FIELDS],
            "data": game.forms().get(me["id"]) or {"name": me.get("char") or ""}, "campaign": game.config["campaign"],
            "stats": list(chargen.STATS), "standard": chargen.STANDARD, "rolls": rolls}


def chargen_roll(d, token, me):
    """Бросок характеристик — один раз на героя в кампании (переброс только через хоста)."""
    all_rolls = game.store.get(game.config["campaign"], "chargen_rolls") or {}
    if all_rolls.get(me["id"]):
        return {"rolls": all_rolls[me["id"]], "again": True}
    rolls = chargen.roll_set()
    all_rolls[me["id"]] = rolls
    game.store.put(game.config["campaign"], "chargen_rolls", all_rolls)
    line = " · ".join(f"{r['total']} ({'+'.join(map(str, r['dice']))})" for r in rolls)
    game.notify_host(f"🎲 {me.get('char') or me['name']} бросает характеристики (4d6 без меньшего): {line}")
    return {"rolls": rolls}


def form_save(d, token, me):
    if not isinstance(d.get("data"), dict):
        raise game.ApiError("Плохая анкета")
    f = game.save_form(me, d["data"])
    game.notify_host(f"Анкета героя обновлена: {f['name']} ({me['name']}). Мастер увидит её в следующем ходе.")
    game.write_turn_file()
    return {"ok": True}


ROUTES = {
    "form_get": form_get,
    "form_save": form_save,
    "chargen_roll": chargen_roll,
}


game.ROUTES.update(ROUTES)
