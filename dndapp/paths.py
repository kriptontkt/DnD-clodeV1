"""Папки программы, настройки лаунчера и импорт кампаний из старого сайта DnD local."""
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime

APP_NAME = "DnDClode"
VERSION = "0.3.0"


def resource_dir():
    """Где лежат web/, tools/ и СТИЛЬ_МАСТЕРА.md: рядом с кодом или внутри собранного exe."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def app_dir():
    """Папка с exe (или с исходниками)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def settings_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def default_data_dir():
    """data/ рядом с программой. Для exe из dist\\DnD\\ — data/ в папке проекта (на два уровня выше),
    чтобы пересборка программы не стирала игры."""
    here = app_dir()
    for cand in (here, os.path.dirname(here), os.path.dirname(os.path.dirname(here))):
        d = os.path.join(cand, "data")
        if os.path.isdir(d):
            return d
    return os.path.join(here, "data")


def load_settings():
    p = os.path.join(settings_dir(), "settings.json")
    s = {"data_dir": "", "port": 8765, "recent": []}
    try:
        with open(p, encoding="utf-8") as f:
            s.update(json.load(f))
    except (OSError, ValueError):
        pass
    if not s["data_dir"]:
        s["data_dir"] = default_data_dir()
    return s


def save_settings(s):
    p = os.path.join(settings_dir(), "settings.json")
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def ensure_data(data_dir):
    """Подготовить папку данных: campaigns/, инструменты мастера, файл стиля."""
    os.makedirs(os.path.join(data_dir, "campaigns"), exist_ok=True)
    res = resource_dir()
    src_tools = os.path.join(res, "tools")
    dst_tools = os.path.join(data_dir, "tools")
    if os.path.isdir(src_tools):
        os.makedirs(dst_tools, exist_ok=True)
        backup = None
        for fn in os.listdir(src_tools):
            src = os.path.join(src_tools, fn)
            if fn.startswith((".", "__")) or not os.path.isfile(src):   # __pycache__ и папки — не инструменты
                continue
            dst = os.path.join(dst_tools, fn)
            try:
                if os.path.exists(dst):
                    with open(src, "rb") as reference, open(dst, "rb") as installed:
                        if reference.read() == installed.read():
                            continue
                    if backup is None:
                        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
                        backup = tempfile.mkdtemp(prefix=f"_old_{stamp}_", dir=dst_tools)
                    shutil.copy2(dst, os.path.join(backup, fn))
                fd, tmp = tempfile.mkstemp(prefix=".tool-", dir=dst_tools)
                os.close(fd)
                try:
                    shutil.copy2(src, tmp)
                    os.replace(tmp, dst)
                finally:
                    if os.path.exists(tmp):
                        os.unlink(tmp)
            except OSError as e:
                print("Инструмент мастера не скопирован:", fn, e)
    style = os.path.join(res, "СТИЛЬ_МАСТЕРА.md")
    if os.path.isfile(style) and not os.path.exists(os.path.join(data_dir, "СТИЛЬ_МАСТЕРА.md")):
        shutil.copy2(style, os.path.join(data_dir, "СТИЛЬ_МАСТЕРА.md"))


def find_dnd_local():
    """Папка старого сайта, если она на обычном месте."""
    home = os.path.expanduser("~")
    for cand in (os.path.join(home, "Desktop", "Новая папка", "DnD local"),
                 os.path.join(home, "OneDrive", "Desktop", "Новая папка", "DnD local"),
                 os.path.join(home, "Desktop", "DnD local")):
        if os.path.isdir(os.path.join(cand, "campaigns")):
            return cand
    return ""


SKIP = shutil.ignore_patterns(".DS_Store", "__MACOSX", "__pycache__", "*.tmp", "session.json.bak*",
                              "*.corrupt-*")


def list_import(src_root, data_dir):
    """Кампании в старой папке и есть ли уже такие в новой."""
    src = os.path.join(src_root, "campaigns")
    out = []
    for n in sorted(os.listdir(src)) if os.path.isdir(src) else []:
        if n.startswith(".") or n.startswith("__") or not os.path.isdir(os.path.join(src, n)):
            continue
        out.append({"name": n, "exists": os.path.isdir(os.path.join(data_dir, "campaigns", n))})
    return out


def import_campaigns(src_root, data_dir, names, overwrite=False):
    """Скопировать кампании. Старая папка не меняется. При замене кампания перечитывается из её session.json."""
    from .store import Store
    ensure_data(data_dir)
    done = []
    store = Store(os.path.join(data_dir, "game.sqlite3"))
    try:
        for n in names:
            src = os.path.join(src_root, "campaigns", n)
            dst = os.path.join(data_dir, "campaigns", n)
            if not os.path.isdir(src):
                continue
            if os.path.exists(dst):
                if not overwrite:
                    done.append({"name": n, "status": "уже есть — пропущено"})
                    continue
                shutil.rmtree(dst)
            shutil.copytree(src, dst, ignore=SKIP)
            store.forget(n)   # сообщения возьмутся из скопированного session.json при первом открытии
            done.append({"name": n, "status": "перенесено"})
    finally:
        store.close()
    cfg_new = os.path.join(data_dir, "config.json")
    cfg_old = os.path.join(src_root, "config.json")
    if not os.path.exists(cfg_new) and os.path.exists(cfg_old):
        try:   # перенести выбранную кампанию, правила API и музыку; ключ хоста — новый
            with open(cfg_old, encoding="utf-8-sig") as f:
                old = json.load(f)
            keep = {k: old[k] for k in ("campaign", "mode", "model", "system", "api_key", "reply_require_header")
                    if k in old}
            with open(cfg_new, "w", encoding="utf-8") as f:
                json.dump(keep, f, ensure_ascii=False, indent=1)
        except (OSError, ValueError):
            pass
    return done


RELEASE_ZIP = "DnD_для_друзей.zip"


def find_release_zip():
    """Архив программы для друзей (его собирает build.bat) — хост раздаёт его по /download."""
    here = app_dir()
    for cand in (here, os.path.dirname(here), os.path.dirname(os.path.dirname(here))):
        for p in (os.path.join(cand, RELEASE_ZIP), os.path.join(cand, "dist", RELEASE_ZIP)):
            if os.path.isfile(p):
                return p
    return ""


def version_tuple(v):
    out = []
    for part in str(v or "0").split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)
