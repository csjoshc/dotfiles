"""How a request reaches a session in each harness.

claude and omp sessions hold an inbox socket, opencode's service takes prompts over HTTP
and codex's CLI files them in a thread's queue; a post starts a turn when the session is idle.
freebuff has no inbox: the step handler of its root template takes held requests at turn
boundaries instead (PULL).
A session this server holds over ACP (a task the board started, the acp package) takes a post as a prompt
through the ACP client instead, whatever its harness.

`NAMES` is every harness whose terminal session av can post to. It is not the ACP start table
(acp/harnesses.py), which offers only codex, opencode and the freebuff terminal for board-started
tasks: claude and omp sessions a user runs in a terminal stay routable here even though av never
starts them, and devin is absent because it has no inbox av can post to (its hooks pull instead).
"""

from __future__ import annotations

from typing import Any

from avlib import claude, codex, core, opencode
from avlib.acp import supervisor

NAMES = ("claude", "codex", "freebuff", "omp", "opencode")
PULL = ("freebuff",)


def check(name: Any) -> str:
    if name not in NAMES:
        raise core.Refused(f"harness must be one of {NAMES}")
    return name


def session_id(name: str, pid: int | None, reported: str | None) -> str | None:
    """The id a session is registered under. Freebuff exports no id of its own, so its process is the
    session; a page and its hook must spell that the same way, or the page binds nothing."""
    if reported:
        return reported
    return f"freebuff-{pid}" if name == "freebuff" and pid else None


def reachable(session_id: str, row: dict[str, Any]) -> bool:
    """Whether a request filed now gets to this session without a new bind."""
    if supervisor.holds(session_id):
        return True
    name = row.get("harness")
    if name == "claude":
        return claude.socket_for(session_id) is not None
    if name == "opencode":
        return opencode.alive()
    if name == "codex":
        return codex.alive()
    # freebuff and omp: the process their template or extension reported
    return bool(row.get("pid")) and core.pid_alive(row["pid"])


def post(session_id: str, row: dict[str, Any], text: str) -> None:
    """Raises OSError when the session can't take it; the caller leaves the request held."""
    if supervisor.holds(session_id):
        refused = supervisor.send(session_id, text)
        if refused:
            raise OSError(refused.said)
        return None
    name = row.get("harness")
    if name == "opencode":
        return opencode.post(session_id, text)
    if name == "codex":
        return codex.post(session_id, text, row.get("config_dir"))
    # av's omp extension reads Claude's one-line inbox format (av/adapters/omp/av-inbox.js)
    sock = claude.socket_for(session_id) if name == "claude" else row.get("socket")
    if not sock:
        raise OSError(f"no inbox for {session_id}")
    claude.post(sock, text)
