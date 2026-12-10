"""HTTP + WebSocket сервер (aiohttp).

Адреса те же, что у сайта DnD local, поэтому index.html почти не менялся:
  GET  /               — страница игры
  GET  /journal        — журнал отряда
  GET  /world/<файл>   — открытые игрокам файлы мира (скрытое мастера не отдаётся)
  POST /api/<команда>  — действия игроков и хоста
  GET  /ws             — поток событий (раньше /events через SSE)

Кадр WebSocket: "<seq> <событие>\\n<json>". После обрыва клиент подключается с ?since=<seq>&epoch=…
и получает только пропущенное.
"""
import asyncio
import json
import os
import re
import threading
import time
from urllib.parse import unquote

from aiohttp import web

from . import game, paths
from .hub import Sub

CLOSE_UNKNOWN = 4001   # нет такой сессии — показать вход
CLOSE_BYE = 4002       # игрока удалил хост

ACCESS_LOG_SKIP = re.compile(r"^/(ws|api/typing|api/pose|api/fx)")


def _no_store(resp):
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _file(path, ctype):
    try:
        with open(path, "rb") as f:
            body = f.read()
    except OSError:
        return web.json_response({"error": "not found"}, status=404)
    return _no_store(web.Response(body=body, content_type=ctype.split(";")[0], charset="utf-8"
                                  if "charset" in ctype else None))


async def index(request):
    return _file(os.path.join(game.WEB, "index.html"), "text/html; charset=utf-8")


async def journal(request):
    return _file(os.path.join(game.WEB, "journal.html"), "text/html; charset=utf-8")


def _journal_data():
    with game.lock:
        access = game.world_access("journal.json")
        try:
            if not access:
                raise FileNotFoundError
            with open(access[1], encoding="utf-8-sig") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return _no_store(web.json_response({"extras": {}}, status=404))
        return _no_store(web.json_response(game.public_data(
            game.journal_with_party_heroes(game.journal.normalize_journal(raw)))))


async def journal_data(request):
    return await asyncio.get_running_loop().run_in_executor(None, _journal_data)


STATIC_TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".png": "image/png",
                ".webp": "image/webp", ".svg": "image/svg+xml", ".jpg": "image/jpeg", ".json": "application/json"}


async def static(request):
    """Файлы программы из web/ (board.js, картинки декораций). Только внутри папки web."""
    rel = request.match_info["rel"]
    root = os.path.realpath(game.WEB)
    full = os.path.realpath(os.path.join(root, rel))
    ctype = STATIC_TYPES.get(os.path.splitext(full)[1].lower())
    if not ctype or not full.startswith(root + os.sep) or not os.path.isfile(full):
        return web.json_response({"error": "not found"}, status=404)
    return _cached(full, ctype, "max-age=86400" if ctype.startswith("image/") else "no-cache")


def _cached(path, ctype, cache):
    """Файл с проверкой «не изменился ли»: гость, у которого карта уже есть, получает 304 без самого файла.
    no-cache = каждый раз спросить сервер (дёшево), max-age = сутки вообще не спрашивать (картинки)."""
    return web.FileResponse(path, headers={"Content-Type": ctype, "Cache-Control": cache})


async def version(request):
    """Версия программы хоста — лаунчер гостя сравнивает со своей."""
    return web.json_response({"version": paths.VERSION, "download": bool(paths.find_release_zip())})


async def download(request):
    z = paths.find_release_zip()
    if not z:
        return web.json_response({"error": "архив программы не собран (build.bat)"}, status=404)
    return web.FileResponse(z, headers={"Content-Type": "application/zip",
                                        "Content-Disposition": "attachment; filename=\"DnD_Clode.zip\""})


async def favicon(request):
    return web.Response(status=204)


def _world_file(rel):
    """Only ordinary public files; serialized data must never expose a raw path."""
    with game.lock:
        access = game.world_access(rel)
    return access[1:] if access and access[0] == "file" else (None, None)


def _world_response(rel):
    with game.lock:
        if rel.lower() == "world.json":
            return _generated_response()
        access = game.world_access(rel)
        if not access:
            return web.json_response({"error": "not found"}, status=404)
        if access[0] == "party":
            return _no_store(web.json_response(game.public_party()))
        if access[0] == "world":
            return _generated_response()
        if os.path.splitext(access[1])[1].lower() in (".txt", ".md", ".json", ".csv"):
            with open(access[1], encoding="utf-8-sig", errors="replace") as f:
                text = f.read()
            if access[1].lower().endswith(".json"):
                try:
                    return _no_store(web.json_response(game.public_data(json.loads(text))))
                except ValueError:
                    pass
            return _no_store(web.Response(body=game.public_text(text).encode("utf-8"),
                                          headers={"Content-Type": access[2]}))
        return _cached(access[1], access[2], "no-cache")


async def world(request):
    rel = unquote(request.match_info["rel"])
    return await asyncio.get_running_loop().run_in_executor(None, _world_response, rel)


def _generated_response(token=""):
    with game.lock:
        data = game.generated_world()
        if not data:
            return _no_store(web.json_response({"error": "not found"}, status=404))
        host = bool(game.players.get(token, {}).get("host"))
        party = (game.load_party() or {}).get("map")
        projected = game.worldmap.project_generated(data, party, host)
        if host:
            projected["secret_ids"] = game.worldmap.secret_ids(game.cdir())
        return _no_store(web.json_response(projected))


async def map_data(request):
    token = request.headers.get("X-DnD-Token", "")
    return await asyncio.get_running_loop().run_in_executor(None, _generated_response, token)


def _location_response(token="", world_id=""):
    """План локации: где сейчас отряд (по умолчанию) или выбранное место мира."""
    from . import locgen
    with game.lock:
        data = game.generated_world()
        if not data:
            return _no_store(web.json_response({"error": "not found"}, status=404))
        host = bool(game.players.get(token, {}).get("host"))
        if not host and token not in game.players:
            return _no_store(web.json_response({"error": "Нужно войти в игру"}, status=401))
        party = (game.load_party() or {}).get("map") or {}
        position = game.worldmap.generated_party(data, party)
        here = locgen.nearest(data, position.get("x", -99), position.get("y", -99))
        if world_id:
            place = next((p for p in locgen.places(data) if p.get("world_id") == world_id), None)
        else:
            place = here
        if place is None:
            return _no_store(web.json_response({"error": "Отряд сейчас не в поселении и не у места на карте"}, status=404))
        if not host:
            shown = game.worldmap.project_generated(data, party, False)
            visible = {p.get("world_id") for c in shown["countries"] for p in [c["capital"], *c["cities"]]}
            visible.update(p.get("world_id") for p in shown["pois"])
            if place.get("world_id") not in visible:
                return _no_store(web.json_response({"error": "Это место ещё не открыто"}, status=403))
        if not os.path.isdir(os.path.join(game.cdir(), "locations")):
            locgen.generate_all(game.cdir(), data, game.write_text)   # старый мир: досоздаём все планы разом
        loc = locgen.get(game.cdir(), data, place, game.write_text)
        out = dict(loc)
        if not host:
            out.pop("seed", None)
        party_here = bool(here and here.get("world_id") == loc["world_id"])
        spot = party.get("loc")
        if not (isinstance(spot, dict) and spot.get("place") == loc["world_id"]):
            spot = loc["spawn"]
        out["party"] = spot if party_here else None
        out["here"] = here.get("name") if here else None
        if host:
            out["world_seed"] = data.get("seed")
        return _no_store(web.json_response(out))


async def location_data(request):
    token = request.headers.get("X-DnD-Token", "")
    world_id = request.query.get("id", "")
    return await asyncio.get_running_loop().run_in_executor(None, _location_response, token, world_id)


async def location_view(request):
    return _file(os.path.join(game.WEB, "locmap.html"), "text/html; charset=utf-8")


async def map_view(request):
    return _file(os.path.join(game.WEB, "worldmap.html"), "text/html; charset=utf-8")


def _call_api(path, d):
    if path in ("npcs", "npc_talk"):       # 💬 болтовня с NPC — тоже нейросеть, тоже вне замка
        return _call_npc(path, d)
    if path in ("ask", "books"):           # 📖 справка: нейросеть думает секунды — не держим общий замок
        return _call_books(path, d)
    with game.lock:
        return game.handle_api(path, d)


def _call_books(path, d):
    from . import books, llm
    with game.lock:
        me = game.players.get(d.get("token") or "")
        if not me:
            raise game.ApiError("Нужно войти в игру", 401)
        data_dir, camp_dir, url = game.BASE, game.world_root(), game.config.get("llm_url") or None
        if d.get("mode") == "lore":
            msgs = [game.public_message(m, d.get("token")) for m in game.state["messages"] if m.get("kind") == "gm"]
            party = game.public_party()
            key = (game.config["campaign"], len(msgs), msgs[-1]["id"] if msgs else 0)
    if path == "ask" and d.get("mode") == "lore":         # 📜 сюжет: только то, что игроки уже слышали
        from . import lore
        chron = lore.load_chronicle(camp_dir)
        try:
            return lore.ask(str(d.get("q") or ""), msgs, party, chron, key + (len(json.dumps(chron)),), llm_url=url)
        except (ValueError, llm.LLMError) as e:
            raise game.ApiError(str(e))
    if path == "books":
        return books.status(data_dir, camp_dir, llm_url=url)
    try:
        return books.ask(str(d.get("q") or ""), data_dir, camp_dir, llm_url=url)
    except (ValueError, llm.LLMError) as e:
        raise game.ApiError(str(e))


def _call_npc(path, d):
    from . import llm, sidekick
    with game.lock:
        me = game.players.get(d.get("token") or "")
        if not me:
            raise game.ApiError("Нужно войти в игру", 401)
        party = game.load_party() or {}
        camp, url = game.config["campaign"], game.config.get("llm_url") or None
        on = game.config.get("llm_helpers", True)
        who = game.label(me)
        scene = next((m["text"] for m in reversed(game.state["messages"]) if m["kind"] == "gm"), "")
    if path == "npcs":
        srv, model = llm.available(url) if on else (False, None)
        return {"npcs": [{k: c[k] for k in ("n", "icon", "c")} for c in sidekick.cards(party)],
                "server": bool(srv), "model": model, "enabled": on}
    if not on:
        raise game.ApiError("Хост выключил помощь нейросети (llm_helpers в config.json)")
    try:
        e = sidekick.talk(game.store, camp, party, me["id"], who, d.get("npc"), d.get("text"),
                          scene=game.squeeze(scene, limit=100000), llm_url=url)
    except (ValueError, llm.LLMError) as er:
        raise game.ApiError(str(er))
    with game.lock:
        if game.config["campaign"] == camp:
            game.add_message("npc", e["a"], author=e["npc"], q=e["q"], who=who, icon=e["icon"], c=e["c"], ai=True)
            game.save()
            game.write_turn_file()
    return {"ok": True}


async def api(request):
    path = request.match_info["cmd"]
    if request.content_length is not None and request.content_length > game.MAX_BODY:
        return web.json_response({"error": "слишком длинное сообщение"}, status=413)
    try:
        raw = await request.content.read(game.MAX_BODY + 1)
        if len(raw) > game.MAX_BODY:
            return web.json_response({"error": "слишком длинное сообщение"}, status=413)
        d = json.loads(raw.decode("utf-8") or "{}")
        if not isinstance(d, dict):
            raise ValueError
    except (ValueError, UnicodeDecodeError):
        return web.json_response({"error": "плохой запрос"}, status=400)
    try:
        # игровая логика синхронная и под общим замком — выполняем вне цикла событий
        res = await asyncio.get_running_loop().run_in_executor(None, _call_api, path, d)
        with game.lock:
            if not game.players.get(d.get("token"), {}).get("host"):
                res = game.public_data(res)
        return web.json_response(res, dumps=lambda o: json.dumps(o, ensure_ascii=False))
    except game.ApiError as e:
        return web.json_response({"error": str(e), **e.extra}, status=e.code,
                                 dumps=lambda o: json.dumps(o, ensure_ascii=False))


async def ws_handler(request):
    token = request.query.get("token", "")
    try:
        since = int(request.query.get("since") or 0)
    except ValueError:
        since = 0
    epoch = request.query.get("epoch", "")
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 16)
    await ws.prepare(request)
    loop = asyncio.get_running_loop()
    q = asyncio.Queue()

    def send(seq, event, text):   # вызывается из любого потока
        loop.call_soon_threadsafe(q.put_nowait, (seq, event, text))

    sub = Sub(token, send)

    def register():
        """Под замком игры: снимок или пропущенное, затем подписка — ни одно событие не теряется."""
        with game.lock:
            if token not in game.players:
                return None
            first = [(0, "hello", json.dumps({"epoch": game.hub.epoch}))]
            missed = game.hub.missed(token, since, epoch)
            if missed is None:
                payload = json.dumps(game.init_payload(token), ensure_ascii=False)
                first.append((game.hub.seq, "init", payload))
            else:
                first += missed
                first.append((0, "state", json.dumps(game.public_state(token), ensure_ascii=False)))
                first.append((0, "party", json.dumps(game.public_party(), ensure_ascii=False)))
                first.append((0, "board", json.dumps(game.board_public(), ensure_ascii=False)))
            for item in first:
                q.put_nowait(item)
            game.hub.add(sub)
            game.broadcast_state()
            return True

    ok = await loop.run_in_executor(None, register)
    if not ok:
        await ws.close(code=CLOSE_UNKNOWN, message=b"no session")
        return ws

    async def reader():
        async for _ in ws:      # клиент ничего не шлёт; читаем, чтобы заметить закрытие
            pass

    rtask = asyncio.ensure_future(reader())
    try:
        while not ws.closed:
            get = asyncio.ensure_future(q.get())
            done, _ = await asyncio.wait({get, rtask}, return_when=asyncio.FIRST_COMPLETED)
            if get not in done:
                get.cancel()
                break
            seq, event, text = get.result()
            with game.lock:
                text = json.dumps(game.wire_event(event, json.loads(text), token), ensure_ascii=False)
            await ws.send_str(f"{seq} {event}\n{text}")
            if event == "bye":
                await ws.close(code=CLOSE_BYE, message=b"bye")
                break
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        rtask.cancel()
        game.hub.remove(sub)

        def gone():
            with game.lock:
                game.broadcast_state()
        try:
            await loop.run_in_executor(None, gone)
        except RuntimeError:
            pass
    return ws


@web.middleware
async def access_log(request, handler):
    resp = await handler(request)
    ip = request.remote or ""
    if not (ip.startswith("127.") or ip == "::1" or ACCESS_LOG_SKIP.match(request.path)):
        line = f"{time.strftime('%H:%M:%S')}  {ip}  {request.method} {request.path} {getattr(resp, 'status', '')}"
        try:
            with open(os.path.join(game.BASE, "access.log"), "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass
    return resp


def make_app():
    app = web.Application(middlewares=[access_log], client_max_size=game.MAX_BODY + 1024)
    app.router.add_get("/", index)
    app.router.add_get("/index.html", index)
    app.router.add_get("/journal", journal)
    app.router.add_get("/journal/data", journal_data)
    app.router.add_get("/map", map_view)
    app.router.add_get("/map/data", map_data)
    app.router.add_get("/map/loc", location_view)
    app.router.add_get("/map/loc/data", location_data)
    app.router.add_get("/favicon.ico", favicon)
    app.router.add_get("/world/{rel:.+}", world)
    app.router.add_get("/static/{rel:.+}", static)
    app.router.add_get("/version", version)
    app.router.add_get("/download", download)
    app.router.add_get("/ws", ws_handler)
    app.router.add_post("/api/{cmd}", api)
    return app


class ServerThread(threading.Thread):
    """Сервер в отдельном потоке со своим циклом событий (главный поток занят окном программы)."""

    def __init__(self, host="0.0.0.0", port=8765):
        super().__init__(daemon=True, name="web")
        self.host, self.port = host, port
        self.ready = threading.Event()
        self.error = None
        self.loop = None
        self._runner = None

    def run(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._start())
        except OSError as e:
            self.error = e
            self.ready.set()
            return
        self.ready.set()
        self.loop.run_forever()

    async def _start(self):
        self._runner = web.AppRunner(make_app(), access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, self.host, self.port)
        await site.start()

    def stop(self):
        if not self.loop:
            return

        async def _stop():
            await self._runner.cleanup()
        try:
            fut = asyncio.run_coroutine_threadsafe(_stop(), self.loop)
            fut.result(timeout=5)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)

