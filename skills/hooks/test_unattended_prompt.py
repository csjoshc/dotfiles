"""unattended-prompt refuses an approval prompt nobody is there to answer: the Mac is idle, or the user
last spoke to this session long ago."""

import importlib.util
import io
import json
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("unattended-prompt.py")
_spec = importlib.util.spec_from_file_location("unattended_prompt", HOOK)
assert _spec and _spec.loader
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)

pytestmark = pytest.mark.pure
PAYLOAD = json.dumps({"hook_event_name": "PermissionRequest", "tool_name": "exec", "tool_input": {"command": "rm x"}})


def answer(monkeypatch, capsys, idle, env=None):
    """What the hook prints for one prompt, with the Mac idle for `idle` seconds (None: not known)."""
    monkeypatch.setattr(hook, "idle_seconds", lambda: idle)
    monkeypatch.setattr(sys, "stdin", io.StringIO(PAYLOAD))
    monkeypatch.delenv(hook.ENV, raising=False)
    if env is not None:
        monkeypatch.setenv(hook.ENV, env)
    assert hook.main() == 0
    return capsys.readouterr().out


def test_a_prompt_nobody_is_there_to_answer_is_refused_with_what_to_do_instead(monkeypatch, capsys):
    # One prompt at night waited seven hours with a whole drive behind it: a prompt has no timeout.
    verdict = json.loads(answer(monkeypatch, capsys, idle=hook.THRESHOLD + 125))
    assert verdict["decision"] == "block"
    assert "12 minutes" in verdict["reason"] and "one plain" in verdict["reason"] and "carry on" in verdict["reason"]










def said(monkeypatch, tmp_path, session, at):
    """The user sends this session a message at clock time `at` (seconds)."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.setattr(hook.time, "time", lambda: at)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": session, "prompt": "status?"})))
    assert hook.main() == 0


def asked(monkeypatch, capsys, tmp_path, session, at, idle):
    """What the hook prints for a prompt this session shows at clock time `at`, the Mac idle for `idle`."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    monkeypatch.delenv(hook.ENV, raising=False)
    monkeypatch.setattr(hook.time, "time", lambda: at)
    monkeypatch.setattr(hook, "idle_seconds", lambda: idle)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"hook_event_name": "PermissionRequest", "session_id": session, "tool_name": "exec"})))
    capsys.readouterr()
    assert hook.main() == 0
    return capsys.readouterr().out


def clock(text):
    hours, minutes, seconds = (int(part) for part in text.split(":"))
    return 1_800_000_000 + hours * 3600 + minutes * 60 + seconds








