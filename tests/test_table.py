"""Synthetic table scenarios over HTTP/WS; no real campaigns or live LLM."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import asyncio
import contextlib
import json
from pathlib import Path
import random
import sys
import threading
import os
import tempfile
import unittest
from unittest.mock import patch

import aiohttp

from test_e2e import Client, ROOT, free_port
from dndapp import autogm, game, llm, web
from dndapp.engine import board, dice
from dndapp.hub import Hub
from dndapp.web import ServerThread
from tools import gm10


class Table(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        camp = self.root / "campaigns" / "SyntheticTable"
        camp.mkdir(parents=True)
        (self.root / "config.json").write_text(json.dumps({
            "campaign": "SyntheticTable", "host_key": "HK", "reader": False, "autogm": "off",
            "llm_helpers": False, "mode": "manual", "api_key": "", "model": "", "system": "",
        }), encoding="utf-8")
        (camp / "party.json").write_text(json.dumps({"members": [
            {"name": name, "bars": [{"label": "HP", "cur": 30, "max": 30}],
             "text": "КД 14"} for name in ("HeroA", "HeroB")
        ]}), encoding="utf-8")
        for target, name, value in (
            (web, "_call_books", {"answer": "SYNTH_BOOK"}),
            (web, "_call_npc", {"answer": "SYNTH_NPC"}),
            (game, "notify_host", None),
        ):
            mock = patch.object(target, name, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        guard = patch.object(llm, "chat", side_effect=AssertionError("Live LLM forbidden"))
        guard.start()
        self.addCleanup(guard.stop)
        hub = patch.object(game, "hub", Hub())
        hub.start()
        self.addCleanup(hub.stop)
        self.port = free_port()
        self._start()
        self.addCleanup(self._stop)
        self.addCleanup(game.shutdown)
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        self.clients = []
        self.addAsyncCleanup(self._close_clients)
        self.host = await self._client("Host", "", "HK")
        self.a = await self._client("PlayerA", "HeroA")
        self.b = await self._client("PlayerB", "HeroB")
        await self.ok(self.host, "engine", cmd=(
            'board plain 12x10 seed=4\nprop none rect A1-L10\n'
            'move HeroA C4\nmove HeroB C6\n'
            'add them EnemyA hp=30 ac=16 at=H4\nadd them EnemyB hp=30 ac=16 at=H6'))
        await self.barrier()
        for client in self.clients:
            client.events.clear()

    def _start(self):
        # No immortal watch/export workers: invoke the actual reply-file processor explicitly.
        with patch.object(game.threading, "Thread"):
            game.start(str(self.root), str(Path(ROOT) / "web"), self.port)
        self.srv = ServerThread(host="127.0.0.1", port=self.port)
        self.srv.start()
        self.assertTrue(self.srv.ready.wait(5))
        if self.srv.error:
            raise self.srv.error
        self.base = f"http://127.0.0.1:{self.port}"

    def _stop(self):
        self.srv.stop()
        self.srv.join(5)
        if self.srv.loop and not self.srv.is_alive():
            self.srv.loop.close()

    async def _client(self, name, char, host_key=""):
        c = Client(self.base, self.session)
        await c.join(name, char, host_key)
        await c.connect()
        await c.wait(lambda e, d: e == "init")
        self.clients.append(c)
        return c

    async def disconnect(self, c):
        if c.ws and not c.ws.closed:
            await c.close()
        if hasattr(c, "reader"):
            c.reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await c.reader

    async def _close_clients(self):
        for c in self.clients:
            await self.disconnect(c)
        await self.session.close()

    async def ok(self, c, path, **data):
        status, result = await c.api(path, **data)
        self.assertEqual(status, 200, (path, result))
        return result

    async def barrier(self, clients=None):
        marker = f"BARRIER_{game.state['next_id']}"
        await self.ok(self.host, "say", text=marker)
        for c in clients or self.clients:
            if c.ws and not c.ws.closed:
                await c.wait(lambda e, d: e == "msg" and d.get("text") == marker)

    async def turn(self):
        await self.ok(self.a, "act", text="SYNTH_ACTION_A")
        await self.ok(self.b, "act", text="SYNTH_ACTION_B")
        for c in self.clients:
            await self.ok(c, "ready", on=True)
        for c in self.clients:
            await c.wait(lambda e, d: e == "msg" and d.get("kind") == "turn")

    async def reply(self, text):
        path = Path(game.REPLY_FILE)
        path.write_text(f'<!-- dnd-reply campaign="SyntheticTable" round="{game.state["round"]}" -->\n'
                        + text, encoding="utf-8")
        st = path.stat()
        result = await asyncio.to_thread(game.process_reply_file, (st.st_mtime_ns, st.st_size))
        self.assertEqual(result, ("published", ""))
        messages = []
        for c in self.clients:
            if c.ws and not c.ws.closed:
                _, msg = await c.wait(lambda e, d: e == "msg" and d.get("kind") == "gm")
                messages.append(msg)
        return messages

    async def test_turn_reply_and_message_order(self):
        await self.turn()
        text = Path(game.TURN_FILE).read_text(encoding="utf-8")
        self.assertIn("SYNTH_ACTION_A", text)
        self.assertIn("SYNTH_ACTION_B", text)
        messages = await self.reply("SYNTH_REPLY")
        self.assertEqual(messages[0], messages[1])
        self.assertEqual(messages[1], messages[2])
        await self.barrier()
        a = [d for e, d in self.a.events if e == "msg"]
        b = [d for e, d in self.b.events if e == "msg"]
        self.assertEqual(a, b)

    async def test_journal_updates_from_engine_and_disk(self):
        worker = threading.Thread(target=game.watch_reply, name="test-reply-watch", daemon=True)
        game._background.append(worker)
        worker.start()
        world = Path(game.world_root())
        legacy = world / "Журнал.html"
        legacy.write_text("SYNTH_LEGACY", encoding="utf-8")
        self.assertFalse(game.world_access(legacy.name))
        (world / "public.json").write_text(json.dumps([legacy.name]), encoding="utf-8")
        await self.ok(self.host, "engine", cmd='quest "SYNTH_QUEST" new')
        for c in (self.a, self.b):
            _, event = await c.wait(lambda e, d: e == "journal")
            self.assertEqual(set(event), {"version"})
        self.assertEqual([p["title"] for p in game.world_pages() if p["path"] in ("#journal", legacy.name)],
                         ["Журнал отряда", "Журнал (старый)"])
        async with self.session.get(self.base + "/journal/data") as response:
            self.assertEqual(response.status, 200)
            data = await response.json()
        self.assertEqual(data["quests"][0]["t"], "SYNTH_QUEST")
        # External writers do not call check_journal_changes.
        updated = {"clues": [{"id": "test", "d": "EnemyA: HP 30"}], "today": "SYNTH_DATE"}
        (world / "journal.json").write_text(json.dumps(updated), encoding="utf-8")
        (world / "chronicle.json").write_text("[]", encoding="utf-8")
        for c in (self.a, self.b):
            _, next_event = await c.wait(lambda e, d: e == "journal" and d["version"] > event["version"])
            await c.wait(lambda e, d: e == "chronicle" and d["version"] > next_event["version"])
        async with self.session.get(self.base + "/journal/data") as response:
            self.assertEqual(response.status, 200)
            raw = await response.text()
        self.assertIn("SYNTH_DATE", raw)
        self.assertNotIn("HP 30", raw)
        self.assertEqual(json.loads((world / "journal.json").read_text(encoding="utf-8")), updated)

    async def test_world_generation_access_and_travel(self):
        status, _ = await self.a.api("worldgen", seed=42)
        self.assertEqual(status, 403)
        await self.ok(self.host, "worldgen", seed=42, size="small")
        _, changed = await self.a.wait(lambda e, d: e == "state" and d.get("generated_world"))
        self.assertTrue(changed["generated_world"])
        path = Path(game.cdir()) / "world.json"
        before = path.read_bytes()
        status, _ = await self.host.api("worldgen", seed=43)
        self.assertEqual(status, 409)
        self.assertEqual(path.read_bytes(), before)
        world = json.loads(before)
        secret = "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ/world_gm.json"
        self.assertTrue((path.parent / secret).is_file())
        async with self.session.get(self.base + "/world/" + secret) as response:
            self.assertEqual(response.status, 404)
        async with self.session.get(self.base + "/world/world.json") as response:
            guest = await response.json()
        async with self.session.get(self.base + "/map/data", headers={"X-DnD-Token": self.host.token}) as response:
            master = await response.json()
        self.assertEqual(len(guest["countries"]), 1)
        self.assertTrue(all(c is not None for c in master["cells"]))
        self.assertEqual(len(master["countries"]), len(world["countries"]))
        capital = world["countries"][1]["capital"]
        await self.ok(self.host, "engine", cmd=f'travel "{capital["name"]}"')
        _, party = await self.a.wait(lambda e, d: e == "party" and 1 in d.get("map", {}).get("discovered", []))
        self.assertEqual((party["map"]["x"], party["map"]["y"]), (capital["x"], capital["y"]))
        async with self.session.get(self.base + "/map/data", headers={"X-DnD-Token": self.a.token}) as response:
            discovered = await response.json()
        self.assertIn(1, discovered["discovered"])
        self.assertGreater(len(discovered["countries"]), len(guest["countries"]))
        await self.ok(self.host, "worldgen", seed=43, size="small", force=True)
        backup, = path.parent.glob("99_*/world_backup_*/world.json")
        self.assertEqual(backup.read_bytes(), before)
        self.assertEqual(json.loads((path.parent / "campaign.json").read_text(encoding="utf-8"))["seed"], 43)

    async def test_location_plans_turn_lines_and_loc_marker(self):
        await self.ok(self.host, "worldgen", seed=42, size="small")
        world = json.loads((Path(game.cdir()) / "world.json").read_text(encoding="utf-8"))
        self.assertTrue(any((Path(game.cdir()) / "locations").glob("*.json")))
        capital = world["countries"][1]["capital"]
        await self.ok(self.host, "engine", cmd=f'travel "{capital["name"]}"')
        await self.a.wait(lambda e, d: e == "party" and d.get("map", {}).get("x") == capital["x"])
        async with self.session.get(self.base + "/map/loc/data", headers={"X-DnD-Token": self.a.token}) as r:
            self.assertEqual(r.status, 200)
            loc = await r.json()
        self.assertEqual(loc["name"], capital["name"])
        self.assertNotIn("seed", loc)
        self.assertEqual(loc["party"], loc["spawn"])
        with game.lock:
            lines = "\n".join(game.location_lines())
            self.assertIn("## План места", lines)
            self.assertIn("Таверна", lines)
            game._apply_loc_marker("таверна")
        async with self.session.get(self.base + "/map/loc/data", headers={"X-DnD-Token": self.host.token}) as r:
            moved = await r.json()
        self.assertTrue(moved["party"]["at"].startswith("Таверна"))
        self.assertIn("seed", moved)
        status = None
        far = next(p for p in world["pois"] if p["country"] not in (0, 1))
        async with self.session.get(self.base + "/map/loc/data?id=" + far["world_id"],
                                    headers={"X-DnD-Token": self.a.token}) as r:
            status = r.status
        self.assertEqual(status, 403)

    async def test_new_world_prompt_and_cli_summary(self):
        original = Path(game.cdir())
        await self.ok(self.host, "campaign", name="SyntheticTable", create=True)
        self.assertFalse((original / "campaign.json").exists())
        await self.ok(self.host, "campaign", name="SyntheticCreation", create=True)
        await self.ok(self.a, "act", text="SYNTH_COLD_ISLANDS")
        await self.ok(self.host, "force")
        turn = Path(game.TURN_FILE).read_text(encoding="utf-8")
        self.assertIn("## СОЗДАНИЕ НОВОГО МИРА", turn)
        self.assertIn("python tools/gm.py worldgen", turn)
        self.assertIn("SYNTH_COLD_ISLANDS", turn)
        cmd = await asyncio.create_subprocess_exec(
            sys.executable, "tools/gm.py", "worldgen", "--seed", "42", "--size", "small",
            "--countries", "6", "7", "--sea", "archipelago", "--climate", "cold",
            cwd=ROOT, env=dict(os.environ, DND_AUTOGM_DATA=str(self.root), PYTHONIOENCODING="utf-8"),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(cmd.communicate(), timeout=10)
        self.assertEqual(cmd.returncode, 0, err.decode("utf-8"))
        summary = json.loads(out)["summary"]
        self.assertEqual(summary["parameters"]["sea"], "archipelago")
        self.assertEqual(summary["parameters"]["climate"], "cold")
        self.assertTrue(summary["biomes"] and summary["major_pois"])
        self.assertTrue(all(c["name"] and c["capital"] for c in summary["countries"]))
        await self.ok(self.host, "gm", text="SYNTH_FIRST_LORE")
        self.assertNotIn("## СОЗДАНИЕ НОВОГО МИРА", Path(game.TURN_FILE).read_text(encoding="utf-8"))

    async def test_combat_public_board_and_host_output(self):
        with patch.object(dice, "RNG", random.Random(7)):
            output = await self.ok(self.host, "engine", cmd="atk HeroA EnemyA +30 2d6+3\ninit\nmove HeroA D4")
        self.assertIn("КД 16", output["out"][0])
        self.assertIn("HP 30 → 21", output["out"][1])
        await self.barrier()
        snapshots = [await self.ok(c, "board") for c in self.clients]
        self.assertEqual(snapshots[0], snapshots[1])
        self.assertEqual(snapshots[1], snapshots[2])
        for c in (self.a, self.b):
            self.assertEqual([d for e, d in c.events if e == "board"][-1], snapshots[0])
        enemy = next(e for e in snapshots[0]["ents"] if e["name"] == "EnemyA")
        with game.lock:
            actual = game.engine().find("EnemyA")
            self.assertEqual(actual["hp"], 21)
            self.assertEqual(enemy["state"], board.unit_state(actual))
        self.assertNotIn("hp", enemy)
        self.assertNotIn("ac", enemy)
        hero = next(e for e in snapshots[0]["ents"] if e["name"] == "HeroA")
        self.assertEqual(hero["pos"], [3, 3])
        await self.turn()
        messages = await self.reply("SYNTH_COMBAT\n" + "\n".join(output["out"][:2]))
        for msg in messages:
            self.assertNotIn("КД 16", msg["text"])
            self.assertNotIn("HP 30", msg["text"])
            self.assertIn("урон 9", msg["text"])
            self.assertIn("ранен", msg["text"])
        world = Path(game.world_root())
        (world / "public.json").write_text('["*.txt"]', encoding="utf-8")
        for line in output["out"][:2]:
            gm10.log_roll(str(world), 1, line)
        async with self.session.get(self.base + "/world/" + Path(gm10.rolls_file(str(world))).name) as response:
            self.assertEqual(response.status, 200)
            public_log = await response.text()
        self.assertNotIn("HP 30", public_log)
        self.assertNotIn("КД 16", public_log)
        self.assertIn("урон 9", public_log)
        self.assertIn("ранен", public_log)

    async def test_permissions(self):
        requests = (("tok", {"key": "h:HeroB", "x": 3, "y": 5}),
                    ("engine", {"cmd": "move HeroA D4"}),
                    ("engine", {"cmd": "hp EnemyA -1", "stage": True}),
                    ("stage", {}), ("reveal", {"mid": 0, "n": -1}))
        for path, data in requests:
            with self.subTest(path=path, data=data):
                status, _ = await self.a.api(path, **data)
                self.assertEqual(status, 403)
                await self.ok(self.host, path, **data)

    def fake_autogm(self, mode, behavior="reply", timeout=5):
        script = self.root / "fake_claude.py"
        script.write_text(
            "import json, os, re, subprocess, sys, time\n"
            "from pathlib import Path\n"
            "data = Path(os.environ['DND_AUTOGM_DATA'])\n"
            "with (data / 'calls.txt').open('a') as f:\n"
            "    f.write(sys.argv[sys.argv.index('--model') + 1] + '\\n')\n"
            "assert 'Bash(python tools/gm.py *)' in sys.argv\n"
            "turn = (data / 'turn.md').read_text(encoding='utf-8')\n"
            "header = re.search(r'<!-- dnd-reply .*? -->', turn).group()\n"
            "assert 'SYNTH_ACTION_A' in turn\n"
            "if sys.argv[1] == 'tools':\n"
            "    gm = subprocess.check_output([sys.executable, 'tools/gm.py', 'header'], encoding='utf-8')\n"
            "    assert gm.strip() == header\n"
            "    subprocess.run([sys.executable, 'tools/engine.py', 'stage', 'hp EnemyA -9'], check=True, stdout=subprocess.DEVNULL)\n"
            "if sys.argv[1] == 'sleep': time.sleep(30)\n"
            "attempt = len((data / 'calls.txt').read_text().splitlines())\n"
            "if sys.argv[1] in ('reply', 'tools') or (sys.argv[1] == 'retry' and attempt == 2):\n"
            "    (data / 'reply.md').write_text(header + '\\nSYNTH_AUTOGM', encoding='utf-8')\n"
            "print(json.dumps({'result': 'PRIVATE_OUTPUT', 'usage': {'input_tokens': 7}, 'total_cost_usd': 0.01}))\n",
            encoding="utf-8")
        build = autogm.command
        mock = patch.object(autogm, "command", side_effect=lambda exe, model, prompt, **kwargs:
                            [sys.executable, str(script), behavior,
                             *build(exe, model, prompt, **kwargs)[1:]])
        launch = mock.start()
        self.addCleanup(mock.stop)
        game.config.update(autogm=mode, autogm_timeout=timeout)
        self.addAsyncCleanup(self.wait_autogm)
        return launch

    async def wait_autogm(self):
        async def wait():
            while autogm.running():
                await asyncio.sleep(.02)
        await asyncio.wait_for(wait(), timeout=7)

    async def test_autogm_auto_publishes_one_reply(self):
        launch = self.fake_autogm("auto", "tools")
        await self.turn()
        await self.wait_autogm()
        path = Path(game.REPLY_FILE)
        st = path.stat()
        result = await asyncio.to_thread(game.process_reply_file, (st.st_mtime_ns, st.st_size))
        self.assertEqual(result, ("published", ""))
        for client in self.clients:
            await client.wait(lambda e, d: e == "msg" and d.get("text") == "SYNTH_AUTOGM")
        self.assertEqual((self.root / "calls.txt").read_text().splitlines(), ["claude-opus-5-5"])
        self.assertEqual(launch.call_count, 1)
        with game.lock:
            self.assertEqual(game.engine().find("EnemyA")["hp"], 21)
        log = (self.root / "autogm.log").read_text(encoding="utf-8")
        self.assertNotIn("PRIVATE_OUTPUT", log)
        self.assertEqual(json.loads(log)["usage"], {"input_tokens": 7})

    async def test_autogm_opus_and_single_run_timeout(self):
        self.fake_autogm("button", "sleep", timeout=1.5)
        await self.turn()
        self.assertFalse(autogm.running())
        status, _ = await self.a.api("autogm_run", model="opus")
        self.assertEqual(status, 403)
        await self.ok(self.host, "autogm_run", model="opus")
        await self.a.wait(lambda e, d: e == "state" and d.get("autogm_running"))
        status, _ = await self.host.api("autogm_run", model="sonnet")
        self.assertEqual(status, 409)
        _, snapshot = await self.host.wait(lambda e, d: e == "state" and
                                         "таймаут" in ((d.get("host") or {}).get("gm_error") or ""))
        self.assertEqual(snapshot["phase"], "gm")
        self.assertFalse(snapshot["autogm_running"])
        game.notify_host.assert_called_with("мастер-бот не ответил: истёк таймаут")
        self.assertEqual((self.root / "calls.txt").read_text().splitlines(), ["claude-opus-5-5"])
        await self.ok(self.host, "gm", text="SYNTH_MANUAL_FALLBACK")

    async def test_autogm_retries_missing_reply_only_once(self):
        self.fake_autogm("auto", "retry")
        await self.turn()
        await self.wait_autogm()
        log = (self.root / "autogm.log").read_text(encoding="utf-8")
        attempts = [json.loads(line) for line in log.splitlines()]
        self.assertEqual([a["attempt"] for a in attempts], [1, 2])
        self.assertEqual(attempts[0]["error"], "reply.md не появился")
        self.assertIsNone(attempts[1]["error"])
        self.assertTrue(Path(game.REPLY_FILE).is_file())

    async def test_autogm_missing_reply_after_retry_notifies_host(self):
        self.fake_autogm("auto", "missing")
        await self.turn()
        await self.host.wait(lambda e, d: e == "state" and
                             "reply.md не появился" in ((d.get("host") or {}).get("gm_error") or ""))
        self.assertEqual((self.root / "calls.txt").read_text().splitlines(), ["claude-opus-5-5", "claude-opus-5-5"])
        self.assertEqual(game.state["phase"], "gm")

    async def test_autogm_off_blocks_auto_and_button(self):
        launch = self.fake_autogm("off")
        await self.turn()
        status, _ = await self.host.api("autogm_run", model="sonnet")
        self.assertEqual(status, 409)
        self.assertFalse(autogm.running())
        launch.assert_not_called()

    async def test_reconnect_replays_once(self):
        await self.turn()
        await self.barrier()
        await self.disconnect(self.b)
        self.b.events.clear()
        texts = [f"SYNTH_MISSED_{i}" for i in range(4)]
        for text in texts:
            await self.ok(self.a, "say", text=text)
        await self.reply("SYNTH_RECONNECT_REPLY")
        await self.b.connect()
        await self.b.wait(lambda e, d: e == "state")
        await self.barrier()
        received = [d for e, d in self.b.events if e == "msg"]
        expected = [d for e, d in self.a.events if e == "msg" and
                    (d.get("text") in texts or d.get("text") == "SYNTH_RECONNECT_REPLY")]
        recovered = [d for d in received if d.get("text") in texts + ["SYNTH_RECONNECT_REPLY"]]
        self.assertEqual(recovered, expected)
        self.assertEqual(len(recovered), 5)
        self.assertEqual(len({d["id"] for d in received}), len(received))
        self.assertNotIn("init", [e for e, _ in self.b.events])

    async def test_reconnect_after_server_restart(self):
        await self.turn()
        await self.reply("SYNTH_BEFORE_RESTART")
        epoch, token = self.b.epoch, self.b.token
        for c in self.clients:
            await self.disconnect(c)
        self._stop()
        game.shutdown()
        game.hub = Hub()
        self._start()
        self.b.events.clear()
        await self.b.connect()
        _, snapshot = await self.b.wait(lambda e, d: e == "init")
        self.assertEqual(self.b.token, token)
        self.assertNotEqual(self.b.epoch, epoch)
        matches = [m for m in snapshot["messages"] if m["text"] == "SYNTH_BEFORE_RESTART"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(snapshot["state"]["round"], 2)

    async def reading(self):
        await self.ok(self.host, "reader", on=True)
        await self.turn()
        messages = await self.reply("SYNTH_PARA_1\n\nSYNTH_PARA_2\n\nSYNTH_PARA_3")
        return messages[1]

    async def test_reader_reveal_protocol_and_reconnect(self):
        msg = await self.reading()
        for c in (self.a, self.b):
            _, r = await c.wait(lambda e, d: e == "reveal" and d.get("mid") == msg["id"])
            self.assertEqual(r["n"], 1)
        await self.ok(self.host, "reveal", mid=msg["id"], n=2)
        await self.b.wait(lambda e, d: e == "reveal" and d.get("n") == 2)
        await self.disconnect(self.b)
        self.b.events.clear()
        await self.b.connect()
        _, state = await self.b.wait(lambda e, d: e == "state")
        self.assertEqual(state["reveal"], {"mid": msg["id"], "n": 2})
        await self.ok(self.host, "reveal", mid=msg["id"], n=-1)
        for c in (self.a, self.b):
            await c.wait(lambda e, d: e == "reveal" and d.get("n") == -1)

    async def test_reader_withholds_unrevealed_network_text(self):
        msg = await self.reading()
        self.assertEqual(msg["text"], "SYNTH_PARA_1")
        host_msg = next(d for e, d in self.host.events if e == "msg" and d.get("id") == msg["id"])
        self.assertIn("SYNTH_PARA_3", host_msg["text"])
        self.assertNotIn("SYNTH_PARA_3", msg["text"])
        await self.ok(self.host, "reveal", mid=msg["id"], n=2)
        for c in (self.a, self.b):
            _, update = await c.wait(lambda e, d: e == "msg_update" and d["reveal"]["n"] == 2)
            self.assertEqual(update["message"]["text"], "SYNTH_PARA_1\n\nSYNTH_PARA_2")
        await self.ok(self.host, "reveal", mid=msg["id"], n=-1)
        for c in (self.a, self.b):
            _, update = await c.wait(lambda e, d: e == "msg_update" and d["reveal"]["n"] == -1)
            self.assertIn("SYNTH_PARA_3", update["message"]["text"])

    async def test_reply_numbers_history_and_world_journals(self):
        await self.ok(self.host, "engine", cmd='add them Латник hp=22 ac=16 at=I4')
        text = "Латник (КД 16, HP 22) рычит\nHeroA: HP 40\nEnemyA: 30/30 HP, хиты 30"
        await self.turn()
        messages = await self.reply(text)
        for msg in messages:
            self.assertNotIn("16", msg["text"])
            self.assertNotIn("22", msg["text"])
            self.assertNotIn("30", msg["text"])
            self.assertIn("HeroA: HP 40", msg["text"])
        history = await self.ok(self.a, "history", before=messages[0]["id"] + 1)
        self.assertEqual(history["messages"][-1]["text"], messages[1]["text"])
        host_history = await self.ok(self.host, "history", before=messages[0]["id"] + 1)
        self.assertEqual(host_history["messages"][-1]["text"], messages[1]["text"])
        world = Path(game.world_root())
        (world / "public.json").write_text('["*.txt"]', encoding="utf-8")
        (world / "rolls.txt").write_text(text, encoding="utf-8")
        for name in ("journal.json", "chronicle.json"):
            (world / name).write_text(json.dumps({"text": text}), encoding="utf-8")
        for name in ("rolls.txt", "journal.json", "chronicle.json"):
            async with self.session.get(self.base + "/world/" + name) as response:
                self.assertEqual(response.status, 200)
                result = (await response.json())["text"] if name.endswith(".json") else await response.text()
                self.assertNotIn("16", result)
                self.assertNotIn("22", result)
                self.assertNotIn("30", result)
                self.assertIn("40", result)

    async def test_npc_party_and_allied_board_have_no_numbers(self):
        world = Path(game.world_root())
        party = json.loads((world / "party.json").read_text(encoding="utf-8"))
        party["npc"] = [{"n": "SYNTH_NPC", "hp": 22, "ac": 16,
                         "text": "HP 22 · КД 16", "card": "SYNTH_SECRET",
                         "bars": [{"label": "HP", "cur": 22, "max": 22}]}]
        (world / "party.json").write_text(json.dumps(party), encoding="utf-8")
        await self.ok(self.host, "engine", cmd='add us Ally hp=22 ac=16 at=I4')
        snapshot = await self.ok(self.a, "board")
        ally = next(e for e in snapshot["ents"] if e["name"] == "Ally")
        self.assertNotIn("hp", ally)
        self.assertNotIn("ac", ally)
        async with self.session.get(self.base + "/world/party.json") as response:
            public = await response.json()
        npc = public["npc"][0]
        self.assertNotIn("22", json.dumps(npc))
        self.assertNotIn("16", json.dumps(npc))
        self.assertNotIn("card", npc)
        self.assertEqual(public["members"], party["members"])
        await self.turn()
        messages = await self.reply("SYNTH_NPC: HP 22, КД 16")
        for msg in messages:
            self.assertNotIn("22", msg["text"])
            self.assertNotIn("16", msg["text"])

    async def test_host_reader_gets_full_public_text_in_all_channels(self):
        await self.ok(self.host, "reader", on=True)
        await self.turn()
        messages = await self.reply("EnemyA: КД 16, HP 30\n\nSYNTH_PARA_2\n\nSYNTH_PARA_3")
        mid = messages[0]["id"]
        self.assertIn("SYNTH_PARA_3", messages[0]["text"])
        self.assertNotIn("SYNTH_PARA_2", messages[1]["text"])
        await self.ok(self.host, "reveal", mid=mid, n=2)
        _, update = await self.host.wait(lambda e, d: e == "msg_update" and d["reveal"]["n"] == 2)
        history = await self.ok(self.host, "history", before=mid + 1)
        await self.disconnect(self.host)
        self.host.events.clear()
        self.host.last_seq = 0
        await self.host.connect()
        _, snapshot = await self.host.wait(lambda e, d: e == "init")
        restored = next(m for m in snapshot["messages"] if m["id"] == mid)
        for m in (messages[0], update["message"], history["messages"][-1], restored):
            self.assertNotIn("КД 16", m["text"])
            self.assertNotIn("HP 30", m["text"])
            self.assertIn("SYNTH_PARA_3", m["text"])

    async def test_world_html_is_byte_exact(self):
        world = Path(game.world_root())
        await self.ok(self.host, "engine", cmd='npc SYNTH_NPC d="SYNTH"')
        raw = b'\xef\xbb\xbf<!doctype html>\r\n<p>SYNTH_NPC HP 5</p>\r\n'
        for suffix in ("html", "htm"):
            path = "synthetic." + suffix
            (world / path).write_bytes(raw)
            async with self.session.get(self.base + "/world/" + path) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(await response.read(), raw)

    async def test_reader_reconnect_snapshot_withholds_text(self):
        msg = await self.reading()
        await self.disconnect(self.b)
        self.b.events.clear()
        self.b.last_seq = 0  # Full snapshot fallback while reading is active.
        await self.b.connect()
        _, snapshot = await self.b.wait(lambda e, d: e == "init")
        self.assertEqual(snapshot["state"]["reveal"]["n"], 1)
        recovered = next(m for m in snapshot["messages"] if m["id"] == msg["id"])
        self.assertNotIn("SYNTH_PARA_3", recovered["text"])
        history = await self.ok(self.b, "history", before=msg["id"] + 1)
        self.assertEqual(history["messages"][-1]["text"], "SYNTH_PARA_1")

    async def test_reader_restart_preserves_partial_snapshot(self):
        msg = await self.reading()
        for c in self.clients:
            await self.disconnect(c)
        self._stop()
        game.shutdown()
        game.hub = Hub()
        self._start()
        self.b.events.clear()
        await self.b.connect()
        _, snapshot = await self.b.wait(lambda e, d: e == "init")
        recovered = next(m for m in snapshot["messages"] if m["id"] == msg["id"])
        self.assertEqual(recovered["text"], "SYNTH_PARA_1")
        self.assertEqual(snapshot["state"]["reveal"], {"mid": msg["id"], "n": 1})

    async def test_reader_missed_updates_replay_without_hidden_text(self):
        msg = await self.reading()
        await self.barrier()
        await self.disconnect(self.b)
        self.b.events.clear()
        await self.ok(self.host, "reveal", mid=msg["id"], n=2)
        await self.b.connect()
        _, update = await self.b.wait(lambda e, d: e == "msg_update" and d["reveal"]["n"] == 2)
        self.assertEqual(update["message"]["text"], "SYNTH_PARA_1\n\nSYNTH_PARA_2")
        await self.barrier()
        self.assertNotIn("SYNTH_PARA_3", json.dumps(self.b.events))
        self.assertEqual(len([d for e, d in self.b.events if e == "msg_update"]), 1)

    async def test_concurrent_actions_and_ready_close_once(self):
        async def player(c, text):
            await self.ok(c, "act", text=text)
            await self.ok(c, "ready", on=True)
        await self.ok(self.host, "ready", on=True)
        with patch.object(game, "finish_turn", wraps=game.finish_turn) as finish:
            await asyncio.gather(player(self.a, "SYNTH_RACE_A"), player(self.b, "SYNTH_RACE_B"))
            await self.barrier()
            self.assertEqual(finish.call_count, 1)
        with game.lock:
            turns = [m for m in game.state["messages"] if m["kind"] == "turn"]
        self.assertEqual(len(turns), 1)
        for text in ("SYNTH_RACE_A", "SYNTH_RACE_B"):
            self.assertEqual(turns[0]["text"].count(text), 1)
        content = Path(game.TURN_FILE).read_text(encoding="utf-8")
        self.assertIn("SYNTH_RACE_A", content)
        self.assertIn("SYNTH_RACE_B", content)
        for c in (self.a, self.b):
            self.assertEqual(len([d for e, d in c.events if e == "msg" and d.get("kind") == "turn"]), 1)


if __name__ == "__main__":
    unittest.main()


def test_npc_agenda_hidden_card_goes_to_turn(tmp_path, monkeypatch):
    from dndapp import game
    from dndapp.engine import board as eb
    monkeypatch.setattr(game, "world_root", lambda: str(tmp_path))
    party = {"members": [], "npc": [{"n": "Мирра", "re": "Мирр[а-яё]*", "c": "#fff"}]}
    e = eb.Engine(eb.new_board(), party)
    e.run('agenda Мирра want="подпись" offer="сундук" threat="долг Элиаса" truth="отчёт" said="ничего больше не надо"')
    game.apply_agenda(party.pop("_agenda_ops"))
    assert "_agenda_ops" not in party
    monkeypatch.setitem(game.state, "pending_turn", "Мирра, ты бредишь")
    monkeypatch.setattr(game, "load_party", lambda: party)
    lines = "\n".join(game.agenda_lines([]))
    assert "хочет: подпись" in lines and "ничего больше не надо" in lines
    party["npc"].append({"n": "Хорг"})
    game.state["pending_turn"] = "Хорг, держи"
    assert "без карточки" in "\n".join(game.agenda_lines([]))


def test_hero_stub_from_form(tmp_path, monkeypatch):
    from dndapp import game
    party = {"members": []}
    monkeypatch.setattr(game, "forms", lambda: {"p1": {"name": "Алгебра Пацци", "race": "человек", "cls": "воин"}})
    monkeypatch.setattr(game, "load_party", lambda: party)
    monkeypatch.setattr(game, "_write_party", lambda p: None)
    monkeypatch.setattr(game, "send_all", lambda *a: None)
    monkeypatch.setattr(game, "public_party", lambda: {})
    assert game.ensure_form_heroes() == ["Алгебра Пацци"]
    assert game.ensure_form_heroes() == []
    assert "нет HP" in "\n".join(game.hero_sheet_lines())
    party["members"][0]["bars"] = [{"label": "HP", "cur": 10, "max": 10}]
    assert game.hero_sheet_lines() == []


def test_level_command_survives_merge():
    from dndapp import game
    from dndapp.engine import board as eb
    current = {"members": [{"name": "Тока", "text": "Ур. 1 · человек", "bars": [{"label": "HP", "cur": 8, "max": 8}],
                            "sheet": {"stats": [["ТЕЛ", 14]], "kv": [["Кость хитов", "d10"]]}}]}
    import copy
    staged = copy.deepcopy(current)
    e = eb.Engine(eb.new_board(), staged)
    e.run("level Тока 5")
    out = game._merge_party(current, staged)
    m = out["members"][0]
    assert m["text"].startswith("Ур. 5") and m["bars"][0]["max"] == 10 + 4 * 6 + 5 * 2
    assert "_sheet_touched" not in m


def test_start_level_raises_heroes(monkeypatch):
    from dndapp import game
    party = {"members": [{"name": "Алгебра Пацци", "text": "Ур. 1 · нефилим", "bars": [{"label": "HP", "cur": 10, "max": 10}],
                          "sheet": {"stats": [["ТЕЛ", 12]], "kv": [["Кость хитов", "d10"]]}}]}
    monkeypatch.setattr(game, "load_party", lambda: party)
    monkeypatch.setattr(game, "campaign_meta", lambda: {"start_level": 12})
    for name in ("_write_party", "send_all", "notify_host"):
        monkeypatch.setattr(game, name, lambda *a, **k: None)
    monkeypatch.setattr(game, "public_party", lambda: {})
    assert game.apply_start_level() == ["Алгебра Пацци"]
    m = party["members"][0]
    assert m["text"].startswith("Ур. 12") and m["bars"][0]["max"] == 10 + 11 * 6 + 12
    assert game.apply_start_level() == []
