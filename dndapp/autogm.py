"""Run one Claude Code turn in a background thread."""
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime


DEFAULTS = {"autogm": "auto", "autogm_model": "sonnet",
            "autogm_cmd": "claude", "autogm_timeout": 360}
BACKGROUND_GUIDE = """## ФОНОВЫЙ РЕЖИМ (автомастер)
Каждый запуск — один ход. Обрабатывай только текущий `turn.md`. Конспект, правила, сейв и скрытый файл целиком НЕ перечитывай: всё нужное для хода уже есть в `turn.md`, детали ищи точечно через `python tools/gm.py` или поиском по ключевому слову в нужном файле. Полное чтение конспекта — только если в `turn.md` прямо сказано «новая глава» или «конспект устарел». Запиши reply-файл с заголовком текущего хода и заверши работу: публикацию подхватит сервер."""

PROMPT = ("Ты мастер DnD Clode. Прочитай data/МАСТЕРУ.md и сделай ОДИН ход по "
          "data/turn.md строго по быстрому протоколу оттуда. "
          "reply пиши инструментом Write в data/reply.md; команды движка — только `python tools/gm.py …` из корня, без cd и цепочек &&. Других команд Bash не запускай. Ничего кроме хода не делай.")
_slot = threading.Lock()
_cancel = threading.Event()
_threads = []


def running():
    return _slot.locked()


def command(executable, model, prompt):
    return [executable, "-p", prompt, "--model", model, "--output-format", "json",
            "--tools", "Read,Write,Edit,Bash", "--allowedTools",
            "Read", "Write(/data/**)", "Edit(/data/**)", "Bash(python tools/gm.py *)",
            "Bash(python tools/engine.py *)",
            "--permission-mode", "dontAsk", "--setting-sources", "",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--disallowedTools", "mcp__*", "--no-session-persistence"]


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


def _run(model, executable, timeout, root, data, round_number, published, current, done):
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
    reason = None
    try:
        prompt = PROMPT
        if data != root / "data":
            prompt = prompt.replace("data/МАСТЕРУ.md", (data / "МАСТЕРУ.md").as_posix())
            prompt = prompt.replace("data/turn.md", (data / "turn.md").as_posix())
            prompt = prompt.replace("data/reply.md", reply.as_posix())
        env = dict(os.environ, DND_AUTOGM_DATA=str(data))
        if os.name == "nt" and not getattr(sys, "frozen", False):
            # Give Git Bash the server's working Python without changing the host PATH.
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env.get("PATH", "")
        with tempfile.TemporaryFile() as output:
            with subprocess.Popen(command(executable, model, prompt), cwd=root, env=env,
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
            try:
                payload = json.load(output)
            except ValueError:
                payload = None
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
