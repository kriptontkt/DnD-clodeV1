import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import json

import pytest

from dndapp.worldgen import generate
from dndapp.worldmap import project_generated


def test_generation_preferences_are_deterministic_and_material():
    default = generate(42, "small")
    presets = dict(countries=(6, 7), sea="archipelago", climate="cold", danger="high")
    islands = generate(42, "small", **presets)
    assert islands == generate(42, "small", **presets)
    assert islands["parameters"] == dict(presets, countries=[6, 7])
    assert 6 <= len(islands["countries"]) <= 7
    assert islands["cells"] != default["cells"]
    wet = generate(42, "small", sea="water")
    dry = generate(42, "small", sea="land")
    assert sum(c[1] == "sea" for c in wet["cells"]) > sum(c[1] == "sea" for c in dry["cells"])
    cold = generate(42, "small", climate="cold")
    assert sum(c[1] == "snow" for c in cold["cells"]) > sum(c[1] == "snow" for c in default["cells"])
    assert len(generate(42, "small", danger="high")["pois"]) > len(default["pois"])


@pytest.mark.parametrize("size", ["small", "medium", "large"])
def test_world_is_deterministic_and_connected(size):
    world = generate(42, size)
    encode = lambda value: json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    assert encode(world) == encode(generate(42, size))
    assert encode(world) != encode(generate(43, size))

    def cell(point):
        x, y = point
        return world["cells"][y * world["width"] + x]

    def position(place):
        return place["x"], place["y"]

    assert 5 <= len(world["countries"]) <= 12
    roads = {(tuple(path[0]), tuple(path[-1])) for path in world["roads"]}
    for c in world["countries"]:
        assert 2 <= len(c["cities"]) <= 6
        for town in [c["capital"], *c["cities"]]:
            assert cell(position(town))[1] not in ("sea", "lake")
            assert cell(position(town))[3] == c["id"]
        for town in c["cities"]:
            assert (position(c["capital"]), position(town)) in roads
        for relation in c["relations"]:
            other = world["countries"][relation["country"]]
            a, b = position(c["capital"]), position(other["capital"])
            assert (a, b) in roads or (b, a) in roads
    for path in world["roads"]:
        assert all(cell(point)[1] not in ("sea", "lake") for point in path)
        assert all(abs(x-a)+abs(y-b) == 1 for (x,y),(a,b) in zip(path,path[1:]))
    for river in world["rivers"]:
        assert cell(river["path"][0])[2] == "mountain"
        assert cell(river["path"][-1])[1] in ("sea", "lake")
        assert all(cell(a)[0] > cell(b)[0] for a, b in zip(river["path"],river["path"][1:]))
    names = [item["name"] for c in world["countries"] for item in (c,c["capital"],*c["cities"])]
    names += [item["name"] for key in ("rivers","lakes","mountains","seas","pois") for item in world[key]]
    assert len(names) == len(set(names))
    guest = project_generated(world, None)
    assert "seed" not in guest
    assert guest["discovered"] == [0]
    assert [c["id"] for c in guest["countries"]] == [0]
    assert {c[3] for c in guest["cells"] if c} <= {None, 0}
    assert None in guest["cells"]
def test_country_name_endings_are_unique_and_cultures_disjoint():
    from dndapp.worldgen import CULTURES

    vocabulary = [part for _, stems, endings in CULTURES for part in (*stems, *endings)]
    assert len(vocabulary) == len(set(vocabulary))
    for seed in range(1, 6):
        world = generate(seed, "small", countries=(12, 12))
        assert world["schema"] == 2
        endings = [c["name_ending"] for c in world["countries"]]
        assert len(endings) == len(set(endings))
        assert all(c["name"].casefold().endswith(c["name_ending"]) for c in world["countries"])
