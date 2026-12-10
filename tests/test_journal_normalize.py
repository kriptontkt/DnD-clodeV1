import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
from copy import deepcopy

import pytest

from dndapp.journal import normalize_journal


@pytest.mark.parametrize("raw,mapped,extras", [
    ({"title": "Synthetic", "party": "Party", "when": "Day 1", "heroes": [{"items": ["Torch"]}],
      "quests": [{"t": "Task"}], "done": [["Task", "Day 1", "Done"]], "tails": [["?", "Task", "Open"]],
      "codex": [{"title": "Index"}], "banner": {"title": "Banner"}},
     {}, {"banner"}),
    ({"today": "Day 2", "when": "Day 1", "heroes": [{"gear": ["Rope"]}], "quests": [{"t": "Task"}],
      "doneQuests": [{"t": "Old task"}], "regions": [{"n": "Region", "fame": 3, "want": 2, "why": "Note"}],
      "clues": [{"id": "a", "d": "Clue"}, {"id": "b", "d": "Other"}], "links": [{"from": "a", "to": "b"}],
      "posters": [], "lawRumors": [], "laws": [], "people": [], "beasts": [], "demigods": [],
      "mighty": [], "moon": {}, "scars": [], "combos": []},
     {"doneQuests": "done", "regions": "realms"}, {"today", "links", "posters", "lawRumors", "laws",
       "people", "beasts", "demigods", "mighty", "moon", "scars", "combos"}),
    ({"today": "Day 3", "heroes": [{"items": []}], "factions": [{"name": "Faction", "rel": 1}],
      "realms": [{"name": "Region", "wanted": 4}], "clues": [{"id": "a", "text": "Clue", "links": ["b"]}],
      "rules": [{"title": "Rule"}], "future": {"data": True}},
     {"today": "when"}, {"rules", "future"}),
])
def test_normalize_three_schemas(raw, mapped, extras):
    before = deepcopy(raw)
    public = normalize_journal(raw)
    assert raw == before
    assert set(public["extras"]) == extras
    for key in raw:
        if key in extras:
            assert public["extras"][key] == raw[key]
        else:
            assert mapped.get(key, key) in public
    if "regions" in raw:
        assert public["realms"][0] == dict(raw["regions"][0], name="Region", wanted=2, note="Note")
        assert public["heroes"][0]["items"] == ["Rope"]
        assert public["clues"][0]["text"] == "Clue"
        assert public["clues"][0]["links"] == ["b"]
        assert public["clues"][1]["links"] == ["a"]
