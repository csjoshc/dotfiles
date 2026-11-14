"""Claude sessions-dir discovery against fixture dirs. Pure."""

import json
import os

import pytest
from avlib import claude

pytestmark = pytest.mark.pure


def write_session(cfg, pid, session_id, **extra):
    sessions = cfg / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    (sessions / f"{pid}.json").write_text(
        json.dumps(
            {
                "sessionId": session_id,
                "cwd": "/repo",
                "status": "idle",
                "messagingSocketPath": f"/tmp/{session_id}.sock",
                **extra,
            }
        )
    )


def test_discovers_live_sessions(tmp_path, monkeypatch):
    cfg = tmp_path / ".claude"
    write_session(cfg, os.getpid(), "sess-1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    procs = claude.processes()
    assert [p.session_id for p in procs] == ["sess-1"]
    assert claude.socket_for("sess-1") == "/tmp/sess-1.sock"
    assert claude.alive("sess-1")


def test_dead_pid_ignored(tmp_path, monkeypatch):
    cfg = tmp_path / ".claude"
    # A pid far above any live one on this machine.
    write_session(cfg, 4194303, "sess-dead")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    assert claude.processes() == []
    assert not claude.alive("sess-dead")


def test_malformed_files_skipped(tmp_path, monkeypatch):
    cfg = tmp_path / ".claude"
    sessions = cfg / "sessions"
    sessions.mkdir(parents=True)
    (sessions / f"{os.getpid()}.json").write_text("{not json")
    (sessions / "notapid.json").write_text("{}")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    assert claude.processes() == []
