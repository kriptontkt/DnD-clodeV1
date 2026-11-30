"""Локальная нейросеть через OpenAI-совместимый сервер: LM Studio (порт 1234) или Ollama (11434).

Ничего не уходит в интернет — запросы идут на 127.0.0.1. Адрес можно задать в config.json: "llm_url".
"""
import json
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


def chat(messages, url=None, model=None, max_tokens=700, temperature=0.2, timeout=180):
    """Один ответ модели (без стриминга). Бросает LLMError с понятной причиной."""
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
