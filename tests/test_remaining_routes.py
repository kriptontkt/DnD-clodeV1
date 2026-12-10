"""API snapshots captured before moving the final branches of handle_api."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from unittest.mock import Mock, patch

from dndapp import game


FIXTURE = Path(__file__).with_name("turn_routes_snapshot.json")
LONG_NAME = "R" * (game.FORM_MAX + 1)
STEPS = {
    "join": [
        ("", "join", {"name": "New"}), ("", "join", {"name": "guest"}),
        ("", "join", {"name": "NewHost", "host_key": "HK"}),
        ("", "join", {"name": "Wrong", "host_key": "wrong"}),
        ("host", "join", {"host_key": "HK"}), ("", "join", {"name": "Host", "host_key": "HK"}),
        ("", "join", {"name": "Offline", "host_key": "HK"}), ("", "join", {}),
        ("", "join", {"name": "Other", "host_key": ["wrong"]}),
    ],
    "turn": [
        ("guest", "act", {}), ("guest", "act", {"text": "First action"}),
        ("other", "del", {"id": 1}), ("guest", "del", {"id": 1}),
        ("guest", "act", {"text": "Second action"}), ("other", "act", {"text": "Other action"}),
        ("guest", "say", {"text": "Collect chat"}), ("other", "roll", {"dice": "d20"}),
        ("host", "ready", {"on": True}), ("guest", "ready", {"on": True}),
        ("other", "ready", {"on": True}), ("guest", "ready", {"on": True}),
        ("guest", "act", {"text": "Blocked"}), ("other", "del", {"id": 3}),
        ("guest", "say", {"text": "GM chat"}), ("guest", "roll", {"dice": "d20"}),
        ("other", "roll", {"dice": "bad"}), ("host", "autogm_run", {"model": "opus"}),
    ],
    "reader": [
        ("guest", "reader", {"on": True}), ("host", "reader", {"on": True}),
        ("guest", "gm", {"text": "Denied"}), ("host", "gm", {}),
        ("host", "gm", {"text": "One\n\nTwo\n\nThree"}), ("guest", "reveal", {"mid": 1, "n": 2}),
        ("host", "reveal", {"mid": 1, "n": "bad"}), ("host", "reveal", {"mid": 1, "n": 2}),
        ("guest", "history", {"before": 10}), ("host", "history", {"before": 10}),
        ("host", "history", {}), ("host", "reveal", {"mid": 1, "n": -1}),
    ],
    "forms": [
        ("guest", "form_get", {}), ("guest", "form_save", {"data": {"name": "Hero"}}),
        ("guest", "form_save", {"data": {"name": LONG_NAME}}), ("guest", "form_get", {}),
        ("other", "form_get", {"pid": "g"}), ("invalid", "form_get", {}),
        ("invalid", "form_save", {"data": {"name": "Denied"}}), ("other", "form_save", {"data": []}),
    ],
    "fallback": [("host", "unknown", {}), ("guest", "unknown", {}), ("", "unknown", {})],
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def capture():
    result = {}
    for group, steps in STEPS.items():
        with tempfile.TemporaryDirectory() as root:
            web = str(Path(__file__).resolve().parents[1] / "web")
            game.configure(root, web)
            game.config.update(campaign="Synthetic", host_key="HK", llm_helpers=False, reader=False)
            game.load_campaign("Synthetic")
            game.players.update(
                guest={"id": "g", "name": "Guest", "char": "Hero"},
                other={"id": "o", "name": "Other", "char": "Other Hero"},
                host={"id": "h", "name": "Host", "host": True},
                offline={"id": "x", "name": "Offline", "host": True})
            events = []

            def emit(*args):
                events.append(copy.deepcopy(args))

            def launch(model, **kwargs):
                assert Path(game.TURN_FILE).is_file()
                emit("autogm", model, kwargs["round_number"])
                return True

            stub = Mock(side_effect=launch)
            try:
                with patch.multiple(game, send_all=emit, broadcast_state=lambda: emit("state"),
                                    online_tokens=lambda: ["host", "guest", "other"],
                                    notify_host=lambda text: emit("host", text)), \
                        patch.object(game.autogm, "start", stub), \
                        patch.object(game.time, "localtime", return_value=game.time.localtime(100)), \
                        patch.object(game.time, "time", return_value=100), \
                        patch.object(game.secrets, "token_urlsafe", side_effect=["new", "new-host", "wrong"]), \
                        patch.object(game.secrets, "token_hex", side_effect=["id1", "id2", "id3"]), \
                        patch.object(game.random, "SystemRandom", return_value=Mock(randint=lambda *_: 11)), game.lock:
                    rows = []
                    for token, path, data in steps:
                        events.clear()
                        try:
                            response = {"response": game.handle_api(path, dict(data, token=token))}
                        except game.ApiError as exc:
                            response = {"error": str(exc), "code": exc.code, "extra": exc.extra}
                        files = [Path(game.TURN_FILE), *Path(game.cdir()).glob("анкеты/*.md")]
                        rows.append({
                            "path": path, "token": token, "result": digest(response),
                            "state": digest(game.state), "players": digest(game.players),
                            "forms": digest(game.forms()), "events": digest(events),
                            "files": {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                                      for p in files if p.is_file()},
                        })
                    if group == "turn":
                        assert [c.args for c in stub.call_args_list] == [("opus",), ("opus",)]
                        assert "Second action" in Path(game.TURN_FILE).read_text(encoding="utf-8")
                    if group == "forms":
                        assert len(game.forms()["g"]["name"]) == game.FORM_MAX
                    result[group] = rows
            finally:
                game.shutdown()
    return result


def test_remaining_route_snapshot():
    assert capture() == json.loads(FIXTURE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(capture(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
