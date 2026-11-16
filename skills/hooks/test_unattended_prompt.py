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


@pytest.mark.parametrize("idle", [0.0, 30.0, hook.THRESHOLD - 1])
def test_with_someone_at_the_keyboard_the_prompt_is_left_to_them(monkeypatch, capsys, idle):
    assert answer(monkeypatch, capsys, idle) == ""


def test_where_the_idle_time_is_not_known_the_prompt_shows(monkeypatch, capsys):
    # No ioreg (Linux, a container), or output it cannot read: the hook has no opinion.
    assert answer(monkeypatch, capsys, idle=None) == ""


@pytest.mark.parametrize(("env", "idle", "refused"), [("60", 61.0, True), ("60", 59.0, False), ("soon", 61.0, False)])
def test_the_threshold_can_be_set_for_a_run_and_a_value_that_is_no_number_is_ignored(monkeypatch, capsys, env, idle, refused):
    assert bool(answer(monkeypatch, capsys, idle, env)) is refused


def test_the_idle_time_is_read_from_what_ioreg_prints(monkeypatch):
    printed = '    | |   "HIDIdleTime" = 754000000000\n    | |   "HIDParameters" = {"HIDIdleTime"=1}\n'
    monkeypatch.setattr(hook.subprocess, "run", lambda *a, **k: type("Ran", (), {"stdout": printed})())
    assert hook.idle_seconds() == 754.0
    monkeypatch.setattr(hook.subprocess, "run", lambda *a, **k: type("Ran", (), {"stdout": "no such class\n"})())
    assert hook.idle_seconds() is None

    def missing(*a, **k):
        raise FileNotFoundError("ioreg")
    monkeypatch.setattr(hook.subprocess, "run", missing)
    assert hook.idle_seconds() is None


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


def test_the_night_the_drive_waited_seven_hours(monkeypatch, capsys, tmp_path):
    # The times are that night's. The user last wrote to the session at 00:20:33 and was still at the
    # keyboard, in other sessions, when a reviewer subagent's prompt came up at 00:43:32. The Mac was not
    # idle, so idleness alone would have let the prompt show, and it waited until 07:43.
    said(monkeypatch, tmp_path, "drive", clock("00:20:33"))
    verdict = json.loads(asked(monkeypatch, capsys, tmp_path, "drive", clock("00:43:32"), idle=20.0))
    assert verdict["decision"] == "block" and "22 minutes" in verdict["reason"] and "this session" in verdict["reason"]


def test_a_prompt_soon_after_the_users_message_is_left_to_them_and_each_session_has_its_own_clock(monkeypatch, capsys, tmp_path):
    said(monkeypatch, tmp_path, "watched", clock("00:40:00"))
    said(monkeypatch, tmp_path, "left-alone", clock("00:00:00"))
    assert asked(monkeypatch, capsys, tmp_path, "watched", clock("00:43:32"), idle=20.0) == ""
    assert json.loads(asked(monkeypatch, capsys, tmp_path, "left-alone", clock("00:43:32"), idle=20.0))["decision"] == "block"
    # A session the hook never saw a message from (it began before the hook was installed): idleness decides.
    assert asked(monkeypatch, capsys, tmp_path, "older-than-the-hook", clock("00:43:32"), idle=20.0) == ""


def test_a_message_prints_nothing_and_old_sessions_are_forgotten(monkeypatch, capsys, tmp_path):
    said(monkeypatch, tmp_path, "last-week", clock("00:00:00"))
    capsys.readouterr()
    said(monkeypatch, tmp_path, "today", clock("00:00:00") + 8 * 86400)
    assert capsys.readouterr().out == ""
    assert sorted(path.name for path in (tmp_path / "unattended-prompt").iterdir()) == ["today"]


def test_a_session_id_cannot_name_a_file_outside_the_state_folder(monkeypatch, capsys, tmp_path):
    said(monkeypatch, tmp_path, "../../escaped", clock("00:00:00"))
    assert not (tmp_path.parent / "escaped").exists() and [path.name for path in tmp_path.rglob("*") if path.is_file()] != ["escaped"]
    assert all(tmp_path / "unattended-prompt" == path.parent for path in tmp_path.rglob("*") if path.is_file())
