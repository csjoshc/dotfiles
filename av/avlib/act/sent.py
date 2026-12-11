"""The text last sent to each task's agent, which Try again sends again, and the cause of the failure
a restart must still show, kept beside the task's brief in its kept file (`board.task_kept`): `keep`
writes it and `last` reads it, so the file replaces what a restarted server loses. One schema holds
the text, the failure and a bounded activity tail (`note`, `tail`), written through the one lock and
merge here, so old files with only `text` and `failed` keep both on the next write. The file is
owner-only and lands at its path only once written whole.

`status` is this module's status listener (hooks.STATUS), put in its list by act/landing.py: the
task's agent turning `failed` writes the cause beside the text; the next turn taking up (`working`)
spends it; a turn's end (`idle`, or the agent gone) removes the file, nothing left to retry — a
resume's own `idle` while a failure is still kept is not a turn's end. `ended` is its listener of a
task's end (hooks.ENDED): it removes the file with the task, by the issue's id — a merge's run can be
named nothing of the task's — and an end once told (`_ENDED`) keeps a failure told after it from
writing a file; a task started again keeps its failures as before. `cause` reads the kept failure,
for a server reattaching an agent whose turn failed. A reviewer's key (`<bead>:review`) is not its
task's. It imports no act module.
"""

from __future__ import annotations

import contextlib
import json
import threading
from pathlib import Path
from typing import Any

from avlib import atomic
from avlib.acp import supervisor
from avlib.board.paths import task_kept

TAIL = 20  # activity entries the kept file holds: enough for a restart's activity feed, bounded
_LOCK = threading.Lock()
# The tasks whose end was told (`drop`): a failure told after it writes no file. `keep` forgets one,
# a task started again keeping its failures as before.
_ENDED: set[tuple[str, str]] = set()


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
    atomic.write(path, json.dumps(kept), 0o600)


def _put(path: Path, kept: dict[str, Any]) -> None:
    """Write `kept`, best effort as the brief's write beside it is: a folder that cannot be written
    stops nothing that keeps or reads the file; the write's failure is logged once."""
    try:
        _write(path, kept)
    except OSError as e:
        print(f"av: {path} could not be written: {e}", flush=True)


def keep(project: Path, bead: str, text: str) -> None:
    """`text` is what the agent of `bead` was sent last; a kept failure and activity stay, a `status`
    that lands between the two writes wins the file. A task that was ended is forgotten with it:
    started again, what its agent fails at is kept as before."""
    path = task_kept(project, bead)
    with _LOCK:
        _ENDED.discard((str(project), bead))
        kept = _read(path)
        kept["text"] = text
        kept["failed"] = str(kept.get("failed") or "")
        kept["activity"] = _tail(kept)
        _put(path, kept)


def _tail(kept: dict[str, Any]) -> list[dict[str, Any]]:
    """The activity entries of `kept`, bounded to the last `TAIL`, without old files' absence."""
    entries = kept.get("activity")
    return [entry for entry in entries if isinstance(entry, dict)][-TAIL:] if isinstance(entries, list) else []


def note(project: Path, bead: str, entry: dict[str, Any]) -> None:
    """Add one activity `entry` to what `bead`'s kept file holds, keeping `text` and `failed` as they
    were. Best effort, as `keep` is: the feed outlives a restart, it never stops a turn."""
    path = task_kept(project, bead)
    with _LOCK:
        kept = _read(path)
        kept["text"] = str(kept.get("text") or "")
        kept["failed"] = str(kept.get("failed") or "")
        kept["activity"] = [*_tail(kept), entry][-TAIL:]
        _put(path, kept)


def tail(project: Path, bead: str) -> list[dict[str, Any]]:
    """The bounded activity entries kept for `bead`, oldest first; [] when none are."""
    with _LOCK:
        return _tail(_read(task_kept(project, bead)))


def last(project: Path, bead: str) -> str | None:
    """The text last sent to the agent of `bead`, or None when nothing kept says one was."""
    with _LOCK:
        text = _read(task_kept(project, bead)).get("text")
        return text if isinstance(text, str) and text else None


def cause(project: Path, bead: str) -> str:
    """The cause kept for `bead`'s failed turn, "" when none is."""
    with _LOCK:
        failed = _read(task_kept(project, bead)).get("failed")
        return failed if isinstance(failed, str) else ""


def drop(project: Path, bead: str) -> None:
    """Remove `bead`'s kept file: its task ended, so nothing is left to retry. Best effort, as the
    writes of it are. The end is remembered (`_ENDED`): a failure told after it writes no file."""
    with _LOCK:
        _ENDED.add((str(project), bead))
        with contextlib.suppress(OSError):
            task_kept(project, bead).unlink(missing_ok=True)


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """The task ended (hooks.ENDED): the kept file goes with it, dropped by the issue's id, also while
    its agent is still starting: what that start then fails at is told after the end, and keeps nothing."""
    drop(project, issue["id"])
    return []


def status(project: Path, key: str, status: dict | None) -> None:
    """An agent's status changed: a `failed` writes its cause beside the kept text — none at all once
    the task's end was told (`_ENDED`); a `working` spends a kept cause (its turn is the retry); a
    turn's end (`idle`, or the agent gone, told None) removes the file. An `idle` while a failure is
    still kept is a resume's own, before the retried text runs: the failure stays. Before a remove it
    asks acp again: a change already past this one made the file the next turn's to keep or to fail."""
    if ":" in key:  # a reviewer's failure is not the task's
        return
    state = str((status or {}).get("status") or "")
    path = task_kept(project, key)
    with _LOCK:
        if state == "failed":
            if (str(project), key) in _ENDED:
                return  # the failure was told after its task's end: nothing is kept of it
            kept = _read(path)
            kept["text"] = str(kept.get("text") or "")
            kept["failed"] = str((status or {}).get("cause") or "the agent failed")
            _put(path, kept)
        elif state == "working":
            kept = _read(path)
            if kept.get("failed"):
                kept["failed"] = ""
                _put(path, kept)
        elif status is None or (state == "idle" and not _read(path).get("failed")):
            now = supervisor.statuses(project).get(key)
            if now and now.get("status") != "idle":
                return
            path.unlink(missing_ok=True)
