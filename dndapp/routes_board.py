"""Board API handlers. The caller holds game.lock."""
from . import game


# поле боя (как видят игроки)
def board(d, token, me):
    return game.board_public()


# передвинуть фишку: игрок — своего героя, хост — любую
def tok(d, token, me):
    key = str(d.get("key") or "")
    if not game.owns_token(me, key):
        raise game.ApiError("Это не ваша фишка", 403)
    eng = game.engine()
    if not eng.b.get("on"):
        raise game.ApiError("Поля боя сейчас нет")
    if eng.b.get("order") and not me.get("host"):
        raise game.ApiError("В бою герой ходит планом: перетащите фишку — она встанет, когда ход уйдёт мастеру")
    try:
        x, y = int(d.get("x")), int(d.get("y"))
    except (TypeError, ValueError):
        raise game.ApiError("Плохие координаты")
    try:
        eng.place(key, x, y)
    except game.eboard.EngineError as e:
        raise game.ApiError(str(e))
    game.commit_engine(eng)
    game.write_turn_file()
    return {"ok": True}


# игрок у предмета на поле: открыть / вскрыть (итог мини-игры) / выломать / обыскать
def use(d, token, me):
    if game.state["phase"] != "collect":
        raise game.ApiError("Сейчас отвечает мастер — дождитесь его ответа")
    eng = game.engine()
    key = game.my_hero_key(me, eng)
    if not key:
        raise game.ApiError("У вас нет героя на поле")
    try:
        x, y = int(d.get("x")), int(d.get("y"))
        text = eng.interact(key, x, y, str(d.get("act") or ""), d.get("res"))
    except (TypeError, ValueError) as e:
        raise game.ApiError(str(e) if isinstance(e, game.eboard.EngineError) else "Плохие координаты")
    game.commit_engine(eng)
    if token in game.state["ready"]:
        game.state["ready"].remove(token)
    if game.state.get("reveal"):
        game.send_all("reveal", {"mid": game.state["reveal"]["mid"], "n": -1})
        game.state["reveal"] = None
    game.add_message("action", text, game.label(me), pid=me["id"])
    game.save()
    game.broadcast_state()
    game.write_turn_file()
    return {"ok": True, "text": text}


# «призрак» хода: куда герой пойдёт (встанет, когда ход уйдёт мастеру)
def plan(d, token, me):
    key = str(d.get("key") or "")
    if not game.owns_token(me, key):
        raise game.ApiError("Это не ваша фишка", 403)
    if game.state["phase"] != "collect":
        raise game.ApiError("Сейчас отвечает мастер — дождитесь его ответа")
    eng = game.engine()
    if not eng.b.get("on"):
        raise game.ApiError("Поля боя сейчас нет")
    try:
        if d.get("clear"):
            eng.b.setdefault("plans", {}).pop(key, None)
            pl = None
        else:
            pl = eng.plan(key, int(d.get("x")), int(d.get("y")), bool(d.get("dis")))
    except (TypeError, ValueError) as e:
        raise game.ApiError(str(e) if isinstance(e, game.eboard.EngineError) else "Плохие координаты")
    game.commit_engine(eng)
    game.write_turn_file()
    return {"ok": True, "plan": pl}


# облик своей фишки: каталог с открытым / сохранить выбор
def skin(d, token, me):
    eng = game.engine()
    key = game.my_hero_key(me, eng)
    if not key:
        if not d.get("set"):          # фоновая проверка в начале игры: героя ещё нет на листе — молча
            return {"ok": True, "hero": None, "cats": {}}
        raise game.ApiError("Твоего героя ещё нет на листе отряда — мастер добавит его по анкете")
    name = key[2:]
    party = game.load_party() or {}
    allskins = game.store.get(game.config["campaign"], "skins") or {}
    if d.get("set"):
        allskins[name] = game.skins.valid(party, name, d.get("set"))
        game.store.put(game.config["campaign"], "skins", allskins)
        game.send_all("board", game.board_public())
    return {"ok": True, "hero": name, "skin": game.skins.valid(party, name, allskins.get(name)),
            **game.skins.options(party, name)}


# метка игрока: куда бьёт / площадь (видят все и мастер в turn.md)
def mark(d, token, me):
    eng = game.engine()
    who = game.label(me)
    if d.get("clear"):
        eng.b.setdefault("marks", {}).pop(who, None)
    else:
        kind = d.get("kind") if d.get("kind") in ("point", "circle") else "point"
        try:
            m = {"kind": kind, "x": int(d.get("x")), "y": int(d.get("y")), "r": max(0, min(12, int(d.get("r") or 0))),
                 "by": me["id"]}
        except (TypeError, ValueError):
            raise game.ApiError("Плохая метка")
        eng.b.setdefault("marks", {})[who] = m
    game.commit_engine(eng)
    game.write_turn_file()
    return {"ok": True}


# команды поля (хост; мастер — через tools/engine.py)
def engine(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    try:
        out = game.run_engine_text(str(d.get("cmd") or "")[:20000], staged=bool(d.get("stage")))
    except game.eboard.EngineError as e:
        raise game.ApiError(str(e))
    if not d.get("stage"):
        game.write_turn_file()
    return {"ok": True, "out": out}


# черновик мастера: показать / сбросить
def stage(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    if d.get("drop"):
        game.store.put(game.config["campaign"], "board_stage", None)
        game.store.put(game.config["campaign"], "party_stage", None)
        return {"ok": True}
    eng = game.engine(staged=True)
    return {"summary": eng.summary(), "party": eng.party.get("members", [])}


ROUTES = {
    "board": board,
    "tok": tok,
    "use": use,
    "plan": plan,
    "skin": skin,
    "mark": mark,
    "engine": engine,
    "stage": stage,
}


game.ROUTES.update(ROUTES)
