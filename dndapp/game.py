# -*- coding: utf-8 -*-
"""Игровая логика DnD Clode (перенесена из DnD local/server.py).

Отличия от сайта:
- состояние кампании хранится в SQLite (store.py), а не перезаписываемым session.json;
- рассылка игрокам — через Hub (WebSocket, с догрузкой пропущенного);
- пути задаются configure(), чтобы одна программа работала с любой папкой данных.
Протокол мастера (turn.md → reply.md, заголовок <!-- dnd-reply ... -->) не изменился.
"""
import copy
import fnmatch
import hashlib
import json
import os
import random
import re
import secrets
import shlex
import subprocess
import threading
import unicodedata
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse

from . import chargen, autogm, journal, locgen, paths, recall, sidekick, skins, worldmap
from .engine import board as eboard
from .hub import Hub
from .store import Store

BASE = CAMP = PLAYERS = TURN_FILE = REPLY_FILE = REPLIES = CONFIG = GUIDE_FILE = STATUS_FILE = ""
WEB = ""
PORT = 8765
MAX_BODY = 200_000
INIT_MESSAGES = 150          # столько последних сообщений клиент получает сразу; ранние — по кнопке
EXPORT_EVERY = 600           # раз в 10 минут — копия session.json (для отката на старый сайт и для глаз)

DEFAULT_SYSTEM = """Ты — мастер (Game Master) настольной ролевой игры в духе D&D. Игра идёт на русском языке.

Как устроена игра:
- Игроки пишут действия и реплики своих персонажей одновременно. Ты получаешь их одним сообщением «ХОД N», где перечислены действия каждого персонажа.
- В ответ опиши, что произошло: реакцию мира и NPC, последствия каждого действия. Учитывай действия всех персонажей, никого не пропускай.
- Не решай и не говори за персонажей игроков. Заканчивай ответ ситуацией, на которую игроки могут отреагировать.
- Все кубики бросаешь ты сам, по-настоящему (кодом, а не «из головы»), и показываешь бросок прямо в тексте в момент действия: что бросал, результат, модификаторы, итог. Игроки кубики не бросают.
- Держи канон: помни имена, места, инвентарь и ранее случившиеся события.
- Твой ответ целиком увидят все игроки в общем чате, поэтому не раскрывай в нём секреты, которые персонажи знать не должны."""

lock = threading.RLock()
hub = Hub()
busy = {"api": False}
_stopping = threading.Event()
_background = []
_api_thread = None
store = None
config = {}
players = {}
dirty = {"export": False}


def new_state():
    return {"round": 1, "phase": "collect", "messages": [],
            "ready": [], "rolls": [], "next_id": 1, "pending_turn": None,
            "gm_error": None}


class SessionLoadError(Exception):
    """Сейв кампании повреждён, и живой резервной копии нет — грузить нельзя, затирать нельзя."""


def _replace(src, dst):
    """os.replace с повтором: на Windows файл бывает занят антивирусом или читателем."""
    for i in range(6):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == 5:
                raise
            time.sleep(0.05 * (i + 1))


def _atomic_write(path, writer):
    """Запись через .tmp в той же папке → flush+fsync → замена. Старый файл цел, пока новый не готов."""
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            writer(f)
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def read_json_file(path):
    """(данные, статус): статус 'ok' | 'missing' | 'corrupt'. Не-словарь считается повреждением."""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError):
        return None, "corrupt"
    return (data, "ok") if isinstance(data, dict) else (None, "corrupt")


def quarantine(path):
    """Повреждённый файл не удаляем и не перезаписываем — откладываем рядом с отметкой времени."""
    root, ext = os.path.splitext(path)
    dst = f"{root}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}{ext or '.json'}"
    try:
        _replace(path, dst)
        print(f"ВНИМАНИЕ: файл {path} повреждён, отложен как {dst}")
        return dst
    except OSError as e:
        print(f"ВНИМАНИЕ: файл {path} повреждён и не отложен ({e})")
        return None


def load_json(path, default):
    data, st = read_json_file(path)
    if st == "corrupt":
        quarantine(path)     # иначе следующее сохранение молча затрёт исходник
    elif st == "ok":
        default.update(data)
    return default


def write_json(path, data):
    _atomic_write(path, lambda f: json.dump(data, f, ensure_ascii=False, indent=1))


state = new_state()


def configure(data_root, web_dir, port=8765):
    """Задать папку данных (campaigns/, config.json, turn.md, reply.md…) и папку веб-страниц."""
    global BASE, CAMP, PLAYERS, TURN_FILE, REPLY_FILE, REPLIES, CONFIG, GUIDE_FILE, STATUS_FILE, WEB, PORT, store
    _stop_background()
    BASE = os.path.abspath(data_root)
    WEB = os.path.abspath(web_dir)
    PORT = int(port)
    CAMP = os.path.join(BASE, "campaigns")
    PLAYERS = os.path.join(BASE, "players.json")
    TURN_FILE = os.path.join(BASE, "turn.md")
    GUIDE_FILE = os.path.join(BASE, "МАСТЕРУ.md")
    STATUS_FILE = os.path.join(BASE, "status.json")
    REPLY_FILE = os.path.join(BASE, "reply.md")
    REPLIES = os.path.join(BASE, "replies")
    CONFIG = os.path.join(BASE, "config.json")
    os.makedirs(CAMP, exist_ok=True)
    config.clear()
    config.update(autogm.DEFAULTS)
    config.update(load_json(CONFIG, {"host_key": secrets.token_urlsafe(6), "mode": "manual",
                                     "api_key": "", "model": "claude-sonnet-5-5",
                                     "system": DEFAULT_SYSTEM, "campaign": "Новая игра"}))
    if "сделанные программой" in config["system"]:   # старый текст правил по умолчанию
        config["system"] = DEFAULT_SYSTEM
    if config.get("autogm_profile") != "opus55-low":   # разовый переход: автомастер на Opus 5.5, низкие рассуждения
        config["autogm_model"] = "opus"
        config["autogm_profile"] = "opus55-low"
    autogm.EFFORT = config.get("autogm_effort", "low")
    from . import llm as _llm
    _llm.BACKEND = os.environ.get("DND_HELPER_LLM") or config.get("helper_llm", "haiku")
    _llm.CLAUDE_EXE = config.get("autogm_cmd") or "claude"
    config["port"] = PORT
    players.clear()
    players.update(load_json(PLAYERS, {}))
    if store is not None:
        store.close()
    store = Store(os.path.join(BASE, "game.sqlite3"))
    sidekick.resume()
    _stopping.clear()

DEFAULT_CAMPAIGN = """# {name}

Заметки хоста для мастера (необязательно). Правила, сейвы и лор мастер сам читает из папки этой кампании.
"""


def nfc(s):
    return unicodedata.normalize("NFC", s)


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", nfc(str(s or ""))).strip(" .")
    return s[:60]


def cdir(name=None):
    return os.path.join(CAMP, name or config["campaign"])


def list_campaigns():
    try:
        return sorted(nfc(n) for n in os.listdir(CAMP)
                      if os.path.isdir(os.path.join(CAMP, n)) and not n.startswith("."))
    except OSError:
        return []


def campaign_text():
    try:
        with open(os.path.join(cdir(), "campaign.md"), "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def campaign_meta():
    return load_json(os.path.join(cdir(), "campaign.json"), {"folder": ""})


def campaign_folder():
    return campaign_meta().get("folder") or ""


def start_level():
    try:
        return max(1, min(20, int(campaign_meta().get("start_level") or 1)))
    except (TypeError, ValueError):
        return 1


def apply_start_level():
    """Стартовый уровень кампании: герои ниже него поднимаются (HP по кости хитов и ТЕЛ) — без мастера."""
    lvl = start_level()
    party = load_party()
    if lvl <= 1 or not party:
        return []
    raised = []
    for m in party.get("members", []):
        if not isinstance(m, dict):
            continue
        cur = re.search(r"Ур\.?\s*(\d+)", str(m.get("text", "")))
        if cur and int(cur.group(1)) >= lvl:
            continue
        eng = eboard.Engine(eboard.new_board(), {"members": [m]})
        eng.run(f'level "{m["name"].split()[0]}" {lvl}')
        m.pop("_sheet_touched", None)
        raised.append(m["name"])
    if raised:
        _write_party(party)
        send_all("party", public_party())
        notify_host(f"Стартовый уровень {lvl}: подняты {', '.join(raised)}")
    return raised


def has_journal():
    root = world_root()
    if os.path.isfile(os.path.join(root, "journal.json")):
        return True
    return any("журнал" in p["title"].lower() for p in world_pages())


JOURNAL_PLAN = [
    "## Журнал отряда и карта — строить ПОСТЕПЕННО (у этого мира их ещё нет)", "",
    "Игроки видят на сайте вкладку «Журнал отряда», как только в корне папки мира появится journal.json.",
    "Не делать всё сразу — первый ответ не должен задерживаться. За каждый ход добавлять один кусок",
    "вместе с обычным ответом (формат — в инструкции мастеру в проекте):",
    "  ход 1 — journal.json: title, party, when, heroes (карточки по сейву/правилам);",
    "  ход 2 — quests, tails, done;  ход 3 — codex: важные лица;  ход 4 — realms/factions;",
    "  ход 5 — clues и codex: места/силы;  ход 6 — rules (шпаргалка) и, если карты нет, простая",
    "  карта 03_МИР/Карта_мира.html (одна SVG-страница, без скриптов извне).",
    "Только то, что знают герои. Дальше обновлять при изменениях (как party.json).", ""]


TEXT_EXT = (".txt", ".md", ".json", ".csv")
HIDDEN_RE = re.compile(r"(^|/)99_|не.открывать|скрыт|ведущего|конспект", re.I)   # то, что игрокам видеть нельзя
SAVE_RE = re.compile(r"save|сейв|сохран|архив|откат", re.I)   # сейвы игрокам не показываем — у них есть журнал
WEB_TYPES = {".html": "text/html; charset=utf-8", ".htm": "text/html; charset=utf-8",
             ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
             ".gif": "image/gif", ".webp": "image/webp", ".svg": "image/svg+xml",
             ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8",
             ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8"}


def world_root():
    folder = campaign_folder()
    return os.path.expanduser(folder) if folder else cdir()


_pages_cache = {}
_world_warning_roots = set()
_READ_PUBLIC = object()
_public_cache = {}


def _world_path(rel, root):
    """Resolve NFC URLs against actual filesystem names, including NFD segments."""
    full = os.path.join(root, rel.replace("\\", "/"))
    if not os.path.lexists(full):
        current = root
        for part in rel.replace("\\", "/").split("/"):
            candidate = os.path.join(current, part)
            if not os.path.lexists(candidate):
                try:
                    matches = [name for name in os.listdir(current) if nfc(name) == nfc(part)]
                except OSError:
                    return os.path.realpath(full)
                if len(matches) != 1:
                    return os.path.realpath(full)
                candidate = os.path.join(current, matches[0])
            current = candidate
            if not os.path.realpath(current).startswith(root + os.sep):
                return os.path.realpath(current)
        full = current
    return os.path.realpath(full)


def world_hard_denied(rel, root):
    root = os.path.realpath(root)
    rel = nfc(rel.replace("\\", "/"))
    full = _world_path(rel, root)
    try:
        canonical = nfc(os.path.relpath(full, root).replace(os.sep, "/"))
    except ValueError:
        return True
    return bool(not full.startswith(root + os.sep)
                or any(p.startswith(".") for p in rel.split("/"))
                or any(p.startswith(".") for p in canonical.split("/"))
                or HIDDEN_RE.search(rel) or HIDDEN_RE.search(canonical)
                or (canonical.lower().endswith(TEXT_EXT)
                    and (SAVE_RE.search(rel) or SAVE_RE.search(canonical)))
                or canonical.lower() in ("campaign.md", "public.json")
                or os.path.basename(canonical).lower() == "world_gm.json")


def _public_stamp(root):
    manifest = os.path.realpath(os.path.join(root, "public.json"))
    try:
        st = os.stat(manifest)
        return manifest, st.st_mtime_ns, st.st_size
    except FileNotFoundError:
        return (manifest, -1, -1) if os.path.lexists(os.path.join(root, "public.json")) else None
    except OSError:
        return manifest, -1, -1


def _public_patterns(root):
    stamp = _public_stamp(root)
    if stamp is None:
        return None
    path = stamp[0]
    with lock:
        cached = _public_cache.get(path)
        if cached and cached[0] == stamp:
            return cached[1]
        patterns = ()
        if path.startswith(root + os.sep) and stamp[1] != -1:
            try:
                with open(path, encoding="utf-8") as f:
                    value = json.load(f)
                if isinstance(value, list) and all(isinstance(p, str) for p in value):
                    patterns = tuple(value)
            except (OSError, ValueError):
                pass
        _public_cache[path] = (stamp, patterns)
        return patterns


def world_access(rel, root=None, patterns=_READ_PUBLIC, warn=True):
    """Return (file|party, canonical path, MIME), or None. Never read file bodies.

    patterns=None selects the no-manifest policy for the names-only audit.
    """
    root = os.path.realpath(world_root() if root is None else root)
    rel = rel.replace("\\", "/")
    if world_hard_denied(rel, root):
        return None
    full = _world_path(rel, root)
    try:
        canonical = os.path.relpath(full, root).replace(os.sep, "/")
    except ValueError:
        return None
    name = canonical.lower()
    if not os.path.isfile(full):
        return None
    if os.path.basename(name) == "world.json":
        return ("world", full, "application/json; charset=utf-8") if name == "world.json" else None
    if name in ("party.json", "journal.json", "chronicle.json"):
        return ("party" if name == "party.json" else "file", full,
                "application/json; charset=utf-8")
    ctype = WEB_TYPES.get(os.path.splitext(name)[1])
    if not ctype:
        return None
    if patterns is _READ_PUBLIC:
        patterns = _public_patterns(root)
    if patterns is None and name.endswith((".html", ".htm")) and "журнал" in os.path.basename(name):
        return None
    if patterns is None:
        if warn and root not in _world_warning_roots:
            _world_warning_roots.add(root)
            # app.py tees stdout to app.log; no campaign names in the warning.
            print("public.json не найден, текстовые файлы мира закрыты")
        if name.endswith(TEXT_EXT):
            return None
    elif not any(fnmatch.fnmatchcase(nfc(canonical), nfc(p.replace("\\", "/"))) for p in patterns):
        return None
    return "file", full, ctype


def world_pages(exts=(".html", ".htm")):
    """Cache listings for 3 seconds; manifest edits invalidate immediately."""
    root = os.path.realpath(world_root())
    key = root, tuple(exts), _public_stamp(root)
    hit = _pages_cache.get(key)
    if hit and time.time() - hit[0] < 3:
        return hit[1]
    pages = _world_pages(exts)
    for previous in list(_pages_cache):
        if previous[:2] == key[:2]:
            del _pages_cache[previous]
    _pages_cache[key] = time.time(), pages
    return pages


def _world_pages(exts=(".html", ".htm")):
    """Открытые файлы мира для игроков: HTML — вкладки рядом с чатом, тексты — вкладка «Файлы»."""
    root, pages = world_root(), []
    html = exts == (".html", ".htm")
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if not d.startswith("."))
        if dp[len(root):].count(os.sep) >= 3:
            dns[:] = []
        for fn in sorted(fns):
            rel = os.path.relpath(os.path.join(dp, fn), root).replace(os.sep, "/")
            if fn.lower().endswith(exts) and world_access(rel, root=root):
                title = os.path.splitext(nfc(fn))[0].replace("_", " ")
                if html and "журнал" in title.lower():
                    title = "Журнал (старый)"
                pages.append({"path": nfc(rel), "title": title})
    if html and world_access("journal.json", root=root):
        pages.insert(0, {"path": "#journal", "title": "Журнал отряда"})
    return pages[:40]


def folder_manifest():
    """Список файлов папки игры (правила, сейвы, лор) — чтобы мастер сам всё изучил."""
    folder = campaign_folder()
    root = world_root()
    shown = folder or f"DnD local/campaigns/{config['campaign']} (папка самой кампании)"
    if not os.path.isdir(root):
        return [f"Папка игры: {folder} — НЕ НАЙДЕНА на компьютере хоста."]
    files = []
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if not d.startswith(".") and d != "scenes")
        if dp[len(root):].count(os.sep) >= 3:
            dns[:] = []
        for fn in sorted(fns):
            if fn.startswith(".") or fn.endswith(".tmp") or (dp == root and (
                    fn in ("campaign.json", "campaign.md", "party.json") or re.match(r"session.*\.json$", fn))):
                continue
            full = os.path.join(dp, fn)
            try:
                st = os.stat(full)
            except OSError:
                continue
            files.append((nfc(os.path.relpath(full, root)), st.st_size, st.st_mtime))
    saves = [f for f in files if re.search(r"save|сейв|сохран", os.path.basename(f[0]), re.I)
             and f[0].lower().endswith(TEXT_EXT)]
    def save_key(f):   # сначала номер версии из имени (v0.2 > v0.1), потом дата изменения
        return ([int(n) for n in re.findall(r"\d+", os.path.basename(f[0]))], f[2])
    newest = max(saves, key=save_key)[0] if saves else None
    if not files:
        return ["(в папке кампании нет материалов — мастер работает только по описанию выше)"]
    if config.get("autogm", "auto") != "off":
        # Автомастер: каждый запуск — продолжение, а не «первый ответ». Полное изучение папки
        # на каждом ходу раздувало ход до сотен тысяч токенов.
        lines = [f"Папка игры: {shown}", "",
                 "АВТОМАСТЕР: папку целиком НЕ изучать и конспект НЕ переписывать — всё для хода уже в этом файле.",
                 "Нужна деталь — python tools/gm.py search <файл> <слово> или tail <файл> 40.",
                 "Файлы больше ~60 КБ целиком не открывать. Список файлов (для поиска):", ""]
    else:
        lines = None
    if lines is None:
        lines = [f"Папка игры: {shown}", "",
             "ПЕРЕД ПЕРВЫМ ОТВЕТОМ в этом мире мастер сам изучает папку и продолжает с последней сцены сейва.",
             "Если есть КОНСПЕКТ МАСТЕРА и он новее правил/лора/скрытого — читать только его и ТЕКУЩИЙ СЕЙВ,",
             "а полные файлы открывать точечно (поиском), когда нужна деталь. Если конспекта нет или он устарел —",
             "прочитать «читать первым»/README, правила, сейв, лор, скрытое и записать конспект (см. инструкцию мастеру).",
             "Дальше вести игру, сейвы и журналы по правилам из этой папки. Список файлов:", ""]
    for rel, size, mt in files[:200]:
        tags = []
        if rel == newest:
            tags.append("ТЕКУЩИЙ СЕЙВ")
        elif (rel, size, mt) in saves:
            tags.append("старый сейв")
        if rel == "journal.json":
            tags.append("ЖУРНАЛ ОТРЯДА — данные вкладки на сайте, вести мастеру")
        if re.search(r"конспект", os.path.basename(rel), re.I):
            tags.append("КОНСПЕКТ МАСТЕРА — читать вместо полных правил, лора и скрытого")
        if world_hard_denied(rel, root):
            tags.append("СЕКРЕТ МАСТЕРА")
        elif not world_access(rel, root=root):
            tags.append("НЕ ОПУБЛИКОВАНО ИГРОКАМ")
        if not rel.lower().endswith(TEXT_EXT):
            tags.append("не текст, читать не обязательно")
        elif size > 60 * 1024:
            tags.append("БОЛЬШОЙ — целиком не читать, только gm.py search/tail")
        lines.append(f"- {rel} ({max(1, size // 1024)} КБ, изменён {time.strftime('%Y-%m-%d %H:%M', time.localtime(mt))})"
                     + (" [" + "; ".join(tags) + "]" if tags else ""))
    return lines


def write_text(path, text):
    _atomic_write(path, lambda f: f.write(text))


blocked_saves = set()   # кампании, чей сейв не загрузился: их session.json не трогаем
SESSION_BAKS = 3


def session_baks(path):
    return [f"{path}.bak{i}" for i in range(1, SESSION_BAKS + 1)]


def load_session(folder):
    """Состояние кампании. Нет файла — новая игра. Битый — берём bak1..bak3, битый откладываем.
    Битые все — SessionLoadError, ни один файл не меняется."""
    path = os.path.join(folder, "session.json")
    data, st = read_json_file(path)
    if st == "ok":
        return data, None
    for bak in session_baks(path):
        bdata, bst = read_json_file(bak)
        if bst == "ok":
            moved = quarantine(path) if st == "corrupt" else None
            why = "повреждён" if st == "corrupt" else "пропал"
            note = (f"session.json {why}, загружена резервная копия {os.path.basename(bak)}"
                    + (f"; повреждённый файл сохранён как {os.path.basename(moved)}" if moved else "")
                    + ". Последние сообщения после этой копии могли потеряться.")
            print("ВНИМАНИЕ:", note)
            return bdata, note
    if st == "missing":
        return new_state(), None
    raise SessionLoadError(
        f"Сейв кампании повреждён: {path}. Резервных копий нет или они тоже повреждены. "
        "Файлы не тронуты — восстановите session.json из копии (session-*.json в папке кампании) "
        "или выберите другую кампанию.")


def load_campaign(name):
    """Переключение кампании. Сначала база; если кампании в базе ещё нет — импорт из её session.json.
    При SessionLoadError текущая кампания и её состояние не меняются."""
    os.makedirs(cdir(name), exist_ok=True)
    loaded, note = store.load(name), None
    if loaded is None:
        loaded, note = load_session(cdir(name))          # старый сейв сайта → в базу
        imported = new_state()
        imported.update(loaded)
        imported.pop("players", None)
        imported.pop("actions", None)
        store.save(name, imported)
        if loaded.get("messages"):
            print(f"Кампания «{name}» перенесена в базу: {len(loaded['messages'])} сообщений.")
        loaded = store.load(name)
    if config.get("campaign") and config["campaign"] != name and state.get("messages") is not None:
        export_session()                                  # уходим с кампании — оставить свежую копию
    config["campaign"] = name
    blocked_saves.discard(name)
    if not os.path.exists(os.path.join(cdir(), "campaign.md")):
        write_text(os.path.join(cdir(), "campaign.md"), DEFAULT_CAMPAIGN.format(name=name))
    fresh = new_state()
    fresh.update(loaded)
    fresh.pop("players", None)
    fresh.pop("actions", None)
    state.clear()
    state.update(fresh)
    if note:
        state["gm_error"] = note
    write_status()
    return note


def export_session():
    """Копия состояния в session.json папки кампании — читаемый экспорт и путь назад на старый сайт.
    Источник истины — база; этот файл программа сама не читает, пока кампания есть в базе."""
    name = config.get("campaign")
    if not name or name in blocked_saves or not state.get("messages"):
        return
    try:
        write_json(os.path.join(cdir(name), "session.json"), state)
        dirty["export"] = False
    except OSError as e:
        print("Не удалось записать session.json:", e)


def write_status():
    """status.json — ход, фаза и порт для инструментов мастера (gm.py)."""
    msgs = state.get("messages") or []
    recent = [m for m in msgs if m["kind"] == "action" and m.get("round") == state["round"]]
    for kind in ("turn", "gm"):
        last = next((m for m in reversed(msgs) if m["kind"] == kind), None)
        if last:
            recent.append(last)
    recent.sort(key=lambda m: m["id"] if isinstance(m.get("id"), int) else 0)
    try:
        write_json(STATUS_FILE, {"campaign": config.get("campaign"), "round": state["round"],
                                 "phase": state["phase"], "port": PORT,
                                 "ready": len(state.get("ready") or []), "messages": recent,
                                 "gm_seconds_last": (state.get("gm_times") or [None])[-1],
                                 "gm_seconds_avg": (sum(state["gm_times"]) // len(state["gm_times"]))
                                 if state.get("gm_times") else None})
    except OSError as e:
        print("Не удалось записать status.json:", e)


def save(strict=False):
    """strict=True — ошибку записи пробрасывать (публикация ответа мастера должна знать, что сейв лёг)."""
    try:
        if config["campaign"] in blocked_saves:
            raise OSError(f"сейв кампании «{config['campaign']}» не загрузился — сохранять поверх нельзя")
        store.save(config["campaign"], state)
        dirty["export"] = True
        write_json(PLAYERS, players)
        write_status()
    except Exception as e:   # OSError или sqlite3.Error
        print("Не удалось сохранить сессию:", e)
        if strict:
            raise OSError(str(e)) from e


WORLD_CREATION_GUIDE = (
    "## СОЗДАНИЕ НОВОГО МИРА",
    "Если в turn.md отмечено создание нового мира, сначала прочитай анкеты и пожелания игроков.",
    "До написания лора вызови python tools/gm.py worldgen с параметрами по пожеланиям:",
    "  --size small|medium|large, --countries MIN MAX (5–12), --sea normal|water|land|archipelago,",
    "  --climate normal|cold|hot|dry|wet, --danger low|normal|high, --seed необязательно.",
    "По сводке карты используй те же названия стран, столиц и городов. Развивай шаблонные описания в лоре, географию и названия сохраняй.",
    "Если карта уже создана хостом, получи её сводку через python tools/gm.py worldgen --summary. Не перегенерируй её.",
    "После генерации выполни python tools/gm.py world brief; по пожеланиям игроков оживи описания стран и столиц через world set (только эти объекты на создании мира).",
    "Переименовывай только ID, которых ещё нет в строке «Открыто игрокам» из world brief. Открытые игрокам названия не менять.",
    "По ходу игры смотри раздел «Впереди» в turn.md и оживляй не больше 1–3 ближайших объектов за ход командами world show/set.",
    "Для точек интереса рядом с отрядом заранее добавляй тайну командой world secret. Тайна хранится только в world_gm.json; в публичный desc её не помещай.",
    "Команды мира: python tools/gm.py world brief | show <id> | set <id> name=… desc=… [ruler=… character=… resources=…] | secret <id> \"текст\".",
    "Если лор уже написан или это существующая кампания без отметки создания мира, не запускай генерацию автоматически.",
)


GUIDE_LINES = [
    "# МАСТЕРУ — постоянная инструкция (читать один раз за сессию)", "",
    autogm.BACKGROUND_GUIDE, "",
    *WORLD_CREATION_GUIDE, "",
    "## ГЛАВНОЕ (важнее любых форматов ниже)",
    "- Мир логичен. Каждый NPC действует из своей цели. Важный NPC (торгуется, требует, угрожает, ведёт",
    "  свою игру) получает СКРЫТУЮ карточку: agenda \"Имя\" want=\"…\" offer=\"…\" threat=\"…\" truth=\"…\".",
    "  Карточки NPC сцены сервер кладёт в turn.md («Цели NPC в этой сцене») — говори ИЗ них.",
    "  Сказал или пообещал важное — agenda \"Имя\" said=\"…\". Условия поменялись — обнови карточку.",
    "- Сделка должна быть нужна ОБЕИМ сторонам: у NPC должен быть реальный рычаг на героя.",
    "  Рычага нет — NPC это понимает и меняет тактику, а не повторяет одно и то же туманом.",
    "- Не зависать: «NPC стоит и ждёт» — максимум два хода; отказ дважды — NPC делает свой ход.",
    "- Журнал живой: изменилась цель отряда — quest; узнали важное — clue. Задания важнее улик.",
    "- Игрокам — только сцена. Служебные пометки («Понял как…», «без бросков») не писать.",
    "- В заявках игроков «в кавычках» — ДЕЙСТВИЯ героя, без кавычек — его прямая речь. Не путать.",
    "- Реплики в ответе — как в пьесе: с новой строки «Имя: слова». Без тире, «— говорит он» и «>».", "",
    "Ход, заявки игроков и строка-заголовок ответа — в turn.md (читать каждый ход).",
    "Стиль ответов — СТИЛЬ_МАСТЕРА.md в папке программы (читать один раз до первого хода).", "",
    "## БЫСТРЫЙ ХОД (цель — 3–4 действия мастера на ход)",
    "1. Прочитать turn.md. В нём уже есть: последний ответ и ход целиком, выжимка ранних ходов, поле боя,",
    "   анкеты и раздел «Из записей мира» — абзацы скрытого/конспекта/лора/сейва по именам из этого хода.",
    "   Искать по файлам вручную — только если нужной детали там нет.",
    "2. ВСЕ броски хода — ОДНИМ вызовом: python tools/engine.py stage с героями и врагами в одном списке",
    "   (вне поля — команды roll/check). Не бросать по одному.",
    "3. Записать reply.md: заголовок, текст, в конце блок <!--engine … --> (урон, перемещения, предметы).",
    "   В заголовок добавь метки time=~ЧЧ:ММ (или утро/день/вечер/ночь), scene=… и place=\"…\" при изменении сцены.",
    "   Метку combat=start|on|end ставь всегда по состоянию боя: это дешевле отдельных команд.",
    "   Внутри города/подземелья отряд перешёл к другому зданию — метка loc=\"Кузня …\" (см. turn.md «План места»).",
    "4. Сейв/конспект/скрытое — только когда в ходе случилось важное (новый факт, смерть, веха), не каждый ход.",
    "   party.json движок обновляет сам: HP (hp), мана (res), инвентарь (item/give/take), часы угроз (clock).",
    "   Руками — только заголовок и редкие поля. Те же команды — в блок <!--engine … --> ответа:",
    "     item Алгебра +\"Зелье лечения\" x2 note=\"2d4+2\"   ·   item Игорян -Стрелы x3   ·   give Алгебра Игорян Зелье",
    "     money Алгебра +150  ·  money Игорян -5 сер  ·  money Алгебра =200 — ДЕНЬГИ (один кошелёк «Деньги» на героя;",
    "       не заводить «Кошель …» отдельной вещью — монеты всегда сюда)",
    "     take F5 Алгебра (добыча сундука на поле → в инвентарь)   ·   clock \"Орден ищет Магистра\" +1 max=6",
    "     quest \"Держать небо\" done=\"луну толкнули\"  ·  quest \"Найти мать\" new kind=personal tag=\"Личное\"",
    "     quest \"Держать небо\" tag=\"Отложено\"  ·  quest \"…\" step=\"Добрались до храма\" state=done  ·  fail=\"…\"",
    "     clue \"Ошейник\" text=\"знак как у культа\" src=\"Ход 118\"  ·  when \"День 19 · утро\" — ЖУРНАЛ (journal.json),",
    "       применяется при публикации. Журнал ведётся только в journal.json (команды движка quest/clue или правка файла), экран обновится сам.",
    "     place \"Мельница · Серый Брод\" scene=plain title=\"День 18 · вечер · у мельницы\" — ОТРЯД СМЕНИЛ МЕСТО:",
    "       плашка при входе, заголовок и фон у игроков. Без этой строки у них остаётся старое место!",
    "     level \"Тока\" 12 — поднять уровень героя (HP пересчитается по кости хитов и ТЕЛ); level all 12 — всем.",
    "       Сказал игрокам «вы 12 уровня» — СРАЗУ выполни level, иначе лист останется 1 уровня.",
    "     at \"Тока\" \"у склада\" — где сейчас герой, если отряд разошёлся; at all \"таверна\" — снова вместе.",
    "     agenda \"Мирра\" want=\"…\" offer=\"…\" threat=\"…\" truth=\"…\" [said=\"…\"] [mood=… state=…] — СКРЫТЫЕ цели",
    "       важного NPC (99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ/npc_agenda.json); said дописывается, остальное заменяется; del — убрать.",
    "     npc Йенна icon=🦊 d=\"лиса\" — новый важный NPC: имя будет цветным в тексте (Пацци читает вслух — так легче).",
    "     npc Трактирщик card=\"ворчлив, жаден; знает: слухи о волках у мельницы, цены на ночлег\" — карточка",
    "       второстепенного NPC: игроки смогут болтать с ним между ходами (💬, отвечает локальная нейросеть строго",
    "       по карточке). В карточку — только то, что NPC может сказать вслух. Секретов и сюжетных NPC — никогда.",
    "       Разговоры приходят в turn.md разделом «Разговоры с NPC»; сказал лишнее — поправь в ответе. card=\"\" — убрать.",
    "Время ответа пишется в data/замеры_мастера.csv (секунды от «Готов» до публикации).", "",
    "Кубики бросает мастер: по-настоящему (кодом), показывая броски в тексте ответа.",
    "ПОРЯДОК ОТВЕТА В БОЮ: игроки пишут действия на ту картину, что прочитали. Поэтому сначала разрешить ИХ заявки,",
    "  потом ходят враги (между собой по инициативе), и текст заканчивается последним ходом врагов. Враги никогда",
    "  не ходят раньше заявок игроков. Реакции героев — сами, по постоянным указаниям из правил кампании.",
    "Инструменты: tools/gm.py turn [--force] — сводка хода; tools/gm.py note «…» — в скрытый файл (ДО бросков);",
    "  tools/combat.py — счёт боя (atk, area, check, death, round, sync); tools/gm.py publish — проверить публикацию.",
    "Схема боя/места: сохранить SVG в папку мира scenes/ (например scenes/boy_hod12.svg) и вставить в ответ",
    "отдельной строкой [[img: scenes/boy_hod12.svg]] — картинка появится в чате. Делать в боях и по просьбе игроков.",
    "Панель отряда: после ответа обновлять party.json в корне папки мира — игроки сразу видят её над чатом.",
    'Формат: {"title": "День 4 · тракт к Цитадели", "members": [{"name": "Алгебра Пацци",',
    '  "bars": [{"label": "HP", "cur": 34, "max": 52, "color": "red"}, {"label": "Мана", "cur": 80, "max": 120, "color": "blue"}],',
    '  "text": "Ур. 6 · состояния: ранен",',
    '  "items": ["Плащ", {"name": "Зелье лечения", "qty": 2, "note": "2d4+2 HP"}]}]}',
    "(color: red, blue, green, gold; items — инвентарь персонажа, обновлять при находках, тратах и покупках; только открытое игрокам).",
    "Дополнительно в party.json (по желанию): \"combat\": {\"round\": 2, \"order\": [{\"name\": \"Алгебра\", \"side\": \"us\"},",
    "  {\"name\": \"Скаль\", \"side\": \"them\", \"state\": \"ранен\", \"now\": true}]} — трекер боя (появление = баннер «БОЙ!»; убрать после боя);",
    "  \"clocks\": [{\"name\": \"Корабль Ордена\", \"cur\": 1, \"max\": 4, \"note\": \"18 Листопада\"}] — часы угроз, видны всем;",
    "  \"weather\": \"rain|snow|fog|embers|ash|leaves|none\" — погода поверх чата.",
    "  \"achievements\": [{\"icon\": \"💀\", \"t\": \"Право Когтя\", \"who\": \"Алгебра\", \"d\": \"оторвал голову вожаку\"}] — ачивки за смешное",
    "  и эпичное; новая ачивка всплывает у всех. Выдавать редко, с юмором.",
    "  Ачивки и уровень героя («Ур. N» в text) открывают игрокам облик фишки (🎨: цвет, рамка, аура, эмблема —",
    "  значок ачивки). Поэтому в ачивке точный icon и who (имя героя; «оба»/«все» — каждому).",
    "  \"scene\": фон локации — dungeon, forest, jungle, plain, mountains, sea, shore, desert, frost, cursed, town, castle",
    "  (время суток берётся из «~ЧЧ:ММ» в title); \"place\": «Рысья Падь · Шаррах» — при смене места у всех заставка.",
    "  Своя картинка: положить в папку мира backgrounds/<сцена>.jpg|png|webp — заменит нарисованный фон.",
    "  \"recap\": {\"title\": \"Ранее…\", \"text\": \"…\"} — «Ранее в сериях» (обновлять при сохранении);",
    "  \"npc\": [{\"n\": \"Йенна\", \"re\": \"Йенн[а-яё]*\", \"icon\": \"🦊\", \"c\": \"#e2702f\", \"d\": \"кто это\"}] — значки NPC в тексте;",
    "  \"map\": {…} — фигурка на карте мира: ставится командой travel (см. ниже), руками не трогать;",
    "  у members — \"sheet\": лист персонажа по клику на имя (stats, kv, abil, status, gear); kv — пары [\"КД\",\"15\"].",
    "Голосование в ответе: строка [[vote: Вариант 1 | Вариант 2 | Вариант 3]] — у игроков кнопки, итог придёт в turn.md.",
    "Летопись: chronicle.json в папке мира — [{\"ch\": \"Глава 3. Лиса\", \"items\": [{\"d\": \"13 Листопада\", \"t\": \"…\", \"r\": 62}]}] (r — номер хода).",
    "Эффекты в тексте ответа (отдельной строкой, игроки видят только эффект): [[fx: shake]] — тряска, [[fx: flash]] — вспышка,",
    "  [[fx: dark]] — затемнение. Броски «d20: 20» и «d20: 1» в строках 🎲 сами дают анимацию крита/провала.",
    "Голосования игроков и мастера — их итоги приходят в turn.md.",
    "",
    "## Движок: листы, поле боя, броски (DnD Clode)",
    "Герои — party.json (как раньше). Враги/NPC — юниты поля. Сводка поля (клетки, местность, укрытия,",
    "расстояния, метки игроков) — в turn.md, раздел «Поле боя». Клетка = 1,5 м, координаты как F7.",
    "Броски ДО ответа — одним вызовом, в черновик (игроки не увидят урон раньше текста):",
    "  python tools/engine.py stage <<'EOF'",
    "  atk Алгебра \"Латник 1\" +9 1d8+3",
    "  save \"Латник 1-3\" ЛОВ 16 4d10 half label=Звезда by=Алгебра",
    "  res Алгебра Мана -6",
    "  EOF",
    "  → печатает готовые строки 🎲 для текста. Черновик применится сам при публикации ответа.",
    "  engine.py stage show — что в черновике; engine.py stage drop — выбросить черновик.",
    "Без бросков (перемещения, состояния, новые враги) — блоком в конце reply.md, игроки его не видят:",
    "  <!--engine",
    "  move \"Латник 2\" H6",
    "  cond Игорян +отравлен 2",
    "  add them \"Арбалетчик\" x2 hp=16 ac=13 speed=9 at=T4",
    "  next",
    "  -->",
    "Фигурки фишек (icon=…): knight рыцарь, soldier латник, skeleton, zombie мертвец, mage, priest жрец, ogre,",
    "  dragon, wolf, beast пантера/рысь, goblin, archer лучник/разбойник, cultist культист, ghost призрак.",
    "  Для героя — поле \"icon\" в его записи party.json. Иначе — эмодзи (icon=🛡) или буквы имени.",
    "Все команды: board, add, del, show, hp, res, cond, move, atk, save, check, roll, init, next, round —",
    "  описание в начале dndapp/engine/board.py или python tools/engine.py help.",
    "Туман войны: fog on|off, light 9 (радиус света в метрах). В пещере/подземелье/склепе включается сам.",
    "  Враги в темноте игрокам не показываются вообще — сводка в turn.md пишет, кого они НЕ видят.",
    "Карта мира: отряд двигать командой travel \"Место\" (имя места с карты, см. turn.md «Карта мира») или travel x,y",
    "  place=\"…\" — фигурка переезжает, след дорисовывается анимацией у игроков. party.json map руками не править.",
    "Планы хода: в бою (после init) игроки тащат фишку — это «призрак» с путём. В ходе — «Планы перемещения»",
    "  (метры, рывок, ⚠ атака по возможности — реши реакцию врага). Фишки встают САМИ при публикации ответа.",
    "  Остановили героя — move в черновике/блоке (план снимется). Укрытия считать с новых мест — «plans» в черновике.",
    "  КД врагов игрокам не видна: программа сама убирает «· КД N» из строк 🎲 по врагам.",
    "Погода: weather rain|snow|fog|ash|embers|none (снега, болото, пещера, склеп, проклятые земли — сама).",
    "Предметы: сундуки и шкафы (замок 0–3), телеги, мешки, ящики, стойки. Игрок подходит, жмёт на предмет —",
    "  мини-игра «отмычки» или «обыскать»; итог приходит ЗАЯВКОЙ игрока (🗝/🔎/💪/📦). Ты описываешь, что внутри.",
    "  🗝 — мини-игра даёт только ПРЕИМУЩЕСТВО или ПОМЕХУ: брось Ловкость рук (+ воровские инструменты) против СЛ",
    "  из заявки и в блоке поставь итог: obj F5 open (вскрыт) / obj F5 jammed (заклинило) / ничего (не вышло, можно ещё).",
    "  «💪 выломать» — бросок СИЛ (Атлетика) против замка: простой 12, хороший 15, мастерский 18.",
    "  Заранее: prop сундук F5 lock=2 trap=\"игла с ядом\" loot=\"40 зм\"; после: obj F5 open|jammed|broken.",
    "  Ловушка/добыча в turn.md видны только тебе. Тракт с телегами: board road (или feature=road).",
    "Поле по местности: board forest|jungle|plain|mountains|sea|shore|desert|frost|cursed|town|castle|dungeon|cave|swamp|crypt [24x16].",
    "  Новое поле и board off убирают фишки прошлого боя; перенести их на новое поле — board <местность> keep.",
    "ПОЛЕ ДОЛЖНО СОВПАДАТЬ С ТЕКСТОМ. Описал сцену — переведи её в команды того же блока:",
    "  особенности: board cave feature=hall (круглый зал), lake, clearing, pass (ущелье), bridge, square, ring;",
    "  АРЕНА: board arena (песчаный овал 26x18, трибуны-стены, ворота слева/справа, колонны, стойки с оружием);",
    "  дорисовка: paint вода circle M8 3 · paint стена line A5-H5 · paint пол rect C3-F6 · prop валун F5 G6 ·",
    "  prop дерево A1-D4 density=0.3 · prop нет F5. Местности paint: вода, мелководье, стена, скала, пол, трава,",
    "  земля, песок, грязь, снег, лёд, доски, дорога, топь, лава. Декорации prop: дерево, ель, валун, камень, ящик,",
    "  бочка, колонна, статуя, сталагмит, грибы, костёр, шатёр, надгробие, кости, бревно, камыш…",
    "Итог блока из ответа — replies/last.json (engine, engine_error).",
]


def write_guide():
    """МАСТЕРУ.md — то, что раньше повторялось в каждом turn.md (~40 строк)."""
    try:
        write_text(GUIDE_FILE, "\n".join(GUIDE_LINES) + "\n")
    except OSError as e:
        print("Не удалось записать МАСТЕРУ.md:", e)


# ---------- анкета героя ----------
FORM_FIELDS = [
    ("name", "Имя персонажа", False, "Как зовут героя"),
    ("gender", "Пол", False, "он / она — как к герою обращаться"),
    ("race", "Раса / происхождение", False, "человек, эльф, полудемон…"),
    ("cls", "Класс / роль", False, "воин, маг, плут, жрец… или своё"),
    ("age", "Возраст и внешность", True, "рост, лицо, шрамы, одежда — то, что видно с первого взгляда"),
    ("persona", "Характер", True, "как говорит, чего не терпит, привычки"),
    ("abilities", "Способности и приёмы", True, "по одной на строку: что умеет герой. Мастер даст цену и правила"),
    ("gear", "Снаряжение", True, "оружие, броня, важные вещи"),
    ("story", "Предыстория", True, "откуда пришёл, что пережил, кого потерял"),
    ("goals", "Цели", True, "чего хочет добиться"),
    ("fears", "Слабости и страхи", True, "что может его сломать"),
    ("wish", "Пожелания мастеру", True, "какой игры хочется: бои, интриги, юмор, жесть…"),
]
FORM_KEYS = {k for k, *_ in FORM_FIELDS}
FORM_MAX = 4000


def forms():
    return store.get(config["campaign"], "forms") or {}


def form_text(f):
    lines = [f"# Анкета: {f.get('name') or '?'} (игрок {f.get('player', '?')})", ""]
    for k, label, _, _ in FORM_FIELDS:
        v = (f.get(k) or "").strip()
        if v:
            lines += [f"## {label}", v, ""]
    if f.get("stats"):
        how = "бросок 4d6" if f.get("method") == "roll" else "стандартный набор"
        lines += ["## Характеристики (" + how + ", уже на листе — не менять)",
                  " · ".join(f"{k} {v}" for k, v in f["stats"].items()), ""]
    return "\n".join(lines)


def save_form(me, data):
    clean = {k: str(data.get(k) or "")[:FORM_MAX].strip() for k in FORM_KEYS}
    if not clean["name"]:
        raise ApiError("Напишите хотя бы имя персонажа")
    if data.get("stats"):
        method = str(data.get("method") or "")
        rolls = (store.get(config["campaign"], "chargen_rolls") or {}).get(me["id"])
        try:
            clean["stats"] = chargen.check_stats(data["stats"], method, rolls)
        except ValueError as e:
            raise ApiError(str(e))
        clean["method"] = method
    else:
        old = forms().get(me["id"]) or {}
        if old.get("stats"):              # характеристики уже заданы — пересохранение текста их не теряет
            clean["stats"], clean["method"] = old["stats"], old.get("method", "")
    all_forms = forms()
    clean.update(player=me["name"], pid=me["id"], updated=int(time.time()))
    all_forms[me["id"]] = clean
    store.put(config["campaign"], "forms", all_forms)
    folder = os.path.join(cdir(), "анкеты")
    os.makedirs(folder, exist_ok=True)
    fname = re.sub(r'[\\/:*?"<>|]+', "_", f"{clean['name']} ({me['name']})")[:80] + ".md"
    write_text(os.path.join(folder, fname), form_text(clean))
    return clean


def _short(t, n):
    t = re.sub(r"\s+", " ", str(t or "")).strip()
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def heroes_lines():
    """Каждый ход: кто за столом, пол, кто играет, как выглядит, ГДЕ сейчас. Не зависит от памяти мастера —
    после перезапуска он видит героев так же, как до него."""
    party = load_party() or {}
    fs = list(forms().values())
    by_name = {}
    for f in fs:
        if f.get("name"):
            by_name[f["name"].lower()] = f
    players_by_char = {str(p.get("char", "")).lower(): p.get("name") for p in players.values() if p.get("char")}
    members = [m for m in party.get("members", []) if isinstance(m, dict) and m.get("name")]
    if not members:
        return []
    out = ["## Герои за столом (всегда сверяйся: пол, кто где — не путать)", ""]
    places = set()
    for m in members:
        name = m["name"]
        f = by_name.get(name.lower()) or next((x for k, x in by_name.items() if _same_hero(k, name)), {})
        who = players_by_char.get(name.lower()) or next((v for k, v in players_by_char.items() if _same_hero(k, name)), "")
        gender = (f.get("gender") or "").strip() or "не указан в анкете — смотри внешность/предысторию, не угадывай"
        line = f"- **{name}**" + (f" (игрок {who})" if who else "") + f" · пол: {gender}"
        if m.get("text"):
            line += f" · {_short(m['text'], 80)}"
        out.append(line)
        if f.get("age"):
            out.append(f"  вид: {_short(f['age'], 160)}")
        if f.get("persona"):
            out.append(f"  характер: {_short(f['persona'], 120)}")
        at = str(m.get("at") or "").strip()
        out.append(f"  где: {at or 'с отрядом'}")
        places.add(at.lower() or "с отрядом")
    out.append("")
    if len(places) > 1:
        out += ["⚠ ОТРЯД РАЗДЕЛЁН. Описывай каждую группу отдельно, в своём месте. Герои в разных местах НЕ видят",
                "и НЕ слышат друг друга и не стоят рядом. Сошлись снова — at \"Имя\" \"место\" (или at all \"место\").", ""]
    out += ["Разошлись или пришли в новое место — команда at \"Имя\" \"где\"; весь отряд вместе — at all \"где\".", ""]
    return out


def forms_for_gm():
    """Новые и изменённые анкеты с прошлого ответа мастера — целиком в turn.md."""
    seen = store.get(config["campaign"], "forms_seen") or {}
    fresh = [f for pid, f in forms().items() if seen.get(pid) != f.get("updated")]
    if not fresh:
        return []
    out = ["## Анкеты героев — новые или изменённые (учти в ответе; файлы — папка «анкеты» кампании)", ""]
    for f in fresh:
        out += [form_text(f), ""]
    return out


def _same_hero(a, b):
    a, b = str(a).lower().strip(), str(b).lower().strip()
    return bool(a and b) and (a == b or a.split()[0] == b.split()[0])


def ensure_form_heroes():
    """Герой есть в анкете, но мастер не завёл его на листе — заводим заготовку сами, чтобы панель
    не была пустой, а мастер получает требование заполнить HP и лист (hero_sheet_lines)."""
    party = load_party()
    if party is None:
        party = {"title": "", "members": []}
    members = party.setdefault("members", [])
    added = []
    for f in forms().values():
        name = (f.get("name") or "").strip()
        if not name:
            continue
        have = next((m for m in members if isinstance(m, dict) and _same_hero(m.get("name", ""), name)), None)
        if have is not None:
            # заготовка без HP, а игрок уже задал характеристики — дописываем лист
            if f.get("stats") and not have.get("bars"):
                built = chargen.build_member(f)
                for k in ("bars", "sheet", "text"):
                    have[k] = built[k]
                have["items"] = have.get("items") or built["items"]
                added.append(name)
            continue
        if f.get("stats"):
            members.append(chargen.build_member(f))
        else:
            who = " ".join(x for x in (f.get("race", ""), f.get("cls", "")) if x).strip()
            members.append({"name": name, "text": "Ур. 1" + (f" · {who[:60]}" if who else ""), "items": []})
        added.append(name)
    if added:
        _write_party(party)
        send_all("party", public_party())
        apply_start_level()
    sync_chars_from_forms()
    return added


def sync_chars_from_forms():
    """Имя героя у игрока = имя из его анкеты в этом мире. Иначе в новом мире у игрока остаётся герой
    из прошлой кампании, и «свои» броски, фишка и лист к нему не привязываются."""
    by_id = {pid: (f.get("name") or "").strip() for pid, f in forms().items()}
    changed = False
    for p in players.values():
        name = by_id.get(p.get("id"))
        if name and p.get("char") != name[:40]:
            p["char"] = name[:40]
            changed = True
    if changed:
        save()
        broadcast_state()


def hero_sheet_lines():
    """Каждый ход, пока у героя нет HP на листе: мастер обязан заполнить."""
    party = load_party() or {}
    bare = [m.get("name") for m in party.get("members", []) if isinstance(m, dict)
            and not any(str(b.get("label", "")).upper() in ("HP", "ХП") for b in m.get("bars", []) or [])]
    if not bare:
        return []
    return [f"## ⚠ У героев нет HP на листе: {', '.join(bare)}", "",
            "Сервер завёл заготовку по анкете. В ЭТОМ ответе допиши в party.json у каждого: bars с HP",
            "(и маной/ресурсом, если есть), \"text\" с уровнем, items из снаряжения анкеты, sheet (stats, kv с КД).",
            "Пока HP нет — не пиши «HP по листу»: листа нет, игрок видит пустую панель.", ""]


def mark_forms_seen():
    store.put(config["campaign"], "forms_seen", {pid: f.get("updated") for pid, f in forms().items()})


HIST_TOTAL = 10     # сколько последних сообщений (ходов и ответов) попадает в turn.md
HIST_FULL = 2       # целиком — только последний ход игроков и последний ответ; остальные выжимкой
SQUEEZE_GM = (220, 520)   # у старых ответов мастера — начало и конец (конец важнее: где остановилась сцена)
SQUEEZE = 300


def squeeze(text, limit=SQUEEZE, ends=None):
    """Выжимка старого сообщения: без строк бросков и служебного, в одну строку, с обрезкой.
    ends=(a, b) — оставить начало a и конец b символов (для ответов мастера)."""
    keep = [ln.strip() for ln in text.splitlines()
            if ln.strip() and not ln.lstrip().startswith(("🎲", "<!--", "Ход:", "HP", "Алгебра:", "📅"))]
    t = re.sub(r"\s+", " ", " ".join(keep))
    if ends and len(t) > sum(ends) + 20:
        head = t[:ends[0]].rsplit(" ", 1)[0]
        tail = t[-ends[1]:].split(" ", 1)[-1]
        return head + " … " + tail
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + " …"


def write_turn_file():
    """turn.md — всё, что нужно мастеру на этот ход (Claude читает этот файл из папки)."""
    waiting = state["phase"] == "gm"
    hist = [m for m in state["messages"] if m["kind"] in ("gm", "turn")]
    if waiting and hist and hist[-1]["kind"] == "turn":
        hist = hist[:-1]
    lines = [
        "# DnD Clode — файл для мастера", "",
        f"Кампания: {config['campaign']}",
        "Состояние: " + (f"ЖДЁТ ОТВЕТА МАСТЕРА (ход {state['round']})" if waiting
                         else f"игроки ещё пишут ход {state['round']}, отвечать пока не на что"),
        *scene_marker_lines(),
        "", "Как ответить: записать ответ мастера в файл reply.md рядом с этим файлом (UTF-8).",
        "ПЕРВОЙ строкой reply.md — заголовок, ровно такой (игроки его не увидят):",
        "  " + (reply_header() if waiting else "(ход ещё не передан мастеру — отвечать не на что)"),
        "  Вступление или внеигровое сообщение без смены хода: " + reply_header(extra=True),
        "Ответ увидят все игроки — секреты мастера туда не писать. Итог публикации — replies/last.json.",
        "Постоянная инструкция (форматы party.json, броски, эффекты, порядок боя) — МАСТЕРУ.md, один раз за сессию.",
        "Стиль ответа — СТИЛЬ_МАСТЕРА.md. Порядок в бою: сначала все заявки игроков, потом враги.",
        "", "## О кампании", "", campaign_text().strip() or "(описание не заполнено)",
        "", "## Материалы мира", ""] + folder_manifest() + [""] + (
        [] if campaign_meta().get("solo") or has_journal() else JOURNAL_PLAN) + [
        "", "## Последние события в чате (старые — выше)", "",
        "(ранние — выжимкой: у ответов мастера начало … конец; полный текст — replies/archive и сейв; "
        "последний ответ и текущий ход — целиком)", ""]
    if (state["round"] == 1 and campaign_meta().get("create_world")
            and not any(m["kind"] == "gm" for m in state["messages"])):
        lines[5:5] = [*WORLD_CREATION_GUIDE, ""]
    recent = hist[-HIST_TOTAL:]
    full_from = max(0, len(recent) - HIST_FULL)
    sums = sidekick.summaries(store, config["campaign"])
    want = []
    for i, m in enumerate(recent):
        if i >= full_from:
            lines += [("[МАСТЕР]\n" if m["kind"] == "gm" else "") + m["text"], ""]
        elif m["kind"] == "gm" and sums.get(str(m["id"])):
            lines += ["[МАСТЕР, пересказ] " + sums[str(m["id"])], ""]
        else:
            if m["kind"] == "gm" and str(m["id"]) not in sums:
                want.append(m)
            lines += [("[МАСТЕР, кратко] " + squeeze(m["text"], ends=SQUEEZE_GM)) if m["kind"] == "gm"
                      else "[ход, кратко] " + squeeze(m["text"]), ""]
    if want and config.get("llm_helpers", True):
        sidekick.summarize_later(want, config["campaign"])
    if not hist:
        lines += ["(игра в этом чате ещё не начиналась)", ""]
    polls = [m for m in state["messages"] if (m["kind"] == "poll" or VOTE_RE.search(m.get("text", "")))
             and m.get("round", 0) >= state["round"] - 1]
    if polls:
        lines += ["## Голосования отряда (последние ходы)", ""]
        for m in polls:
            opts = m.get("opts") or [o.strip() for o in (VOTE_RE.search(m["text"]).group(1).split("|"))]
            res = "; ".join(f"{o} — {', '.join(m.get('votes', {}).get(str(i), [])) or 'никто'}" for i, o in enumerate(opts))
            lines += [f"- «{m['text'][:120] if m['kind'] == 'poll' else 'голосование мастера'}»: {res}"]
        lines += [""]
    try:
        ensure_form_heroes()
    except Exception as e:    # заготовка героя не должна ломать turn.md
        print("Заготовка героя:", e)
    lines += forms_for_gm()
    lines += sidekick.talk_lines(store, config["campaign"], mark=waiting)
    lines += board_summary()
    errs = store.get(config["campaign"], "engine_errors") or []
    if errs:
        lines += ["## ⚠ Команды из твоего прошлого ответа, которые НЕ выполнились (остальные — выполнены)", ""]
        lines += ["  " + e for e in errs] + ["Поправь в этом ответе (не отдельным сообщением — у игроков режим чтеца).", ""]
    lines += place_lines()
    lines += journal_lines()
    last_gm = next((m["id"] for m in reversed(state["messages"]) if m["kind"] == "gm"), None)
    lines += sidekick.chron_lines(store, config["campaign"], last_gm)
    lines += world_lines()
    lines += location_lines()
    lines += world_ahead_lines()
    if waiting:
        lines += heroes_lines()
        lines += hero_sheet_lines()
        lines += audit_lines()
        lines += agenda_lines(hist)
        lines += recall_hints(hist)
    lines += ["## Текущий ход — на него нужен ответ", "",
              "Как читать заявки этой группы: текст «в кавычках» — ДЕЙСТВИЯ и ремарки героя (что он делает),",
              "текст без кавычек — то, что герой ГОВОРИТ вслух. «цепью забираю молот» — он забирает молот цепью,",
              "а не произносит эти слова. Не превращай действия из кавычек в реплики.", "",
              state["pending_turn"] if waiting else "(пока нет)", ""]
    try:
        write_text(TURN_FILE, "\n".join(lines))
    except OSError as e:
        print("Не удалось записать turn.md:", e)
        return False
    return True


def recall_hints(hist):
    """Абзацы из записей мира по именам из текущего хода и прошлого ответа (dndapp/recall.py)."""
    try:
        last_gm = next((m["text"] for m in reversed(hist) if m["kind"] == "gm"), "")
        party = load_party() or {}
        skip = [m.get("name", "") for m in party.get("members", []) if isinstance(m, dict)]
        skip += [p.get("name", "") for p in players.values()] + [p.get("char", "") for p in players.values()]
        text = (state.get("pending_turn") or "") + "\n" + last_gm[-4000:]
        must = [str(n.get("n")) for n in party.get("npc", []) if isinstance(n, dict) and n.get("n")
                and _npc_in_text(str(n["n"]), text)]
        return recall.hints(world_root(), [(state.get("pending_turn") or "", 2), (last_gm[-4000:], 1)], skip,
                            must=must)
    except Exception as e:    # подсказки не должны ломать turn.md
        print("Подсказки из записей:", e)
        return []


def gm_timing(answered_round):
    """Сколько мастер отвечал на ход: в status.json (среднее) и data/замеры_мастера.csv."""
    since = state.pop("gm_since", None)
    if not since:
        return
    sec = max(0, int(time.time() - since))
    times = (state.get("gm_times") or [])[-19:] + [sec]
    state["gm_times"] = times
    try:
        size = os.path.getsize(TURN_FILE)
    except OSError:
        size = 0
    try:
        path = os.path.join(os.path.dirname(TURN_FILE), "замеры_мастера.csv")
        new = not os.path.exists(path)
        with open(path, "a", encoding="utf-8") as f:
            if new:
                f.write("дата;кампания;ход;секунд;turn.md КБ\n")
            f.write(f"{time.strftime('%Y-%m-%d %H:%M')};{config['campaign']};{answered_round};{sec};{size // 1024}\n")
    except OSError as e:
        print("Замер:", e)


def public_party(data=None):
    """party.json для игроков: без карточек NPC (их видит только нейросеть-собеседник и мастер)."""
    data = load_party() if data is None else data
    if not isinstance(data, dict):
        return {}
    if data.get("npc"):
        data = dict(data, npc=[dict({k: v for k, v in n.items() if k not in ("card", "hp", "max", "max_hp", "ac", "bars", "sheet")}, **({"talk": True} if n.get("card") else {}))
                               for n in data["npc"] if isinstance(n, dict)])
        for n in data["npc"]:
            for k, v in n.items():
                if isinstance(v, str):
                    n[k] = ENEMY_NUMBERS_RE.sub("", v)
    return data


def load_party():
    """party.json в папке мира — панель отряда (ведёт мастер)."""
    try:
        with open(os.path.join(world_root(), "party.json"), "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    eboard.merge_clock_dupes(data)   # дубли часов видно слитыми сразу; в файл ляжет со следующей правкой
    return data


REPLY_HDR_RE = re.compile(r"\A\ufeff?\s*<!--\s*dnd-reply\b(.*?)-->[ \t]*(?:\r?\n)?", re.S)
ATTR_RE = re.compile(r'([a-z_]+)\s*=\s*(?:"([^"]*)"|([^\s]+))')


def reply_header(extra=False):
    return (f'<!-- dnd-reply campaign="{config["campaign"]}" round="{state["round"]}"'
            + (' kind="extra"' if extra else "") + " -->")


def notify_host(text, *, log=True):
    """Сообщение только хосту (в чат хоста, не в общий лог и не в сейв)."""
    if log:
        print("Хосту:", text)
    m = {"id": f"h{int(time.time() * 1000)}{random.randint(0, 999)}", "kind": "sys", "author": "",
         "text": "⚠ " + text, "round": state["round"], "ts": int(time.time())}
    for t, p in players.items():
        if p.get("host"):
            hub.push("msg", m, token=t)


def _reply_dest(sub, camp, rnd):
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = os.path.join(REPLIES, sub, safe_name(camp) or "_") if sub == "archive" else os.path.join(REPLIES, sub)
    os.makedirs(folder, exist_ok=True)
    name = (f"{rnd:04d}_{stamp}.md" if sub == "archive"
            else f"{stamp}_{safe_name(camp) or '_'}_{rnd}.md")
    dst, i = os.path.join(folder, name), 1
    while os.path.exists(dst):
        i += 1
        dst = os.path.join(folder, name[:-3] + f"-{i}.md")
    return dst


def _last_result(status, reason="", **extra):
    if status == "published" and (last_engine["out"] or last_engine["error"]):
        extra.setdefault("engine", last_engine["out"])
        extra.setdefault("engine_error", last_engine["error"])
    try:
        os.makedirs(REPLIES, exist_ok=True)
        write_json(os.path.join(REPLIES, "last.json"),
                   {"status": status, "reason": reason, "campaign": config["campaign"],
                    "round": state["round"], "phase": state["phase"], "ts": int(time.time()), **extra})
    except OSError as e:
        print("Не удалось записать replies/last.json:", e)


def check_reply(raw):
    """(текст без заголовка, атрибуты, причина отказа или None)."""
    m = REPLY_HDR_RE.match(raw)
    attrs = ({item.group(1): item.group(2) if item.group(2) is not None else item.group(3)
              for item in ATTR_RE.finditer(m.group(1))} if m else {})
    body = (raw[m.end():] if m else raw).strip()
    if not body:
        return body, attrs, "пустой ответ"
    if not m:
        if config.get("reply_require_header", True):
            return body, attrs, ("нет строки-заголовка <!-- dnd-reply … --> (готовая строка — в turn.md, "
                                 "раздел «Как ответить»)")
        return body, attrs, None
    camp, rnd = attrs.get("campaign", ""), attrs.get("round", "")
    if nfc(camp) != nfc(config["campaign"]):
        return body, attrs, f"ответ для кампании «{camp}», а сейчас идёт «{config['campaign']}»"
    if rnd != str(state["round"]):
        return body, attrs, f"ответ на ход {rnd or '?'}, а сейчас ход {state['round']}"
    if state["phase"] != "gm" and attrs.get("kind") != "extra":
        return body, attrs, ("ход ещё не передан мастеру (идёт сбор действий). Для вступления или "
                             'внеигрового сообщения добавьте в заголовок kind="extra"')
    return body, attrs, None


class PublishError(Exception):
    pass


last_engine = {"out": [], "error": ""}


def _time_title(title, value):
    value = str(value or "").strip()
    dayparts = {"утро": "~07:00", "morning": "~07:00", "день": "~12:00", "day": "~12:00",
                "вечер": "~19:00", "evening": "~19:00", "ночь": "~23:00", "night": "~23:00"}
    clock = dayparts.get(value.lower())
    if clock is None:
        match = re.fullmatch(r"~?(\d{1,2}):(\d{2})", value)
        if not match or int(match.group(1)) > 23 or int(match.group(2)) > 59:
            return None
        clock = f"~{int(match.group(1)):02d}:{int(match.group(2)):02d}"
    title = str(title or "").strip()
    if re.search(r"~\d{1,2}:\d{2}", title):
        return re.sub(r"~\d{1,2}:\d{2}", clock, title, count=1)
    return f"{title} · {clock}".strip(" ·")


def _title_clock(title):
    match = re.search(r"~?(\d{1,2}):(\d{2})", str(title or ""))
    return f"~{int(match.group(1)):02d}:{match.group(2)}" if match else None


def _scene_marker_engine(attrs, *, before_block=False, block=""):
    """Apply reply header marks through the same Engine commands available to the GM."""
    party = load_party() or {}
    combat = str(attrs.get("combat", "")).lower()
    board_now = engine()
    has_field = bool(board_now.b.get("w") and board_now.b.get("tiles"))
    commands = []
    place = attrs.get("place")
    scene = attrs.get("scene")
    title = _time_title(party.get("title"), attrs["time"]) if attrs.get("time") else None
    place_args = [shlex.quote(str(place))] if place else []
    if scene:
        place_args.append("scene=" + shlex.quote(str(scene)))
    if title:
        place_args.append("title=" + shlex.quote(title))
    place_command = "place " + " ".join(place_args) if place_args else ""
    if before_block:
        has_board_command = bool(re.search(r"(?im)^\s*board(?:\s|$)", block))
        if combat == "start" and not has_field and not has_board_command:
            # Establish the requested scene before board resolves its biome.
            if scene:
                commands.append("place scene=" + shlex.quote(str(scene)))
            # c_board resolves the omitted biome from the just-updated party scene.
            commands.append("board")
        elif combat == "start" and has_field and not board_now.b.get("on"):
            # новый бой — новое поле по нынешней сцене, а не карта прошлой драки
            if scene:
                commands.append("place scene=" + shlex.quote(str(scene)))
            commands.append("board")
    else:
        if place_command:
            commands.append(place_command)
        if combat == "end" and board_now.b.get("on"):
            commands.append("board off")
        elif combat == "start" and has_field and not board_now.b.get("on"):
            commands.append("board on")
    if not commands:
        return
    eng = engine()
    eng.run("\n".join(commands), keep_going=True)
    commit_engine(eng)
    if eng.errors:
        notify_host(f"Не применились метки ответа мастера: {len(eng.errors)}")


def _update_scene_marker_history(attrs, was_turn):
    if not was_turn:
        return
    key = "scene_markers"
    markers = store.get(config["campaign"], key) or {"unchanged_turns": 0, "combat": ""}
    current_time = _title_clock((load_party() or {}).get("title"))
    previous_time = markers.get("time")
    if previous_time is None:
        markers["unchanged_turns"] = 0 if attrs.get("time") else 1
    elif current_time != previous_time:
        markers["unchanged_turns"] = 0
    else:
        markers["unchanged_turns"] = int(markers.get("unchanged_turns", 0)) + 1
    markers["time"] = current_time
    if str(attrs.get("combat", "")).lower() in ("start", "on", "end"):
        markers["combat"] = str(attrs["combat"]).lower()
    store.put(config["campaign"], key, markers)


def _after_publish(block, was_turn=False, attrs=None):
    """После ответа мастера: черновик бросков → в игру, планы хода игроков → фишки на поле,
    затем команды из блока <!--engine--> (move в них перекрывает план)."""
    last_engine.update(out=[], error="")
    store.put(config["campaign"], "engine_errors", None)
    try:
        mark_forms_seen()
    except Exception as e:
        print("Анкеты:", e)
    try:
        apply_stage()
        attrs = attrs or {}
        _scene_marker_engine(attrs, before_block=True, block=block)
        if was_turn:
            sidekick.talk_seen(store, config["campaign"])
            eng = engine()
            moved = eng.apply_plans() if eng.b.get("plans") else []
            eng.end_turn_cleanup()
            commit_engine(eng)
            if moved:
                last_engine["out"] = ["Планы игроков:"] + moved
        if block.strip():
            eng = engine()
            try:
                last_engine["out"] = last_engine["out"] + eng.run(block, keep_going=True)
            finally:
                commit_engine(eng)
            if eng.errors:                       # остальные строки блока выполнены; ошибки — мастеру
                last_engine["error"] = "; ".join(eng.errors)
                store.put(config["campaign"], "engine_errors", eng.errors[-10:])
                # хосту — без текста команд: он тоже играет, а в командах имена и места наперёд
                notify_host(f"Не сработало команд мастера: {len(eng.errors)} — мастер увидит и поправит в следующем ответе. "
                            "Остальное применено.")
        _scene_marker_engine(attrs, before_block=False)
        if attrs.get("loc"):
            _apply_loc_marker(attrs["loc"])
        _update_scene_marker_history(attrs, was_turn)
        if was_turn:                             # новый ход героев: метры считаются от того, где фишка стоит сейчас
            eng = engine()
            if eng.b.get("on"):
                eng._turn_start()
                commit_engine(eng)
    except eboard.EngineError as e:
        last_engine["error"] = str(e)
        store.put(config["campaign"], "engine_errors", [str(e)])
        notify_host("Команда мастера не сработала — мастер увидит и поправит в следующем ответе.")
    except Exception as e:
        last_engine["error"] = f"сбой движка: {e}"
        store.put(config["campaign"], "engine_errors", [last_engine["error"]])
        notify_host("Сбой движка после ответа мастера — мастер увидит в следующем ходе.")


def publish_reply(body, attrs=None):
    """Сначала сообщение в состояние и сейв на диск, потом рассылка. Сейв не лёг — откат состояния."""
    body, block = run_reply_block(body)
    snap = copy.deepcopy(state)
    m = {"id": state["next_id"], "kind": "gm", "author": "Мастер", "text": body[:30000],
         "round": state["round"], "ts": int(time.time())}
    m["_public_text"] = public_text(m["text"])
    state["next_id"] += 1
    state["messages"].append(m)
    answered = state["round"]
    was_turn = state["phase"] == "gm"
    if state["phase"] == "gm":
        gm_timing(answered)
        state["round"] += 1
        state.update(phase="collect", pending_turn=None, gm_error=None)
    start_reveal(m, announce=False)
    try:
        save(strict=True)
    except OSError as e:
        state.clear()
        state.update(snap)
        raise PublishError(f"не удалось сохранить сессию ({e}) — ответ не опубликован, reply.md оставлен на месте")
    if snap.get("reveal"):
        send_all("reveal", {"mid": snap["reveal"]["mid"], "n": -1})
    if state.get("reveal"):
        send_all("reveal", state["reveal"])
    send_all("msg", m)
    if config.get("llm_helpers", True):
        sidekick.summarize_later([m], config["campaign"], chron=True)
    _after_publish(block, was_turn, attrs)
    write_turn_file()
    broadcast_state()
    return answered


def process_reply_file(sig):
    """Обработать reply.md. Возвращает итог ('published'|'rejected'|'failed'|'changed', причина)."""
    with open(REPLY_FILE, "r", encoding="utf-8", errors="replace") as f:
        raw = f.read()
    with lock:
        body, attrs, reason = check_reply(raw)
        camp = attrs.get("campaign") or config["campaign"]
        rnd = int(attrs["round"]) if attrs.get("round", "").isdigit() else state["round"]
        if reason:
            dst = _reply_dest("rejected", camp, rnd)
            _replace(REPLY_FILE, dst)
            msg = f"Ответ мастера отклонён: {reason}. Файл: replies/rejected/{os.path.basename(dst)}"
            if state["phase"] == "gm":
                state["gm_error"] = msg
                save()
                broadcast_state()
            notify_host(msg)
            _last_result("rejected", reason, file=os.path.relpath(dst, BASE))
            return "rejected", reason
        try:
            answered = publish_reply(body, attrs=attrs)
        except PublishError as e:
            notify_host(str(e))
            _last_result("failed", str(e))
            return "failed", str(e)
        try:
            st = os.stat(REPLY_FILE)
            if (st.st_mtime_ns, st.st_size) != sig:   # мастер успел переписать файл — новый обработаем отдельно
                _last_result("published", "", answered_round=answered)
                return "changed", ""
            dst = _reply_dest("archive", config["campaign"], answered)
            _replace(REPLY_FILE, dst)
            _last_result("published", "", answered_round=answered, file=os.path.relpath(dst, BASE))
        except OSError as e:
            try:
                os.remove(REPLY_FILE)
            except OSError:
                notify_host(f"Ответ опубликован, но reply.md не убрать ({e}) — удалите файл вручную")
                _last_result("published", "", answered_round=answered)
                return "stuck", str(e)
            _last_result("published", "", answered_round=answered)
        return "published", ""


_journal_stamps = {}
_journal_version = 0
_world_stamps = {}
_world_version = 0


def check_world_changes(*, prime=False):
    """Publish an ID-free world refresh event when public or GM world files change."""
    global _world_version
    root = os.path.realpath(cdir())
    key = (config["campaign"], root)
    stamps = []
    for rel in ("world.json", os.path.join("99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ", "world_gm.json")):
        path = os.path.join(root, rel)
        try:
            st = os.stat(path)
            stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            stamp = None
        stamps.append(stamp)
    stamps = tuple(stamps)
    before = _world_stamps.get(key)
    _world_stamps[key] = stamps
    if prime or stamps == before:
        return False
    _world_version += 1
    send_all("world", {"version": _world_version})
    _pages_cache.clear()
    if before is None or (before[0] is None) != (stamps[0] is None):
        broadcast_state()
    return True


def check_journal_changes(*, prime=False):
    """Called under game.lock by engine writes and the existing file watcher."""
    global _journal_version
    world = (config["campaign"], os.path.realpath(world_root()))
    changed = False
    presence_changed = False
    for event in ("journal", "chronicle"):
        access = world_access(event + ".json", root=world[1])
        try:
            st = os.stat(access[1]) if access else None
        except OSError:
            st = None
        stamp = (st.st_mtime_ns, st.st_size, st.st_ino) if st else None
        key = (*world, event)
        before = _journal_stamps.get(key)
        _journal_stamps[key] = stamp
        if not prime and stamp != before:
            _journal_version += 1
            send_all(event, {"version": _journal_version})
            changed = True
            presence_changed |= (before is None) != (stamp is None)
    if changed:
        _pages_cache.clear()
    if presence_changed:
        broadcast_state()


def watch_reply():
    seen = None
    skip = None   # подпись файла, который не удалось обработать — не повторять, пока не изменится
    while not _stopping.wait(1):
        with lock:
            check_journal_changes()
            check_world_changes()
        try:
            path = os.path.join(world_root(), "party.json")
            stamp = (path, os.path.getmtime(path) if os.path.exists(path) else 0)
            if stamp != seen:
                first, seen = seen is None, stamp
                if not first:
                    with lock:
                        data = load_party()
                        if data is not None or not stamp[1]:   # битый файл — оставляем старую панель
                            send_all("party", public_party(data or {}))
                            send_all("board", board_public())
        except OSError:
            pass
        try:
            st = os.stat(REPLY_FILE)
        except OSError:
            continue
        if time.time() - st.st_mtime < 1.0:
            continue
        sig = (st.st_mtime_ns, st.st_size)
        if sig == skip:
            continue
        try:
            res, _ = process_reply_file(sig)
        except OSError as e:
            print("Не удалось обработать reply.md:", e)
            res = "failed"
        skip = sig if res in ("failed", "stuck") else None


def save_config():
    try:
        write_json(CONFIG, config)
    except OSError as e:
        print("Не удалось сохранить настройки:", e)


def online_tokens():
    return hub.tokens()


def label(p):
    return f"{p['char']} ({p['name']})" if p.get("char") else p["name"]


def public_state(token):
    me = players.get(token)
    on = online_tokens()
    out = {
        "round": state["round"], "phase": state["phase"], "campaign": config["campaign"],
        "reveal": state.get("reveal"), "reader": config.get("reader", True),
        "rolls_shown": state.get("rolls_shown", [])[-30:],
        "autogm_running": state["phase"] == "gm" and autogm.running(),
        "music": config.get("music") or None, "now": time.time(),
        "pages": world_pages()[:12], "texts": world_pages((".txt", ".md")),
        "chronicle": os.path.isfile(os.path.join(world_root(), "chronicle.json")),
        **({"generated_world": True} if generated_world() else {}),
        "players": [{"id": p["id"], "name": p["name"], "char": p.get("char", ""),
                     "host": p.get("host", False), "ready": t in state["ready"],
                     **({"look": p["look"]} if p.get("look") else {})}
                    for t, p in players.items() if t in on],
        "you": me["id"] if me else None,
        "is_host": bool(me and me.get("host")),
    }
    if out["is_host"]:
        out["host"] = {"autogm_model": config.get("autogm_model", "opus"),
                       "autogm_effort": config.get("autogm_effort", "low"), "mode": config["mode"], "has_key": bool(config["api_key"]),
                       "autogm": config.get("autogm", "auto"),
                       "model": config["model"], "system": config["system"],
                       "pending_turn": state["pending_turn"], "rollback": rollback_info(),
                       "gm_error": state["gm_error"], "busy": busy["api"],
                       "campaigns": list_campaigns(), "campaign_text": campaign_text(),
                       "campaign_folder": campaign_folder(),
                       "start_level": start_level(),
                       "links": player_links(), "firewall": _fw_cached(), "extra_link": config.get("extra_link", ""),
                       "reclaims": [{"id": k, "name": v["name"]} for k, v in reclaims.items()
                                    if v["status"] == "wait"]}
    return out


def send_all(event, data=None):
    """data=None -> персональный снимок состояния каждому подключённому игроку."""
    if data is not None:
        if event == "reveal":
            m = next((m for m in state["messages"] if m["id"] == data["mid"]), None)
            if m:
                hub.push("msg_update", {"message": m, "reveal": dict(data)})
        hub.push(event, data)
        return
    for token in hub.tokens():
        hub.push(event, public_state(token), token=token)


def init_payload(token, limit=INIT_MESSAGES):
    """Полный снимок для игрока: состояние, последние сообщения, панель отряда."""
    msgs = state["messages"]
    context = _public_context()
    return {"state": public_state(token), "messages": [public_message(m, token, context=context) for m in msgs[-limit:]],
            "more": max(0, len(msgs) - limit), "party": public_party(), "board": board_public()}


def with_skins(pub):
    """Облик фишек героев (выбор игроков, только открытое уровнем/ачивками)."""
    try:
        chosen = store.get(config["campaign"], "skins") or {}
        party = load_party() or {}
        for e in pub.get("ents", []):
            if e.get("hero"):
                e["skin"] = skins.valid(party, e["name"], chosen.get(e["name"]))
    except Exception as e:
        print("Облик фишек:", e)
    return pub


def board_public():
    try:
        return with_skins(engine().public())
    except Exception as e:
        print("Поле боя не прочиталось:", e)
        return {"on": False}


def broadcast_state():
    send_all("state")


def round_actions(pid=None):
    return [m for m in state["messages"] if m["kind"] == "action"
            and m["round"] == state["round"] and (pid is None or m.get("pid") == pid)]


fun_last = {}
VOTE_RE = re.compile(r"\[\[vote:\s*([^\]\n]+)\]\]")
REACTIONS = ["🔥", "😂", "💀", "😱", "👍", "❤️", "🎲", "🤔"]


def add_message(kind, text, author="", **extra):
    m = {"id": state["next_id"], "kind": kind, "author": author, "text": text,
         "round": state["round"], "ts": int(time.time()), **extra}
    m["_public_text"] = public_text(text)
    state["next_id"] += 1
    state["messages"].append(m)
    send_all("msg", m)
    return m


# ---- Откат хода мастера -----------------------------------------------------------------
# Перед каждой передачей хода мастеру снимаем всё, что мастер может поменять: состояние игры,
# поле и черновики в SQLite, панель отряда, журнал, летопись, карту мира. Откат возвращает
# игру к сбору заявок этого хода (заявки на месте, «готов» сброшен). Храним последние ROLLBACK_KEEP.
ROLLBACK_KEEP = 3
ROLLBACK_FILES = ("party.json", "journal.json", "chronicle.json", "world.json",
                  os.path.join("99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ", "world_gm.json"))
ROLLBACK_KV = ("board", "board_stage", "party_stage", "public_rolls")


def _rollback_paths():
    roots = {os.path.realpath(world_root()), os.path.realpath(cdir())}
    return [os.path.join(r, rel) for r in sorted(roots) for rel in ROLLBACK_FILES]


def take_turn_snapshot():
    """Вызывается под lock в finish_turn, до сообщения «ХОД N»."""
    camp = config["campaign"]
    files = {}
    for path in _rollback_paths():
        try:
            with open(path, "r", encoding="utf-8") as f:
                files[path] = f.read()
        except FileNotFoundError:
            files[path] = None
        except OSError:
            continue
    snap = {"round": state["round"], "ts": int(time.time()), "state": copy.deepcopy(state),
            "files": files, "kv": {k: store.get(camp, k) for k in ROLLBACK_KV}}
    snaps = (store.get(camp, "rollback") or [])[-(ROLLBACK_KEEP - 1):] + [snap]
    store.put(camp, "rollback", snaps)


def rollback_info():
    snaps = store.get(config["campaign"], "rollback") or []
    return {"round": snaps[-1]["round"], "count": len(snaps)} if snaps else None


def rollback_last():
    """Вернуть игру к сбору заявок последнего хода, переданного мастеру. Под lock."""
    camp = config["campaign"]
    snaps = store.get(camp, "rollback") or []
    if not snaps:
        raise ApiError("Откатывать нечего: снимков ходов ещё нет")
    if autogm.running():
        raise ApiError("Мастер сейчас отвечает — дождись ответа или ошибки", 409)
    snap = snaps.pop()
    for path, text in snap["files"].items():
        try:
            if text is None:
                if os.path.exists(path):
                    os.remove(path)
            else:
                _atomic_write(path, lambda f, s=text: f.write(s))
        except OSError as e:
            print("Откат: не удалось вернуть", os.path.basename(path), e)
    for k, v in snap["kv"].items():
        store.put(camp, k, v)
    state.clear()
    state.update(snap["state"])
    state.update(phase="collect", ready=[], pending_turn=None, gm_error=None)
    store.put(camp, "rollback", snaps)
    save()
    write_turn_file()
    send_all("reset", {})
    hub.mark("init")            # кто был не в сети — получит полный снимок при переподключении
    for t in hub.tokens():      # подключённым — сразу, иначе после «reset» у них пустой чат
        hub.push("init", init_payload(t), token=t)
    check_journal_changes()
    check_world_changes()
    broadcast_state()
    return snap["round"]


def finish_turn():
    """Собирает действия всех игроков в один ход и передаёт мастеру."""
    lines = [f"ХОД {state['round']}"]
    on = online_tokens()
    known = {p["id"] for p in players.values()}
    # заявки игрока, которого кикнули и он перезашёл (новый id): привязываем по подписи, иначе отдельной строкой
    orphans = [m for m in round_actions() if m.get("pid") not in known]
    for t, p in players.items():
        mine = [m for m in orphans if m.get("author") == label(p)]
        for m in mine:
            orphans.remove(m)
        acts = [m["text"] for m in round_actions(p["id"]) + mine]
        if acts:
            lines.append(f"— {label(p)}: " + "\n  ".join(acts))
        elif t in on:
            lines.append(f"— {label(p)}: в этот ход ничего не делает.")
    for author in dict.fromkeys(m.get("author", "?") for m in orphans):
        lines.append(f"— {author}: " + "\n  ".join(m["text"] for m in orphans if m.get("author", "?") == author))
    if state["rolls"]:
        lines.append("Броски кубиков (честные, сделаны программой):")
        lines += [f"— {r}" for r in state["rolls"]]
    try:                       # планы перемещения игроков — фишки встанут с ответом мастера
        eng = engine()
        if eng.b.get("plans"):
            lines += ["", "Планы перемещения на поле (фишки встанут, когда опубликуешь ответ; move героя — отменяет его план;",
                      "в черновике первой строкой «plans» — поставить их сразу, чтобы укрытия считались с новых мест):"]
            lines += ["— " + eng.describe_plan(k, pl) for k, pl in eng.b["plans"].items()]
    except Exception as e:
        print("Планы хода:", e)
    text = "\n".join(lines)
    try:
        take_turn_snapshot()
    except Exception as e:  # снимок — страховка, ход из-за него не должен вставать
        print("Снимок хода для отката не сохранён:", e)
    add_message("turn", text)
    state.update(phase="gm", pending_turn=text, ready=[], rolls=[], gm_error=None, gm_since=time.time())
    save()
    written = write_turn_file()
    mode = config.get("autogm", "auto")
    if mode == "auto":
        if written:
            start_autogm(config.get("autogm_model", "opus"))
        else:
            autogm_error("не удалось записать turn.md")
    broadcast_state()
    if mode == "off" and config["mode"] == "api" and config["api_key"]:
        start_api_call()


def autogm_error(reason):
    message = "мастер-бот не ответил: " + reason
    state["gm_error"] = message
    notify_host(message)


def start_autogm(model):
    if _stopping.is_set():
        return False
    turn = (store, config["campaign"], state["round"], state.get("gm_since"))
    first_id = state["next_id"]

    def current_turn():
        with lock:
            return not _stopping.is_set() and state["phase"] == "gm" and turn == (
                store, config["campaign"], state["round"], state.get("gm_since"))

    def published():
        with lock:
            return (store is turn[0] and config["campaign"] == turn[1]
                    and any(m.get("kind") == "gm" and m.get("round") == turn[2]
                            and isinstance(m.get("id"), int) and m["id"] >= first_id
                            for m in state["messages"]))

    def done(reason):
        with lock:
            current = (store, config["campaign"], state["round"], state.get("gm_since"))
            if _stopping.is_set() or turn[0] is not store:
                return
            if reason and current == turn and state["phase"] == "gm":
                autogm_error(reason)
            broadcast_state()

    try:
        timeout = float(config.get("autogm_timeout", 360))
        if not 0 < timeout < float("inf"):
            raise ValueError
    except (TypeError, ValueError):
        timeout = 360
    try:
        started = autogm.start(model, executable=config.get("autogm_cmd") or "claude",
                               timeout=timeout, root=paths.app_dir(), data=BASE,
                               round_number=state["round"], published=published,
                               current=current_turn, done=done)
    except RuntimeError:
        autogm_error("не удалось создать поток")
        return False
    if started:
        state["gm_error"] = None
    return started


def has_plans():
    try:
        return bool(engine().b.get("plans"))
    except Exception:
        return False


def maybe_finish_turn():
    on = [t for t in online_tokens() if t in players]
    if state["phase"] == "collect" and on and (round_actions() or has_plans()) and all(t in state["ready"] for t in on):
        finish_turn()


def _close_reveal():
    """Новый ответ мастера, а прошлый ещё не дочитан — прошлый открыть целиком, иначе у игроков он застрянет."""
    r = state.get("reveal")
    if r:
        send_all("reveal", {"mid": r["mid"], "n": -1})
        state["reveal"] = None


def start_reveal(m, announce=True):
    """Режим чтеца: ответ открывается у игроков по абзацам, пока хост читает вслух."""
    if announce:
        _close_reveal()
    state["reveal"] = None
    if len([p for p in re.split(r"\n[ \t]*\n", m.get("text", "")) if p.strip()]) <= 1:
        return                               # один абзац — читать нечего, сразу целиком
    if config.get("reader", True):
        state["reveal"] = {"mid": m["id"], "n": 1}
        if announce:
            send_all("reveal", state["reveal"])
    else:
        state.pop("reveal", None)


def gm_reply(text):
    text, block = run_reply_block(text)
    _close_reveal()
    state["reveal"] = {"mid": state["next_id"], "n": 1} if config.get("reader", True) else None
    if state["reveal"]:
        send_all("reveal", state["reveal"])
    add_message("gm", text, "Мастер")
    _after_publish(block)
    if state["phase"] == "gm":
        state["round"] += 1
        state.update(phase="collect", pending_turn=None, gm_error=None)
    save()
    write_turn_file()
    broadcast_state()


def api_messages():
    msgs = []
    for m in state["messages"]:
        role = "assistant" if m["kind"] == "gm" else "user" if m["kind"] == "turn" else None
        if not role:
            continue
        if msgs and msgs[-1]["role"] == role:
            msgs[-1]["content"] += "\n\n" + m["text"]
        else:
            msgs.append({"role": role, "content": m["text"]})
    if msgs and msgs[0]["role"] == "assistant":
        msgs.insert(0, {"role": "user", "content": "Начни игру."})
    return msgs


def start_api_call():
    global _api_thread
    if busy["api"] or _stopping.is_set():
        return
    busy["api"] = True
    request_messages = state["messages"]
    request_round = state["round"]
    broadcast_state()
    body = json.dumps({"model": config["model"], "max_tokens": 3000,
                       "system": config["system"] + "\n\n# Кампания\n" + campaign_text(),
                       "messages": api_messages()}).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body, method="POST",
        headers={"content-type": "application/json", "x-api-key": config["api_key"],
                 "anthropic-version": "2023-06-01"})

    def work():
        text, err = None, None
        try:
            with urllib.request.urlopen(req, timeout=180) as r:
                data = json.loads(r.read().decode("utf-8"))
            text = "".join(b.get("text", "") for b in data.get("content", [])
                           if b.get("type") == "text").strip()
            if not text:
                err = "Claude вернул пустой ответ."
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8"))["error"]["message"]
            except Exception:
                detail = e.reason
            err = f"Ошибка API {e.code}: {detail}"
        except Exception as e:  # сеть, таймаут и т.п.
            err = f"Не удалось связаться с API: {e}"
        with lock:
            busy["api"] = False
            if _stopping.is_set():
                return
            if (state["phase"] != "gm" or state["messages"] is not request_messages
                    or state["round"] != request_round):
                broadcast_state()
            elif err:
                state["gm_error"] = err
                broadcast_state()
            else:
                gm_reply(text)

    _api_thread = threading.Thread(target=work, daemon=True, name="gm-api")
    _api_thread.start()


def parse_youtube(url):
    """Ссылка YouTube -> {"id": видео, "list": плейлист}. None, если ссылка не распознана."""
    try:
        u = urlparse(str(url).strip() if "://" in str(url) else "https://" + str(url).strip())
    except ValueError:
        return None
    host = re.sub(r"^(www\.|m\.|music\.)", "", u.netloc.lower())
    q = parse_qs(u.query)
    vid = ""
    if host == "youtu.be":
        vid = u.path.strip("/").split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if u.path == "/watch":
            vid = q.get("v", [""])[0]
        else:
            m = re.match(r"^/(?:embed|shorts|live|v)/([\w-]+)", u.path)
            vid = m.group(1) if m else ""
    else:
        return None
    lst = q.get("list", [""])[0]
    if not re.fullmatch(r"[\w-]{6,20}", vid or ""):
        vid = ""
    if not re.fullmatch(r"[\w-]{10,64}", lst or ""):
        lst = ""
    return {"id": vid, "list": lst} if (vid or lst) else None


ROLL_RE = re.compile(r"^(\d{0,2})\s*[dдк]\s*(\d{1,4})\s*([+-]\s*\d{1,3})?$", re.I)


def do_roll(spec):
    m = ROLL_RE.match(spec.strip())
    if not m:
        return None
    n = int(m.group(1) or 1)
    sides = int(m.group(2))
    mod = int(m.group(3).replace(" ", "")) if m.group(3) else 0
    if not (1 <= n <= 20 and 2 <= sides <= 1000):
        return None
    dice = [random.SystemRandom().randint(1, sides) for _ in range(n)]
    total = sum(dice) + mod
    name = f"{n if n > 1 else ''}d{sides}{'%+d' % mod if mod else ''}"
    detail = f" ({' + '.join(map(str, dice))}{' %+d' % mod if mod else ''})" if n > 1 or mod else ""
    return f"{name} → {total}{detail}"


class ApiError(Exception):
    def __init__(self, msg, code=400, extra=None):
        super().__init__(msg)
        self.code = code
        self.extra = extra or {}


def clean(v, limit):
    return str(v or "").strip()[:limit]


ROUTES = {}


def handle_api(path, d):
    token = d.get("token") or ""
    if not isinstance(token, str):
        raise ApiError("Некорректная сессия", 400)
    me = players.get(token)

    if not me and path not in ("join", "reclaim", "reclaim_status"):
        raise ApiError("Сессия не найдена, войдите заново", 401)

    if path in ROUTES:
        return ROUTES[path](d, token, me)

    if not me.get("host"):
        raise ApiError("Только для хоста", 403)
    raise ApiError("Неизвестная команда", 404)


def primary_ip():
    """Адрес основной сети (Wi-Fi/кабель), через которую компьютер выходит наружу."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sk:
            sk.connect(("10.255.255.255", 1))
            ip = sk.getsockname()[0]
        return ip if not ip.startswith("127.") else None
    except OSError:
        return None


_ips_cache = {"t": 0, "v": []}


def link_kind(ip):
    """Как сеть называется для людей: по диапазону адреса."""
    a = [int(x) for x in ip.split(".")]
    if a[0] == 26:
        return "Radmin VPN"
    if a[0] == 100 and 64 <= a[1] <= 127:
        return "Tailscale"
    if a[0] == 25:
        return "Hamachi"
    if a[0] == 192 and a[1] == 168 or a[0] == 10 or a[0] == 172 and 16 <= a[1] <= 31:
        return "домашняя сеть (Wi-Fi)"
    return "интернет / другое"


ORDER = {"Radmin VPN": 0, "домашняя сеть (Wi-Fi)": 2}


_fw = {"t": 0, "v": "unknown"}


def _fw_cached():
    if time.time() - _fw["t"] > 30:
        _fw.update(t=time.time(), v=firewall_state())
    return _fw["v"]


def player_links():
    """Ссылки для друзей с подписью сети; Radmin — первой (так вы играете), свой внешний адрес — сверху."""
    out = []
    extra = str(config.get("extra_link") or "").strip()
    if extra:
        out.append({"url": extra if "://" in extra else "http://" + extra, "kind": "свой адрес (портхол и т.п.)"})
    ips = sorted(local_ips(), key=lambda ip: ORDER.get(link_kind(ip), 1))
    out += [{"url": f"http://{ip}:{PORT}/", "kind": link_kind(ip)} for ip in ips]
    # Porthole (Steam): хост делится портом в лобби, у друга порт открывается на его же компьютере
    out.append({"url": f"http://localhost:{PORT}/", "kind": f"Porthole — друг открывает у себя (порт {PORT} в лобби)"})
    return out


FW_RULE = "DnD Clode"


def firewall_state():
    """open / closed / unknown — есть ли входящее правило для порта игры."""
    if os.name != "nt":
        return "unknown"
    try:
        out = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={FW_RULE}"],
                             capture_output=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW
                             ).stdout.decode("cp866", "ignore")
    except Exception:
        return "unknown"
    return "open" if str(PORT) in out else "closed"


def open_firewall():
    if os.name != "nt":
        raise ApiError("Брандмауэр настраивается только на Windows")
    args = (f'advfirewall firewall add rule name="{FW_RULE}" dir=in action=allow protocol=TCP localport={PORT}'
            f' & netsh advfirewall firewall add rule name="{FW_RULE}" dir=in action=allow protocol=UDP localport={PORT + 1}')
    ps = ("Start-Process cmd -Verb RunAs -WindowStyle Hidden -ArgumentList "
          f"'/c netsh {args}'")
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as e:
        raise ApiError(f"Не получилось запустить настройку брандмауэра: {e}")
    return {"ok": True, "note": "Windows спросит разрешение администратора — нажми «Да»."}


# ---- возврат игрока к своему герою с другого браузера/компа: только с одобрения хоста ----
reclaims = {}


def reclaim_request(name):
    on = online_tokens()
    tok = next((t for t, p in players.items() if p["name"].lower() == name.lower()), None)
    if tok is None:
        raise ApiError("Такого игрока нет — просто войдите под этим именем", 404)
    if tok in on:
        raise ApiError("Этот игрок сейчас в игре — со второго места не войти", 409)
    if players[tok].get("host"):
        raise ApiError("Это хост — он входит со своего компьютера", 409)
    for k, v in list(reclaims.items()):
        if time.time() - v["t"] > 600:
            reclaims.pop(k, None)
    rid = secrets.token_urlsafe(8)
    reclaims[rid] = {"name": players[tok]["name"], "token": tok, "status": "wait", "t": time.time()}
    notify_host(f"🔑 «{players[tok]['name']}» хочет вернуться к своему герою с другого устройства — "
                f"разрешить можно в панели хоста.")
    broadcast_state()
    return rid


def reclaim_answer(rid, ok):
    r = reclaims.get(rid)
    if not r or r["status"] != "wait":
        raise ApiError("Запрос уже не актуален", 404)
    r["status"] = "ok" if ok else "no"
    broadcast_state()


def reclaim_status(rid):
    r = reclaims.get(rid)
    if not r:
        return {"status": "gone"}
    if r["status"] == "ok":
        reclaims.pop(rid, None)
        return {"status": "ok", "token": r["token"]}
    return {"status": r["status"]}


def local_ips():
    """Адреса этого компьютера (кэш на минуту: ipconfig медленный, а состояние рассылается часто)."""
    if time.time() - _ips_cache["t"] < 60:
        return _ips_cache["v"]
    _ips_cache.update(t=time.time(), v=_local_ips())
    return _ips_cache["v"]


def _local_ips():
    ips = []
    main_ip = primary_ip()
    if main_ip:
        ips.append(main_ip)
    try:
        cmd = ["ipconfig"] if os.name == "nt" else ["ifconfig"]
        # в собранном .exe без консоли иначе раз в минуту мелькает чёрное окно ipconfig
        hide = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        out = subprocess.run(cmd, capture_output=True, timeout=5, **hide).stdout.decode("utf-8", "ignore")
        for ip in re.findall(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])", out):
            first, last = ip.split(".")[0], ip.split(".")[-1]
            if first not in ("127", "255", "0", "169") and last not in ("255", "0") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips




# ---------- поле боя и листы (движок) ----------
def _party_path():
    return os.path.join(world_root(), "party.json")


def _write_party(party):
    write_json(_party_path(), party)
    _party_seen["mtime"] = os.path.getmtime(_party_path())


_party_seen = {"mtime": 0}


def engine(staged=False):
    """Движок над текущим полем. staged — черновик мастера (видно только мастеру до публикации ответа)."""
    camp = config["campaign"]
    b = store.get(camp, "board_stage") if staged else None
    p = store.get(camp, "party_stage") if staged else None
    if b is None:
        b = store.get(camp, "board") or eboard.new_board()
    if p is None:
        p = load_party() or {}
    eng = eboard.Engine(copy.deepcopy(b), copy.deepcopy(p))
    eng.world = world_map_data()
    return eng


AC_RE = re.compile(r"\s*·\s*КД\s*\d+")

ENEMY_NUMBERS_RE = re.compile(
    r"\b(?:КД|HP|ХП|хиты)\s*[:=]?\s*\d+(?:\s*/\s*\d+)?(?:\s*→\s*\d+)?"
    r"|\b\d+\s*/\s*\d+\s*(?:HP|ХП)\b"
    r"|\b\d+\s*(?:HP|ХП|хит(?:а|ов)?)\b", re.I)


_public_context_cache = None


def _stem_pattern(name):
    """Имя с учётом падежей: «Мать-Сирота» ловит и «Матери-Сироты», «Латник 1» — «Латника 1».
    Каждое слово режется до основы (без 1–2 последних букв) + любые окончания."""
    def word(w):
        if not w.isalpha() or len(w) <= 3:
            return re.escape(w)
        return re.escape(w[:max(3, len(w) - (1 if len(w) <= 4 else 2))]) + r"\w*"
    return "".join(word(p) if p and p.isalnum() else re.escape(p) for p in re.split(r"(\W+)", name))


def _names_regex(names):
    """(regex, {имя группы: каноническое имя}). Длинные имена раньше коротких."""
    if not names:
        return None, {}
    canonical, parts = {}, []
    for i, n in enumerate(sorted(names, key=len, reverse=True)):
        canonical[f"n{i}"] = n
        parts.append(f"(?P<n{i}>{_stem_pattern(n)})")
    return re.compile(r"(?<!\w)(?:" + "|".join(parts) + r")(?!\w)", re.I), canonical


def _public_context():
    global _public_context_cache
    root = os.path.realpath(world_root())
    try:
        st = os.stat(os.path.join(root, "party.json"))
        party_stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        party_stamp = None
    b = store.get(config["campaign"], "board") or {}
    records = store.get(config["campaign"], "public_rolls") or []
    # The bounded roll history can change while its length stays at 3000.
    key = (store, config["campaign"], root, party_stamp,
           hash(json.dumps(b, sort_keys=True)), len(records), hash(json.dumps(records, sort_keys=True)))
    if _public_context_cache is not None and _public_context_cache[0] == key:
        return _public_context_cache[1]
    party = load_party() or {}
    heroes = {m.get("name", "") for m in party.get("members", []) if isinstance(m, dict)}
    enemies = {m.get("name") or m.get("n", "") for m in party.get("npc", []) if isinstance(m, dict)}
    enemies.update(e.get("name", "") for e in b.get("units", {}).values() if not e.get("hero"))
    enemies.update(r["target"] for r in records if r["private"] != r["public"])
    heroes.discard("")
    heroes |= {n.split()[0] for n in heroes}
    enemies.discard("")
    enemies -= heroes
    names = heroes | enemies
    name_re, canonical = _names_regex(names)
    context = (heroes, enemies, {r["private"]: r["public"] for r in records}, canonical, name_re)
    _public_context_cache = (key, context)
    return context


NAMED_HP_RE = re.compile(r"\s*·?\s*\b(?:HP|ХП|хиты|КД)\s+([^\d:\n·→][^:\n·→]{0,39}?)\s*:\s*\d+(?:\s*/\s*\d+)?(?:\s*→\s*\d+)?", re.I)


def _hide_named_hp(text, hero_re):
    """«HP Второй: 160 → 113» мастер пишет руками — у не-героев убираем целиком."""
    def sub(m):
        who = m.group(1).strip()
        return m.group(0) if hero_re and hero_re.match(who) else ""
    return NAMED_HP_RE.sub(sub, text)


def public_text(text, context=None):
    """Only known non-hero names and recorded engine output; never guess prose stats."""
    if not re.search(r"КД|HP|ХП|хиты|🎲", text, re.I):
        return text
    heroes, enemies, records, canonical, name_re = context or _public_context()
    hero_re = _names_regex(heroes)[0]
    text = _hide_named_hp(text, hero_re)
    out, target_is_enemy = [], False
    for line in text.split("\n"):
        found = list(name_re.finditer(line)) if name_re else []
        prefix_len = re.match(r"^[ \t>*-]*(?:Ход \d+ · )?", line).end()
        stripped = line[prefix_len:]
        # «🎲 Кто → Цель, …»: цель справа от стрелки — враг, если это не герой (даже если её нет на поле).
        # Строка урона без имени («🎲 Урон: … HP 180 → 132») относится к последней такой цели.
        # до стрелки — только имя атакующего (без «:»), иначе это строка урона «… HP 180 → 132»
        roll = re.match(r"\s*🎲[^→:\n]*→\s*([^,·:\n]+)", stripped)
        if roll:
            who = roll.group(1).strip()
            target_is_enemy = bool(who) and not (hero_re and hero_re.match(who))
        elif "🎲" not in stripped:
            target_is_enemy = False
        if stripped in records:
            line = line[:prefix_len] + records[stripped]
        elif "🎲" in stripped and target_is_enemy and (roll or not found):
            head, arrow, tail = line.partition("→") if roll else ("", "", line)
            line = head + arrow + ENEMY_NUMBERS_RE.sub("", tail)
            line = re.sub(r"·\s*·", "·", line).rstrip(" ·")
        elif found:
            # A hero's segment on a mixed line remains untouched.
            prefix = line[:found[0].start()]
            pieces = [ENEMY_NUMBERS_RE.sub("", prefix) if all(canonical[m.lastgroup] in enemies for m in found) else prefix]
            for i, match in enumerate(found):
                segment = line[match.start():found[i + 1].start() if i + 1 < len(found) else len(line)]
                pieces.append(ENEMY_NUMBERS_RE.sub("", segment) if canonical[match.lastgroup] in enemies else segment)
            line = "".join(pieces)
            line = re.sub(r"·\s*·", "·", line)
            line = re.sub(r"\(\s*[,;]?\s*\)", "", line)
        out.append(line)
    return hide_enemy_ac("\n".join(out), hero_names=heroes)


def public_data(data, context=None, hidden=False):
    if isinstance(data, str):
        return ENEMY_NUMBERS_RE.sub("", data) if hidden else public_text(data, context)
    if isinstance(data, list):
        return [public_data(v, context, hidden) for v in data]
    if isinstance(data, dict):
        name = data.get("name") or data.get("n")
        if isinstance(name, str):
            context = context or _public_context()
            hidden = name in context[1]
        return {k: public_data(v, context, hidden) for k, v in data.items()
                if not (hidden and k.lower() in ("hp", "max", "max_hp", "ac", "кд", "хиты", "bars", "sheet"))}
    return data


def public_message(m, token, reveal=None, context=None):
    out = {k: v for k, v in m.items() if not k.startswith("_") and k != "text"}
    out = public_data(out, context)
    out["text"] = m["_public_text"] if "_public_text" in m else public_text(m.get("text", ""), context)
    if players.get(token, {}).get("host"):
        return out
    r = reveal if reveal is not None else state.get("reveal")
    if r and r.get("mid") == m["id"] and r["n"] >= 0:
        paragraphs = [p for p in re.split(r"\n[ \t]*\n", out["text"]) if p.strip()]
        out["total_paragraphs"] = len(paragraphs)
        out["text"] = "\n\n".join(paragraphs[:r["n"]])
    return out


def wire_event(event, data, token):
    if event == "msg":
        return public_message(data, token)
    if event == "msg_update":
        return dict(data, message=public_message(data["message"], token, data["reveal"]))
    if players.get(token, {}).get("host") or event == "init":
        return data
    return public_data(data)


def hide_enemy_ac(text, hero_names=None):
    """Игрокам не видна КД врагов: в строках 🎲 «… → Враг …» убираем «· КД N». По героям — оставляем."""
    if hero_names is not None:
        names = [n.split()[0].lower() for n in hero_names if n]
    else:
        try:
            names = [m.get("name", "").split()[0].lower() for m in (load_party() or {}).get("members", [])
                     if isinstance(m, dict) and m.get("name")]
        except Exception:
            names = []
    out = []
    for ln in text.split("\n"):
        if "🎲" in ln and "КД" in ln and "→" in ln:
            target = ln.split("→", 1)[1].split(",")[0].split(":")[0].strip().lower()
            if not any(target.startswith(n) for n in names if n):
                ln = AC_RE.sub("", ln)
        out.append(ln)
    return "\n".join(out)


JOURNAL_STALE = 4     # через сколько ходов без правок журнала напоминать мастеру


def journal_files():
    """Файл данных, по которому проверяется свежесть общего журнала."""
    return ["journal.json"] if os.path.isfile(os.path.join(world_root(), "journal.json")) else []


def journal_lines():
    """turn.md: напоминание, если журнал (задания, улики) давно не правили, а игра идёт."""
    files = journal_files()
    if not files:
        return []
    root = world_root()
    mt = max((os.path.getmtime(os.path.join(root, f)) for f in files if os.path.exists(os.path.join(root, f))),
             default=0)
    seen = store.get(config["campaign"], "journal_seen") or {}
    if seen.get("mtime") != mt:                        # журнал правили — запомнить, на каком ходу
        since = state["round"]
        if not seen:                                   # первый раз: на каком ходу журнал правили в последний раз
            since = next((m.get("round") or since for m in state["messages"]
                          if m.get("kind") == "gm" and m.get("ts", 0) >= mt), since)
        seen = {"mtime": mt, "round": since}
        store.put(config["campaign"], "journal_seen", seen)
    behind = state["round"] - seen.get("round", state["round"])
    lines = _quest_stale_lines()
    if behind < JOURNAL_STALE:
        return lines
    return [f"## ⚠ Журнал отряда не обновлялся {behind} ходов (с хода {seen['round']})", "",
            "Игроки видят в нём старые задания и улики. Сверь с последними событиями и поправь в этом ответе",
            "  командами quest / clue / when (задания взяты / выполнены / провалены / отложены, улики, «когда мы»).",
            "  Журнал ведётся только в journal.json (команды движка quest/clue или правка файла), экран обновится сам.", ""] + lines


QUEST_STALE = 6   # ходов без изменений в заданиях (улики не в счёт)


def _quest_stale_lines():
    """Улики мастер дописывает часто, а задания забывает: следим за заданиями отдельно."""
    try:
        data = journal.load(world_root()) or {}
    except Exception:
        return []
    sig = hashlib.md5(json.dumps([data.get("quests"), data.get("done")], ensure_ascii=False,
                                 sort_keys=True).encode()).hexdigest()
    seen = store.get(config["campaign"], "quests_seen") or {}
    if seen.get("sig") != sig:
        seen = {"sig": sig, "round": state["round"]}
        store.put(config["campaign"], "quests_seen", seen)
    behind = state["round"] - seen.get("round", state["round"])
    if behind < QUEST_STALE:
        return []
    active = len(data.get("quests") or [])
    return [f"## ⚠ Задания в журнале не менялись {behind} ходов (активных: {active})", "",
            "Улики ты пишешь, а цели отряда стоят. Пройдись по последним ходам и в ЭТОМ ответе:",
            "  новая цель или поручение → quest \"…\" new;  продвинулись → quest \"…\" step=\"…\";",
            "  сделано → quest \"…\" done=\"…\";  бросили/отложили → tag=\"Отложено\" или fail=\"…\".",
            "  Если по заданиям правда ничего не изменилось — добавь шаг к текущему, где отряд сейчас.", ""]


def _current_location():
    """(party, место мира, план места) для отряда или (party, None, None) — вне поселений."""
    party = load_party() or {}
    world = generated_world()
    if not world:
        return party, None, None
    position = worldmap.generated_party(world, party.get("map"))
    place = locgen.nearest(world, position.get("x", -99), position.get("y", -99))
    if not place:
        return party, None, None
    return party, place, locgen.get(cdir(), world, place, write_text)


def _loc_spot(loc, party):
    """Где отряд внутри плана: метка loc= мастера или вход."""
    spot = (party.get("map") or {}).get("loc")
    if isinstance(spot, dict) and spot.get("place") == loc["world_id"]:
        return spot
    return dict(loc["spawn"], at="вход")


def location_lines():
    """turn.md: план места, где стоит отряд (город/деревня/подземелье) — заведения и расстояния."""
    try:
        party, place, loc = _current_location()
    except Exception as e:      # план — подсказка, ход без него не ломаем
        print("План места:", e)
        return []
    if loc is None:
        return [] if not generated_world() else ["## План места", "", "Отряд вне поселений (дорога или дикие земли).", ""]
    spot = _loc_spot(loc, party)
    kinds = {"capital": "столица", "city": "город"}
    def far(b):
        return round(((b["x"] + b["w"] / 2 - spot["x"]) ** 2 + (b["y"] + b["h"] / 2 - spot["y"]) ** 2) ** .5)
    named = sorted((b for b in loc["buildings"] if b["type"] != "дом"), key=far)
    houses = sum(1 for b in loc["buildings"] if b["type"] == "дом")
    lines = ["## План места (игроки видят его на карте «🏘 Где мы»)", "",
             f"{loc['name']} — {kinds.get(loc['kind'], loc['kind'])}, {loc['size']}×{loc['size']} м"
             + (", стена с воротами" if loc.get("walled") else "")
             + f". Отряд сейчас: {spot.get('at') or 'вход'}.",
             "Рядом (от отряда): " + "; ".join(f"{b['name']} {far(b)} м" for b in named[:18])
             + (f". Жилых домов: {houses}." if houses else "."),
             "Названия заведений — канон этого места: используй их, не выдумывай другие таверны/кузни.",
             "Отряд перешёл к другому зданию — в заголовок ответа метку loc=\"<название>\" (или «вход», «площадь», «ворота»).", ""]
    return lines


def _apply_loc_marker(value):
    """Метка loc= из заголовка ответа: переставить фишку отряда на плане места."""
    try:
        party, place, loc = _current_location()
        if loc is None:
            return
        want = str(value).strip().lower().strip("«»\"")
        if not want:
            return
        spot = None
        if want in ("вход", "entrance"):
            spot = dict(loc["spawn"], at="вход")
        elif want.startswith("площад") and loc.get("square"):
            spot = {"x": loc["square"]["x"], "y": loc["square"]["y"], "at": loc["square"]["name"]}
        else:
            targets = [(b["name"], b["x"] + b["w"] / 2, b["y"] + b["h"] / 2) for b in loc["buildings"]]
            targets += [(g["name"], g["x"], g["y"]) for g in loc.get("gates", [])]
            for name, x, y in targets:
                low = name.lower()
                if low == want or want in low or low in want:
                    spot = {"x": round(x, 1), "y": round(y, 1), "at": name}
                    break
            if spot is None and want.startswith("ворот") and loc.get("gates"):
                g = loc["gates"][0]
                spot = {"x": g["x"], "y": g["y"], "at": g["name"]}
        if spot is None:
            notify_host("Метка loc= мастера не нашла место на плане — фишка не сдвинута.")
            return
        spot["place"] = loc["world_id"]
        party.setdefault("map", {})["loc"] = spot
        write_json(os.path.join(world_root(), "party.json"), party)
        check_world_changes()
    except Exception as e:
        print("Метка loc=:", e)


def place_lines():
    """turn.md: что сейчас видят игроки (плашка места при входе, заголовок, фон) — чтобы не застревало."""
    p = load_party() or {}
    return ["## Сейчас на экране у игроков", "",
            f"Место: {p.get('place') or '—'} · фон: {p.get('scene') or '—'} · заголовок: {p.get('title') or '—'}",
            "Отряд ушёл в другое место или прошло время — в блоке <!--engine--> строка:",
            "  place \"Место · регион\" scene=forest title=\"День N · время · где\"",
            "  (фон: dungeon forest jungle plain mountains sea shore desert frost cursed town castle)", ""]


def scene_marker_lines():
    """Короткая серверная сводка и только нужные мастеру напоминания."""
    party = load_party() or {}
    b = engine().b
    has_field = bool(b.get("w") and b.get("tiles"))
    in_combat = bool(b.get("on") or party.get("combat"))
    current_time = _title_clock(party.get("title")) or "—"
    lines = [f"Сцена сейчас: время {current_time} · сцена {party.get('scene') or '—'} · "
             f"место {party.get('place') or '—'} · бой {'да' if in_combat else 'нет'}"]
    if state.get("phase") != "gm":
        return lines + [""]
    markers = store.get(config["campaign"], "scene_markers") or {}
    alerts = []
    if markers.get("combat") in ("start", "on") and not has_field:
        alerts.append("⚠ Бой без поля")
    try:
        reminder_after = max(1, int(config.get("scene_time_reminder_turns", 5)))
        unchanged = max(0, int(markers.get("unchanged_turns", 0)))
    except (TypeError, ValueError):
        reminder_after, unchanged = 5, 0
    if unchanged >= reminder_after:
        alerts.append(f"⏱ Время не менялось {unchanged} ходов")
    return lines + (alerts + [""] if alerts else [""])


def world_lines():
    """turn.md: где отряд на карте мира и какие места можно назвать в travel."""
    w = world_map_data()
    if not w:
        return []
    mp = (load_party() or {}).get("map") or w.get("party") or {}
    names = [p["n"] for p in w["places"]]
    out = ["## Карта мира", "",
           f"Отряд на карте: {mp.get('place') or '?'}" + (f" · {mp['when']}" if mp.get("when") else "")
           + ". Переход — в блоке <!--engine-->: travel \"Место\" [when=…] [via=\"A, B\"] (у игроков — анимация)."]
    if names:
        shown = ", ".join(names[:60]) + (" …" if len(names) > 60 else "")
        out.append(f"Места на карте ({len(names)}): {shown}")
    return out + [""]


def world_ahead_lines():
    """Master-only IDs for the nearest generated objects whose descriptions are still templates."""
    world = generated_world()
    if not world:
        return []
    party_map = (load_party() or {}).get("map") or {}
    if not isinstance(party_map, dict) or not isinstance(party_map.get("x"), (int, float)):
        party_map = worldmap.generated_party(world, None)
    x, y = party_map.get("x", 0), party_map.get("y", 0)
    objects = []
    for country in world.get("countries", []):
        cid = country.get("world_id", f"country-{country.get('id')}")
        objects.append((cid, country, "страна"))
        capital = country.get("capital") or {}
        objects.append((capital.get("world_id", f"capital-{country.get('id')}"), capital, "столица"))
        for i, city in enumerate(country.get("cities", []), 1):
            objects.append((city.get("world_id", f"city-{country.get('id')}-{i}"), city, "город"))
    for i, poi in enumerate(world.get("pois", []), 1):
        objects.append((poi.get("world_id", poi.get("id", f"poi-{i}")), poi, poi.get("kind", "точка")))
    nearest = []
    for object_id, item, kind in objects:
        if item.get("desc_source") == "gm" or not isinstance(item.get("x"), (int, float)):
            continue
        distance = abs(item["x"] - x) + abs(item["y"] - y)
        if distance <= 12:
            nearest.append((distance, str(object_id), item.get("name", "?"), kind))
    nearest.sort(key=lambda row: (row[0], row[1]))
    if not nearest:
        return []
    return ["## Впереди: ещё не оживлённые объекты мира", "",
            "Оживи только 1–3 ближайших объекта за этот ход; для тайны используй `python tools/gm.py world secret <id> \"…\"`.",
            *[f"- [{object_id}] {name} ({kind}, {distance} клеток)"
              for distance, object_id, name, kind in nearest[:3]], ""]


def world_map_data():
    """Места с карты мира кампании (для команды travel) или None."""
    try:
        generated = generated_world()
        if generated:
            return worldmap.generated_engine(generated)
        path = worldmap.find_map(world_root())
        return worldmap.load(path) if path else None
    except Exception as e:
        print("Карта мира:", e)
        return None


def generated_world():
    access = world_access("world.json", root=cdir())
    return worldmap.load_generated(access[1]) if access else None


def _merge_party(current, staged):
    """В party.json переносим из черновика только то, что меняет движок: полосы, состояния, трекер боя,
    инвентарь и часы угроз (если их трогали командами)."""
    out = copy.deepcopy(current)
    by = {m.get("name"): m for m in staged.get("members", []) if isinstance(m, dict)}
    for m in out.get("members", []):
        s = by.get(m.get("name"))
        if s:
            m["bars"] = s.get("bars", m.get("bars"))
            if s.get("cond"):
                m["cond"] = s["cond"]
            else:
                m.pop("cond", None)
            if s.get("_items_touched"):           # инвентарь — только если его меняли командами item/give/take
                m["items"] = [i for i in s.get("items", [])]
            if "at" in s:                          # где герой (команда at)
                m["at"] = s["at"]
            if s.get("_sheet_touched"):            # уровень (команда level): строка героя и лист
                m["text"] = s.get("text", m.get("text"))
                m["sheet"] = s.get("sheet", m.get("sheet"))
    if staged.get("_clocks_touched"):
        out["clocks"] = staged.get("clocks", [])
    if staged.get("_npc_touched"):
        out["npc"] = staged.get("npc", [])
    if staged.get("_map_touched"):
        out["map"] = staged.get("map", {})
    if staged.get("_place_touched"):
        for k in ("place", "scene", "title"):
            if staged.get(k):
                out[k] = staged[k]
    if "combat" in staged:
        out["combat"] = staged["combat"]
    else:
        out.pop("combat", None)
    return out


def commit_engine(eng, staged=False):
    camp = config["campaign"]
    if eng.public_records:
        records = store.get(camp, "public_rolls") or []
        store.put(camp, "public_rolls", (records + eng.public_records)[-3000:])
    if staged:
        store.put(camp, "board_stage", eng.b)
        store.put(camp, "party_stage", eng.party)
        return
    pub = with_skins(eng.public())         # заодно отмечает разведанные клетки тумана — до записи
    store.put(camp, "board", eng.b)
    ops = eng.party.pop("_journal_ops", None)
    if ops:
        apply_journal(ops)
    agenda_ops = eng.party.pop("_agenda_ops", None)
    if agenda_ops:
        apply_agenda(agenda_ops)
    if eng.party_changed:
        _write_party(_merge_party(load_party() or {}, eng.party))
        send_all("party", public_party())
    send_all("board", pub)


def apply_journal(ops):
    """Команды quest/clue/when → journal.json мира (видят игроки во вкладке журнала)."""
    root = world_root()
    data = journal.load(root)
    if not data and not os.path.isfile(journal.path(root)):
        data = {"title": "Журнал отряда", "quests": []}
    changed, out = journal.apply(data, ops)
    if changed:
        journal.save(root, data)
        check_journal_changes()
    for line in out:
        if "нет; есть" in line:
            add_message("sys", "Мастеру: " + line.strip("()"))
    return out


def _abil_pairs(a):
    """Способности в виде [[заголовок, [строки]]] — как ждёт журнал, из любого формата мастера."""
    if isinstance(a, dict):
        return [[str(k), v if isinstance(v, list) else [str(v)]] for k, v in a.items()]
    if not isinstance(a, list):
        return [["Способности", [str(a)]]] if a else []
    pairs, loose = [], []
    for x in a:
        if isinstance(x, (list, tuple)) and len(x) == 2 and isinstance(x[1], (list, str)):
            pairs.append([str(x[0]), x[1] if isinstance(x[1], list) else [x[1]]])
        else:
            loose.append(x if isinstance(x, str) else json.dumps(x, ensure_ascii=False))
    return pairs + ([["Способности", loose]] if loose else [])


def journal_with_party_heroes(j):
    """Карточки героев в журнале — из листа отряда (party.json), чтобы мастеру не вести их дважды.
    Что мастер сам написал в journal.heroes (заметки, статусы), сохраняется поверх."""
    party = load_party() or {}
    own = {str(h.get("name", "")).lower(): h for h in j.get("heroes") or [] if isinstance(h, dict)}
    out = []
    for m in party.get("members", []):
        if not isinstance(m, dict) or not m.get("name"):
            continue
        sheet = m.get("sheet") if isinstance(m.get("sheet"), dict) else {}
        bars = [b for b in m.get("bars") or [] if isinstance(b, dict)]
        hp = next((b for b in bars if str(b.get("label", "")).upper() in ("HP", "ХП")), None)
        res = next((b for b in bars if b is not hp), None)
        text = str(m.get("text", ""))
        lvl = re.search(r"Ур\.?\s*(\d+)", text)
        view = eboard.hero_view(m)
        h = {"name": m["name"], "who": re.sub(r"^Ур\.?\s*\d+\s*·?\s*", "", text),
             "lvl": int(lvl.group(1)) if lvl else None,
             "hp": [hp.get("cur", 0), hp.get("max", 0)] if hp else None,
             "mana": [res.get("cur", 0), res.get("max", 0)] if res else None,
             "manaLabel": res.get("label") if res else None,
             "stats": [[k, v] for k, v in view["stats"].items()],
             "kv": [list(x) for x in sheet.get("kv", []) if isinstance(x, (list, tuple)) and len(x) >= 2],
             "abil": _abil_pairs(sheet.get("abil")),
             "status": sheet.get("status") if isinstance(sheet.get("status"), list) else [],
             "items": [x for x in m.get("items", []) if isinstance(x, (str, dict))],
             "money": sheet.get("money") or ""}
        mine = own.pop(m["name"].lower(), None) or own.pop(m["name"].split()[0].lower(), None)
        if mine:
            h.update({k: v for k, v in mine.items() if v not in (None, "", [], {})})
        out.append({k: v for k, v in h.items() if v not in (None, "", [])})
    out += list(own.values())   # герои, которых мастер держит только в журнале
    if out:
        j = dict(j, heroes=out)
    return j


AGENDA_FILE = os.path.join("99_ВЕДУЩИЙ_НЕ_ОТКРЫВАТЬ", "npc_agenda.json")


def load_agenda():
    try:
        with open(os.path.join(world_root(), AGENDA_FILE), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def apply_agenda(ops):
    """Скрытые карточки целей NPC: что хочет, что даёт, чем грозит, настоящая цель, что уже сказал."""
    data = load_agenda()
    for op in ops:
        name = op["n"]
        key = next((k for k in data if k.lower() == name.lower()), name)
        if op.get("del"):
            data.pop(key, None)
            continue
        card = data.setdefault(key, {})
        card.update({k: v for k, v in op.get("set", {}).items() if v})
        if op.get("said"):
            said = card.setdefault("said", [])
            said.append(f"ход {state['round']}: {op['said']}")
            card["said"] = said[-8:]
        card["round"] = state["round"]
    path = os.path.join(world_root(), AGENDA_FILE)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


AGENDA_LABELS = (("want", "хочет"), ("offer", "даёт"), ("threat", "отказ грозит"), ("truth", "правда"),
                 ("mood", "настрой"), ("state", "где сейчас разговор"))


def _npc_in_text(name, text):
    first = re.escape(name.split()[0][:max(3, len(name.split()[0]) - 1)])
    return re.search(r"(?<![а-яёa-z])" + first, text, re.I) is not None


AUDIT_EVERY = 25


def audit_lines():
    """Раз в 25 ходов — сверка записей: так память не превращается в непрочитанный архив."""
    last = store.get(config["campaign"], "audit_round") or 0
    if state["round"] - last < AUDIT_EVERY:
        return []
    store.put(config["campaign"], "audit_round", state["round"])
    return ["## 🧹 Аудит записей (раз в 25 ходов) — сделай в этом ходе, игрокам не пиши об этом", "",
            "1. Журнал: задания соответствуют тому, что отряд реально делает? Новые цели — quest new,",
            "   закрытые — done/fail, брошенные — tag=\"Отложено\". Повторяющиеся улики — не плодить новые.",
            "2. Часы угроз: заполненные — что-то должно было случиться; ненужные — clock \"…\" del.",
            "3. Карточки целей NPC (agenda): противоречия с тем, что NPC говорил в чате? Поправь карточку,",
            "   а в игре сделай так, чтобы NPC вёл себя по ней. Ушедшим из сюжета — agenda \"Имя\" del.",
            "4. Скрытые заметки: слухи и ложь NPC не записаны ли как факт? Пометь «слух»/«ложь».", ""]


def agenda_lines(hist):
    """Карточки целей NPC, которые есть в текущем ходе или прошлом ответе — мастер говорит ИЗ НИХ."""
    last_gm = next((m["text"] for m in reversed(hist) if m["kind"] == "gm"), "")
    text = (state.get("pending_turn") or "") + "\n" + last_gm
    data = load_agenda()
    lines = []
    for name, card in data.items():
        if not _npc_in_text(name, text):
            continue
        lines.append(f"### {name}")
        for key, label in AGENDA_LABELS:
            if card.get(key):
                lines.append(f"- {label}: {card[key]}")
        for said in card.get("said", []):
            lines.append(f"- уже сказал/обещал ({said})")
        lines.append("")
    # важные NPC в сцене (цветные имена) без карточки — напомнить завести
    party = load_party() or {}
    missing = [n.get("n") for n in party.get("npc", []) if isinstance(n, dict) and n.get("n")
               and not any(k.lower() == str(n["n"]).lower() for k in data)
               and _npc_in_text(str(n["n"]), text)]
    head = []
    if lines:
        head = ["## Цели NPC в этой сцене (скрыто, только мастеру)", "",
                "Реплики этих NPC строй ИЗ карточки. Условия не меняй без причины в игре; изменились —",
                "обнови карточку командой agenda. Сказал что-то важное или пообещал — agenda \"Имя\" said=\"…\".", ""]
    if missing:
        head += [f"⚠ В заявке игроков важные NPC без карточки целей: {', '.join(missing[:5])}.",
                 "Если NPC торгуется, требует, угрожает или ведёт свою игру — заведи карточку В ЭТОМ ответе:",
                 'agenda "Имя" want="…" offer="…" threat="…" truth="…"', ""]
    return head + lines


def broadcast_board(eng=None):
    eng = eng or engine()
    send_all("board", with_skins(eng.public()))


def apply_stage():
    """Публикация ответа мастера: черновик бросков становится настоящим состоянием."""
    camp = config["campaign"]
    sb, sp = store.get(camp, "board_stage"), store.get(camp, "party_stage")
    if sb is None and sp is None:
        return False
    eng = eboard.Engine(sb or (store.get(camp, "board") or eboard.new_board()), sp or (load_party() or {}))
    eng.world = world_map_data()
    eng.party_changed = sp is not None
    store.put(camp, "board_stage", None)
    store.put(camp, "party_stage", None)
    commit_engine(eng)
    return True


ACK_RE = re.compile(r"^[ \t]*\((?:Понял|Понимаю|Трактую|Принял)[^()\n]*(?:\([^()\n]*\)[^()\n]*)*\)[ \t]*$\n?", re.M)


def strip_acks(text):
    """Служебные «(Понял как … без боя и без бросков.)» игрокам не нужны — убираем отдельные такие строки."""
    cleaned = re.sub(r"\n{3,}", "\n\n", ACK_RE.sub("", text)).strip()
    return cleaned or text   # ответ из одной такой строки не превращаем в пустой


def run_reply_block(body):
    """Блок <!--engine … --> из ответа мастера: убрать из текста, выполнить после публикации."""
    blocks = eboard.ENGINE_BLOCK_RE.findall(body)
    public = strip_acks(eboard.ENGINE_BLOCK_RE.sub("", body).strip())
    return public, "\n".join(blocks)


def run_engine_text(text, staged=False):
    eng = engine(staged)
    try:
        out = eng.run(text)
    finally:
        commit_engine(eng, staged)   # выполненное до ошибки — сохраняется
    return out


def my_hero_key(me, eng):
    """Фишка героя этого игрока (хост тоже играет героем — без хостовых прав на чужие фишки)."""
    char = (me.get("char") or "").lower().strip()
    if not char:
        return None
    for e in eng.entities():
        if e.get("hero") and owns_token({**me, "host": False}, e["key"]):
            return e["key"]
    return None


def owns_token(me, key):
    """Игрок двигает только своего героя; хост — любую видимую фишку."""
    if me.get("host"):
        return True
    if not key.startswith("h:"):
        return False
    hero, char = key[2:].lower(), (me.get("char") or "").lower().strip()
    if not char:
        return False
    return hero == char or hero.startswith(char) or char.startswith(hero) or hero.split()[0] == char.split()[0]


def board_summary():
    try:
        return engine().summary()
    except Exception as e:   # сводка не должна ломать turn.md
        return [f"(сводка поля не построена: {e})", ""]


def start(data_root, web_dir, port=8765):
    """Подготовка к работе: настройки, кампания, файлы для мастера, наблюдатель за reply.md."""
    configure(data_root, web_dir, port)
    with lock:
        name = safe_name(config.get("campaign")) or "Новая игра"
        try:
            load_campaign(name)
        except SessionLoadError as e:
            print("=" * 62 + "\n ОШИБКА ЗАГРУЗКИ КАМПАНИИ\n " + str(e) + "\n" + "=" * 62)
            config["campaign"] = name
            blocked_saves.add(name)        # её файлы не трогаем, пока хост не выберет другую кампанию
            state.clear()
            state.update(new_state())
            state["gm_error"] = str(e) + " Сохранение этой кампании отключено."
        save_config()
        save()
        write_guide()
        write_turn_file()
        _journal_stamps.clear()
        _world_stamps.clear()
        check_journal_changes(prime=True)
        check_world_changes(prime=True)
    for target, name in ((watch_reply, "reply-watch"), (_export_loop, "export")):
        worker = threading.Thread(target=target, daemon=True, name=name)
        worker.start()
        _background.append(worker)


def _export_loop():
    while not _stopping.wait(EXPORT_EVERY):
        with lock:
            if dirty["export"]:
                export_session()


def _stop_background():
    global _api_thread
    with lock:
        _stopping.set()
    # Workers may need game.lock to finish, so join outside it.
    autogm.stop()
    for worker in _background:
        worker.join()
    _background.clear()
    if _api_thread is not None:
        _api_thread.join()
        _api_thread = None
    sidekick.stop()


def shutdown():
    """Закрытие программы: свежая копия session.json и аккуратное закрытие базы."""
    global store
    _stop_background()
    with lock:
        if store is None:
            return
        try:
            save()
            export_session()
        finally:
            store.close()
            store = None


def host_url():
    return f"http://127.0.0.1:{PORT}/?host={config['host_key']}"


from . import routes_admin, routes_auth, routes_board, routes_forms, routes_social, routes_turn, routes_world
