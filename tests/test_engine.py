"""Движок: кубы, генератор поля, команды мастера, черновик, блок <!--engine--> в ответе.
Run: python -m unittest discover -s tests -v"""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import json
import os
import random
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dndapp import game as app  # noqa: E402
from dndapp.engine import board as eb, dice, mapgen  # noqa: E402

WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")

PARTY = {"title": "тест", "members": [
    {"name": "Алгебра Пацци", "bars": [{"label": "HP", "cur": 50, "max": 104, "color": "red"},
                                       {"label": "Мана", "cur": 20, "max": 54, "color": "blue"}],
     "text": "Ур. 9 · КД 14",
     "sheet": {"stats": [["СИЛ", 16], ["ЛОВ", 12], ["ТЕЛ", 16], ["ИНТ", 8], ["МДР", 14], ["ХАР", 20]],
               "kv": [["КД", 14], ["Инициатива", "+1"], ["Скорость", "9 м · полёт 12 м"]]}},
    {"name": "Игорян Килька", "bars": [{"label": "HP", "cur": 92, "max": 112, "color": "red"}], "text": "Ур. 9 · КД 15"},
]}


class Dice(unittest.TestCase):
    def test_wound_boundaries(self):
        for hp, word in ((101, "невредим"), (100, "невредим"), (99, "задет"),
                         (75, "задет"), (74, "ранен"), (50, "ранен"),
                         (49, "тяжело ранен"), (25, "тяжело ранен"),
                         (24, "еле стоит"), (1, "еле стоит"), (0, "повержен"), (-1, "повержен")):
            with self.subTest(hp=hp):
                self.assertEqual(eb.wound_word(hp, 100), word)

    def test_patched_rng_repeats_seeded_rolls(self):
        results = []
        for _ in range(2):
            with patch.object(dice, "RNG", random.Random(7)):
                results.append((dice.d20(5), dice.roll("2d6+3")))
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0][0][:2], (11, 16))
        self.assertEqual(results[0][1], (9, "2 + 4 + 3"))

    def test_expressions(self):
        rng = random.Random(1)
        for expr in ("d20", "2d6+4", "1d8+3+2d10", "4d6kh3", "2d20kl1", "3к6-1"):
            total, det = dice.roll(expr, rng=rng)
            self.assertIsInstance(total, int, expr)
        t, _ = dice.roll("10", rng=rng)
        self.assertEqual(t, 10)
        for bad in ("", "d", "2d6+", "1000d6", "abc"):
            with self.assertRaises(dice.DiceError, msg=bad):
                dice.roll(bad)

    def test_crit_doubles_dice_not_mods(self):
        class Max:
            def randint(self, a, b):
                return b
        t, _ = dice.roll("2d6+3", crit=True, rng=Max())
        self.assertEqual(t, 4 * 6 + 3)

    def test_d20_text(self):
        nat, tot, txt = dice.d20(5, adv=True, rng=random.Random(3))
        self.assertIn(" и ", txt)
        self.assertEqual(tot, nat + 5)


class MapGen(unittest.TestCase):
    def test_all_biomes_connected_and_deterministic(self):
        for b in mapgen.BIOMES:
            for seed in (1, 2, 3, 77):
                g = mapgen.generate(b, 24, 16, seed)
                self.assertEqual(g, mapgen.generate(b, 24, 16, seed), b)
                self.assertEqual(len(g["tiles"]), 24 * 16)
                us = mapgen.spawn_cells({**g, "tokens": {}}, "us", 4)
                them = mapgen.spawn_cells({**g, "tokens": {}}, "them", 6)
                self.assertEqual((len(us), len(them)), (4, 6), f"{b} seed {seed}: мало места в зонах")


class FeaturesAndPaint(unittest.TestCase):
    def test_features_keep_field_playable(self):
        for b in ("cave", "swamp", "crypt", "forest", "mountains", "town", "plain"):
            for f in mapgen.FEATURES:
                g = mapgen.generate(b, 24, 16, 9, features=[f])
                self.assertEqual(g["features"], [f])
                self.assertEqual(len(mapgen.spawn_cells({**g, "tokens": {}}, "us", 3)), 3, f"{b}+{f}")
                self.assertEqual(len(mapgen.spawn_cells({**g, "tokens": {}}, "them", 4)), 4, f"{b}+{f}")

    def test_cave_hall_is_open_in_center(self):
        g = mapgen.generate("cave", 24, 16, 3, features=["hall"])
        center = [g["tiles"][y * 24 + x] for y in range(6, 10) for x in range(9, 15)]
        self.assertFalse(any(mapgen.TILES[c].get("block") for c in center))

    def test_paint_and_prop(self):
        e = eb.Engine(eb.new_board(), json.loads(json.dumps(PARTY)))
        e.run("board plain 20x12 seed=1\npaint вода circle J6 2\nprop валун C3 D3\nprop нет D3")
        x, y = eb.parse_cell("J6")
        self.assertEqual(e.b["tiles"][y * 20 + x], "w")
        props = {(p["x"], p["y"]): p["t"] for p in e.b["props"]}
        self.assertEqual(props.get(eb.parse_cell("C3")), "boulder")
        self.assertNotIn(eb.parse_cell("D3"), props)
        with self.assertRaises(eb.EngineError):
            e.run("board луна")
        with self.assertRaises(eb.EngineError):
            e.run("paint чай F5")

    def test_scene_alias(self):
        p = json.loads(json.dumps(PARTY))
        p["scene"] = "ship"
        e = eb.Engine(eb.new_board(), p)
        e.run("board")
        self.assertEqual(e.b["biome"], "sea")


class EngineCommands(unittest.TestCase):
    def setUp(self):
        self.party = json.loads(json.dumps(PARTY))
        self.e = eb.Engine(eb.new_board(), self.party)
        self.e.run("board plain 20x12 seed=4\nadd them \"Латник\" x3 hp=22 ac=16 speed=9 save=ЛОВ+1")

    def test_board_places_everyone(self):
        keys = set(self.e.b["tokens"])
        self.assertIn("h:Алгебра Пацци", keys)
        self.assertEqual(len([k for k in keys if k.startswith("u:")]), 3)

    def test_attack_hits_and_damages(self):
        with patch.object(dice, "RNG", random.Random(5)):
            out = self.e.run('atk Алгебра "Латник 1" +30 2d6+3')
        self.assertIn("Алгебра Пацци → Латник 1", out[0])
        self.assertIn("HP 22 →", out[1])
        self.assertLess(self.e.find("Латник 1")["hp"], 22)

    def test_attack_uses_patched_rng(self):
        with patch.object(dice, "RNG", random.Random(7)):
            out = self.e.run('atk Алгебра "Латник 1" +30 2d6+3')
        self.assertIn("d20: 11", out[0])
        self.assertIn("попадание", out[0])
        self.assertIn("HP 22 → 13", out[1])
        self.assertEqual(self.e.find("Латник 1")["hp"], 13)
        with patch.object(dice, "RNG", random.Random(31)):
            out = self.e.run('atk Алгебра "Латник 1" +30 2d6+3')
        self.assertEqual(len(out), 1)
        self.assertIn("d20: 1 ·", out[0])
        self.assertIn("провал", out[0])
        self.assertEqual(self.e.find("Латник 1")["hp"], 13)

    def test_area_save_one_damage_roll(self):
        out = self.e.run('save "Латник 1-3" ЛОВ 30 3d6 half label=Звезда by=Алгебра')
        self.assertEqual(len(out), 4)                    # одна строка урона + три спасброска
        self.assertTrue(all("провал" in l for l in out[1:]))

    def test_public_hp_save_and_hero_resources(self):
        self.e.run('hp "Латник 1" -9\nhp Алгебра -10\nres Алгебра Мана -5')
        public = self.e.public_output()
        self.assertEqual(public[0], "(Латник 1: урон 9 · ранен)")
        self.assertEqual(public[1:], self.e.out[1:])
        self.assertIn("HP 50 → 40", public[1])
        with patch.object(dice, "RNG", random.Random(7)):
            private = self.e.run('save "Латник 2" ЛОВ 30 9')
        public = self.e.public_output()
        self.assertIn("HP 22 → 13", private[-1])
        self.assertNotIn("HP", public[-1])
        self.assertIn("урон 9", public[-1])
        self.assertIn("ранен", public[-1])

    def test_hero_hp_and_resource_go_to_party(self):
        self.e.run("hp Алгебра -10\nres Алгебра Мана -5")
        bars = self.party["members"][0]["bars"]
        self.assertEqual((bars[0]["cur"], bars[1]["cur"]), (40, 15))
        with self.assertRaises(eb.EngineError):
            self.e.run("res Алгебра Мана -100")

    def test_hero_stats_from_sheet(self):
        a = self.e.find("Алгебра")
        self.assertEqual((a["ac"], a["speed"], a["init"], a["stats"]["ХАР"]), (14, 9, 1, 20))

    def test_conditions_tick_on_round(self):
        self.e.run('cond "Латник 2" +сбит 1\ninit\nnext\nnext\nnext\nnext\nnext')
        self.assertNotIn("сбит", self.e.find("Латник 2")["cond"])

    def test_move_validates_cells(self):
        with self.assertRaises(eb.EngineError):
            self.e.run('move "Латник 1" Z99')
        x, y = self.e.pos(self.e.find("Игорян"))
        with self.assertRaises(eb.EngineError):
            self.e.run(f'move "Латник 1" {eb.cell_name(x, y)}')   # клетка занята

    def test_cover_from_prop(self):
        b = self.e.b
        b["props"] = [{"t": "boulder", "x": 5, "y": 5}]
        self.assertEqual(self.e.cover_between((3, 5), (7, 5)), 2)
        self.assertEqual(self.e.cover_between((3, 3), (7, 3)), 0)

    def test_public_hides_enemy_hp_and_hidden(self):
        self.e.run('add them "Засада" hp=10 ac=12 hidden')
        pub = self.e.public()
        names = [x["name"] for x in pub["ents"]]
        self.assertNotIn("Засада", names)
        lat = next(x for x in pub["ents"] if x["name"] == "Латник 1")
        self.assertNotIn("hp", lat)
        self.assertEqual(lat["state"], "невредим")
        self.assertIn("Засада", "\n".join(self.e.summary()))   # мастер видит


class GameIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        camp = os.path.join(root, "campaigns", "Т")
        os.makedirs(camp)
        with open(os.path.join(root, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Т", "host_key": "k"}, f)
        with open(os.path.join(camp, "party.json"), "w", encoding="utf-8") as f:
            json.dump(PARTY, f, ensure_ascii=False)
        app.configure(root, WEB)
        self.addCleanup(app.store.close)
        app.load_campaign("Т")
        app.players.clear()
        app.players.update({"H": {"id": "h", "name": "Артем", "char": "Алгебра Пацци", "host": True},
                            "P": {"id": "p", "name": "Антон", "char": "Игорян", "host": False}})
        for name in ("notify_host",):
            p = patch.object(app, name, Mock())
            p.start()
            self.addCleanup(p.stop)
        app.handle_api("engine", {"token": "H", "cmd": 'board plain 20x12 seed=4\nadd them "Латник" x2 hp=22 ac=16'})

    def party_hp(self, i=0):
        return app.load_party()["members"][i]["bars"][0]["cur"]

    def test_public_context_cache_invalidation_and_last_record_wins(self):
        app._public_context_cache = None
        with patch.object(app, "load_party", wraps=app.load_party) as load:
            first = app._public_context()
            self.assertIs(app._public_context(), first)
            self.assertEqual(load.call_count, 1)
            path = os.path.join(app.world_root(), "party.json")
            party = app.load_party()
            party["npc"] = [{"n": "SYNTH_NPC"}]
            stamp = os.stat(path).st_mtime_ns
            with open(path, "w", encoding="utf-8") as f:
                json.dump(party, f)
            os.utime(path, ns=(stamp + 1000000, stamp + 1000000))
            second = app._public_context()
            self.assertIsNot(second, first)
            self.assertIn("SYNTH_NPC", second[1])
            b = app.store.get(app.config["campaign"], "board")
            next(iter(b["units"].values()))["name"] = "SYNTH_ENEMY"
            app.store.put(app.config["campaign"], "board", b)
            third = app._public_context()
            self.assertIsNot(third, second)
            self.assertIn("SYNTH_ENEMY", third[1])
            records = [{"private": "SYNTH_NPC HP 5", "public": word, "target": "SYNTH_NPC"}
                       for word in ("old", "new")]
            app.store.put(app.config["campaign"], "public_rolls", records)
            fourth = app._public_context()
            self.assertIsNot(fourth, third)
            self.assertEqual(app.public_text("SYNTH_NPC HP 5", fourth), "new")
            records[-1]["public"] = "changed"
            app.store.put(app.config["campaign"], "public_rolls", records)
            fifth = app._public_context()
            self.assertIsNot(fifth, fourth)
            self.assertEqual(app.public_text("SYNTH_NPC HP 5", fifth), "changed")

    def test_init_reuses_one_context_and_cached_public_text(self):
        records = [{"private": f"SYNTH_NPC HP {i}", "public": "SYNTH_PUBLIC", "target": "SYNTH_NPC"}
                   for i in range(3000)]
        app.store.put(app.config["campaign"], "public_rolls", records)
        for cached in (False, True):
            app.state["messages"] = [dict(id=i, kind="gm", author="Master", text="SYNTH_NPC HP 2999",
                                         **({"_public_text": "SYNTH_PUBLIC"} if cached else {})) for i in range(150)]
            with patch.object(app, "_public_context", wraps=app._public_context) as context, \
                    patch.object(app, "public_text", wraps=app.public_text) as text:
                payload = app.init_payload("P", limit=150)
                self.assertEqual(context.call_count, 1)
                if cached:
                    self.assertFalse(any(c.args[0] == "SYNTH_NPC HP 2999" for c in text.call_args_list))
            self.assertEqual(len(payload["messages"]), 150)
            self.assertTrue(all(m["text"] == "SYNTH_PUBLIC" for m in payload["messages"]))

    def test_campaign_delete(self):
        other = os.path.join(app.CAMP, "Старый мир")
        os.makedirs(os.path.join(other, "03_МИР"))
        with open(os.path.join(other, "party.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        app.store.put("Старый мир", "board", {"x": 1})
        for token, data, why in (
                ("P", {"name": "Старый мир", "confirm": "Старый мир"}, "гость"),
                ("H", {"name": "Старый мир", "confirm": "старый"}, "подтверждение не совпало"),
                ("H", {"name": "Т", "confirm": "Т"}, "текущий мир"),
                ("H", {"name": "../config", "confirm": "../config"}, "путь наружу"),
                ("H", {"name": "Нет такого", "confirm": "Нет такого"}, "нет мира")):
            with self.subTest(why), self.assertRaises(app.ApiError):
                app.handle_api("campaign_delete", dict(data, token=token))
        self.assertTrue(os.path.isdir(other))
        self.assertTrue(os.path.isfile(os.path.join(os.path.dirname(app.CAMP), "config.json")))
        app.handle_api("campaign_delete", {"token": "H", "name": "Старый мир", "confirm": "Старый мир"})
        self.assertFalse(os.path.exists(other))
        self.assertNotIn("Старый мир", app.list_campaigns())
        self.assertIsNone(app.store.get("Старый мир", "board"))
        self.assertIn("Т", app.list_campaigns())

    def test_rollback_restores_turn(self):
        """Ход ушёл мастеру → мастер сменил HP/поле/журнал и ответил → откат возвращает всё к сбору заявок."""
        with patch.object(app.autogm, "running", Mock(return_value=False)), \
                patch.object(app, "start_autogm", Mock()), patch.object(app, "write_turn_file", Mock(return_value=True)):
            app.handle_api("act", {"token": "H", "text": "бью Латника"})
            app.handle_api("act", {"token": "P", "text": "стреляю"})
            rnd = app.state["round"]
            enemy_before = app.engine().find("Латник 1")["hp"]
            journal = os.path.join(app.world_root(), "journal.json")
            self.assertFalse(os.path.exists(journal))
            app.finish_turn()
            self.assertEqual(app.state["phase"], "gm")
            self.assertEqual(app.rollback_info()["round"], rnd)
            app.handle_api("engine", {"token": "H", "cmd": 'hp "Латник 1" -10'})
            app.handle_api("engine", {"token": "H", "cmd": "hp Алгебра -20", "stage": True})
            with open(journal, "w", encoding="utf-8") as f:
                json.dump({"quests": [{"n": "новое"}]}, f)
            app.publish_reply("Ответ мастера.")
            self.assertEqual(self.party_hp(), 30)
            self.assertEqual(app.state["round"], rnd + 1)
            with self.assertRaises(app.ApiError):
                app.handle_api("rollback", {"token": "P"})          # гость не может
            with patch.object(app.hub, "tokens", Mock(return_value=["H", "P"])), \
                    patch.object(app.hub, "push", wraps=app.hub.push) as push:
                out = app.handle_api("rollback", {"token": "H"})
        self.assertEqual(out["round"], rnd)
        pushed = [c for c in push.call_args_list if c.args and c.args[0] == "init"]
        self.assertTrue(pushed, "после отката подключённые клиенты должны получить init")
        self.assertEqual(app.state["round"], rnd)
        self.assertEqual(app.state["phase"], "collect")
        self.assertEqual(app.state["ready"], [])
        self.assertFalse(any(m["kind"] in ("gm", "turn") and m.get("round") == rnd for m in app.state["messages"]))
        self.assertEqual(sorted(m["text"] for m in app.round_actions()), ["бью Латника", "стреляю"])
        self.assertEqual(app.engine().find("Латник 1")["hp"], enemy_before)
        self.assertEqual(self.party_hp(), 50)
        self.assertFalse(os.path.exists(journal))
        self.assertIsNone(app.rollback_info())
        with self.assertRaises(app.ApiError):
            app.handle_api("rollback", {"token": "H"})              # снимков больше нет
        # после перезагрузки из SQLite — то же состояние
        app.load_campaign("Т")
        self.assertEqual(app.state["round"], rnd)
        self.assertFalse(any(m["kind"] == "gm" for m in app.state["messages"]))

    def test_stage_is_invisible_until_reply_published(self):
        app.state.update(phase="gm", round=7, pending_turn="ХОД 7")
        r = app.handle_api("engine", {"token": "H", "cmd": "hp Алгебра -20", "stage": True})
        self.assertIn("50 → 30", r["out"][0])
        self.assertEqual(self.party_hp(), 50)                  # игроки ещё видят 50
        app.publish_reply("Текст ответа.\n<!--engine\nprop none J6\nmove \"Латник 1\" J6\n-->")
        self.assertEqual(self.party_hp(), 30)                  # после публикации — 30
        gm = [m for m in app.state["messages"] if m["kind"] == "gm"][-1]
        self.assertEqual(gm["text"], "Текст ответа.")          # блок команд игрокам не виден
        e = app.engine()
        self.assertEqual(e.pos(e.find("Латник 1")), eb.parse_cell("J6"))

    def test_plans_apply_on_publish_and_move_overrides(self):
        eng = app.engine()
        eng.run('board plain 22x14 seed=5\nprop none rect A1-V14\nmove Алгебра E7\nmove Игорян E9')
        app.commit_engine(eng)
        eng = app.engine()
        eng.plan("h:Алгебра Пацци", 8, 6); eng.plan("h:Игорян Килька", 8, 8)
        app.commit_engine(eng)
        app.state.update(phase="gm", round=9, pending_turn="ХОД 9")
        self.assertEqual(app.engine().pos(next(x for x in app.engine().entities() if x["key"] == "h:Алгебра Пацци")), (4, 6))
        app.publish_reply('Игорян споткнулся.\n<!--engine\nmove Игорян F9\n-->')
        eng = app.engine()
        pos = {x["key"]: eng.pos(x) for x in eng.entities() if x.get("hero")}
        self.assertEqual(pos["h:Алгебра Пацци"], (8, 6))
        self.assertEqual(pos["h:Игорян Килька"], (5, 8))
        self.assertFalse(eng.b.get("plans"))

    def test_enemy_ac_hidden_hero_ac_kept(self):
        app.state.update(phase="gm", round=10, pending_turn="ХОД 10")
        app.publish_reply("Удар.\n🎲 Алгебра Пацци → Латник 1, удар: d20: 14 · итого 23 · КД 16 · попадание\n"
                          "🎲 Латник 1 → Алгебра Пацци, меч: d20: 9 · итого 14 · КД 14 · промах")
        txt = app.state["messages"][-1]["text"]
        self.assertIn("КД 16", txt)  # Raw master history remains intact.
        txt = app.public_message(app.state["messages"][-1], "")["text"]
        self.assertIn("итого 23 · попадание", txt)
        self.assertIn("КД 14 · промах", txt)

    def test_items_in_reply_block_reach_party(self):
        app.state.update(phase="gm", round=8, pending_turn="ХОД 8")
        app.publish_reply('Нашли.\n<!--engine\nitem Алгебра +"Лунное стекло" x2\nclock "Погоня" +1 max=4\n-->')
        party = app.load_party()
        self.assertIn({"name": "Лунное стекло", "qty": 2}, party["members"][0]["items"])
        self.assertEqual(party["clocks"][0]["cur"], 1)

    def test_bad_block_command_reports_but_publishes(self):
        app.state.update(phase="gm", round=3, pending_turn="ХОД 3")
        app.publish_reply("Ответ\n<!--engine\nхрень какая-то\n-->")
        self.assertEqual(app.state["round"], 4)
        self.assertIn("неизвестная команда", app.last_engine["error"])
        app.notify_host.assert_called()

    def test_token_permissions(self):
        e = app.engine()
        free = next((x, y) for y in range(12) for x in range(5, 15)
                    if e.b["tiles"][y * 20 + x] in "gGdr" and not any(p["x"] == x and p["y"] == y for p in e.b["props"]))
        app.handle_api("tok", {"token": "P", "key": "h:Игорян Килька", "x": free[0], "y": free[1]})
        e = app.engine()
        self.assertEqual(e.pos(e.find("Игорян")), free)
        x, y = e.pos(e.find("Алгебра"))
        with self.assertRaises(app.ApiError) as err:
            app.handle_api("tok", {"token": "H", "key": "u:1", "x": x, "y": y})
        self.assertIn("занята", str(err.exception))
        with self.assertRaises(app.ApiError):
            app.handle_api("tok", {"token": "P", "key": "h:Алгебра Пацци", "x": 1, "y": 1})
        with self.assertRaises(app.ApiError):
            app.handle_api("engine", {"token": "P", "cmd": "hp Игорян =999"})

    def test_character_form_reaches_gm_once(self):
        with self.assertRaises(app.ApiError):
            app.handle_api("form_save", {"token": "P", "data": {"name": ""}})
        app.handle_api("form_save", {"token": "P", "data": {"name": "Игорян Килька", "abilities": "Читаю мысли\nДуховные кошки",
                                                            "story": "Вырос среди пантер", "hack": "x"}})
        r = app.handle_api("form_get", {"token": "P"})
        self.assertEqual(r["data"]["story"], "Вырос среди пантер")
        self.assertNotIn("hack", r["data"])
        self.assertEqual(app.handle_api("form_get", {"token": "H"})["data"].get("story"), None)   # чужую не видно
        app.write_turn_file()
        with open(app.TURN_FILE, encoding="utf-8") as f:
            self.assertIn("Вырос среди пантер", f.read())
        files = os.listdir(os.path.join(app.cdir(), "анкеты"))
        self.assertEqual(len(files), 1)
        app.state.update(phase="gm", round=2, pending_turn="ХОД 2")
        app.publish_reply("Ответ.")
        with open(app.TURN_FILE, encoding="utf-8") as f:
            self.assertNotIn("Вырос среди пантер", f.read())                                   # после ответа — уже не новая

    def test_turn_file_has_board_summary_and_marks(self):
        app.handle_api("mark", {"token": "P", "kind": "circle", "x": 15, "y": 6, "r": 2})
        app.write_turn_file()
        with open(app.TURN_FILE, encoding="utf-8") as f:
            t = f.read()
        self.assertIn("## Поле боя", t)
        self.assertIn("Расстояния и укрытия", t)
        self.assertIn("круг радиусом 3 м", t)


class FogAndWeather(unittest.TestCase):
    def test_fog_hides_unseen_enemies(self):
        e = eb.Engine(eb.new_board(), json.loads(json.dumps(PARTY)))
        e.run("board cave 30x16 seed=3 feature=hall")
        self.assertTrue(e.b["fog"]); self.assertEqual(e.b["weather"], "embers")
        e.run('add them "Тролль" hp=84 ac=15 at=AB8')
        pub = e.public()
        self.assertEqual(len(pub["vis"]), 30 * 16)
        self.assertFalse(any(x["name"] == "Тролль" for x in pub["ents"]), "враг во тьме не уходит игрокам")
        self.assertIn("Туман", "\n".join(e.summary()))
        e.run("fog off")
        self.assertTrue(any(x["name"] == "Тролль" for x in e.public()["ents"]))
        e.run("weather rain")
        self.assertEqual(e.public()["weather"], "rain")

    def test_seen_cells_persist(self):
        e = eb.Engine(eb.new_board(), json.loads(json.dumps(PARTY)))
        e.run("board dungeon 24x16 seed=5")
        first = e.public()["seen"]
        self.assertIn("1", first)
        self.assertEqual(e.public()["seen"], first)

    def test_open_field_no_fog(self):
        e = eb.Engine(eb.new_board(), json.loads(json.dumps(PARTY)))
        e.run("board plain 20x12 seed=1")
        self.assertFalse(e.public().get("fog"))


class Interactables(unittest.TestCase):
    def setUp(self):
        self.e = eb.Engine(eb.new_board(), json.loads(json.dumps(PARTY)))
        self.e.run('board plain 20x12 seed=1\nprop none E5 F5 G5\nprop сундук F5 lock=2 trap="игла" loot="кольцо"\n'
                   'prop телега G5\nmove Алгебра E5')
        self.key = next(x["key"] for x in self.e.entities() if x["name"].startswith("Алгебра"))

    def test_pick_gives_advantage_and_hides_secrets(self):
        t = self.e.interact(self.key, 5, 4, "pick", {"ok": True, "pins": 3, "broke": 0})
        self.assertIn("С ПРЕИМУЩЕСТВОМ, СЛ 15", t)
        p = next(p for p in self.e.public()["props"] if p["t"] == "chest")
        self.assertEqual((p["st"], p["lock"]), ("closed", 2))           # открывает мастер по броску
        self.assertNotIn("trap", p); self.assertNotIn("loot", p)
        self.assertIn("кольцо", "\n".join(self.e.summary()))
        with self.assertRaises(eb.EngineError):                            # второй раз до ответа — нельзя
            self.e.interact(self.key, 5, 4, "pick", {"ok": True, "pins": 3})
        self.e.run("obj F5 open")
        self.assertNotIn("try", self.e._prop_at(5, 4))

    def test_pick_fail_gives_disadvantage_then_force(self):
        self.assertIn("С ПОМЕХОЙ", self.e.interact(self.key, 5, 4, "pick", {"ok": False, "pins": 1, "broke": 3}))
        self.assertIn("💪", self.e.interact(self.key, 5, 4, "force"))
        self.e.end_turn_cleanup()
        self.assertIn("обычный" if False else "Ловкости рук", self.e.interact(self.key, 5, 4, "pick", {"skip": True}))

    def test_must_stand_next_to_it(self):
        with self.assertRaises(eb.EngineError):
            self.e.interact(self.key, 6, 4, "search")      # телега в двух клетках
        self.e.run("move Алгебра F4")
        self.assertIn("🔎", self.e.interact(self.key, 6, 4, "search"))
        with self.assertRaises(eb.EngineError):
            self.e.interact(self.key, 6, 4, "search")      # второй раз — уже обыскана

    def test_road_board_has_carts(self):
        self.e.run("board road 24x16 seed=3")
        self.assertIn("cart", [p["t"] for p in self.e.b["props"]])


class Inventory(unittest.TestCase):
    def setUp(self):
        self.p = json.loads(json.dumps(PARTY))
        self.p["members"][0]["items"] = ["Плащ", {"name": "Зелье лечения", "qty": 1, "note": "2d4+2"}]
        self.e = eb.Engine(eb.new_board(), self.p)

    def items(self, i):
        return self.p["members"][i].get("items", [])

    def test_add_spend_give(self):
        self.e.run('item Алгебра +"Зелье лечения" x2\nitem Алгебра -Плащ\ngive Алгебра Игорян Зелье x1')
        self.assertEqual(self.items(0), [{"name": "Зелье лечения", "qty": 2, "note": "2d4+2"}])
        self.assertEqual(self.items(1), [{"name": "Зелье лечения", "note": "2d4+2"}])
        with self.assertRaises(eb.EngineError):
            self.e.run('item Игорян -Зелье x5')

    def test_take_loot_from_chest(self):
        self.e.run('board plain 20x12 seed=1\nprop none F5\nprop сундук F5 loot="40 зм, кольцо, стрелы x12"\ntake F5 Игорян')
        self.assertEqual(self.items(1), [{"name": "Деньги", "note": "40 зол."}, "Кольцо", {"name": "Стрелы", "qty": 12}])
        self.assertNotIn("loot", self.e._prop_at(5, 4))

    def test_npc_name_any_case(self):
        import re as _re
        self.e.run('npc "Карн Узда" icon=⛓')
        rx = self.p["npc"][0]["re"]
        self.assertEqual(_re.findall(rx, "видит Карна Узду"), ["Карна Узду"])

    def test_clock_fills(self):
        out = self.e.run('clock "Орден ищет" +1 max=3\nclock "Орден ищет" +5')
        self.assertIn("ЗАПОЛНЕНЫ", out[-1])
        self.assertEqual(self.p["clocks"], [{"name": "Орден ищет", "cur": 3, "max": 3}])
        self.e.run('clock "Орден ищет" del')
        self.assertEqual(self.p["clocks"], [])


class Plans(unittest.TestCase):
    def setUp(self):
        self.e = eb.Engine(eb.new_board(), json.loads(json.dumps(PARTY)))
        self.e.run('board plain 22x14 seed=5\nprop none rect A1-V14\nmove Алгебра E7\nadd them "Латник" hp=20 ac=16 at=F7')
        self.key = next(x["key"] for x in self.e.entities() if x["name"].startswith("Алгебра"))

    def test_leaving_melee_warns_and_disengage_does_not(self):
        pl = self.e.plan(self.key, 0, 6)
        self.assertEqual([o["n"] for o in pl["oa"]], ["Латник"])
        self.assertEqual(self.e.plan(self.key, 0, 6, disengage=True)["oa"], [])

    def test_dash_and_too_far(self):
        self.assertFalse(self.e.plan(self.key, 4, 0)["dash"])              # 6 клеток = 9 м — ровно скорость
        self.assertTrue(self.e.plan(self.key, 4, 13)["dash"])
        with self.assertRaises(eb.EngineError):
            self.e.plan(self.key, 21, 0)

    def test_cannot_walk_through_enemy_and_plan_applies(self):
        pl = self.e.plan(self.key, 6, 6)
        self.assertNotIn([5, 6], pl["path"])                                # сквозь латника не идёт
        lines = self.e.apply_plans()
        self.assertIn("E7 → G7", lines[0])
        self.assertEqual(self.e.pos(next(x for x in self.e.entities() if x["key"] == self.key)), (6, 6))
        self.assertEqual(self.e.b.get("plans"), None)


if __name__ == "__main__":
    unittest.main()
