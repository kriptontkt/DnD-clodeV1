"""Журнал как данные (quest/clue/when) и хроникёр (Gemma): место сам, остальное черновиком."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dndapp import journal, sidekick  # noqa: E402
from dndapp.engine import board as eb  # noqa: E402

J = {"quests": [{"id": "q1", "t": "Держать небо", "tag": "Отложено", "giver": "Жрец", "steps": [["done", "Пришли"]]},
                {"id": "q2", "t": "Найти мать", "kind": "personal"}],
     "doneQuests": [["Старое", "кто-то", "сделано"]], "clues": []}


class Ops(unittest.TestCase):
    def run_ops(self, text):
        eng = eb.Engine(eb.new_board(), {})
        eng.run(text)
        data = json.loads(json.dumps(J))
        changed, out = journal.apply(data, eng.party["_journal_ops"])
        return data, out

    def test_done_moves_to_done_list(self):
        d, out = self.run_ops('quest "держать небо" done="луну толкнули"')
        self.assertEqual([q["t"] for q in d["quests"]], ["Найти мать"])
        self.assertEqual(d["doneQuests"][-1], ["Держать небо", "Жрец", "луну толкнули"])

    def test_new_step_tag_clue_when(self):
        d, _ = self.run_ops('quest "Сломать печать" new kind=main tag=Главное\nquest "Найти мать" step="Храм" state=now'
                            '\nquest мать tag="Срочно"\nclue "Ошейник" text="знак культа" src="Ход 118"\nwhen "День 19"')
        self.assertEqual(d["quests"][-1]["t"], "Сломать печать")
        mom = journal.find_quest(d, "Найти мать")
        self.assertEqual((mom["steps"], mom["tag"]), ([["now", "Храм"]], "Срочно"))
        self.assertEqual((d["clues"][0]["t"], d["clues"][0]["d"], d["when"]), ("Ошейник", "знак культа", "День 19"))

    def test_unknown_quest_reported(self):
        d, out = self.run_ops('quest "Абырвалг" done="x"')
        self.assertIn("нет; есть", out[0])
        self.assertEqual(len(d["quests"]), 2)

    def test_bad_state_rejected(self):
        with self.assertRaises(eb.EngineError):
            eb.Engine(eb.new_board(), {}).run('quest X step="a" state=почти')


class Chronicle(unittest.TestCase):
    CTX = {"place": "Устье", "scene": "shore", "quests": ["Держать небо [Отложено]"], "quests_raw": J["quests"],
           "items": {"Игорян Килька": ["Кольцо"], "Алгебра Пацци": []}}
    TEXT = "Отряд поднимается по тропе к храму на скале. " * 10

    def chat(self, answer):
        return lambda msgs, **kw: (answer, 5, "fake")

    def test_moves_and_drafts(self):
        ans = json.dumps({"moved": True, "place": "Храм на скале · Шаррах", "scene": "mountains",
                          "quests": [{"t": "Держать небо", "change": "done", "note": "луну толкнули"},
                                     {"t": "Выдуманное", "change": "done"},
                                     {"t": "Спасти пса", "change": "new", "note": "просил мальчишка"}],
                          "items": [{"who": "Игорян", "item": "Кольцо", "change": "-"},
                                    {"who": "Незнакомец", "item": "Меч", "change": "+"}],
                          "clues": [{"t": "Печать", "text": "трескается от луны"}]}, ensure_ascii=False)
        r = sidekick.chronicle(self.TEXT, self.CTX, chat=self.chat("Вот: " + ans))
        self.assertEqual(r["place"], ("Храм на скале · Шаррах", "mountains"))
        self.assertIn('quest "Держать небо" done="луну толкнули"', r["lines"])
        self.assertFalse(any("Выдуманное" in ln for ln in r["lines"]))        # нет такого задания — не done
        self.assertIn('quest "Спасти пса" new terms="просил мальчишка"', r["lines"])
        self.assertIn('item Игорян -"Кольцо"', r["lines"])
        self.assertFalse(any("Меч" in ln for ln in r["lines"]))               # не герой — мимо
        eng = eb.Engine(eb.new_board(), {})
        eng.run("\n".join(ln for ln in r["lines"] if ln.startswith(("quest", "clue"))))   # строки рабочие

    def test_not_moved_and_garbage(self):
        r = sidekick.chronicle(self.TEXT, self.CTX, chat=self.chat('{"moved": false, "place": "Где-то"}'))
        self.assertIsNone(r["place"])
        self.assertIsNone(sidekick.chronicle(self.TEXT, self.CTX, chat=self.chat("не знаю")))

    def test_turn_lines_only_for_last_reply(self):
        from dndapp.store import Store
        st = Store(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
        st.put("c", sidekick.CHRON_KEY, {"reply": 7, "lines": ['quest "X" done="y"'], "place": "Храм"})
        self.assertTrue(any("quest" in ln for ln in sidekick.chron_lines(st, "c", 7)))
        self.assertEqual(sidekick.chron_lines(st, "c", 8), [])


class JournalOnPublish(unittest.TestCase):
    def test_publish_applies_quest_to_journal_json(self):
        from dndapp import game as app
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "campaigns", "Т"))
        with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Т", "host_key": "k"}, f)
        app.configure(tmp, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"))
        self.addCleanup(app.store.close)
        app.load_campaign("Т")
        for name in ("notify_host",):
            p = patch.object(app, name, Mock()); p.start(); self.addCleanup(p.stop)
        p = patch.object(sidekick, "summarize_later", Mock()); p.start(); self.addCleanup(p.stop)
        journal.save(app.world_root(), json.loads(json.dumps(J)))
        app.state.update(phase="gm", round=5, pending_turn="ХОД 5")
        app.publish_reply('Луна сдвинулась.\n<!--engine\nquest "Держать небо" done="луну толкнули"\n-->')
        d = journal.load(app.world_root())
        self.assertEqual([q["t"] for q in d["quests"]], ["Найти мать"])
        self.assertNotIn("_journal_ops", app.load_party() or {})


class Money(unittest.TestCase):
    def eng(self, items):
        return eb.Engine(eb.new_board(), {"members": [{"name": "Алгебра Пацци", "bars": [], "items": items}]})

    def money(self, e):
        return next(i for i in e.party["members"][0]["items"] if isinstance(i, dict) and i.get("name") == "Деньги")["note"]

    def test_adds_to_existing_text_purse(self):
        e = self.eng([{"name": "Деньги", "note": "73 зол. 9 сер. 1 мед."}])
        e.run("money Алгебра +150")
        self.assertEqual(self.money(e), "223 зол. 9 сер. 1 мед.")
        e.run("money Алгебра -10 сер\nitem Алгебра -зм x3")
        self.assertEqual(self.money(e), "219 зол. 9 сер. 1 мед.")
        with self.assertRaises(eb.EngineError):
            e.run("money Алгебра -1000")

    def test_old_gold_qty_and_set(self):
        e = self.eng([{"name": "Золото", "qty": 40}])
        e.run("item Алгебра +золото x5")
        self.assertEqual(self.money(e), "45 зол.")
        e.run("money Алгебра =12")
        self.assertEqual(self.money(e), "12 зол.")


class Arena(unittest.TestCase):
    def test_board_arena(self):
        e = eb.Engine(eb.new_board(), {})
        e.run("board arena seed=3")
        b = e.b
        self.assertEqual((b["w"], b["h"], b["features"]), (26, 18, ["arena"]))
        kinds = {p["t"] for p in b["props"]}
        self.assertIn("pillar", kinds)
        self.assertIn("rack", kinds)
        self.assertNotIn("cactus", kinds)
        self.assertEqual(b["tiles"][0], "x")                         # трибуны по углам
        w = b["w"]
        self.assertEqual(b["tiles"][(b["h"] // 2) * w], "a")            # ворота слева на линии зоны расстановки
        e.run('add them "Гладиатор" x2 hp=30 ac=14\nadd us "Алгебра Пацци" hp=10 ac=12')   # расстановка работает


class ReplyBlockRobust(unittest.TestCase):
    def setUp(self):
        from dndapp import game as app
        self.app = app
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "campaigns", "Т"))
        with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Т", "host_key": "k"}, f)
        app.configure(tmp, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"))
        self.addCleanup(app.store.close)
        app.load_campaign("Т")
        self.host = Mock()
        p = patch.object(app, "notify_host", self.host); p.start(); self.addCleanup(p.stop)
        p = patch.object(sidekick, "summarize_later", Mock()); p.start(); self.addCleanup(p.stop)

    def test_bad_line_does_not_stop_rest_and_host_sees_no_text(self):
        app = self.app
        app.state.update(phase="gm", round=3, pending_turn="ХОД 3")
        app.publish_reply('А.\n\nБ.\n<!--engine\nplace "Ямы Тайны" scene=луна\nmove "Никто" B2\n'
                          'place "Ямы" scene=cave\nclock "Обряд" +1 max=30\n-->')
        p = app.load_party()
        self.assertEqual((p.get("place"), p.get("scene")), ("Ямы", "dungeon"))     # cave → подземелье
        self.assertEqual(p["clocks"][0]["name"], "Обряд")                         # после ошибок — выполнено
        said = " ".join(str(c.args[0]) for c in self.host.call_args_list)
        self.assertNotIn("Тайны", said)
        self.assertIn("2", said)
        app.state.update(phase="collect")
        app.write_turn_file()
        with open(app.TURN_FILE, encoding="utf-8") as f:
            self.assertIn("Ямы Тайны", f.read())                               # мастер видит, что не вышло

    def test_new_reply_closes_unfinished_reveal(self):
        app = self.app
        app.state.update(phase="gm", round=3, pending_turn="ХОД 3")
        app.publish_reply("Абзац 1.\n\nАбзац 2.\n\nАбзац 3.")
        first = app.state["reveal"]["mid"]
        sent = []
        with patch.object(app, "send_all", lambda ev, d=None: sent.append((ev, d))):
            app.publish_reply("(Поле поправлено.)")
        self.assertIn(("reveal", {"mid": first, "n": -1}), sent)
        self.assertIsNone(app.state.get("reveal"))


class TurnStartAfterPublish(ReplyBlockRobust):
    def test_distance_counts_from_new_position(self):
        app = self.app
        eng = app.engine()
        eng.run('board plain 22x14 seed=5\nprop none rect A1-V14\nadd us "Алгебра Пацци" hp=10 ac=12')
        eng.run("move Алгебра E7")
        eng._turn_start()
        app.commit_engine(eng)
        eng = app.engine()
        eng.plan("u:Алгебра Пацци" if "u:Алгебра Пацци" in eng.b["tokens"] else next(iter(eng.b["tokens"])), 9, 6)
        app.commit_engine(eng)
        app.state.update(phase="gm", round=4, pending_turn="ХОД 4")
        app.publish_reply("Дальше.")
        pub = app.engine().public()
        e = next(x for x in pub["ents"] if x["name"].startswith("Алгебра"))
        self.assertEqual(e["from"], e["pos"])                  # пройдено 0 — новый ход
        self.assertEqual(e["pos"], [9, 6])
