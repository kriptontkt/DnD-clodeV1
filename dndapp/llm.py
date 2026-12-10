"""Вспомогательная нейросеть для пересказов, хроники, справки и болтовни с NPC.

По умолчанию — Claude Haiku через установленный Claude Code (как и мастер, без отдельного ключа).
Запасной вариант — локальный OpenAI-совместимый сервер: LM Studio (1234) или Ollama (11434).
config.json: "helper_llm": "haiku" | "local"; "llm_url" — адрес локального сервера.
"""
import json
import os
import subprocess
import time
import urllib.error
import urllib.request

CANDIDATES = ["http://127.0.0.1:1234/v1", "http://127.0.0.1:11434/v1"]
_found = {"url": None, "model": None, "t": 0}


class LLMError(Exception):
    pass


class LLMUnavailable(LLMError):
    pass


def _get(url, timeout=2.0):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def find(prefer=None, force=False):
    """(url, модель) первого живого сервера или (None, None). Кэш на 20 секунд."""
    if not force and _found["url"] and time.time() - _found["t"] < 20:
        return _found["url"], _found["model"]
    for url in ([prefer] if prefer else []) + CANDIDATES:
        try:
            data = _get(url.rstrip("/") + "/models")
        except (OSError, ValueError, urllib.error.URLError):
            continue
        ids = [m.get("id", "") for m in (data.get("data") or []) if isinstance(m, dict)]
        ids = [i for i in ids if i and not any(k in i.lower() for k in ("embed", "nomic", "bge", "e5-"))]
        _found.update(url=url.rstrip("/"), model=ids[0] if ids else None, t=time.time())
        return _found["url"], _found["model"]
    _found.update(url=None, model=None, t=time.time())
    return None, None


BACKEND = "haiku"          # game.start выставляет из config["helper_llm"]
CLAUDE_EXE = "claude"      # game.start выставляет из config["autogm_cmd"]
HAIKU_MODEL = "claude-haiku-5-5"
_haiku_down = {"t": 0}     # Claude Code недоступен — минуту не дёргаем, сразу локальная


def _prompt_from(messages):
    parts = []
    for m in messages:
        role = {"system": "ИНСТРУКЦИЯ", "user": "ЗАПРОС", "assistant": "ТВОЙ ПРОШЛЫЙ ОТВЕТ"}.get(m.get("role"), "ТЕКСТ")
        parts.append(f"### {role}\n{m.get('content', '')}")
    parts.append("Ответь только текстом ответа, без вступлений и пояснений.")
    return "\n\n".join(parts)


def _backend():
    # переменная окружения важнее настройки: тесты так отключают настоящий Haiku
    return os.environ.get("DND_HELPER_LLM") or BACKEND


def available(url=None):
    """(есть ли кому отвечать, подпись модели) — для кнопок и статуса."""
    if _backend() == "haiku" and time.time() - _haiku_down["t"] > 60:
        return True, "Claude Haiku"
    u, m = find(url)
    return bool(u), m or ""


def haiku_chat(messages, max_tokens=700, timeout=180):
    """Ответ Claude Haiku через `claude -p` (промпт через stdin — без ограничения длины командной строки)."""
    cmd = [CLAUDE_EXE, "-p", "--model", HAIKU_MODEL, "--output-format", "text",
           "--permission-mode", "dontAsk", "--setting-sources", "", "--strict-mcp-config",
           "--mcp-config", '{"mcpServers":{}}', "--no-session-persistence"]
    env = dict(os.environ, CLAUDE_CODE_EFFORT_LEVEL="low")
    hide = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
    t0 = time.time()
    try:
        r = subprocess.run(cmd, input=_prompt_from(messages), capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=env, **hide)
    except FileNotFoundError:
        raise LLMUnavailable("Claude Code не найден (нужна команда claude)")
    except subprocess.TimeoutExpired:
        raise LLMError("Claude Haiku не ответил вовремя")
    except OSError as e:
        raise LLMUnavailable(f"Claude Code не запустился ({e})")
    text = (r.stdout or "").strip()
    if r.returncode != 0 or not text:
        raise LLMUnavailable(f"Claude Haiku: {(r.stderr or r.stdout or 'пустой ответ').strip()[:200]}")
    return text, int((time.time() - t0) * 1000), HAIKU_MODEL


def chat(messages, url=None, model=None, max_tokens=700, temperature=0.2, timeout=180):
    """Один ответ модели. Haiku по умолчанию, при недоступности — локальная; LLMError с понятной причиной."""
    if _backend() == "haiku" and time.time() - _haiku_down["t"] > 60:
        try:
            return haiku_chat(messages, max_tokens=max_tokens, timeout=timeout)
        except LLMUnavailable:
            _haiku_down["t"] = time.time()
            local_url, _ = find(url) if url else find()
            if not local_url:
                raise LLMUnavailable("Ни Claude Haiku, ни локальная нейросеть недоступны")
    return local_chat(messages, url=url, model=model, max_tokens=max_tokens, temperature=temperature,
                      timeout=timeout)


def local_chat(messages, url=None, model=None, max_tokens=700, temperature=0.2, timeout=180):
    """Один ответ локальной модели (без стриминга). Бросает LLMError с понятной причиной."""
    if not url:
        url, model2 = find()
        model = model or model2
    if not url:
        raise LLMUnavailable("Нейросеть не запущена: откройте LM Studio → Developer → Start Server (или Ollama)")
    body = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature, "stream": False}
    if model:
        body["model"] = model
    req = urllib.request.Request(url + "/chat/completions", json.dumps(body).encode("utf-8"),
                                 {"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error")
            msg = msg.get("message") if isinstance(msg, dict) else msg
        except Exception:
            msg = str(e)
        detail = f"нейросеть ответила ошибкой: {msg or e}"
        if "no models loaded" in detail.casefold() or e.code in (502, 503, 504):
            raise LLMUnavailable(detail)
        raise LLMError(detail)
    except (OSError, urllib.error.URLError) as e:
        _found["t"] = 0
        raise LLMUnavailable(f"нет связи с нейросетью ({e})")
    try:
        text = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise LLMError("непонятный ответ нейросети")
    # у «думающих» моделей вырезаем рассуждения
    if "</think>" in text:
        text = text.split("</think>", 1)[1]
    return text.strip(), int((time.time() - t0) * 1000), data.get("model") or model
