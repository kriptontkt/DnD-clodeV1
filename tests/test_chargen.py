import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import random

import pytest

from dndapp import chargen


def test_roll_set_drops_lowest():
    rolls = chargen.roll_set(random.Random(1))
    assert len(rolls) == 6
    for r in rolls:
        assert r["total"] == sum(r["dice"]) - min(r["dice"]) and 3 <= r["total"] <= 18


def test_check_stats_array_and_roll():
    std = dict(zip(chargen.STATS, [8, 10, 12, 13, 14, 15]))
    assert chargen.check_stats(std, "array", None)["ХАР"] == 15
    with pytest.raises(ValueError):
        chargen.check_stats(dict(std, СИЛ=18), "array", None)
    rolls = [{"total": t, "dice": []} for t in (16, 12, 11, 9, 14, 7)]
    good = dict(zip(chargen.STATS, [16, 14, 12, 11, 9, 7]))
    assert chargen.check_stats(good, "roll", rolls)
    with pytest.raises(ValueError):
        chargen.check_stats(dict(good, СИЛ=17), "roll", rolls)


def test_build_member_hp_ac():
    stats = dict(zip(chargen.STATS, [15, 14, 13, 8, 12, 10]))   # ТЕЛ 13 → +1, ЛОВ 14 → +2
    m = chargen.build_member({"name": "Тест", "cls": "Варвар", "race": "орк", "stats": stats, "gear": "секира, щит"})
    assert m["bars"][0]["max"] == 13
    assert dict(m["sheet"]["kv"])["КД"] == "13"                   # 10 + ЛОВ 2 + ТЕЛ 1
    assert m["items"] == ["секира", "щит"]
    mage = chargen.build_member({"name": "М", "cls": "маг", "stats": stats})
    assert mage["bars"][0]["max"] == 7 and dict(mage["sheet"]["kv"])["КД"] == "12"


def test_class_resources_by_level():
    assert chargen.class_resource("Маг", 1) == ("Ячейки", 2, "blue")
    assert chargen.class_resource("волшебник", 12)[1] == 16
    assert chargen.class_resource("Варвар", 12)[:2] == ("Ярость", 5)
    assert chargen.class_resource("Паладин", 1) is None and chargen.class_resource("Паладин", 5)[1] == 6
    assert chargen.class_resource("плут", 10) is None
    assert chargen.class_resource("Колдун (Ведьмовской клинок)", 12)[1] == 3


def test_level_up_updates_auto_resource_not_gm_bar():
    from dndapp.engine import board as eb
    stats = dict(zip(chargen.STATS, [10, 14, 12, 16, 12, 10]))
    m = chargen.build_member({"name": "Тока", "cls": "Колдун", "stats": stats})
    gm = {"name": "Анал", "text": "Ур. 1 · крокодил · повелитель жизни", "bars": [
        {"label": "HP", "cur": 9, "max": 9}, {"label": "Жизненная сила", "cur": 30, "max": 30}]}
    party = {"members": [m, gm]}
    eb.Engine(eb.new_board(), party).run("level all 12")
    bars = {b["label"]: b for b in m["bars"]}
    assert bars["Ячейки (колдун)"]["max"] == 3 and m["text"].startswith("Ур. 12")
    assert [b["label"] for b in gm["bars"]] == ["HP", "Жизненная сила"]   # чужой ресурс мастера не тронут
