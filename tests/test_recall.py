"""Подсказки мастеру из записей мира и выжимка истории.
Run: python -m unittest discover -s tests -v"""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dndapp import game as app, recall  # noqa: E402

HIDDEN = """СКРЫТОЕ ВЕДУЩЕГО

Йенна — дочь Тигра. Слово-ключ «уздечка» действует только из уст печатника ближе 10 м.
Магистр это знает и держит слово в тайне даже от Остапа.

Корабль Ордена стоит у мыса. На борту тридцать латников, два старших печатника и свинцовый гроб.
Капитан — Вигго, трус, сдастся при первой крови.

Рысья Падь: вождь Ирр-Тава, суровая, честная. Должна отряду за спасение Ушки.
""" + "\n\n".join(f"Пустой абзац про погоду номер {i}, ничего важного здесь нет вообще." for i in range(30))


class Recall(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "99_ВЕДУЩИЙ"))
        with open(os.path.join(self.d, "99_ВЕДУЩИЙ", "Скрытое_Ведущего.txt"), "w", encoding="utf-8") as f:
            f.write(HIDDEN)
        recall.INDEX.key = None

    def test_finds_paragraph_by_name_in_other_case(self):
        lines = recall.hints(self.d, [("— Алгебра: «Идём к Ирр-Таве в Рысью Падь»", 2)])
        text = "\n".join(lines)
        self.assertIn("Ушки", text)
        self.assertNotIn("Вигго", text)

    def test_heroes_are_skipped_and_nothing_found_means_no_section(self):
        self.assertEqual(recall.hints(self.d, [("Алгебра Пацци отдыхает", 2)], skip=["Алгебра Пацци"]), [])

    def test_stem_matches_cases(self):
        self.assertEqual(recall.stem("Йенна"), recall.stem("Йенну"))
        self.assertEqual(recall.stem("Магистр"), recall.stem("Магистру"))


class Squeeze(unittest.TestCase):
    def test_gm_reply_keeps_end(self):
        text = "Начало сцены. " + "середина " * 300 + "Финал: отряд у ворот."
        s = app.squeeze(text, ends=(40, 60))
        self.assertTrue(s.startswith("Начало сцены."))
        self.assertTrue(s.endswith("отряд у ворот."))
        self.assertLess(len(s), 140)


if __name__ == "__main__":
    unittest.main()


class Skins(unittest.TestCase):
    PARTY = {"members": [{"name": "Алгебра Пацци", "text": "Ур. 5 · КД 14"}, {"name": "Игорян Килька", "text": "Ур. 2"}],
             "achievements": [{"icon": "💀", "t": "Право Когтя", "who": "Алгебра"},
                              {"icon": "🔥", "t": "Поджог", "who": "Алгебра и Игорян"}]}

    def test_level_and_achievements_unlock(self):
        from dndapp import skins
        o = skins.options(self.PARTY, "Алгебра Пацци")
        self.assertEqual((o["level"], o["ach"]), (5, 2))
        opened = {c: {x["id"] for x in l if x["open"]} for c, l in o["cats"].items()}
        self.assertIn("runes", opened["frame"])          # ур. 5
        self.assertIn("thorns", opened["frame"])         # 2 ачивки
        self.assertNotIn("crown", opened["frame"])       # ур. 7
        self.assertEqual(opened["emblem"], {"", "💀", "🔥"})
        self.assertEqual(skins.options(self.PARTY, "Игорян Килька")["ach"], 1)

    def test_locked_choice_falls_back(self):
        from dndapp import skins
        v = skins.valid(self.PARTY, "Игорян Килька", {"color": "gold", "frame": "plain", "emblem": "💀"})
        self.assertEqual((v["color"], v["emblem"]), ("blue", ""))


class WorldMap(unittest.TestCase):
    HTML = """<html><script>
const D = {"geo": {"km": 0.5}, "pois": [{"id": "lynx", "n": "Рысья Падь", "x": 100, "y": 200},
           {"id": "ford", "n": "Брод", "x": 140, "y": 230}], "party": {"x": 10, "y": 20, "place": "Старт", "trail": []}};
addEventListener('message', e => { if (e.data.type === 'dnd-party') {} });
</script></html>"""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "03_МИР"))
        with open(os.path.join(self.d, "03_МИР", "Карта_мира.html"), "w", encoding="utf-8") as f:
            f.write(self.HTML)

    def test_places_and_travel(self):
        from dndapp import worldmap
        from dndapp.engine import board as eb
        w = worldmap.load(worldmap.find_map(self.d))
        self.assertEqual([p["n"] for p in w["places"]], ["Рысья Падь", "Брод"])
        self.assertEqual(worldmap.find_place(w["places"], "рысью падь")["id"], "lynx")
        party = {"members": []}
        e = eb.Engine(eb.new_board(), party)
        e.world = w
        out = e.run('travel "Рысья Падь" via="Брод" when="день 2"')
        self.assertEqual(party["map"]["trail"], [[10, 20], [140, 230], [100, 200]])
        self.assertEqual((party["map"]["place"], party["map"]["when"]), ("Рысья Падь", "день 2"))
        self.assertIn("км", out[0])
        with self.assertRaises(eb.EngineError):
            e.run('travel "Луна"')
