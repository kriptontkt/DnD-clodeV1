"""Resolve the game's data directory from source, installed tools, or a build."""
import json
import os
from pathlib import Path


def data_dir():
    override = os.environ.get("DND_AUTOGM_DATA")
    if override:
        return str(Path(override).expanduser().resolve())

    here = Path(__file__).resolve().parent.parent
    if (here / "data").is_dir():
        return str(here / "data")
    # Copies installed under <data>/tools also work with a custom data folder name.
    if (here / "config.json").is_file() or (here / "campaigns").is_dir():
        return str(here)
    for root in list(here.parents)[:3]:
        candidate = root / "data"
        if candidate.is_dir():
            return str(candidate)
    return str(here / "data")


def server_port(root):
    for name in ("status.json", "config.json"):
        try:
            with open(Path(root) / name, encoding="utf-8-sig") as f:
                port = int(json.load(f)["port"])
            if 0 < port <= 65535:
                return port
        except (OSError, KeyError, TypeError, ValueError):
            pass
    return 8765
