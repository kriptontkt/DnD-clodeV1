"""API handlers. The caller holds game.lock."""
from . import game


# своя анкета героя в этой кампании
def form_get(d, token, me):
    return {"fields": [{"key": k, "label": l, "multi": m, "hint": h} for k, l, m, h in game.FORM_FIELDS],
            "data": game.forms().get(me["id"]) or {"name": me.get("char") or ""}, "campaign": game.config["campaign"]}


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
}


game.ROUTES.update(ROUTES)
