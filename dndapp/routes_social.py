"""Social API handlers. The caller holds game.lock."""
import os
import time

from . import game


# реакция-эмодзи на сообщение (повторное нажатие снимает)
def react(d, token, me):
    emo = str(d.get("emoji") or "")[:8]
    if emo not in game.REACTIONS:
        raise game.ApiError("Нет такой реакции")
    m = next((x for x in game.state["messages"] if x["id"] == d.get("id")), None)
    if not m:
        raise game.ApiError("Сообщение не найдено")
    re_ = m.setdefault("re", {})
    who = re_.setdefault(emo, [])
    if me["name"] in who:
        who.remove(me["name"])
    else:
        who.append(me["name"])
    if not who:
        re_.pop(emo, None)
    game.send_all("react", {"id": m["id"], "re": re_})
    game.save()
    return {"ok": True}


# приколы: звук на всех, эмодзи в экран, «пнуть» игрока
def fun(d, token, me):
    kind = d.get("kind")
    if kind not in ("sound", "emoji", "poke"):
        raise game.ApiError("Нет такого прикола")
    now = time.time()
    if now - game.fun_last.get(token, 0) < 2.5:
        raise game.ApiError("Не так часто :)")
    game.fun_last[token] = now
    game.send_all("fun", {"kind": kind, "v": str(d.get("v") or "")[:16], "to": str(d.get("to") or "")[:16],
                     "from": me["id"], "name": game.label(me)})
    return {"ok": True}


# голосование от игрока
def poll(d, token, me):
    q = game.clean(d.get("q"), 200)
    opts = [game.clean(o, 60) for o in (d.get("opts") or []) if game.clean(o, 60)][:6]
    if not q or len(opts) < 2:
        raise game.ApiError("Нужен вопрос и хотя бы два варианта")
    game.add_message("poll", q, game.label(me), opts=opts, votes={}, pid=me["id"])
    game.save()
    return {"ok": True}


# удалить голосование: хост — любое, игрок — своё
def delpoll(d, token, me):
    m = next((x for x in game.state["messages"] if x["id"] == d.get("id") and x.get("kind") == "poll"), None)
    if not m:
        raise game.ApiError("Голосование не найдено")
    if not (me.get("host") or (m.get("pid") and m.get("pid") == me["id"])):
        raise game.ApiError("Удалить голосование может только хост или тот, кто его создал", 403)
    game.state["messages"].remove(m)
    game.send_all("del", {"id": m["id"]})
    game.save()
    return {"ok": True}


# голос: один вариант на игрока, повторное нажатие снимает
def vote(d, token, me):
    m = next((x for x in game.state["messages"] if x["id"] == d.get("id")), None)
    if not m:
        raise game.ApiError("Сообщение не найдено")
    try:
        opt = str(int(d.get("opt")))
    except (TypeError, ValueError):
        raise game.ApiError("Нет такого варианта")
    match = game.VOTE_RE.search(m.get("text", "")) if m.get("kind") == "gm" else None
    opts = m.get("opts", []) if m.get("kind") == "poll" else (
        [o.strip() for o in match.group(1).split("|") if o.strip()][:6] if match else [])
    if not 0 <= int(opt) < len(opts):
        raise game.ApiError("Нет такого варианта")
    votes = m.setdefault("votes", {})
    had = me["name"] in votes.get(opt, [])
    for k in list(votes):
        votes[k] = [n for n in votes[k] if n != me["name"]]
        if not votes[k]:
            votes.pop(k)
    if not had:
        votes.setdefault(opt, []).append(me["name"])
    game.send_all("vote", {"id": m["id"], "votes": votes})
    game.save()
    game.write_turn_file()
    return {"ok": True}


# «… печатает» — без сохранения
def typing(d, token, me):
    game.send_all("typing", {"from": me["id"], "name": game.label(me)})
    return {"ok": True}


# заметки: общие на отряд (видят все) и личные (только свои)
def notes(d, token, me):
    nf = os.path.join(game.cdir(), "notes.json")
    notes, nst = game.read_json_file(nf)
    if nst == "corrupt":
        raise game.ApiError("Файл заметок notes.json повреждён — чтобы не затереть его, заметки сейчас "
                       "не сохраняются. Хосту: исправьте или уберите файл.", 500)
    notes = notes or {}
    notes.setdefault("shared", "")
    notes.setdefault("personal", {})
    notes.setdefault("personal_version", {})
    notes.setdefault("personal_by", {})
    sver = int(notes.get("shared_version") or 0)
    camp = d.get("campaign")
    if (d.get("append") or "text" in d) and camp is not None and game.nfc(str(camp)) != game.nfc(game.config["campaign"]):
        raise game.ApiError("Кампания сменилась — заметка не сохранена, черновик остался у вас", 409,
                       {"campaign_changed": True, "campaign": game.config["campaign"]})
    if d.get("append"):   # «📌 в заметки» из чата — дописать к текущей версии
        add = str(d.get("append"))[:5000].strip()
        notes["shared"] = (notes["shared"].rstrip() + "\n\n" + add).strip()[:50000]
        notes["shared_by"] = me["name"]
        notes["shared_version"] = sver + 1
        game.write_json(nf, notes)
        game.send_all("notes", {"shared": notes["shared"], "by": me["name"], "from": "",
                           "version": sver + 1, "campaign": game.config["campaign"]})
        return {"ok": True, "version": sver + 1}
    if "text" in d:
        text = str(d.get("text") or "")[:50000]
        shared = d.get("kind") == "shared"
        cur = sver if shared else int(notes["personal_version"].get(me["name"]) or 0)
        base = d.get("base_version")
        if base is not None:
            try:
                base = int(base)
            except (TypeError, ValueError):
                raise game.ApiError("Плохая версия заметки")
            if base != cur:
                raise game.ApiError("Заметку уже изменили", 409, {
                    "conflict": True, "version": cur,
                    "text": notes["shared"] if shared else notes["personal"].get(me["name"], ""),
                    "by": notes.get("shared_by", "") if shared else notes["personal_by"].get(me["name"], "")})
        if shared:
            notes["shared"] = text
            notes["shared_by"] = me["name"]
            notes["shared_version"] = cur + 1
        else:
            notes["personal"][me["name"]] = text
            notes["personal_version"][me["name"]] = cur + 1
            notes["personal_by"][me["name"]] = me["name"]
        game.write_json(nf, notes)
        if shared:
            game.send_all("notes", {"shared": text, "by": me["name"], "from": me["id"],
                               "version": cur + 1, "campaign": game.config["campaign"]})
        return {"ok": True, "version": cur + 1}
    return {"shared": notes["shared"], "mine": notes["personal"].get(me["name"], ""),
            "by": notes.get("shared_by", ""), "version": sver,
            "mine_version": int(notes["personal_version"].get(me["name"]) or 0),
            "campaign": game.config["campaign"]}


ROUTES = {
    "react": react,
    "fun": fun,
    "poll": poll,
    "delpoll": delpoll,
    "vote": vote,
    "typing": typing,
    "notes": notes,
}


game.ROUTES.update(ROUTES)
