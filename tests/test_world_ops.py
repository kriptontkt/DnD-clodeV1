"""World editing and live map refresh on an isolated synthetic campaign."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

import aiohttp

from test_e2e import Client, ROOT, free_port
from dndapp import game, worldmap
from dndapp.web import ServerThread
from dndapp.worldgen import generate
from tools import gm
from tools.world_ops import WorldError, add_secret, brief, secret_ids, set_object, show


class WorldOperations(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="dnd-world-ops-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.campaign = self.root / "campaigns" / "SyntheticWorld"
        self.campaign.mkdir(parents=True)
        self.world = generate(314, "small", countries=(5, 5))
        self.world["discovered"] = [0]
        (self.campaign / "world.json").write_text(json.dumps(self.world, ensure_ascii=False), encoding="utf-8")
        private = self.campaign / "99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ"
        private.mkdir()
        (private / "world_gm.json").write_text(json.dumps({
            "schema": 1, "pois": {p["id"]: {"secrets": [], "enemies": [], "allies": [], "treasures": []}
                                    for p in self.world["pois"]},
        }), encoding="utf-8")
        (self.root / "config.json").write_text(json.dumps({
            "campaign": "SyntheticWorld", "host_key": "SYNTH_HOST_KEY", "autogm": "off",
            "llm_helpers": False,
        }), encoding="utf-8")
        self.port = free_port()
        game.start(str(self.root), str(Path(ROOT) / "web"), self.port)
        self.server = ServerThread(host="127.0.0.1", port=self.port)
        self.server.start()
        self.assertTrue(self.server.ready.wait(5))
        if self.server.error:
            raise self.server.error
        self.base = f"http://127.0.0.1:{self.port}"
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10))
        self.addAsyncCleanup(self.session.close)
        self.addCleanup(self._stop_server)
        self.addCleanup(game.shutdown)
        self.host = Client(self.base, self.session)
        self.guest = Client(self.base, self.session)
        await self.host.join("Synthetic Host", "", "SYNTH_HOST_KEY")
        await self.guest.join("Synthetic Guest", "Synthetic Hero")
        await self.host.connect()
        await self.guest.connect()
        await self.host.wait(lambda event, _: event == "init")
        await self.guest.wait(lambda event, _: event == "init")
        self.host.events.clear()
        self.guest.events.clear()

    def _stop_server(self):
        self.server.stop()
        self.server.join(5)
        if self.server.loop and not self.server.loop.is_closed():
            self.server.loop.close()

    async def asyncTearDown(self):
        await self.host.close()
        await self.guest.close()

    async def test_world_edit_secret_privacy_and_two_client_refresh(self):
        info = brief(self.campaign)
        self.assertIn("country-0", info)
        self.assertIn("capital-0", info)
        self.assertIn("Открыто игрокам", info)
        output = StringIO()
        with patch.object(gm, "cdir", return_value=str(self.campaign)), \
                patch.object(gm.sys, "argv", ["gm.py", "world", "brief"]), redirect_stdout(output):
            gm.main()
        self.assertIn("country-0", output.getvalue())
        with self.assertRaises(WorldError):
            set_object(self.campaign, "country-0", {"name": "Forbidden Rename"})

        set_object(self.campaign, "country-0", {"desc": "SYNTH_PUBLIC_DESC", "ruler": "SYNTH_RULER"})
        await self.host.wait(lambda event, data: event == "world" and "version" in data)
        await self.guest.wait(lambda event, data: event == "world" and "version" in data)
        self.host.events.clear()
        self.guest.events.clear()

        poi = self.world["pois"][0]
        object_id = poi.get("world_id", poi["id"])
        add_secret(self.campaign, object_id, "SYNTH_PRIVATE_SECRET")
        await self.host.wait(lambda event, data: event == "world" and "version" in data)
        await self.guest.wait(lambda event, data: event == "world" and "version" in data)

        self.assertIn(object_id, secret_ids(self.campaign))
        host_map = await self._map(self.host.token)
        guest_map = await self._map(self.guest.token)
        self.assertIn(object_id, host_map.get("secret_ids", []))
        self.assertNotIn("secret_ids", guest_map)
        self.assertNotIn("SYNTH_PRIVATE_SECRET", json.dumps(host_map, ensure_ascii=False))
        self.assertNotIn("SYNTH_PRIVATE_SECRET", json.dumps(guest_map, ensure_ascii=False))
        self.assertEqual(show(self.campaign, object_id)["gm"]["secrets"], ["SYNTH_PRIVATE_SECRET"])

        async with self.session.get(self.base + "/world/99_%D0%92%D0%95%D0%94%D0%A3%D0%A9%D0%98%D0%99_%D0%9D%D0%95_%D0%9E%D0%A2%D0%9A%D0%A0%D0%AB%D0%92%D0%90%D0%A2%D0%AC/world_gm.json") as response:
            self.assertEqual(response.status, 404)

    async def test_travel_reveals_region_and_turn_hints_name_ids(self):
        target = next(c for c in self.world["countries"] if c["id"] != 0)
        status, result = await self.host.api("engine", cmd=f'travel "{target["capital"]["name"]}"')
        self.assertEqual(status, 200, result)
        party_map = (game.load_party() or {}).get("map", {})
        self.assertIn(target["id"], party_map.get("discovered", []))
        hints = game.world_ahead_lines()
        self.assertTrue(hints)
        self.assertLessEqual(sum(line.startswith("- [") for line in hints), 3)
        self.assertTrue(any("[country-" in line or "[capital-" in line or "[city-" in line
                            or "[poi-" in line for line in hints))

    async def _map(self, token):
        async with self.session.get(self.base + "/map/data", headers={"X-DnD-Token": token}) as response:
            self.assertEqual(response.status, 200)
            return await response.json()


if __name__ == "__main__":
    unittest.main()
