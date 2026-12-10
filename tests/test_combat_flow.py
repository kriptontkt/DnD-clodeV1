"""Бой без ручного кликанья: combat=start сам ставит поле, враги встают, урон, смерть, combat=end убирает всё."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import aiohttp  # noqa: E402

from dndapp import game  # noqa: E402
from dndapp.web import ServerThread  # noqa: E402
from test_e2e import Client, free_port  # noqa: E402

STD = {"СИЛ": 15, "ЛОВ": 14, "ТЕЛ": 13, "ИНТ": 12, "МДР": 10, "ХАР": 8}


class CombatFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        data = os.path.join(cls.tmp, "data")
        os.makedirs(os.path.join(data, "campaigns", "Бой"))
        with open(os.path.join(data, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Бой", "host_key": "HK", "autogm": "off"}, f, ensure_ascii=False)
        cls.data = data
        cls.port = free_port()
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

    def reply(self, text, **attrs):
        rnd = game.state["round"]
        extra = "".join(f' {k}="{v}"' for k, v in attrs.items())
        hdr = f'<!-- dnd-reply campaign="{game.config["campaign"]}" round="{rnd}"{extra} -->\n'
        p = os.path.join(self.data, "reply.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(hdr + text)
        os.utime(p, (time.time() - 2, time.time() - 2))

    async def turn(self, players, gm_text, watch, **attrs):
        for p in players:
            await p.api("act", text='"жду"')
            await p.api("ready", on=True)
        await watch.wait(lambda e, d: e == "msg" and d.get("kind") == "turn", timeout=6)
        watch.events.clear()
        self.reply(gm_text, **attrs)
        await watch.wait(lambda e, d: e == "msg" and d.get("kind") == "gm", timeout=8)
        await asyncio.sleep(0.3)

    def board(self):
        with game.lock:
            return game.engine().b

    def test_fight_from_start_to_end(self):
        async def go():
            async with aiohttp.ClientSession() as s:
                host, p1 = Client(self.base, s), Client(self.base, s)
                await host.join("Артем", "Алгебра Пацци", host_key="HK")
                await p1.join("Олег", "Тока Амаги")
                for c in (host, p1):
                    await c.connect()
                    await c.wait(lambda e, d: e == "init")
                await host.api("form_save", data={"name": "Алгебра Пацци", "cls": "Варвар", "stats": STD, "method": "array"})
                await p1.api("form_save", data={"name": "Тока Амаги", "cls": "Колдун", "stats": STD, "method": "array"})
                await self.turn([host, p1], "Тихо.", host)        # герои заведены на листе

                # 1-й бой: поле появляется само, враги встают
                await self.turn([host, p1], "Из кустов вылезают волки.\n<!--engine\nadd them Волк x2 hp=11 ac=13\n-->",
                                host, combat="start", scene="forest")
                b = self.board()
                self.assertTrue(b.get("on") and b.get("w"), "поле должно включиться само")
                wolves = [u for u in b["units"].values() if u["name"].startswith("Волк")]
                self.assertEqual(len(wolves), 2)
                self.assertTrue(all(("u:" + u["id"]) in b["tokens"] for u in wolves), "враги стоят на клетках")
                heroes_on = [k for k in b["tokens"] if k.startswith("h:")]
                self.assertTrue(heroes_on, "герои тоже на поле")

                # урон и смерть
                await self.turn([host, p1], "Секира падает.\n<!--engine\nhp \"Волк 1\" -20\nhp \"Волк 2\" -4\n-->",
                                host, combat="on")
                b = self.board()
                w = {u["name"]: u for u in b["units"].values()}
                self.assertEqual(w["Волк 1"]["hp"], 0)
                self.assertTrue(w["Волк 1"].get("dead"), "убитый помечен мёртвым")
                self.assertEqual(w["Волк 2"]["hp"], 7)

                # конец боя: поле прячется, фишки боя убраны
                await self.turn([host, p1], "Волки бегут.", host, combat="end")
                b = self.board()
                self.assertFalse(b.get("on"))
                self.assertEqual(b["units"], {})

                # 2-й бой в другой местности: свежее поле, никаких волков из прошлого
                old_tiles = json.dumps(b.get("tiles"))[:200]
                await self.turn([host, p1], "Из пещеры выходит тролль.\n<!--engine\nadd them Тролль hp=60 ac=15\n-->",
                                host, combat="start", scene="cave")
                b = self.board()
                names = [u["name"] for u in b["units"].values()]
                self.assertEqual(names, ["Тролль"])
                self.assertTrue(b.get("on"))
                self.assertNotEqual(json.dumps(b.get("tiles"))[:200], old_tiles, "новое поле, а не карта прошлого боя")

                for c in (host, p1):
                    await c.close()
        asyncio.new_event_loop().run_until_complete(go())


if __name__ == "__main__":
    unittest.main()
