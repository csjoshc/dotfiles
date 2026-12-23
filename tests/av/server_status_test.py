"""`av server status --json`: each fact in its own field, including the runtime venv and what it lacks.

Split from server_test.py, which is over the module length limit, so the venv-gap fields have a
focused home without growing that file.
"""

import argparse
import json

import pytest
from avlib import core

import av

pytestmark = pytest.mark.pure


def test_server_status_json_fields(monkeypatch, capsys):
    """status --json keeps each fact in its own field: the supervisor's pid is not the serving pid."""
    (core.pidfile()).write_text("4242\n")
    monkeypatch.setattr(core, "pid_alive", lambda pid: pid == 4242)
    monkeypatch.setattr(av.runtime, "supervised", lambda: True)
    monkeypatch.setattr(av.runtime, "job_pid", lambda: 4100)
    monkeypatch.setattr(av.runtime, "venv_gap", lambda: None)
    monkeypatch.setattr(av, "running_version", lambda: "abc123")
    board = core.state_dir() / "repo"
    monkeypatch.setattr(av.repos, "registered", lambda: {board: "page.repo"})

    av.cmd_server(argparse.Namespace(action="status", json=True))
    got = json.loads(capsys.readouterr().out)

    assert got == {
        "supervisor_pid": 4100,
        "serving_pid": 4242,
        "owner": "launchd",
        "version": "abc123",
        "runtime": {"venv": str(av.runtime.venv()), "missing": None},
        "ports": {"api": core.api_port(), "page": core.page_port(), "content": core.content_port()},
        "state_dir": str(core.state_dir()),
        "log": str(core.state_dir() / "server.log"),
        # The board watcher logs beside its board, not in av's state, so status names it per board.
        "watch_logs": {str(board): str(board / ".agent-local" / "av" / "board" / "watch.log")},
    }
    # Without a supervisor the server is the one ensure() spawned, and no pid stands for launchd.
    monkeypatch.setattr(av.runtime, "supervised", lambda: False)
    av.cmd_server(argparse.Namespace(action="status", json=True))
    got = json.loads(capsys.readouterr().out)
    assert (got["owner"], got["supervisor_pid"], got["serving_pid"]) == ("spawn", None, 4242)
