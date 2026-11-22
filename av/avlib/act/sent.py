"""The text last sent to each task's agent, which Try again sends again: `keep` and `last`, over `_SENT` under a
lock of its own. It is held in memory only, so a server that restarts has none.

`status` is this module's status listener (hooks.STATUS), put in its list by act/__init__.py; it does nothing
yet. It imports no act module.
"""

from __future__ import annotations

import threading
from pathlib import Path

# (project, bead) -> the text last sent to the task's agent.
_SENT: dict[tuple[str, str], str] = {}
_LOCK = threading.Lock()


def keep(project: Path, bead: str, text: str) -> None:
    """`text` is what the agent of `bead` was sent last."""
    with _LOCK:
        _SENT[(str(project), bead)] = text


def last(project: Path, bead: str) -> str | None:
    """The text last sent to the agent of `bead`, or None when this server sent it none."""
    with _LOCK:
        return _SENT.get((str(project), bead))


def status(project: Path, key: str, status: dict | None) -> None:
    """An agent's status changed. Nothing follows from it here yet."""
