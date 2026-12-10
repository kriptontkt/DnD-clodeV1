"""📜 «Что мы знаем»: только опубликованное, поиск с родственными словами, без секретов."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dndapp import lore  # noqa: E402

MSGS = [
    {"id": 1, "kind": "gm", "round": 10, "text": "Вы оставили матушку Игоряна в Сером Броде, в доме у мельника Тиса. Она плачет, но цела."},
    {"id": 2, "kind": "turn", "round": 11, "text": "ХОД 11: где моя мать?"},
    {"id": 3, "kind": "gm", "round": 12, "text": "Дорога уходит к перевалу. Волки воют где-то в долине, и туман ползёт по камням.\n<!--engine\nnpc Тайный card=\"СЕКРЕТ\"\n-->"},
    {"id": 4, "kind": "gm", "round": 30, "text": "Гонец приносит весть: мать Игоряна перевезли в храм Светлой Реки, подальше от войны."},
]
PARTY = {"place": "Перевал", "npc": [{"n": "Тис", "d": "мельник из Серого Брода", "card": "СЕКРЕТНАЯ карточка"}]}


class FakeChat:
    def __init__(self):
        self.msgs = None

    def __call__(self, msgs, **kw):
        self.msgs = msgs
        return "Ответ [Ход 30]", 7, "fake"


class Lore(unittest.TestCase):
    def test_finds_mother_both_forms_in_order(self):
        lore.build(("t", 1), lore.collect(MSGS, PARTY, []))
        f = lore.search("Где мать?")
        self.assertEqual([x["label"] for x in f], ["Ход 10", "Ход 30"])     # «матушку» тоже нашёл, порядок событий

    def test_only_published_no_secrets(self):
        src = lore.collect(MSGS, PARTY, [{"ch": "Глава 1", "items": [{"d": "1 день", "t": "Вышли из Брода", "r": 5}]}])
        joined = " ".join(t for _l, _o, t in src)
        self.assertNotIn("ХОД 11", joined)          # заявки игроков — не источник
        self.assertNotIn("СЕКРЕТ", joined)          # ни блок движка, ни карточки NPC
        self.assertIn("Вышли из Брода", joined)
        self.assertIn("мельник", joined)

    def test_ask_prompt_and_no_hit(self):
        fc = FakeChat()
        r = lore.ask("где мать игоряна", MSGS, PARTY, [], ("t", 2), chat=fc)
        self.assertEqual(r["answer"], "Ответ [Ход 30]")
        self.assertIn("храм Светлой Реки", fc.msgs[1]["content"])
        r = lore.ask("кто такой Абырвалг", MSGS, PARTY, [], ("t", 2), chat=FakeChat())
        self.assertIn("не нашёл", r["answer"])


class PlaceCommand(unittest.TestCase):
    def test_place_sets_and_merges(self):
        from dndapp.engine import board as eb
        from dndapp import game
        eng = eb.Engine(eb.new_board(), {"place": "Старое", "scene": "shore", "title": "т"})
        eng.run('place "Лагерь · Лес" scene=forest title="День 18 · вечер"')
        out = game._merge_party({"place": "Старое", "scene": "shore", "title": "т", "members": []}, eng.party)
        self.assertEqual((out["place"], out["scene"], out["title"]), ("Лагерь · Лес", "forest", "День 18 · вечер"))
        with self.assertRaises(eb.EngineError):
            eng.run("place X scene=луна")


class JournalReminder(unittest.TestCase):
    def test_reminds_after_stale_rounds(self):
        import json
        import tempfile
        from unittest.mock import Mock, patch
        from dndapp import game
        tmp = tempfile.mkdtemp()
        os.makedirs(os.path.join(tmp, "campaigns", "Т"))
        with open(os.path.join(tmp, "config.json"), "w", encoding="utf-8") as f:
            json.dump({"campaign": "Т", "host_key": "k"}, f)
        game.configure(tmp, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web"))
        self.addCleanup(game.store.close)
        game.load_campaign("Т")
        p = patch.object(game, "notify_host", Mock()); p.start(); self.addCleanup(p.stop)
        jf = os.path.join(game.world_root(), "journal.json")
        with open(jf, "w", encoding="utf-8") as f:
            json.dump({"quests": []}, f)
        game.state["round"] = 10
        self.assertEqual(game.journal_lines(), [])
        game.state["round"] = 15
        self.assertIn("не обновлялся 5 ходов", game.journal_lines()[0])
        os.utime(jf, (1, 1))                             # мастер поправил журнал
        self.assertEqual(game.journal_lines(), [])
