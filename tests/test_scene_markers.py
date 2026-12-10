import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from dndapp import game
from dndapp.engine import board as eboard
from dndapp import sidekick


class SceneMarkers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="scene-markers-")
        camp = os.path.join(self.tmp, "campaigns", "Synthetic")
        os.makedirs(camp)
        with open(os.path.join(self.tmp, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Synthetic", "host_key": "test", "llm_helpers": False}, f)
        game.configure(self.tmp, os.path.join(os.path.dirname(os.path.dirname(__file__)), "web"))
        game.load_campaign("Synthetic")
        self.party = {"title": "~12:00 · Синтетическое место", "scene": "plain",
                      "place": "Учебная площадь", "members": []}
        game.write_json(os.path.join(camp, "party.json"), self.party)
        game.store.put("Synthetic", "board", eboard.new_board())
        game.store.put("Synthetic", "board_stage", None)
        game.store.put("Synthetic", "party_stage", None)
        game.state.update(phase="gm", round=2, pending_turn="Синтетический ход")
        self.no_helpers = patch.object(sidekick, "summarize_later")
        self.no_helpers.start()
        self.addCleanup(self.no_helpers.stop)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        try:
            game.shutdown()
        finally:
            import shutil
            shutil.rmtree(self.tmp, ignore_errors=True)

    def test_header_markers_update_party_and_create_map_before_add(self):
        raw = ('<!-- dnd-reply campaign="Synthetic" round="2" time=ночь scene=forest '
               'place="Синтетический лес" combat=start -->\nОтвет.\n'
               '<!--engine\nplace "Другая площадка" scene=plain title="~21:30"\n'
               'add them "Учебный противник" hp=9 ac=12\n-->')
        body, attrs, error = game.check_reply(raw)
        self.assertIsNone(error)
        self.assertEqual(attrs["time"], "ночь")
        self.assertEqual(attrs["place"], "Синтетический лес")
        game.publish_reply(body, attrs=attrs)
        party = game.load_party()
        self.assertIn("~23:00", party["title"])
        self.assertEqual((party["scene"], party["place"]), ("forest", "Синтетический лес"))
        board = game.store.get("Synthetic", "board")
        self.assertTrue(board["on"])
        self.assertEqual(board["biome"], "forest")
        self.assertEqual([u["name"] for u in board["units"].values()], ["Учебный противник"])
        self.assertEqual(game.store.get("Synthetic", "scene_markers")["combat"], "start")

    def test_old_reply_without_markers_keeps_scene_and_board(self):
        before = game.load_party()
        board = eboard.new_board()
        game.store.put("Synthetic", "board", board)
        body, attrs, error = game.check_reply(game.reply_header() + "\nОбычный ответ.")
        self.assertIsNone(error)
        self.assertNotIn("time", attrs)
        game.publish_reply(body, attrs=attrs)
        self.assertEqual(game.load_party(), before)
        self.assertEqual(game.store.get("Synthetic", "board"), board)

    def test_engine_time_change_resets_reminder_counter(self):
        game.publish_reply("Обычный ответ.", attrs={})
        markers = game.store.get("Synthetic", "scene_markers")
        self.assertEqual(markers["unchanged_turns"], 1)
        game.state.update(phase="gm", round=3, pending_turn="Синтетический ход")
        game.publish_reply('Ответ со сменой времени.\n<!--engine\nplace title="~14:00"\n-->', attrs={})
        markers = game.store.get("Synthetic", "scene_markers")
        self.assertEqual(markers["time"], "~14:00")
        self.assertEqual(markers["unchanged_turns"], 0)

    def test_turn_hints_follow_threshold_and_missing_board(self):
        game.config["scene_time_reminder_turns"] = 5
        game.store.put("Synthetic", "scene_markers", {"unchanged_turns": 5, "combat": "on"})
        game.state.update(phase="gm")
        self.assertTrue(game.write_turn_file())
        with open(game.TURN_FILE, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("Сцена сейчас: время", text)
        self.assertIn("⚠ Бой без поля", text)
        self.assertIn("⏱ Время не менялось 5 ходов", text)

    def test_generated_master_guide_documents_marker_protocol(self):
        game.write_guide()
        with open(game.GUIDE_FILE, encoding="utf-8") as f:
            guide = f.read()
        self.assertIn("Метку combat=start|on|end ставь всегда", guide)
        self.assertIn("time=~ЧЧ:ММ", guide)


if __name__ == "__main__":
    unittest.main()
