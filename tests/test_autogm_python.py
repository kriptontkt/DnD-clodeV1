import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dndapp import autogm


class FindPython(unittest.TestCase):
    def test_source_mode_uses_server_python(self):
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(autogm.find_python_dir(), Path(sys.executable).parent)

    def test_frozen_finds_project_venv_next_to_dist(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "DND CLODE v1"
            exe = proj / "dist" / "DnD" / "DnD.exe"
            py = proj / ".venv" / "Scripts" / "python.exe"
            for f in (exe, py):
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text("x")
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(exe)), \
                    patch.dict(os.environ, {"DND_PYTHON": ""}):
                self.assertEqual(autogm.find_python_dir(), py.parent)

    def test_frozen_without_python_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "DnD" / "DnD.exe"
            exe.parent.mkdir(parents=True)
            exe.write_text("x")
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(exe)), \
                    patch.object(autogm.shutil, "which", return_value=None), \
                    patch.dict(os.environ, {"DND_PYTHON": "", "LOCALAPPDATA": tmp}):
                self.assertIsNone(autogm.find_python_dir())

    def test_store_stub_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "DnD" / "DnD.exe"
            exe.parent.mkdir(parents=True)
            exe.write_text("x")
            stub = r"C:\Users\x\AppData\Local\Microsoft\WindowsApps\python.exe"
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(exe)), \
                    patch.object(autogm.shutil, "which", return_value=stub), \
                    patch.dict(os.environ, {"DND_PYTHON": "", "LOCALAPPDATA": tmp}):
                self.assertIsNone(autogm.find_python_dir())


class ToolsRoot(unittest.TestCase):
    def make(self, base, *parts):
        for name in ("gm.py", "engine.py"):
            f = Path(base, *parts, "tools", name)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("x")

    def test_exe_in_dist_uses_project_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            (proj / "dist" / "DnD").mkdir(parents=True)
            (proj / "data").mkdir()
            self.make(proj)
            self.assertEqual(autogm.tools_root(proj / "dist" / "DnD", proj / "data"), proj)

    def test_friends_layout_uses_data_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "DnD"
            (app / "data").mkdir(parents=True)
            self.make(app, "data")
            self.assertEqual(autogm.tools_root(app, app / "data"), app / "data")

    def test_source_mode_keeps_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "data").mkdir()
            self.make(proj)
            self.assertEqual(autogm.tools_root(proj, proj / "data"), proj)


class ManualDiceLines(unittest.TestCase):
    """Мастер написал броски руками: враг не на поле, HP в строке урона без имени."""
    def test_enemy_hp_hidden_hero_kept(self):
        from dndapp import game
        heroes, enemies = {"Алгебра Пацци", "Алгебра"}, {"Латник 1"}
        rx, can = game._names_regex(heroes | enemies)
        ctx = (heroes, enemies, {}, can, rx)
        text = ("🎲 Алгебра Пацци → Матерь, секира: d20: 5 · итого 16 · КД 14 · попадание\n"
                "🎲 Урон: 7d10+6 = 1 + 5 + 8 + 9 + 9 + 2 + 8 + 6 = 48 · HP: 180 → 132\n"
                "🎲 Матерь → Алгебра Пацци, коготь: d20: 12 · итого 17 · КД 15 · попадание\n"
                "🎲 Урон: 2d6 = 7 · HP 60 → 53")
        out = game.public_text(text, ctx).split("\n")
        self.assertNotIn("180", out[1]); self.assertNotIn("132", out[1]); self.assertIn("= 48", out[1])
        self.assertNotIn("КД 14", out[0])
        self.assertIn("КД 15", out[2]); self.assertIn("HP 60 → 53", out[3])
