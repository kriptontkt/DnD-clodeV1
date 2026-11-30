"""API handlers. The caller holds game.lock."""
from . import game


def act(d, token, me):
    if game.state["phase"] != "collect":
        raise game.ApiError("Сейчас отвечает мастер — дождитесь его ответа")
    text = game.clean(d.get("text"), 4000)
    if not text:
        raise game.ApiError("Пустое действие")
    if token in game.state["ready"]:       # дописывает — значит, ещё не готов
        game.state["ready"].remove(token)
    if game.state.get("reveal"):           # игроки уже пишут ход — ответ мастера открыть целиком
        game.send_all("reveal", {"mid": game.state["reveal"]["mid"], "n": -1})
        game.state["reveal"] = None
    game.add_message("action", text, game.label(me), pid=me["id"])
    game.save()
    game.broadcast_state()
    return {"ok": True}


def ready(d, token, me):
    if game.state["phase"] != "collect":
        raise game.ApiError("Сейчас отвечает мастер")
    if d.get("on") and token not in game.state["ready"]:
        game.state["ready"].append(token)
    elif not d.get("on") and token in game.state["ready"]:
        game.state["ready"].remove(token)
    game.save()
    game.broadcast_state()
    game.maybe_finish_turn()
    return {"ok": True}


def delete_action(d, token, me):
    m = next((m for m in game.round_actions(me["id"]) if m["id"] == d.get("id")), None)
    if not m or game.state["phase"] != "collect":
        raise game.ApiError("Это сообщение уже нельзя удалить")
    game.state["messages"].remove(m)
    if token in game.state["ready"]:
        game.state["ready"].remove(token)
    game.send_all("del", {"id": m["id"]})
    game.save()
    game.broadcast_state()
    return {"ok": True}


def say(d, token, me):
    text = game.clean(d.get("text"), 1000)
    if text:
        game.add_message("ooc", text, me["name"])
        game.save()
    return {"ok": True}


def roll(d, token, me):
    res = game.do_roll(str(d.get("dice", "")))
    if not res:
        raise game.ApiError("Не понял бросок. Примеры: d20, 2d6+3")
    line = f"{game.label(me)}: {res}"
    if game.state["phase"] == "collect":
        game.state["rolls"].append(line)
    game.add_message("roll", line)
    game.save()
    return {"ok": True}


def gm(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    text = game.clean(d.get("text"), 30000)
    if not text:
        raise game.ApiError("Пустой ответ мастера")
    game.gm_reply(text)
    return {"ok": True}


# хост дочитал до абзаца n (n<0 — открыть всё)
def reveal(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    r = game.state.get("reveal")
    try:
        n = int(d.get("n"))
    except (TypeError, ValueError):
        raise game.ApiError("Плохой номер абзаца")
    if r and r.get("mid") == d.get("mid"):
        game.state["reveal"] = None if n < 0 else {"mid": r["mid"], "n": max(r["n"], n)}
        game.send_all("reveal", game.state["reveal"] or {"mid": r["mid"], "n": -1})
        game.save()
    return {"ok": True}


# включить/выключить режим чтеца
def reader(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    game.config["reader"] = bool(d.get("on"))
    game.save_config()
    game.broadcast_state()
    return {"ok": True}


# ранние сообщения (клиент сначала получает только последние)
def history(d, token, me):
    try:
        before = int(d.get("before"))
        limit = max(1, min(500, int(d.get("limit") or 200)))
    except (TypeError, ValueError):
        raise game.ApiError("Плохой запрос истории")
    older = [m for m in game.state["messages"] if isinstance(m.get("id"), int) and m["id"] < before]
    context = game._public_context()
    return {"messages": [game.public_message(m, token, context=context) for m in older[-limit:]], "more": max(0, len(older) - limit)}


ROUTES = {
    "act": act,
    "ready": ready,
    "del": delete_action,
    "say": say,
    "roll": roll,
    "gm": gm,
    "reveal": reveal,
    "reader": reader,
    "history": history,
}


game.ROUTES.update(ROUTES)
