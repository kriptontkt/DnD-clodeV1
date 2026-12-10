"""Run one Claude Code turn in a background thread."""
import json
import os
import shutil
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime


DEFAULTS = {"autogm": "auto", "autogm_model": "opus", "autogm_effort": "low",
            "autogm_cmd": "claude", "autogm_timeout": 360}
BACKGROUND_GUIDE = """## ФОНОВЫЙ РЕЖИМ (автомастер)
Каждый запуск — один ход. Обрабатывай только текущий `turn.md`. Конспект, правила, сейв и скрытый файл целиком НЕ перечитывай: всё нужное для хода уже есть в `turn.md`, детали ищи точечно через `python tools/gm.py` или поиском по ключевому слову в нужном файле. Полное чтение конспекта — только если в `turn.md` прямо сказано «новая глава» или «конспект устарел». Запиши reply-файл с заголовком текущего хода и заверши работу: публикацию подхватит сервер.
Указание «перед первым ответом изучить папку / записать конспект» в фоне НЕ выполняй. Файлы больше ~60 КБ целиком не открывай — только `python tools/gm.py search <файл> <слово>` или `tail <файл> 40`, не больше 2–3 поисков на ход."""

PROMPT = ("Ты мастер DnD Clode. Прочитай data/МАСТЕРУ.md и сделай ОДИН ход по "
          "data/turn.md строго по быстрому протоколу оттуда. "
          "reply пиши инструментом Write в data/reply.md; для сводки используй `python tools/gm.py …`, "
          "для серверного поля — `python tools/engine.py …`. Вызывай их из корня, без cd и цепочек &&. "
          "В Bash пиши только относительные команды `python tools/gm.py …` и `python tools/engine.py …`; "
          "не указывай абсолютный путь к скрипту и не заключай путь к скрипту в кавычки. "
          "Других команд Bash не запускай. Папку кампании целиком не изучай и конспект не переписывай; "
          "большие файлы (скрытое, сейвы, правила) не читай целиком — только `python tools/gm.py search/tail`. "
          "Экономия касается ТОЛЬКО чтения файлов, не текста: прочитай data/СТИЛЬ_МАСТЕРА.md и пиши "
          "ответ полноценный, живой и подробный по нему (обычный ход ~2500–7000 знаков, каждому игроку — "
          "своё место, конкретные детали, реплики NPC). Для живых деталей сцены можно 3–5 точечных "
          "`gm.py search` по лору и скрытому. "
          "ПЕРЕД записью ответа — чек-лист погружения (команды в блок <!--engine … --> по МАСТЕРУ.md): "
          "1) прошло время → обнови title с «~ЧЧ:ММ» (от него фон дня/ночи); "
          "2) сменилось место → строка place … scene=…; "
          "3) начался бой → board <местность> и add врагов, если поля нет; в бою — ходы по полю. "
          "Если `tools/engine.py` или `tools/gm.py` не запускаются — НЕ выдумывай броски и средние значения: "
          "запиши в reply только короткое сообщение вне игры с текстом ошибки и не разрешай заявки. "
          "Ничего кроме хода не делай. "
          "ПОСЛЕДНЯЯ ПРОВЕРКА перед записью reply.md (перечитай свой текст): "
          "а) каждая реплика важного NPC совпадает с его карточкой целей и с тем, что он уже сказал; "
          "противоречие — переписать реплику; нет карточки у торгующегося/угрожающего NPC — завести agenda; "
          "б) NPC не стоит третий ход подряд в ожидании — он действует; "
          "в) если цели отряда сдвинулись — в блоке engine есть quest; "
          "г) в тексте нет служебных строк вроде «(Понял как…)»; "
          "д) время и место обновлены, если изменились.")
# Лимит «обдумывания». 6000 оказалось мало: ответы стали суше и вдвое короче нормы стиля.
THINKING_TOKENS = 16000
# Денежный потолок одного запуска: самый дорогой живой ход был $0,75, обычный — $0,1–0,5.
BUDGET_USD = 1.50
_slot = threading.Lock()
_cancel = threading.Event()
_threads = []


def running():
    return _slot.locked()


MODELS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
EFFORT = "low"


def command(executable, model, prompt, *, data=None):
    model = MODELS.get(model, model)
    allowed = ["Read", "Write(/data/**)", "Edit(/data/**)",
               "Bash(python tools/gm.py *)", "Bash(python tools/engine.py *)"]
    if data is not None:
        data = Path(data).resolve()
        for tool in ("Write", "Edit"):
            allowed.append(f"{tool}({data.as_posix()}/**)")
            allowed.append(f"{tool}({str(data)}\\**)")
    return [executable, "-p", prompt, "--model", model, "--output-format", "stream-json", "--verbose",
            "--tools", "Read,Write,Edit,Bash", "--allowedTools", *allowed,
            "--permission-mode", "dontAsk", "--setting-sources", "",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--disallowedTools", "mcp__*", "--no-session-persistence",
            "--max-budget-usd", f"{BUDGET_USD:.2f}"]


def signature(path):
    try:
        st = path.stat()
        return st.st_mtime_ns, st.st_size, st.st_ino
    except OSError:
        return None


def start(model, *, executable, timeout, root, data, round_number, published, current, done):
    if not _slot.acquire(blocking=False):
        return False
    try:
        _cancel.clear()
        worker = threading.Thread(target=_run, args=(model, executable, timeout, Path(root),
                                  Path(data), round_number, published, current, done),
                                  name="autogm", daemon=True)
        worker.start()
        _threads[:] = [t for t in _threads if t.is_alive()] + [worker]
    except BaseException:
        _slot.release()
        raise
    return True


def stop():
    _cancel.set()
    for worker in _threads:
        worker.join()
    _threads.clear()


def denial_details(denials):
    details = []
    for denial in denials:
        if not isinstance(denial, dict):
            continue
        tool = denial.get("tool_name")
        fields = denial.get("tool_input")
        fields = fields if isinstance(fields, dict) else {}
        safe = {"tool_name": tool}
        if tool == "Bash" and isinstance(fields.get("command"), str):
            # Inline shell scripts and write commands can contain the reply itself.
            command_text = fields["command"].split("\n", 1)[0]
            if re.search(r"\breply\.md\b|<<|(?:^|\s)(?:-c|-Command)\s|\b(?:printf|echo)\s", command_text, re.I):
                safe["command"] = "[команда с возможным текстом ответа]"
            else:
                safe["command"] = command_text[:120]
        elif tool in ("Write", "Edit", "Read") and isinstance(fields.get("file_path"), str):
            safe["file_path"] = fields["file_path"]
        details.append(safe)
    return details


class _NoPython(Exception):
    pass


def find_python_dir(root=None):
    """Папка с python.exe для команд мастера. None — не нашли (тогда ход мастеру не отдаём)."""
    if not getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    explicit = os.environ.get("DND_PYTHON")
    if explicit and Path(explicit).is_file():
        return Path(explicit).parent
    starts = [Path(sys.executable).resolve().parent] + ([Path(root).resolve()] if root else [])
    for start in starts:                       # .venv проекта: dist/DnD/DnD.exe → ../../.venv
        for folder in [start, *start.parents][:5]:
            py = folder / ".venv" / "Scripts" / "python.exe"
            if py.is_file():
                return py.parent
    found = shutil.which("python")
    if found and "WindowsApps" not in found:   # заглушка Microsoft Store — не настоящий Python
        return Path(found).parent
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python"
    for py in sorted(local.glob("Python3*/python.exe"), reverse=True):
        return py.parent
    return None


def _size(value):
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        return sum(_size(v.get("text", "") if isinstance(v, dict) else v) for v in value)
    return 0


def parse_output(text):
    """stream-json (по строке на событие) или старый одиночный JSON.
    Возвращает (итоговый payload, след шагов). В след попадают только имена инструментов,
    пути/команды и размеры в символах — текст ответа и содержимое файлов не пишется."""
    text = text.strip()
    try:
        single = json.loads(text)
        if isinstance(single, dict):
            return single, []
    except ValueError:
        pass
    payload, steps, by_id = None, [], {}
    for line in text.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "result":
            payload = ev
            continue
        msg = ev.get("message") if isinstance(ev.get("message"), dict) else {}
        for block in msg.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                fields = block.get("input") if isinstance(block.get("input"), dict) else {}
                step = {"tool": block.get("name", "?")}
                if isinstance(fields.get("file_path"), str):
                    step["path"] = fields["file_path"][-80:]
                if isinstance(fields.get("command"), str):
                    # только «python tools/x.py подкоманда» — аргументы могут содержать текст мастера
                    step["cmd"] = " ".join(fields["command"].split()[:3])[:60]
                for key in ("offset", "limit"):
                    if type(fields.get(key)) is int:
                        step[key] = fields[key]
                step["in"] = sum(_size(fields.get(k)) for k in ("content", "new_string", "old_string", "command"))
                steps.append(step)
                if block.get("id"):
                    by_id[block["id"]] = step
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in by_id:
                by_id[block["tool_use_id"]]["out"] = _size(block.get("content"))
    return payload, steps[:60]


def tools_root(root, data):
    """Папка, из которой мастер зовёт `python tools/gm.py`: там, где реально лежит tools/gm.py.
    Из исходников это корень проекта; из собранного .exe — папка проекта рядом с dist или сама data/
    (у друзей data лежит рядом с .exe, а инструменты копируются в data/tools)."""
    for folder in (Path(root), Path(data).parent, Path(data)):
        if (folder / "tools" / "gm.py").is_file() and (folder / "tools" / "engine.py").is_file():
            return folder
    return Path(root)


def _run(model, executable, timeout, root, data, round_number, published, current, done):
    root = tools_root(root, data)
    reply = data / "reply.md"
    before = signature(reply)
    reason = None
    try:
        for attempt in (1, 2):
            if _cancel.is_set() or not current() or published() or signature(reply) not in (None, before):
                reason = None
                break
            reason = _attempt(model, executable, timeout, root, data, round_number,
                              attempt, reply, before, published)
            if reason != "reply.md не появился":
                break
    finally:
        _slot.release()
        done(reason)


def _attempt(model, executable, timeout, root, data, round_number, attempt,
             reply, before, published):
    started = time.monotonic()
    entry = {"time": datetime.now().astimezone().isoformat(), "round": round_number,
             "model": model, "attempt": attempt, "exit_code": None}
    try:  # какая кампания — чтобы в логе отличать тяжёлые миры от лёгких
        entry["campaign"] = json.loads((data / "config.json").read_text(encoding="utf-8")).get("campaign")
    except (OSError, ValueError, AttributeError):
        pass
    reason = None
    try:
        prompt = PROMPT
        if data != root / "data":
            prompt = prompt.replace("data/МАСТЕРУ.md", (data / "МАСТЕРУ.md").as_posix())
            prompt = prompt.replace("data/turn.md", (data / "turn.md").as_posix())
            prompt = prompt.replace("data/reply.md", reply.as_posix())
        env = dict(os.environ, DND_AUTOGM_DATA=str(data))
        env["CLAUDE_CODE_EFFORT_LEVEL"] = EFFORT   # уровень рассуждений мастера (low/medium/high)
        # Ограничить «обдумывание»: ход в большой кампании давал ~14k токенов вывода.
        env.setdefault("MAX_THINKING_TOKENS", str(THINKING_TOKENS))
        if os.name == "nt":
            # Мастеру нужен Python для `python tools/gm.py` и `engine.py` (кубы, поле, HP).
            # Из исходников — тот же, что у сервера; из собранного .exe — ищем рядом/в системе.
            py_dir = find_python_dir(root)
            if py_dir is None:
                raise _NoPython()
            env["PATH"] = str(py_dir) + os.pathsep + env.get("PATH", "")
        with tempfile.TemporaryFile() as output:
            with subprocess.Popen(command(executable, model, prompt, data=data), cwd=root, env=env,
                                  stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0) as process:
                try:
                    deadline = time.monotonic() + timeout
                    while process.poll() is None:
                        if _cancel.wait(min(.1, max(0, deadline - time.monotonic()))):
                            reason = "остановлен при завершении"
                            return reason
                        if time.monotonic() >= deadline and process.poll() is None:
                            raise subprocess.TimeoutExpired(process.args, timeout)
                finally:
                    if process.poll() is None:
                        process.kill()
                    entry["exit_code"] = process.wait()
            output.seek(0)
            payload, trace = parse_output(output.read().decode("utf-8", "replace"))
            if trace:
                entry["trace"] = trace
                entry["heaviest"] = sorted(trace, key=lambda s: -(s.get("in", 0) + s.get("out", 0)))[:5]
        if isinstance(payload, dict):
            denials = payload.get("permission_denials")
            if isinstance(denials, list):
                entry["permission_denials"] = len(denials)
                entry["denials"] = denial_details(denials)
            usage = payload.get("usage")
            if isinstance(usage, dict):
                entry["usage"] = {k: usage[k] for k in (
                    "input_tokens", "output_tokens", "cache_creation_input_tokens",
                    "cache_read_input_tokens") if type(usage.get(k)) in (int, float)}
            if type(payload.get("total_cost_usd")) in (int, float):
                entry["total_cost_usd"] = payload["total_cost_usd"]
        if entry["exit_code"]:
            reason = f"CLI завершился с кодом {entry['exit_code']}"
        elif signature(reply) in (None, before) and not published():
            reason = "reply.md не появился"
    except _NoPython:
        reason = ("не найден Python для команд движка (кубы, поле, HP) — ход мастеру не отдан, "
                  "броски не выдуманы. Запусти игру из исходников или поставь Python")
        entry["error"] = reason
    except FileNotFoundError:
        reason = "Claude CLI не найден"
    except subprocess.TimeoutExpired:
        reason = "истёк таймаут"
    except (OSError, ValueError):
        reason = "не удалось запустить Claude CLI"
    finally:
        entry.update(duration_seconds=round(time.monotonic() - started, 3), error=reason)
        try:
            with (data / "autogm.log").open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except OSError:
            print("Не удалось записать autogm.log")
    return reason
