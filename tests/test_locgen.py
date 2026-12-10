"""Карты локаций: детерминированность и базовая форма."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
from dndapp import locgen, worldgen


def test_locations_are_deterministic_and_complete(tmp_path):
    world = worldgen.generate(777, "small")
    places = locgen.places(world)
    assert places
    for place in places:
        a = locgen.generate(world, place)
        assert a == locgen.generate(world, place)
        assert a["buildings"], place["kind"]
        s = a["size"]
        for b in a["buildings"]:
            assert 0 <= b["x"] and b["x"] + b["w"] <= s and 0 <= b["y"] and b["y"] + b["h"] <= s
    ids = locgen.generate_all(str(tmp_path), world)
    assert len(ids) == len(places)
    cap = world["countries"][0]["capital"]
    saved = locgen.get(str(tmp_path), world, cap)
    assert saved["name"] == cap["name"] and any(b["type"] == "таверна" for b in saved["buildings"])
    assert locgen.nearest(world, cap["x"], cap["y"])["world_id"] == cap["world_id"]
