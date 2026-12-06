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


LOOKS = ("Knight", "Mage", "Rogue_Hooded", "Barbarian", "Rogue")


def look(d, token, me):
    """Облик героя за 3D-столом (модель KayKit). Видят все игроки."""
    value = str(d.get("look") or "")
    if value not in LOOKS:
        raise game.ApiError("Неизвестный облик", 400)
    me["look"] = value
    game.save()
    game.broadcast_state()
    return {"ok": True}


def pose(d, token, me):
    """Куда смотрит игрок за 3D-столом (повороты головы). Не сохраняется — только рассылается."""
    try:
        yaw = max(-120.0, min(120.0, float(d.get("yaw") or 0)))
        pitch = max(-60.0, min(60.0, float(d.get("pitch") or 0)))
    except (TypeError, ValueError):
        raise game.ApiError("Некорректная поза", 400)
    game.send_all("pose", {"id": me["id"], "yaw": round(yaw, 1), "pitch": round(pitch, 1)})
    return {"ok": True}


FX_KINDS = ("ping", "wave", "cheer", "shrug", "knock", "finger")


def fx(d, token, me):
    """Пинг по столу и жесты за 3D-столом. Не сохраняется — только рассылается всем."""
    kind = str(d.get("kind") or "")
    if kind not in FX_KINDS:
        raise game.ApiError("Неизвестный жест", 400)
    out = {"id": me["id"], "kind": kind}
    if kind == "ping":
        try:
            out["x"] = round(max(-5.0, min(5.0, float(d.get("x") or 0))), 2)
            out["z"] = round(max(-5.0, min(5.0, float(d.get("z") or 0))), 2)
        except (TypeError, ValueError):
            raise game.ApiError("Некорректная точка", 400)
    game.send_all("fx", out)
    return {"ok": True}


ROUTES = {
    "join": join,
    "fx": fx,
    "look": look,
    "pose": pose,
}


game.ROUTES.update(ROUTES)
