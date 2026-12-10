"""Живая сессия от начала до конца: настоящий сервер + WebSocket, хост и два игрока.

Проверяет то, что раньше ловили только посреди игры: анкеты и создание героев, стартовый уровень,
ресурсы класса, блок «Герои за столом», разделение отряда, карточки целей NPC, склейку часов,
вырезание «(Понял как…)», скрытие HP врагов, синхронный бросок d20, журнал из листа отряда,
имя героя из анкеты, фоновую проверку фишки без героя.

Run: python -m pytest tests/test_session.py -q
"""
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


class Session(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        data = os.path.join(cls.tmp, "data")
        os.makedirs(os.path.join(data, "campaigns", "Сессия"))
        with open(os.path.join(data, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Сессия", "host_key": "HK", "autogm": "off"}, f, ensure_ascii=False)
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

    # ---- помощники ----
    def reply(self, text):
        rnd = game.state["round"]
        hdr = f'<!-- dnd-reply campaign="{game.config["campaign"]}" round="{rnd}" -->\n'
        p = os.path.join(self.data, "reply.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(hdr + text)
        os.utime(p, (time.time() - 2, time.time() - 2))

    def turn_md(self):
        with open(os.path.join(self.data, "turn.md"), encoding="utf-8") as f:
            return f.read()

    def party(self):
        return game.load_party() or {}

    def member(self, first):
        return next(m for m in self.party().get("members", []) if m["name"].startswith(first))

    async def round_trip(self, players, acts, gm_text, watcher):
        """Все пишут и жмут «Готов», мастер отвечает, ждём публикации."""
        for p, a in zip(players, acts):
            st, j = await p.api("act", text=a)
            self.assertEqual(st, 200, j)
        for p in players:
            await p.api("ready", on=True)
        await watcher.wait(lambda e, d: e == "msg" and d.get("kind") == "turn", timeout=6)
        turn = self.turn_md()
        watcher.events.clear()
        self.reply(gm_text)
        await watcher.wait(lambda e, d: e == "msg" and d.get("kind") == "gm", timeout=8)
        return turn

    def run_async(self, coro):
        return asyncio.new_event_loop().run_until_complete(coro)

    # ---- сценарий ----
    def test_full_session(self):
        async def go():
            async with aiohttp.ClientSession() as s:
                host, oleg, anton = Client(self.base, s), Client(self.base, s), Client(self.base, s)
                await host.join("Артем", "Алгебра Пацци", host_key="HK")
                await oleg.join("Олег", "Тока Амаги")
                await anton.join("Антон", "Игорян Килька")          # старый герой из прошлой кампании
                for c in (host, oleg, anton):
                    await c.connect()
                    await c.wait(lambda e, d: e == "init")

                # фоновая проверка фишки до появления героя — без ошибки
                st, j = await oleg.api("skin")
                self.assertEqual((st, j.get("hero")), (200, None), j)

                # стартовый уровень кампании
                st, j = await host.api("settings", start_level=5)
                self.assertEqual(st, 200, j)

                # анкеты: Тока бросает 4d6 (один раз), остальные — стандартный набор
                st, r1 = await oleg.api("chargen_roll")
                st, r2 = await oleg.api("chargen_roll")
                self.assertTrue(r2.get("again"))
                self.assertEqual(r1["rolls"], r2["rolls"], "переброс не должен давать новые числа")
                rolled = [r["total"] for r in r1["rolls"]]
                toka_stats = dict(zip(STD, sorted(rolled, reverse=True)))
                cheat = dict(toka_stats, СИЛ=18 if toka_stats["СИЛ"] != 18 else 3)
                st, j = await oleg.api("form_save", data={"name": "Тока Амаги", "gender": "он", "race": "человек",
                                                          "cls": "Колдун", "stats": cheat, "method": "roll"})
                self.assertNotEqual(st, 200, "подсунутые характеристики должны отклоняться")
                st, j = await oleg.api("form_save", data={"name": "Тока Амаги", "gender": "он", "race": "человек",
                                                          "cls": "Колдун", "age": "высокий, цепи на руках",
                                                          "stats": toka_stats, "method": "roll"})
                self.assertEqual(st, 200, j)
                st, j = await host.api("form_save", data={"name": "Алгебра Пацци", "gender": "он", "race": "нефилим",
                                                          "cls": "Варвар", "gear": "секира, плащ",
                                                          "stats": STD, "method": "array"})
                self.assertEqual(st, 200, j)
                st, j = await anton.api("form_save", data={"name": "Анал Оговый", "gender": "он",
                                                           "race": "зверолюд-крокодил", "cls": "Жрец",
                                                           "stats": STD, "method": "array"})
                self.assertEqual(st, 200, j)

                # ход 1: сервер сам заводит героев (5 ур.), мастер видит героев с полом
                turn = await self.round_trip(
                    [host, oleg, anton],
                    ['"иду к воротам" Пропустите', '"цепью забираю молот" Сам понесу', '"молюсь"'],
                    "Стражник: Проходите.\n\n(Понял как проход в город: без боя и без бросков.)\n\n"
                    "Ворота открываются.\n"
                    "<!--engine\nnpc Мирра\n"
                    'agenda "Мирра" want="подпись Алгебры" offer="сундук" threat="долг Элиаса" truth="отчёт"\n'
                    'clock "Десять услышали о Гордыне" +4 max=6\nclock "Десять услышали" +2\n'
                    'quest "Попасть в город" new\n'
                    "-->",
                    host)
                self.assertIn("Герои за столом", turn)
                self.assertIn("пол: он", turn)
                self.assertIn("ДЕЙСТВИЯ", turn, "мастер должен знать: в кавычках — действия")
                for name in ("Алгебра", "Тока", "Анал"):
                    m = self.member(name)
                    self.assertTrue(m["text"].startswith("Ур. 5"), m)
                    self.assertTrue(any(b["label"] == "HP" and b["max"] > 10 for b in m["bars"]), m)
                bars = {b["label"]: b["max"] for b in self.member("Алгебра")["bars"]}
                self.assertEqual(bars.get("Ярость"), 3)
                self.assertEqual({b["label"]: b["max"] for b in self.member("Тока")["bars"]}.get("Ячейки (колдун)"), 2)
                self.assertEqual({b["label"]: b["max"] for b in self.member("Анал")["bars"]}.get("Ячейки"), 9)
                anton_p = next(p for t, p in game.players.items() if t == anton.token)
                self.assertEqual(anton_p["char"], "Анал Оговый", "герой игрока берётся из анкеты этого мира")

                gm_msgs = [m for m in game.state["messages"] if m["kind"] == "gm"]
                self.assertNotIn("Понял как", gm_msgs[-1]["text"])
                self.assertIn("Стражник: Проходите.", gm_msgs[-1]["text"])
                clocks = self.party().get("clocks", [])
                self.assertEqual(len(clocks), 1, clocks)
                self.assertEqual(clocks[0]["cur"], 6)

                # ход 2: отряд разошёлся; Мирра в заявке — её карточка у мастера; враг теряет HP
                turn = await self.round_trip(
                    [host, oleg, anton],
                    ["Мирра, чего ты хочешь?", '"ухожу к складу"', '"жду"'],
                    'Мирра молчит.\n\n🎲 Алгебра Пацци, секира: d20: 14 · модификатор +5 · итого 19 · КД 15 · попадание\n'
                    "🎲 Урон: 1d12+3 = 9 · HP Громила: 40 → 31\n"
                    '<!--engine\nat Тока "у склада"\nlevel all 6\n-->',
                    host)
                self.assertIn("Цели NPC в этой сцене", turn)
                self.assertIn("хочет: подпись Алгебры", turn)
                self.assertEqual(self.member("Тока").get("at"), "у склада")
                self.assertTrue(self.member("Анал")["text"].startswith("Ур. 6"))
                self.assertEqual({b["label"]: b["max"] for b in self.member("Анал")["bars"]}.get("Ячейки"), 10)

                # игрок не видит HP врага (фильтр текста для игроков), в базе текст полный
                full = [m for m in game.state["messages"] if m["kind"] == "gm"][-1]["text"]
                self.assertIn("40 → 31", full)
                shown = game.public_text(full)
                self.assertNotIn("40 → 31", shown)
                self.assertIn("d20: 14", shown)

                # ход 3: в заявке есть отряд в разных местах — мастер видит «разделён»
                turn = await self.round_trip(
                    [host, oleg, anton], ["жду", "жду", "жду"],
                    'Тишина.\n<!--engine\nat all "таверна"\n-->', host)
                self.assertIn("ОТРЯД РАЗДЕЛЁН", turn)
                self.assertEqual({m.get("at") for m in self.party()["members"]}, {"таверна"})

                # синхронный бросок: игрок нажал «Бросить» — все получают rollshow
                host.events.clear()
                st, j = await oleg.api("roll_show", k="токавнимательность1d2041341317")
                self.assertEqual(st, 200, j)
                await host.wait(lambda e, d: e == "rollshow" and d["k"] == "токавнимательность1d2041341317")
                self.assertIn("токавнимательность1d2041341317", game.state.get("rolls_shown", []))

                # журнал: карточки героев из листа отряда
                j = game.journal_with_party_heroes({"heroes": []})
                self.assertEqual({h["name"] for h in j["heroes"]}, {"Алгебра Пацци", "Тока Амаги", "Анал Оговый"})
                self.assertTrue(all(h.get("hp") for h in j["heroes"]))

                # чужое имя офлайн-игрока занять нельзя
                await anton.close()
                intruder = Client(self.base, s)
                st, j = await intruder.api("join", name="Антон", char="x")
                self.assertEqual(st, 409, j)
                self.assertTrue(j.get("reclaim"), j)

                # «Это я»: хост отказал — токен не выдаётся
                st, j = await intruder.api("reclaim", name="Антон")
                self.assertEqual(st, 200, j)
                rid = j["id"]
                st, j = await intruder.api("reclaim_status", id=rid)
                self.assertEqual(j["status"], "wait")
                st, j = await oleg.api("reclaim_answer", id=rid, ok=True)
                self.assertEqual(st, 403, "игрок не может одобрять возврат")
                await host.api("reclaim_answer", id=rid, ok=False)
                st, j = await intruder.api("reclaim_status", id=rid)
                self.assertEqual(j["status"], "no")
                self.assertNotIn("token", j)
                # хост разрешил — тот же герой, тот же токен
                st, j = await intruder.api("reclaim", name="Антон")
                await host.api("reclaim_answer", id=j["id"], ok=True)
                st, j = await intruder.api("reclaim_status", id=j["id"])
                self.assertEqual((j["status"], j.get("token")), ("ok", anton.token))
                st, j = await intruder.api("reclaim", name="Олег")
                self.assertEqual(st, 409, "игрок в сети — его место не забрать")
                st, j = await intruder.api("reclaim", name="Артем")
                self.assertEqual(st, 409, "хоста не забрать")

                # ссылки для друзей подписаны по сетям
                self.assertTrue(all("kind" in x and x["url"].startswith("http") for x in game.player_links()))
                self.assertEqual(game.link_kind("26.102.185.252"), "Radmin VPN")
                self.assertEqual(game.link_kind("192.168.0.9"), "домашняя сеть (Wi-Fi)")

                for c in (host, oleg):
                    await c.close()
        self.run_async(go())


if __name__ == "__main__":
    unittest.main()
