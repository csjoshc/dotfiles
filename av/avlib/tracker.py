"""The one place av starts bd: every read and write of a project's tracker goes through `run`, the binding a test replaces."""

from __future__ import annotations

import subprocess
from pathlib import Path

from avlib import core

TIMEOUT = 15  # seconds bd is given
MISMATCH = 13  # what bd exits with when `update --if-status` found another status, having written nothing


def run(project: Path, argv: list[str]) -> tuple[int, str]:
    """One bd call in `project`, `argv` starting with "bd": its exit status and what it printed, its
    errors when it refused. It raises what subprocess does; each caller says what that means to it."""
    # core.run replaces bytes that are not text, so a note in another encoding is read, not raised.
    return core.run(argv, TIMEOUT, cwd=project)


def read(project: Path, *args: str) -> str | None:
    """What `bd <args>` printed, or None when bd refused, is missing or did not answer."""
    try:
        status, printed = run(project, ["bd", *args])
    except (OSError, subprocess.TimeoutExpired):
        return None
    return printed if status == 0 else None


def export(project: Path) -> str | None:
    """The tracker's export, one JSON row per line."""
    return read(project, "export")


def ready(project: Path) -> str | None:
    """What bd says is ready, as JSON."""
    return read(project, "ready", "--json")


def history(project: Path, bead: str) -> str | None:
    """bd's history of `bead` as JSON."""
    return read(project, "history", bead, "--json")
