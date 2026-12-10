"""Snapshot the social API against a synthetic campaign and fixed clock."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import copy
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from dndapp import game


SNAPSHOT = Path(__file__).with_name("social_routes_snapshot.json")
STEPS = {
    "react": [("guest", {"id": 1, "emoji": "🔥"})] * 2 + [
        ("host", {"id": 99, "emoji": "🔥"}), ("guest", {})],
    "fun": [("guest", {"kind": "poke", "to": "h", "v": "hi"}),
            ("guest", {"kind": "sound"}), ("host", {"kind": "emoji"}), ("host", {})],
    "poll": [("guest", {"q": "Where?", "opts": ["", "East", "West"]}),
             ("host", {"q": "When?", "opts": ["Now", "Later"]}), ("guest", {})],
    "delpoll": [("other", {"id": 1}), ("host", {"id": 1}),
                ("guest", {"id": 2}), ("guest", {})],
    "vote": [("guest", {"id": 1, "opt": 0}), ("guest", {"id": 1, "opt": 1}),
             ("guest", {"id": 1, "opt": 1}), ("host", {"id": 3, "opt": 1}),
             ("host", {"id": 1, "opt": 2}), ("guest", {"id": 1}), ("guest", {})],
    "typing": [("guest", {}), ("host", {})],
    "notes": [("guest", {}), ("guest", {"text": "private"}),
              ("other", {}), ("host", {"text": "public", "kind": "shared", "base_version": 0}),
              ("guest", {"append": "pinned", "campaign": "Synthetic"}),
              ("guest", {"text": "stale", "kind": "shared", "base_version": 1}),
              ("guest", {"text": "", "base_version": "bad"}),
              ("guest", {"text": "", "campaign": "Old"}), ("guest", {})],
}


def capture():
    result = {}
    for route, steps in STEPS.items():
        with tempfile.TemporaryDirectory() as directory:
            notes = Path(directory) / "notes.json"
            state = game.new_state()
            state.update(next_id=4, messages=[
                {"id": 1, "kind": "poll", "opts": ["A", "B"], "pid": "g"},
                {"id": 2, "kind": "poll", "opts": ["C", "D"], "pid": "g"},
                {"id": 3, "kind": "gm", "text": "[[vote: A | B]]"},
            ])
            players = {
                "guest": {"id": "g", "name": "Guest", "char": "Hero"},
                "other": {"id": "o", "name": "Other"},
                "host": {"id": "h", "name": "Host", "host": True},
            }
            calls = []
            with patch.multiple(game, state=state, players=players, fun_last={},
                                config={"campaign": "Synthetic"},
                                cdir=lambda: directory,
                                send_all=lambda *args: calls.append(copy.deepcopy(args)),
                                save=lambda: calls.append(("save",)),
                                write_turn_file=lambda: calls.append(("write_turn_file",))), \
                    patch.object(game.time, "time", return_value=100):
                rows = []
                for token, data in [("invalid", {}), *steps]:
                    calls.clear()
                    with game.lock:
                        try:
                            row = {"response": game.handle_api(route, dict(data, token=token))}
                        except game.ApiError as exc:
                            row = {"error": str(exc), "code": exc.code, "extra": exc.extra}
                    row.update(messages=copy.deepcopy(state["messages"]), next_id=state["next_id"],
                               cooldown=dict(game.fun_last), calls=copy.deepcopy(calls),
                               notes=json.loads(notes.read_text(encoding="utf-8")) if notes.exists() else None)
                    rows.append(row)
                result[route] = rows
    return json.loads(json.dumps(result, ensure_ascii=False))


def test_social_route_snapshot():
    assert capture() == json.loads(SNAPSHOT.read_text(encoding="utf-8"))


if __name__ == "__main__":
    SNAPSHOT.write_text(json.dumps(capture(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
