"""Compare administrative routes with their behavior before step 5c."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import copy
import hashlib
import json
from pathlib import Path
import tempfile
from unittest.mock import Mock, patch

from dndapp import game


FIXTURE = Path(__file__).with_name("admin_routes_snapshot.json")
COMMANDS = {
    "settings": {"mode": "manual", "api_key": "synthetic", "model": "Test",
                 "system": "Synthetic instructions", "campaign_text": "Synthetic campaign",
                 "campaign_folder": ""},
    "music": {"url": "https://youtu.be/dQw4w9WgXcQ"},
    "force": {},
    "autogm_run": {"model": "opus"},
    "retry": {},
    "campaign": {"name": "SecondSynthetic"},
    "kick": {"id": "g"},
    "reset": {},
}
HOST_STEPS = [
    ("retry", {}), ("autogm_run", {"model": "sonnet"}),
    ("settings", COMMANDS["settings"]),
    ("music", {"url": "invalid"}), ("music", COMMANDS["music"]), ("music", {"stop": True}),
    ("force", {}), ("force", {}),
    ("autogm_run", {"model": "invalid"}), ("autogm_run", COMMANDS["autogm_run"]),
    ("retry", {}), ("campaign", {}), ("campaign", COMMANDS["campaign"]),
    ("kick", {"id": "h"}), ("kick", COMMANDS["kick"]), ("reset", {}),
]


def capture():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        game.configure(temp, str(Path(__file__).resolve().parents[1] / "web"))
        game.config.update(host_key="HK", llm_helpers=False, autogm="button")
        game.load_campaign("Synthetic")
        game.players.update(guest={"id": "g", "name": "Guest", "char": "Hero"},
                            host={"id": "h", "name": "Host", "host": True})
        rows, events = [], []

        def emit(*args, **kwargs):
            events.append(copy.deepcopy([args, kwargs]))

        hub = Mock()
        hub.tokens.return_value = ["host", "guest"]
        hub.mark.side_effect = lambda *args: emit("mark", *args)
        hub.push.side_effect = lambda *args, **kwargs: emit("push", *args, **kwargs)
        real_strftime = game.time.strftime
        fixed_time = game.time.localtime(100)
        steps = [("guest", k, d) for k, d in COMMANDS.items()]
        steps += [("host", k, d) for k, d in HOST_STEPS]
        try:
            with patch.multiple(game, hub=hub, send_all=emit,
                                broadcast_state=lambda: emit("state"),
                                start_api_call=lambda: emit("start_api_call"),
                                local_ips=lambda: ["127.0.0.1"]), \
                    patch.object(game.autogm, "start", side_effect=lambda model, **_: emit("launch", model) or True), \
                    patch.object(game.autogm, "running", return_value=False), \
                    patch.object(game.time, "time", return_value=100), \
                    patch.object(game.time, "strftime", side_effect=lambda fmt, when=None: real_strftime(fmt, when or fixed_time)), \
                    game.lock:
                for token, path, data in steps:
                    events.clear()
                    try:
                        result = {"response": game.handle_api(path, dict(data, token=token))}
                    except game.ApiError as exc:
                        result = {"error": str(exc), "code": exc.code, "extra": exc.extra}
                    if token == "guest":
                        assert result == {"error": "Только для хоста", "code": 403, "extra": {}}
                        assert not events
                    files = [p for p in root.rglob("*") if p.is_file() and p.suffix in (".json", ".md")]
                    rows.append(copy.deepcopy({
                        "path": path, "token": token, **result, "events": events,
                        "state": game.state, "players": game.players, "config": game.config,
                        "files": {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
                    }))
        finally:
            game.shutdown()
    return json.loads(json.dumps(rows, ensure_ascii=False))


def test_admin_route_snapshot():
    assert capture() == json.loads(FIXTURE.read_text(encoding="utf-8"))


if __name__ == "__main__":
    FIXTURE.write_text(json.dumps(capture(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
