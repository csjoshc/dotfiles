"""`av hook agent`: what each harness's hook prints back, and whose hook it answers. Pure."""

import io
import json
from argparse import Namespace

import pytest

import av

pytestmark = pytest.mark.pure


@pytest.fixture()
def posted(monkeypatch):
    """Calls the hook would make to the server; each answers with one waiting request."""
    calls = []

    def api_post(path, body):
        calls.append(body)
        return {"notices": ["Doc requests ..."]}

    monkeypatch.setattr(av.server, "ensure", lambda: None)
    monkeypatch.setattr(av, "api_post", api_post)
    monkeypatch.setattr(av, "harness_process", lambda: ("devin", 4242))
    monkeypatch.delenv("DEVIN_PROJECT_DIR", raising=False)
    return calls


def run_hook(monkeypatch, capsys, harness, payload):
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(payload)))
    av.cmd_hook(Namespace(harness=harness))
    out = capsys.readouterr().out
    return json.loads(out) if out else None


def test_devin_stop_hook_keeps_the_turn_going_with_the_requests(posted, monkeypatch, capsys):
    monkeypatch.setenv("DEVIN_PROJECT_DIR", "/repo")
    out = run_hook(monkeypatch, capsys, "devin", {"hook_event_name": "Stop", "session_id": "dv"})
    assert out == {"decision": "block", "reason": "Doc requests ..."}
    # Devin's payload has no cwd or pid: the project dir and the devin process stand in.
    assert posted[0]["harness"] == "devin"
    assert posted[0]["cwd"] == "/repo"
    assert posted[0]["pid"] == 4242


def test_prompt_hook_adds_the_requests_as_context(posted, monkeypatch, capsys):
    out = run_hook(monkeypatch, capsys, "claude", {"hook_event_name": "UserPromptSubmit", "session_id": "c1"})
    assert out == {
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": "Doc requests ..."}
    }


def test_claude_hook_imported_by_devin_stays_silent(posted, monkeypatch, capsys):
    """Devin can load ~/.claude/settings.json hooks; its own entry is the one that reports."""
    monkeypatch.setenv("DEVIN_PROJECT_DIR", "/repo")
    out = run_hook(monkeypatch, capsys, "claude", {"hook_event_name": "UserPromptSubmit", "session_id": "dv"})
    assert out is None
    assert posted == []


def test_opencode_spawn_names_its_own_session(monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.setenv("OPENCODE_SESSION_ID", "ses_9")
    monkeypatch.setenv("REX_BLOCK", "b1")
    assert av.session_env() == {"harness": "opencode", "session_id": "ses_9", "rex_block": "b1", "pid": None}


def test_devin_spawn_is_tied_to_its_harness_process(monkeypatch):
    """Devin exports no session id to the commands it runs; the devin process above them stands in."""
    for var in ("CLAUDE_CODE_SESSION_ID", "OPENCODE_SESSION_ID", "REX_BLOCK", "CLAUDE_PID"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(av, "harness_process", lambda: ("devin", 4242))
    assert av.session_env() == {"harness": "devin", "session_id": None, "rex_block": None, "pid": 4242}
