"""API handlers. The caller holds game.lock."""
from . import game


def autogm_run(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    model = d.get("model")
    if model not in ("sonnet", "opus"):
        raise game.ApiError("Выберите sonnet или opus")
    if game.config.get("autogm", "auto") == "off" or game.state["phase"] != "gm":
        raise game.ApiError("Автомастер недоступен", 409)
    if game.autogm.running() or game.busy["api"] or game.os.path.isfile(game.REPLY_FILE):
        raise game.ApiError("Мастер уже отвечает", 409)
    if not game.write_turn_file():
        game.autogm_error("не удалось записать turn.md")
        game.broadcast_state()
        raise game.ApiError("Не удалось записать ход", 500)
    if not game.start_autogm(model):
        raise game.ApiError("Не удалось запустить автомастера", 409)
    game.broadcast_state()
    return {"ok": True}


def force(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    if game.state["phase"] != "collect":
        raise game.ApiError("Ход уже у мастера")
    game.finish_turn()
    return {"ok": True}


def retry(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    if game.state["phase"] != "gm":
        raise game.ApiError("Сейчас нечего отправлять")
    if game.autogm.running():
        raise game.ApiError("Мастер уже отвечает", 409)
    if not game.config["api_key"]:
        raise game.ApiError("Не задан API-ключ")
    game.state["gm_error"] = None
    game.start_api_call()
    return {"ok": True}


def settings(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    if isinstance(d.get("extra_link"), str):
        game.config["extra_link"] = d["extra_link"].strip()[:200]
    if d.get("autogm_model") in ("opus", "sonnet"):
        game.config["autogm_model"] = d["autogm_model"]
    if d.get("autogm_effort") in ("low", "medium", "high"):
        game.config["autogm_effort"] = d["autogm_effort"]
        game.autogm.EFFORT = d["autogm_effort"]
    if d.get("mode") in ("manual", "api"):
        game.config["mode"] = d["mode"]
    if d.get("api_key"):
        game.config["api_key"] = game.clean(d["api_key"], 300)
    if d.get("clear_key"):
        game.config["api_key"] = ""
    if d.get("model"):
        game.config["model"] = game.clean(d["model"], 80)
    if d.get("system"):
        game.config["system"] = game.clean(d["system"], 20000)
    if isinstance(d.get("campaign_text"), str):
        game.write_text(game.os.path.join(game.cdir(), "campaign.md"), d["campaign_text"][:100000])
    if isinstance(d.get("campaign_folder"), str) or "start_level" in d:
        meta = game.campaign_meta()
        if isinstance(d.get("campaign_folder"), str):
            meta["folder"] = d["campaign_folder"].strip()[:500]
        if "start_level" in d:
            try:
                meta["start_level"] = max(1, min(20, int(d["start_level"] or 1)))
            except (TypeError, ValueError):
                raise game.ApiError("Стартовый уровень — число от 1 до 20")
        game.write_json(game.os.path.join(game.cdir(), "campaign.json"), meta)
        if "start_level" in d:
            game.apply_start_level()
    game.save_config()
    game.write_turn_file()
    game.broadcast_state()
    return {"ok": True}


def music(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    if d.get("stop"):
        game.config["music"] = None
    else:
        m = game.parse_youtube(d.get("url") or "")
        if not m:
            raise game.ApiError("Не похоже на ссылку YouTube")
        m["start"] = game.time.time()
        game.config["music"] = m
    game.save_config()
    game.broadcast_state()
    return {"ok": True}


def campaign(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    name = game.safe_name(d.get("name"))
    if not name:
        raise game.ApiError("Введите название кампании")
    if game.busy["api"]:
        raise game.ApiError("Дождитесь ответа мастера")
    creating = d.get("create") is True and not game.os.path.exists(game.cdir(name))
    game.save()
    try:
        note = game.load_campaign(name)
    except game.SessionLoadError as e:
        raise game.ApiError(str(e), 409)
    if creating:
        meta = game.campaign_meta()
        meta["create_world"] = True
        game.write_json(game.os.path.join(game.cdir(), "campaign.json"), meta)
    game.save_config()
    game.save()
    game.write_turn_file()
    if note:
        game.notify_host(note)
    game.hub.mark("init")   # кто был не в сети, после переподключения получит полный снимок
    for t in game.hub.tokens():
        game.hub.push("init", game.init_payload(t), token=t)
    return {"ok": True}


def kick(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    for t, p in list(game.players.items()):
        if p["id"] == d.get("id") and t != token:
            del game.players[t]
            if t in game.state["ready"]:
                game.state["ready"].remove(t)
            game.add_message("sys", f"{p['name']} удалён из игры.")
            game.hub.push("bye", {}, token=t)
    game.save()
    game.broadcast_state()
    game.maybe_finish_turn()
    return {"ok": True}


def reset(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    if game.state["messages"]:
        game.write_json(game.os.path.join(game.cdir(), game.time.strftime("session-%Y%m%d-%H%M%S.json")), game.state)
    game.state.clear()
    game.state.update(game.new_state())
    game.save()
    game.write_turn_file()
    game.send_all("reset", {})
    game.hub.mark("init")
    game.broadcast_state()
    return {"ok": True}


def rollback(d, token, me):
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    return {"ok": True, "round": game.rollback_last()}


def campaign_delete(d, token, me):
    """Удалить мир насовсем: папку кампании и её данные в базе. Нужна точная повторная запись названия."""
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    name = game.safe_name(d.get("name"))
    if not name or name not in game.list_campaigns():
        raise game.ApiError("Такого мира нет")
    if d.get("confirm") != name:
        raise game.ApiError("Подтверждение не совпало с названием мира — ничего не удалено")
    if name == game.config["campaign"]:
        raise game.ApiError("Это текущий мир. Сначала переключись на другой, потом удаляй")
    if game.busy["api"] or game.autogm.running():
        raise game.ApiError("Дождитесь ответа мастера", 409)
    path = game.os.path.realpath(game.cdir(name))
    root = game.os.path.realpath(game.CAMP)
    if game.os.path.dirname(path) != root:      # только папка прямо внутри campaigns/
        raise game.ApiError("Странный путь мира — удаление отменено")
    import shutil
    try:
        shutil.rmtree(path)
    except OSError as e:
        raise game.ApiError(f"Не удалось удалить папку мира: {e}")
    game.store.forget(name)
    game.broadcast_state()
    return {"ok": True}


def firewall(d, token, me):
    """Открыть порт игры в брандмауэре Windows (Windows сама спросит права администратора)."""
    if not me.get("host"):
        raise game.ApiError("Только для хоста", 403)
    return game.open_firewall()


ROUTES = {
    "firewall": firewall,
    "autogm_run": autogm_run,
    "force": force,
    "retry": retry,
    "settings": settings,
    "music": music,
    "campaign": campaign,
    "campaign_delete": campaign_delete,
    "kick": kick,
    "reset": reset,
    "rollback": rollback,
}


game.ROUTES.update(ROUTES)
