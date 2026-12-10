import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
from pathlib import Path
from unittest.mock import patch

from dndapp import paths
from tools import _paths


def test_tools_sync_replaces_different_copy_and_keeps_backup(tmp_path):
    source = tmp_path / "source" / "tools"
    source.mkdir(parents=True)
    (source / "gm.py").write_bytes(b"new")
    (source / "_paths.py").write_bytes(b"shared")
    data = tmp_path / "custom-data"
    installed = data / "tools"
    installed.mkdir(parents=True)
    (installed / "gm.py").write_bytes(b"old")
    with patch.object(paths, "resource_dir", return_value=str(source.parent)):
        paths.ensure_data(str(data))
        paths.ensure_data(str(data))
    backup, = installed.glob("_old_*")
    assert (backup / "gm.py").read_bytes() == b"old"
    assert (installed / "gm.py").read_bytes() == b"new"
    assert (installed / "_paths.py").read_bytes() == b"shared"


def test_data_dir_resolves_source_installed_build_and_override(tmp_path, monkeypatch):
    monkeypatch.delenv("DND_AUTOGM_DATA", raising=False)
    data = tmp_path / "data"
    data.mkdir()
    for tools in (tmp_path / "tools", tmp_path / "dist" / "DnD" / "_internal" / "tools"):
        monkeypatch.setattr(_paths, "__file__", str(tools / "_paths.py"))
        assert Path(_paths.data_dir()) == data
    custom = tmp_path / "custom"
    (custom / "campaigns").mkdir(parents=True)
    monkeypatch.setattr(_paths, "__file__", str(custom / "tools" / "_paths.py"))
    assert Path(_paths.data_dir()) == custom
    monkeypatch.setenv("DND_AUTOGM_DATA", str(data))
    assert Path(_paths.data_dir()) == data
