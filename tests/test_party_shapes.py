import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import unittest

from dndapp.engine.board import Engine, new_board, _kv


class PartyShapeTolerance(unittest.TestCase):
    def test_kv_accepted_shapes_and_malformed_records(self):
        variants = [
            [["КД", "15"]],
            [["КД", "15", "лишнее"]],
            [{"k": "КД", "v": "15"}],
            [{"name": "КД", "value": "15"}],
            [{"КД": "15"}],
            {"КД": "15"},
            {"k": "КД", "v": "15"},
            {"name": "КД", "value": "15"},
        ]
        for kv in variants:
            with self.subTest(shape=type(kv).__name__):
                self.assertEqual(_kv({"sheet": {"kv": kv}}, "КД"), "15")
        self.assertIsNone(_kv({"sheet": {"kv": [["КД"], None, {"bad": 1}]}}, "КД"))

    def test_malformed_party_records_do_not_break_entities_or_public(self):
        party = {"members": [
            {"name": "HeroA", "sheet": {"kv": [["КД"], ["Скорость", "9", "extra"], None,
                                                   {"k": "Инициатива", "v": "+2"},
                                                   {"name": "Ловкость", "value": "14"},
                                                   {"ключ": "Сила", "value": "12"}]},
             "bars": [None, {"label": "HP", "cur": 8, "max": 10}],
             "items": [None, {"name": "Пайки"}], "cond": ["bad"]},
            None,
        ]}
        eng = Engine(new_board(), party)
        entities = eng.entities()
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0]["ac"], 10)  # malformed pair skipped
        self.assertEqual(entities[0]["speed"], 9)
        self.assertEqual(entities[0]["hp"], 8)
        self.assertEqual(entities[0]["cond"], {})
        self.assertEqual(eng.public()["ents"][0]["name"], "HeroA")


if __name__ == "__main__":
    unittest.main()
