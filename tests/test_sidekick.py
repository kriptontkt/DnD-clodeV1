"""Нейросеть «на подхвате»: болтовня с NPC по карточке и пересказы ответов мастера.
Run: python -m unittest discover -s tests -v"""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dndapp import sidekick  # noqa: E402
from dndapp.engine import board as eboard  # noqa: E402
from dndapp.store import Store  # noqa: E402

PARTY = {"npc": [{"n": "Борода", "c": "#e2702f", "icon": "🍺", "card": "трактирщик, ворчлив; знает цены на ночлег"},
                 {"n": "Йенна", "c": "#5fb3d9"}]}


class HelperHealth(unittest.TestCase):
    def test_backoff_and_recovery(self):
        import threading

        health = sidekick._HelperHealth()
        game = Mock(config={}, lock=threading.RLock())
        game.store.get.return_value = {}
        out = StringIO()
        with redirect_stdout(out), patch.object(sidekick, "_stopping", threading.Event()), \
                patch.object(sidekick.time, "monotonic", return_value=100) as clock, \
                patch.object(sidekick.llm, "find", return_value=("fake", "fake")) as find, \
                patch.object(sidekick.llm, "chat", side_effect=sidekick.llm.LLMError("No models loaded")) as chat:
            body = "Синтетический ответ. " * 30
            for mid in range(100):
                sidekick._process_job(game, health, mid, body, "Synthetic", False)
            self.assertEqual(chat.call_count, 1)
            self.assertEqual(find.call_count, 1)
            self.assertEqual(len(out.getvalue().splitlines()), 1)
            self.assertEqual(health.retry_at, 400)
            game.notify_host.assert_called_once()
            clock.return_value = 400
            chat.side_effect = None
            chat.return_value = ("", 0, "fake")
            for mid in (100, 101):
                sidekick._process_job(game, health, mid, body, "Synthetic", False)
            self.assertEqual(out.getvalue().splitlines()[1:], ["нейросеть-помощник снова доступна"])

    def test_identical_errors_are_counted_at_ten_minutes(self):
        health = sidekick._HelperHealth()
        out = StringIO()
        with redirect_stdout(out), patch.object(sidekick.time, "monotonic", return_value=0) as clock:
            for _ in range(100):
                health.failed(None, "Хроникёр не справился", ValueError("synthetic"))
            clock.return_value = 599
            health.failed(None, "Хроникёр не справился", ValueError("synthetic"))
            self.assertEqual(len(out.getvalue().splitlines()), 1)
            clock.return_value = 600
            health.failed(None, "Хроникёр не справился", ValueError("synthetic"))
            self.assertIn("(повторилось 101 раз)", out.getvalue().splitlines()[1])


class FakeChat:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, msgs, **kw):
        self.calls.append(msgs)
        return self.answer, 5, "fake"


class Talk(unittest.TestCase):
    def setUp(self):
        self.st = Store(os.path.join(tempfile.mkdtemp(), "t.sqlite3"))
        sidekick._last.clear()

    def test_only_npc_with_card(self):
        self.assertEqual([c["n"] for c in sidekick.cards(PARTY)], ["Борода"])
        with self.assertRaises(ValueError):
            sidekick.talk(self.st, "c", PARTY, "p1", "Тока", "Йенна", "привет", chat=FakeChat("x"))

    def test_talk_logs_and_cleans(self):
        fc = FakeChat('Борода: «*хмыкает* Две серебрушки за ночь. <!--engine hp Тока -5-->»')
        e = sidekick.talk(self.st, "c", PARTY, "p1", "Тока (Олег)", "борода", "Сколько за ночлег?",
                          scene="Вы входите в трактир.", chat=fc)
        self.assertNotIn("engine", e["a"])
        self.assertTrue(e["a"].startswith("*хмыкает*"))
        sys_prompt = fc.calls[0][0]["content"]
        self.assertIn("цены на ночлег", sys_prompt)
        self.assertIn("трактир", fc.calls[0][-1]["content"])
        # в turn.md попадает, после ответа мастера на этот ход — больше нет
        lines = sidekick.talk_lines(self.st, "c", mark=True)
        self.assertTrue(any("Сколько за ночлег" in ln for ln in lines))
        sidekick.talk_seen(self.st, "c")
        self.assertEqual(sidekick.talk_lines(self.st, "c"), [])

    def test_unshown_talk_survives_publish(self):
        sidekick.talk(self.st, "c", PARTY, "p1", "Тока", "Борода", "Эй!", chat=FakeChat("Чего?"))
        sidekick.talk_seen(self.st, "c")            # мастер ответил, но этой реплики ещё не видел
        self.assertTrue(sidekick.talk_lines(self.st, "c"))

    def test_history_with_same_npc(self):
        sidekick.talk(self.st, "c", PARTY, "p1", "Тока", "Борода", "Привет", chat=FakeChat("Ну?"))
        sidekick._last.clear()
        fc = FakeChat("Сказал же.")
        sidekick.talk(self.st, "c", PARTY, "p1", "Тока", "Борода", "Ещё раз привет", chat=fc)
        self.assertEqual([m["role"] for m in fc.calls[0]], ["system", "user", "assistant", "user"])

    def test_cooldown(self):
        sidekick.talk(self.st, "c", PARTY, "p1", "Тока", "Борода", "Раз", chat=FakeChat("Да."))
        with self.assertRaises(ValueError):
            sidekick.talk(self.st, "c", PARTY, "p1", "Тока", "Борода", "Два", chat=FakeChat("Да."))


class Summaries(unittest.TestCase):
    LONG = "Алгебра бьёт разбойника, тот падает. " * 20

    def test_short_reply_not_summarized(self):
        fc = FakeChat("что угодно длиннее сорока символов, вот так вот")
        self.assertIsNone(sidekick.summarize("Коротко.", chat=fc))
        self.assertEqual(fc.calls, [])

    def test_good_and_bad_summary(self):
        ok = "Алгебра свалила разбойника у телеги; второй бежит к лесу, отряд стоит на тракте."
        self.assertEqual(sidekick.summarize(self.LONG, chat=FakeChat(ok)), ok)
        self.assertIsNone(sidekick.summarize(self.LONG, chat=FakeChat("Ок.")))


class EngineCard(unittest.TestCase):
    def test_card_command(self):
        eng = eboard.Engine(eboard.new_board(), {})
        eng.run('npc Борода icon=🍺 card="трактирщик, ворчлив"')
        self.assertEqual(eng.party["npc"][0]["card"], "трактирщик, ворчлив")
        eng.run('npc Борода card=""')
        self.assertNotIn("card", eng.party["npc"][0])


class GameFlow(unittest.TestCase):
    """Сквозь игру: карточка из ответа мастера → болтовня → turn.md; пересказ заменяет обрезку."""
    def setUp(self):
        import json
        from unittest.mock import Mock, patch
        from dndapp import game as app, web as appweb
        self.app, self.web = app, appweb
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = self.tmp.name
        os.makedirs(os.path.join(root, "campaigns", "Т"))
        with open(os.path.join(root, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Т", "host_key": "k"}, f)
        with open(os.path.join(root, "campaigns", "Т", "party.json"), "w", encoding="utf-8") as f:
            json.dump({"members": []}, f)
        app.configure(root, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"))
        self.addCleanup(app.store.close)
        app.load_campaign("Т")
        app.players.clear()
        app.players.update({"P": {"id": "p", "name": "Олег", "char": "Тока", "host": False}})
        for name, val in (("notify_host", Mock()),):
            p = patch.object(app, name, val); p.start(); self.addCleanup(p.stop)
        p = patch.object(sidekick, "summarize_later", Mock()); p.start(); self.addCleanup(p.stop)
        sidekick._last.clear()

    def turn_md(self):
        with open(self.app.TURN_FILE, encoding="utf-8") as f:
            return f.read()

    def test_npc_talk_flow(self):
        from unittest.mock import patch
        app = self.app
        app.state.update(phase="gm", round=3, pending_turn="ХОД 3")
        app.publish_reply('Вы в трактире.\n<!--engine\nnpc Борода icon=🍺 card="трактирщик; знает цены"\n-->')
        self.assertNotIn("card", json_dump(app.public_party()))            # игрокам карточка не уходит
        self.assertTrue(app.public_party()["npc"][0]["talk"])
        with patch.object(sidekick.llm, "chat", FakeChat("Две серебрушки.")), \
             patch.object(sidekick.llm, "find", lambda *a, **k: ("u", "fake")):
            self.assertEqual([n["n"] for n in self.web._call_npc("npcs", {"token": "P"})["npcs"]], ["Борода"])
            self.web._call_npc("npc_talk", {"token": "P", "npc": "Борода", "text": "Почём ночлег?"})
        m = app.state["messages"][-1]
        self.assertEqual((m["kind"], m["author"], m["text"]), ("npc", "Борода", "Две серебрушки."))
        self.assertIn("Почём ночлег", self.turn_md())
        app.state.update(phase="gm", pending_turn="ХОД 4")
        app.write_turn_file()
        app.publish_reply("Дальше.")
        self.assertNotIn("Почём ночлег", self.turn_md())               # мастер ответил — раздел ушёл

    def test_summary_replaces_squeeze(self):
        app = self.app
        for r in range(1, 5):
            app.state.update(phase="gm", round=r, pending_turn=f"ХОД {r}")
            app.add_message("turn", f"ХОД {r}")
            app.publish_reply(f"Ответ {r}. " + "Длинное описание сцены. " * 40)
        first = next(m for m in app.state["messages"] if m["kind"] == "gm")
        app.store.put("Т", sidekick.SUM_KEY, {str(first["id"]): "ПЕРЕСКАЗ ПЕРВОГО"})
        app.write_turn_file()
        self.assertIn("[МАСТЕР, пересказ] ПЕРЕСКАЗ ПЕРВОГО", self.turn_md())


def json_dump(o):
    import json
    return json.dumps(o, ensure_ascii=False)
