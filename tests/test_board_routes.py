"""Behavior snapshot captured before extracting the board API routes."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import copy
import json
from pathlib import Path
import random
import tempfile
from unittest.mock import patch

from dndapp import game
from dndapp.engine import dice
from dndapp.store import Store


SNAPSHOT = Path(__file__).with_name("board_routes_snapshot.json")
OWN, OTHER = "h:HeroA", "h:HeroB"
STEPS = {
    "board": [("guest", {}), ("host", {})],
    "tok": [("guest", {"key": OWN, "x": 3, "y": 4}),
            ("guest", {"key": OTHER, "x": 3, "y": 6}),
            ("host", {"key": OTHER, "x": 3, "y": 6}),
            ("guest", {"key": OWN, "x": "bad"})],
    "use": [("guest", {"act": "open", "x": 3, "y": 3}),
            ("guest", {"act": "pick", "x": 4, "y": 3, "res": {"ok": True, "pins": 3}}),
            ("guest", {"act": "force", "x": 4, "y": 3}),
            ("guest", {"act": "search", "x": 4, "y": 4}),
            ("guest", {"act": "search", "x": 4, "y": 4}),
            ("guest", {"act": "open", "x": 11, "y": 9}), ("host", {})],
    "plan": [("guest", {"key": OWN, "x": 2, "y": 4}),
             ("guest", {"key": OTHER, "x": 2, "y": 6}),
             ("host", {"key": OTHER, "x": 2, "y": 6}),
             ("guest", {"key": OWN, "clear": True})],
    # mark uses the caller's identity, even when the payload supplies another hero.
    "mark": [("guest", {"key": OWN, "x": 4, "y": 4}),
             ("guest", {"key": OTHER, "kind": "circle", "x": 5, "y": 5, "r": 99}),
             ("host", {"key": OTHER, "x": 7, "y": 7}),
             ("guest", {"key": OTHER, "clear": True}), ("guest", {})],
    "skin": [("guest", {}), ("guest", {"set": {"color": "missing"}}), ("host", {})],
    "engine": [("guest", {"cmd": "hp Enemy -1"}),
               ("host", {"cmd": "atk HeroA Enemy +30 2d6+3"}),
               ("host", {"cmd": "hp Enemy -2", "stage": True}),
               ("host", {"cmd": "unknown"})],
    "stage": [("guest", {}), ("guest", {"drop": True}),
              ("host", {}), ("host", {"drop": True}), ("host", {})],
}


def capture():
    result = {}
    for route, steps in STEPS.items():
        with tempfile.TemporaryDirectory() as directory:
            store = Store(str(Path(directory) / "synthetic.sqlite3"))
            party = {"members": [{"name": n, "bars": [{"label": "HP", "cur": 30, "max": 30}],
                                   "text": "КД 14"} for n in ("HeroA", "HeroB")]}
            party_path = Path(directory) / "party.json"
            party_path.write_text(json.dumps(party), encoding="utf-8")
            state = game.new_state()
            state.update(ready=["guest"], reveal={"mid": 99, "n": 1})
            players = {"guest": {"id": "g", "name": "Guest", "char": "HeroA"},
                       "host": {"id": "h", "name": "Host", "host": True}}
            calls = []

            def event(*args):
                calls.append(copy.deepcopy(args))

            def broadcast():
                event("state", copy.deepcopy(state))

            try:
                with patch.multiple(game, store=store, state=state, players=players,
                                    config={"campaign": "Synthetic"}, world_root=lambda: directory,
                                    world_map_data=lambda: None, _party_seen={},
                                    send_all=event, broadcast_state=broadcast,
                                    save=lambda: event("save"),
                                    write_turn_file=lambda: event("write_turn_file")), \
                        patch.object(game.time, "time", return_value=100), \
                        patch.object(dice, "RNG", random.Random(7)), game.lock:
                    game.run_engine_text(
                        "board plain 12x10 seed=4\nprop none rect A1-L10\n"
                        "move HeroA D5\nmove HeroB D7\nadd them Enemy hp=30 ac=16 at=H5\n"
                        "prop сундук D4 lock=0\nprop сундук E4 lock=2\nprop телега E5")
                    if route == "stage":
                        game.run_engine_text("hp Enemy -9", staged=True)
                    rows = []
                    for token, data in [("missing", {}), *steps]:
                        calls.clear()
                        try:
                            row = {"response": game.handle_api(route, dict(data, token=token))}
                        except game.ApiError as exc:
                            row = {"error": str(exc), "code": exc.code, "extra": exc.extra}
                        row.update(state=copy.deepcopy(state), calls=copy.deepcopy(calls),
                                   store={key: store.get("Synthetic", key) for key in (
                                       "board", "board_stage", "party_stage", "skins", "public_rolls")})
                        rows.append(row)
                    result[route] = rows
            finally:
                store.close()
    return json.loads(json.dumps(result, ensure_ascii=False))


def test_board_route_snapshot():
    result = capture()
    assert result == json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    enemy = next(e for e in result["board"][1]["response"]["ents"] if e["name"] == "Enemy")
    assert "hp" not in enemy and "ac" not in enemy
    assert "HP 30" in "\n".join(result["engine"][2]["response"]["out"])
    for row in result["use"][1:5]:
        assert row["response"]["ok"]


if __name__ == "__main__":
    snapshot = capture()
    SNAPSHOT.write_text("{\n" + ",\n".join(
        json.dumps(key) + ": " + json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        for key, rows in snapshot.items()) + "\n}\n", encoding="utf-8")
