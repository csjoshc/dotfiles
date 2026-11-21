"""The text last sent to each task's agent, which Try again sends again, and the cause of the failure
a restart must still show, kept beside the task's brief in its kept file (`board.task_kept`): `keep`
writes it and `last` reads it, so the file replaces what a restarted server loses. The file is
owner-only and lands at its path only once written whole.

`status` is this module's status listener (hooks.STATUS), put in its list by act/__init__.py: the
task's agent turning `failed` writes the cause beside the text; the next turn taking up (`working`)
spends it; a turn's end (`idle`, or the agent gone) removes the file, nothing left to retry — a
resume's own `idle` while a failure is still kept is not a turn's end. A reviewer's key
(`<bead>:review`) is not its task's. It imports no act module.
"""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from avlib import acp
from avlib.board.paths import task_kept

_LOCK = threading.Lock()


def _read(path: Path) -> dict[str, Any]:
    """The kept dict at `path`, {} for none or one no reader should act on."""
    try:
        kept = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return kept if isinstance(kept, dict) else {}


def _write(path: Path, kept: dict[str, Any]) -> None:
    """Write `kept` so its path never holds part of it: a sibling named once, swapped in (a crash can
    leave the sibling)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(kept))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def keep(project: Path, bead: str, text: str) -> None:
    """`text` is what the agent of `bead` was sent last; a kept failure stays, a `status` that lands
    between the two writes wins the file."""
    path = task_kept(project, bead)
    with _LOCK:
        kept = _read(path)
        kept["text"] = text
        kept["failed"] = str(kept.get("failed") or "")
        _write(path, kept)


def last(project: Path, bead: str) -> str | None:
    """The text last sent to the agent of `bead`, or None when nothing kept says one was."""
    with _LOCK:
        text = _read(task_kept(project, bead)).get("text")
        return text if isinstance(text, str) and text else None


def status(project: Path, key: str, status: dict | None) -> None:
    """An agent's status changed: a `failed` writes its cause beside the kept text; a `working`
    spends a kept cause (its turn is the retry); a turn's end (`idle`, or the agent gone, told None)
    removes the file. An `idle` while a failure is still kept is a resume's own, before the retried
    text runs: the failure stays. Before a remove it asks acp again: a change already past this one
    made the file the next turn's to keep or to fail."""
    if ":" in key:  # a reviewer's failure is not the task's
        return
    state = str((status or {}).get("status") or "")
    path = task_kept(project, key)
    with _LOCK:
        if state == "failed":
            kept = _read(path)
            kept["text"] = str(kept.get("text") or "")
            kept["failed"] = str((status or {}).get("cause") or "the agent failed")
            _write(path, kept)
        elif state == "working":
            kept = _read(path)
            if kept.get("failed"):
                kept["failed"] = ""
                _write(path, kept)
        elif status is None or (state == "idle" and not _read(path).get("failed")):
            now = acp.statuses(project).get(key)
            if now and now.get("status") != "idle":
                return
            path.unlink(missing_ok=True)
