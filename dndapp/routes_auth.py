"""API handlers. The caller holds game.lock."""
from . import game


def join(d, token, me):
    hk = d.get("host_key") or ""
    if not isinstance(hk, str):
        raise game.ApiError("Некорректный ключ хоста", 400)
    is_host = bool(hk) and game.secrets.compare_digest(hk.encode("utf-8"), game.config["host_key"].encode("utf-8"))
    if not me:
        name = game.clean(d.get("name"), 30)
        if not name:
            raise game.ApiError("Введите имя", 401)
        on = game.online_tokens()
        for t, p in game.players.items():
            if p["name"].lower() == name.lower():
                if not (is_host and p.get("host")):
                    raise game.ApiError("Имя уже занято. Войдите из прежнего браузера или выберите другое имя.", 409)
                if t in on:
                    raise game.ApiError("Игрок с таким именем уже в сети")
                token, me = t, p
                break
        if not me:
            token = game.secrets.token_urlsafe(16)
            me = {"id": game.secrets.token_hex(4), "name": name, "char": "", "host": False}
            game.players[token] = me
            game.add_message("sys", f"{name} присоединяется к игре.")
    char = game.clean(d.get("char"), 40)
    if char:
        me["char"] = char
    if is_host:
        me["host"] = True
    game.save()
    game.broadcast_state()
    return {"token": token}


ROUTES = {
    "join": join,
}


game.ROUTES.update(ROUTES)
