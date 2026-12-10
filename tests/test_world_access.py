"""Synthetic HTTP access checks for the shared world-file policy."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import asyncio
import base64
import contextlib
import json
import os
from pathlib import Path
import tempfile
import unittest
import unicodedata
from urllib.parse import quote
from unittest.mock import patch

import aiohttp

from test_e2e import Client, ROOT, free_port
from dndapp import game
from dndapp.web import ServerThread


SECRET = "SYNTH_SECRET_CARD"
PUBLIC = ("карта.html", "maps/tile.png", "journal.json", "chronicle.json")
BLOCKED = ("99_x/plan.md", "конспект.md")
PRIVATE = ("босс_финал.md", "план_мастера.md", "gm_notes.md",
           "secret.md", "npc/злодей_правда.md")


class WorldAccess(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        world = root / "campaigns" / "Synthetic"
        world.mkdir(parents=True)
        (root / "config.json").write_text(json.dumps({
            "campaign": "Synthetic", "host_key": "SYNTH_HOST_KEY",
            "llm_helpers": False,
        }), encoding="utf-8")
        cls.party = {"members": [], "npc": [
            {"name": "Synthetic NPC", "card": SECRET, "icon": "N"},
        ]}
        cls.files = {
            "карта.html": b'<!doctype html><img src="maps/tile.png">',
            "maps/tile.png": base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aD1sAAAAASUVORK5CYII="),
            "journal.json": json.dumps({"title": "SYNTH_PUBLIC_JOURNAL"}).encode(),
            "chronicle.json": json.dumps([{"ch": "SYNTH_PUBLIC_CHAPTER", "items": []}]).encode(),
            "party.json": json.dumps(cls.party).encode(),
        }
        for rel in BLOCKED + PRIVATE:
            cls.files[rel] = b"SYNTH_PRIVATE_DOCUMENT"
        for rel, body in cls.files.items():
            target = world / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)

        # Reuse E2E's server/client helpers, never its optional real-campaign import.
        # File watching/export workers are unnecessary for read-only HTTP checks.
        with patch.object(game.threading, "Thread"):
            game.start(str(root), os.path.join(ROOT, "web"), free_port())
        cls.addClassCleanup(game.shutdown)
        if Path(game.world_root()).resolve() != world.resolve():
            raise AssertionError("world_root must be the synthetic temporary directory")
        cls.srv = ServerThread(host="127.0.0.1", port=game.PORT)
        cls.srv.start()
        cls.addClassCleanup(cls._stop_server)
        if not cls.srv.ready.wait(5):
            raise AssertionError("synthetic server did not start")
        if cls.srv.error:
            raise cls.srv.error
        cls.base = f"http://127.0.0.1:{game.PORT}"
        # Transport/setup errors fail the fixture, never count as expected failures.
        cls.responses, cls.guest_init = asyncio.run(cls._observe_http())

    @classmethod
    def _stop_server(cls):
        cls.srv.stop()
        cls.srv.join(timeout=5)
        if cls.srv.is_alive():
            raise AssertionError("synthetic server did not stop")
        if cls.srv.loop and not cls.srv.loop.is_closed():
            cls.srv.loop.close()

    @classmethod
    async def _observe_http(cls):
        responses = {}
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as anonymous:
            for rel in cls.files:
                async with anonymous.get(cls.base + "/world/" + quote(rel, safe="/")) as r:
                    responses["anonymous", rel] = (r.status, await r.read())
        async with aiohttp.ClientSession(timeout=timeout) as session:
            guest = Client(cls.base, session)
            await guest.join("Synthetic Guest", "Synthetic Hero")
            await guest.connect()
            try:
                _, init = await guest.wait(lambda event, data: event == "init")
                if init["state"]["is_host"]:
                    raise AssertionError("synthetic guest unexpectedly has host access")
                for rel in cls.files:
                    # Same valid token as /ws, plus any cookies issued by join.
                    async with session.get(cls.base + "/world/" + quote(rel, safe="/"),
                                           params={"token": guest.token}) as r:
                        responses["guest", rel] = (r.status, await r.read())
            finally:
                await guest.close()
                with contextlib.suppress(asyncio.CancelledError):
                    await guest.reader
        for (role, rel), (status, _) in responses.items():
            if status not in (200, 401, 403, 404):
                raise AssertionError(f"unexpected HTTP status: {role} {rel}: {status}")
        return responses, init

    def test_guest_ws_init_filters_npc_card(self):
        # web.py ws -> game.init_payload -> game.public_party.
        party = self.guest_init["party"]
        self.assertNotIn(SECRET, json.dumps(party))
        self.assertNotIn("card", party["npc"][0])
        self.assertIs(party["npc"][0]["talk"], True)
        self.assertEqual(party, game.public_party(self.party))

    async def _check_listing_and_urls(self, allowed):
        listed = {p["path"] for p in game.world_pages(tuple(game.WEB_TYPES) + (".json",))}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
            for rel in self.files:
                with self.subTest(file=rel):
                    async with session.get(self.base + "/world/" + quote(rel, safe="/")) as r:
                        self.assertEqual(r.status, 200 if rel in allowed else 404)
                        self.assertEqual(rel in listed, r.status == 200)
                        if rel == "party.json":
                            self.assertNotIn(SECRET, await r.text())

    def test_default_listing_matches_http(self):
        asyncio.run(self._check_listing_and_urls(set(PUBLIC) | {"party.json"}))

    def test_manifest_listing_matches_http_and_hard_denies_win(self):
        manifest = Path(game.world_root()) / "public.json"
        try:
            # HTML excluded, PNG and selected text included; hard denies still win.
            manifest.write_text(json.dumps(["maps/*", "gm_notes.md", "99_x/*", "конспект.md"]),
                                encoding="utf-8")
            asyncio.run(self._check_listing_and_urls({
                "maps/tile.png", "gm_notes.md", "journal.json", "chronicle.json", "party.json",
            }))
            # An empty/invalid manifest must not silently revert to permissive defaults.
            for content in ("[]", "{", '{"allow": ["*"]}'):
                manifest.write_text(content, encoding="utf-8")
                asyncio.run(self._check_listing_and_urls({"journal.json", "chronicle.json", "party.json"}))
        finally:
            manifest.unlink(missing_ok=True)

    def test_missing_manifest_warns_once(self):
        with patch.object(game, "_world_warning_roots", set()), patch("builtins.print") as output:
            game.world_access("карта.html")
            game.world_access("gm_notes.md")
            output.assert_called_once_with("public.json не найден, текстовые файлы мира закрыты")

    def test_manifest_cache_reads_once_and_invalidates(self):
        manifest = Path(game.world_root()) / "public.json"
        real_open, real_load = open, json.load
        try:
            manifest.write_text('["gm_notes.md"]', encoding="utf-8")
            with patch.object(game, "_public_cache", {}), \
                    patch.object(game, "world_root", return_value=str(manifest.parent)), \
                    patch.object(game, "open", wraps=real_open, create=True) as opened, \
                    patch.object(game.json, "load", wraps=real_load) as loaded:
                for _ in range(10):
                    self.assertIsNotNone(game.world_access("gm_notes.md"))
                self.assertEqual((opened.call_count, loaded.call_count), (1, 1))
                stamp = manifest.stat()
                os.utime(manifest, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
                self.assertIsNotNone(game.world_access("gm_notes.md"))
                self.assertEqual((opened.call_count, loaded.call_count), (2, 2))
            manifest.write_text('{', encoding="utf-8")
            with patch.object(game, "_public_cache", {}), \
                    patch.object(game, "world_root", return_value=str(manifest.parent)), \
                    patch.object(game, "open", wraps=real_open, create=True) as opened, \
                    patch.object(game.json, "load", wraps=real_load) as loaded:
                for _ in range(10):
                    self.assertIsNone(game.world_access("gm_notes.md"))
                self.assertEqual((opened.call_count, loaded.call_count), (1, 1))
        finally:
            manifest.unlink(missing_ok=True)

    def test_pages_cache_tracks_manifest_and_three_seconds(self):
        manifest = Path(game.world_root()) / "public.json"
        try:
            manifest.write_text('["gm_notes.md"]', encoding="utf-8")
            with patch.object(game, "_pages_cache", {}), \
                    patch.object(game.time, "time", return_value=100) as now, \
                    patch.object(game, "_world_pages", wraps=game._world_pages) as scan:
                self.assertEqual([p["path"] for p in game.world_pages((".md",))], ["gm_notes.md"])
                game.world_pages((".md",))
                self.assertEqual(scan.call_count, 1)
                stamp = manifest.stat()
                manifest.write_text('["secret.md"]', encoding="utf-8")
                os.utime(manifest, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000_000))
                self.assertEqual([p["path"] for p in game.world_pages((".md",))], ["secret.md"])
                self.assertEqual(scan.call_count, 2)
                now.return_value = 104
                game.world_pages((".md",))
                self.assertEqual(scan.call_count, 3)
                manifest.unlink()
                self.assertEqual(game.world_pages((".md",)), [])
        finally:
            manifest.unlink(missing_ok=True)

    def test_nfd_file_is_served_by_nfc_url(self):
        root = Path(game.world_root())
        manifest = root / "public.json"
        name = "мой_файл.md"
        target = root / unicodedata.normalize("NFD", name)
        target.write_bytes(b"SYNTH_NFD")
        async def request():
            async with aiohttp.ClientSession() as session:
                async with session.get(self.base + "/world/" + quote(name)) as response:
                    self.assertEqual(response.status, 200)
                    self.assertEqual(await response.read(), b"SYNTH_NFD")
        try:
            manifest.write_text(json.dumps([name]), encoding="utf-8")
            asyncio.run(request())
            self.assertEqual([p["path"] for p in game.world_pages((".md",))], [name])
            manifest.write_text(json.dumps([unicodedata.normalize("NFD", name)]), encoding="utf-8")
            asyncio.run(request())
        finally:
            target.unlink()
            manifest.unlink(missing_ok=True)

    def test_master_manifest_distinguishes_secret_and_unpublished(self):
        lines = game.folder_manifest()
        secret = next(line for line in lines if "99_x" in line and "plan.md" in line)
        unpublished = next(line for line in lines if "gm_notes.md" in line)
        self.assertIn("СЕКРЕТ МАСТЕРА", secret)
        self.assertNotIn("НЕ ОПУБЛИКОВАНО ИГРОКАМ", secret)
        self.assertIn("НЕ ОПУБЛИКОВАНО ИГРОКАМ", unpublished)
        self.assertNotIn("СЕКРЕТ МАСТЕРА", unpublished)


def access_test(role, rel):
    def test(self):
        status, body = self.responses[role, rel]
        if rel in PUBLIC:
            self.assertEqual(status, 200)
            self.assertEqual(body, self.files[rel])
        elif rel == "party.json":
            if status in (401, 403, 404):
                self.assertNotIn(SECRET.encode(), body)
            else:
                self.assertEqual(status, 200)
                self.assertNotIn(SECRET.encode(), body)
                self.assertEqual(json.loads(body), self.guest_init["party"])
        else:
            self.assertIn(status, (401, 403, 404))
            self.assertNotIn(b"SYNTH_PRIVATE_DOCUMENT", body)
    return test


# One test per file and role: fixing one leak yields its own unexpected success.
for _role in ("anonymous", "guest"):
    for _index, _rel in enumerate(PUBLIC + BLOCKED + PRIVATE + ("party.json",)):
        setattr(WorldAccess, f"test_{_role}_{_index:02d}_" + _rel.replace("/", "_").replace(".", "_"),
                access_test(_role, _rel))


if __name__ == "__main__":
    unittest.main()
