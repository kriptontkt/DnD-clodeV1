"""Сквозная проверка сервера: настоящий aiohttp + WebSocket, несколько игроков, протокол мастера.

Run: python -m unittest discover -s tests -v
Работает во временной папке; если рядом лежит копия реальной кампании (DND_TEST_CAMPAIGNS), берёт её.
"""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import asyncio
import json
import os
import shutil
import socket
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import aiohttp  # noqa: E402

from dndapp import game  # noqa: E402
from dndapp.web import ServerThread  # noqa: E402


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Client:
    def __init__(self, base, session):
        self.base, self.s = base, session
        self.token = ""
        self.ws = None
        self.events = []
        self.last_seq = 0
        self.epoch = ""

    async def api(self, path, **data):
        async with self.s.post(f"{self.base}/api/{path}", json={"token": self.token, **data}) as r:
            return r.status, await r.json()

    async def join(self, name, char="", host_key=""):
        st, j = await self.api("join", name=name, char=char, host_key=host_key)
        assert st == 200, j
        self.token = j["token"]

    async def connect(self):
        url = (f"{self.base.replace('http', 'ws')}/ws?token={self.token}"
               f"&since={self.last_seq}&epoch={self.epoch}")
        self.ws = await self.s.ws_connect(url)
        self.reader = asyncio.ensure_future(self._read())

    async def _read(self):
        async for msg in self.ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                break
            head, body = msg.data.split("\n", 1)
            seq, ev = head.split(" ", 1)
            if int(seq) > self.last_seq:
                self.last_seq = int(seq)
            data = json.loads(body)
            if ev == "hello":
                self.epoch = data["epoch"]
            self.events.append((ev, data))

    async def close(self):
        await self.ws.close()
        self.reader.cancel()

    async def wait(self, pred, timeout=5):
        t = time.time()
        while time.time() - t < timeout:
            for ev, d in self.events:
                if pred(ev, d):
                    return ev, d
            await asyncio.sleep(0.05)
        raise AssertionError("событие не пришло; были: " + ", ".join(e for e, _ in self.events[-15:]))


class E2E(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        data = os.path.join(cls.tmp, "data")
        os.makedirs(os.path.join(data, "campaigns"))
        src = os.environ.get("DND_TEST_CAMPAIGNS")
        camp = "Тест"
        if src and os.path.isdir(src):
            for n in os.listdir(src):
                shutil.copytree(os.path.join(src, n), os.path.join(data, "campaigns", n))
            camp = sorted(os.listdir(src))[-1]
        with open(os.path.join(data, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": camp, "host_key": "HK", "autogm": "off"}, f, ensure_ascii=False)
        cls.port = free_port()
        cls.data = data
        game.start(data, os.path.join(ROOT, "web"), cls.port)
        cls.srv = ServerThread(host="127.0.0.1", port=cls.port)
        cls.srv.start()
        cls.srv.ready.wait(5)
        cls.base = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()
        game.shutdown()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def run_async(self, coro):
        return asyncio.new_event_loop().run_until_complete(coro)

    def test_full_turn_cycle(self):
        async def go():
            async with aiohttp.ClientSession() as s:
                host, p1 = Client(self.base, s), Client(self.base, s)
                await host.join("Артем", "Алгебра", host_key="HK")
                await p1.join("Антон", "Игорян")
                await host.connect()
                await p1.connect()
                ev, init = await p1.wait(lambda e, d: e == "init")
                n_all = len(game.state["messages"])
                self.assertLessEqual(len(init["messages"]), game.INIT_MESSAGES)
                self.assertEqual(init["more"], max(0, n_all - game.INIT_MESSAGES))
                # история по кнопке
                if init["more"]:
                    first = init["messages"][0]["id"]
                    st, h = await p1.api("history", before=first, limit=50)
                    self.assertEqual(st, 200)
                    self.assertTrue(all(m["id"] < first for m in h["messages"]))
                # если кампания ждёт мастера — снять это, опубликовав ответ
                if game.state["phase"] == "gm":
                    self._reply(game.state["round"], "Ответ на висящий ход.")
                    await host.wait(lambda e, d: e == "msg" and d.get("kind") == "gm"
                                    and d["text"] == "Ответ на висящий ход.", timeout=6)
                rnd = game.state["round"]
                await host.api("act", text="Алгебра бьёт Магистра.")
                await p1.api("act", text="Игорян читает мысли.")
                await p1.wait(lambda e, d: e == "msg" and d.get("text") == "Алгебра бьёт Магистра.")
                await host.api("ready", on=True)
                await p1.api("ready", on=True)
                await host.wait(lambda e, d: e == "msg" and d.get("kind") == "turn" and d["round"] == rnd)
                with open(os.path.join(self.data, "turn.md"), encoding="utf-8") as f:
                    turn = f.read()
                self.assertIn(f'round="{rnd}"', turn)
                self.assertIn("Игорян читает мысли.", turn)
                self.assertLess(len(turn.encode("utf-8")), 60000)
                with open(os.path.join(self.data, "status.json"), encoding="utf-8") as f:
                    status = json.load(f)
                self.assertEqual((status["round"], status["phase"]), (rnd, "gm"))
                # игрок отваливается, мастер отвечает, игрок возвращается — получает только пропущенное
                await p1.close()
                self._reply(rnd, "🎲 Алгебра, атака: d20: 20 · модификатор +5 · итого 25 · КД 17 · крит")
                await host.wait(lambda e, d: e == "msg" and d.get("kind") == "gm" and "крит" in d["text"], timeout=6)
                p1.events.clear()
                await p1.connect()
                await p1.wait(lambda e, d: e == "state")
                kinds = [e for e, _ in p1.events]
                self.assertNotIn("init", kinds, "после короткого обрыва должна быть догрузка, а не полный снимок")
                self.assertTrue(any(e == "msg" and "крит" in d.get("text", "") for e, d in p1.events))
                self.assertEqual(game.state["round"], rnd + 1)
                # хост удаляет игрока — тот получает bye
                pid = next(p["id"] for t, p in game.players.items() if t == p1.token)
                await host.api("kick", id=pid)
                await p1.wait(lambda e, d: e == "bye")
                await host.close()
        self.run_async(go())

    def _reply(self, rnd, text):
        hdr = f'<!-- dnd-reply campaign="{game.config["campaign"]}" round="{rnd}" -->\n'
        p = os.path.join(self.data, "reply.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(hdr + text)
        os.utime(p, (time.time() - 2, time.time() - 2))   # наблюдатель ждёт, пока файл «устоится»

    def test_private_files_not_served(self):
        async def go():
            camp = os.path.join(self.data, "campaigns", game.config["campaign"])
            os.makedirs(os.path.join(camp, "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ"), exist_ok=True)
            with open(os.path.join(camp, "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ", "x.txt"), "w") as f:
                f.write("секрет")
            async with aiohttp.ClientSession() as s:
                for rel in ("99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ/x.txt", "../config.json", "session.json", "campaign.md"):
                    async with s.get(f"{self.base}/world/{rel}") as r:
                        self.assertEqual(r.status, 404, rel)
                async with s.get(f"{self.base}/") as r:
                    self.assertEqual(r.status, 200)
                    self.assertIn("WebSocket", await r.text())
        self.run_async(go())

    def test_version_and_conditional_cache(self):
        async def go():
            async with aiohttp.ClientSession() as s:
                async with s.get(f"{self.base}/version") as r:
                    v = await r.json()
                    self.assertIn("version", v)
                async with s.get(f"{self.base}/static/board.js") as r:
                    self.assertEqual(r.status, 200)
                    etag = r.headers.get("ETag")
                    lm = r.headers.get("Last-Modified")
                hdr = {"If-None-Match": etag} if etag else {"If-Modified-Since": lm}
                async with s.get(f"{self.base}/static/board.js", headers=hdr) as r:
                    self.assertEqual(r.status, 304)           # у гостя файл уже есть — не качаем заново
                async with s.get(f"{self.base}/static/../dndapp/game.py") as r:
                    self.assertEqual(r.status, 404)
        self.run_async(go())

    def test_unknown_token_is_rejected(self):
        async def go():
            async with aiohttp.ClientSession() as s:
                ws = await s.ws_connect(f"{self.base.replace('http', 'ws')}/ws?token=nope")
                msg = await ws.receive()
                self.assertEqual(ws.close_code, 4001, msg)
        self.run_async(go())

    def test_persisted_in_sqlite(self):
        from dndapp.store import Store
        with game.lock:
            game.add_message("ooc", "проверка базы", "Тест")
            game.save()
            n = len(game.state["messages"])
        st = Store(os.path.join(self.data, "game.sqlite3"))
        try:
            loaded = st.load(game.config["campaign"])
        finally:
            st.close()
        self.assertEqual(len(loaded["messages"]), n)
        self.assertEqual(loaded["messages"][-1]["text"], "проверка базы")


if __name__ == "__main__":
    unittest.main()
