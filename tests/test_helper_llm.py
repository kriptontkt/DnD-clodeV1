"""Помощник (пересказы/хроника): Claude Haiku через CLI, при недоступности — локальная нейросеть."""
import os as _os
_os.environ.setdefault("DND_HELPER_LLM", "local")   # тесты не ходят в настоящий Claude Haiku
import os
import stat
import sys

import pytest

from dndapp import llm


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    script = tmp_path / "claude"
    script.write_text("#!" + sys.executable + "\nimport sys\nprompt = sys.stdin.read()\n"
                      "print('пересказ:' + str(len(prompt)) + ':' + ' '.join(sys.argv[1:]))\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(llm, "CLAUDE_EXE", str(script))
    monkeypatch.setattr(llm, "BACKEND", "haiku")
    monkeypatch.delenv("DND_HELPER_LLM", raising=False)
    llm._haiku_down["t"] = 0
    return script


@pytest.mark.skipif(os.name == "nt", reason="скрипт-заглушка с shebang — только на Linux/Mac")
def test_haiku_used_by_default(fake_claude):
    text, ms, model = llm.chat([{"role": "system", "content": "кратко"}, {"role": "user", "content": "ход"}])
    assert text.startswith("пересказ:") and model == llm.HAIKU_MODEL
    assert "--model claude-haiku-5-5" in text and "--no-session-persistence" in text
    assert llm.available() == (True, "Claude Haiku")


def test_falls_back_to_local_when_claude_missing(monkeypatch):
    monkeypatch.setattr(llm, "CLAUDE_EXE", "/nonexistent/claude")
    monkeypatch.setattr(llm, "BACKEND", "haiku")
    monkeypatch.delenv("DND_HELPER_LLM", raising=False)
    llm._haiku_down["t"] = 0
    monkeypatch.setattr(llm, "find", lambda url=None, force=False: ("http://127.0.0.1:1234/v1", "local-model"))
    monkeypatch.setattr(llm, "local_chat", lambda messages, **kw: ("локально", 5, "local-model"))
    assert llm.chat([{"role": "user", "content": "x"}])[0] == "локально"
    assert llm.available()[0] is True        # Haiku помечен недоступным, но локальная есть


def test_nothing_available_is_clear_error(monkeypatch):
    monkeypatch.setattr(llm, "CLAUDE_EXE", "/nonexistent/claude")
    monkeypatch.setattr(llm, "BACKEND", "haiku")
    monkeypatch.delenv("DND_HELPER_LLM", raising=False)
    llm._haiku_down["t"] = 0
    monkeypatch.setattr(llm, "find", lambda url=None, force=False: (None, None))
    with pytest.raises(llm.LLMUnavailable):
        llm.chat([{"role": "user", "content": "x"}])
