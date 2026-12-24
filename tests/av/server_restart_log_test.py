"""The line a failed restart start leaves in the server log, on its own because server_test.py is full."""

import pytest
from avlib import restart, server
from server_support import health

pytestmark = pytest.mark.pure


@pytest.fixture()
def changed(monkeypatch):
    """Changed code on disk whose next process never starts: the start and its refusal, faked."""
    made: list[object] = []

    def start(listening):
        made.append(listening)
        return "a test starts no process"

    # contract: av/avlib/restart.py, start(listening sockets) -> None once the next process serves, or why it failed.
    monkeypatch.setattr(restart, "start", start)
    monkeypatch.setattr(restart, "_REFUSED", None)
    monkeypatch.setattr(restart, "on_disk", lambda: "changed")
    return made


def test_a_failed_restart_start_is_logged_once_with_the_serving_version(servers, changed, capsys):
    """The line names the version tried, why it failed, and what goes on serving; a second look says nothing."""
    capsys.readouterr()
    server.restart_when_idle()
    assert capsys.readouterr().out.splitlines() == [
        f"av: restart onto changed failed: a test starts no process; still serving {server.VERSION}"
    ]
    server.restart_when_idle()
    assert len(changed) == 1 and capsys.readouterr().out == ""
    assert health()[0] == 200
