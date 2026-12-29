"""Where a board's files live: a project's board page and what is written beside it, a task's brief,
and the hub. It says where each is and whether a file is one, and imports no other board module.
"""

from __future__ import annotations

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO

from avlib import core

# One board per repo. Its own directory keeps the dir-mtime reload off pages for diffs.
DIR = (".agent-local", "av", "board")
_INDEX = "index.html"


def page_path(top: Path) -> Path:
    return top.joinpath(*DIR, _INDEX)


# Where a task's own file is kept: the brief its agent was started with, beside the board's directory.
_TASKS = (".agent-local", "av", "tasks")


def task_subject(project: Path, bead: str) -> str:
    """The subject of a task's av requests, as deliver spells one: its brief, `<bead>.md` under the
    project's `.agent-local/av/tasks/`. A start binds it to the task's session, so a request filed on
    it (a Reply, a comment on its changes) reaches the task's agent."""
    return os.path.realpath(project.joinpath(*_TASKS, f"{bead}.md"))


def task_kept(project: Path, bead: str) -> Path:
    """The file a task's kept work is recorded in, `<bead>.kept.json` beside its brief
    (`task_subject`): in the project's tasks folder, never in its worktree."""
    return Path(task_subject(project, bead)).with_name(f"{bead}.kept.json")


def project_of(path: Path) -> Path | None:
    """The project a file is the board page of, when it is one: the one place `page_path` puts one."""
    top = path.parents[len(DIR)] if len(path.parents) > len(DIR) else None
    return top if top and path == page_path(top) else None


def is_page(path: Path) -> bool:
    """Whether a file is the board page of a project."""
    return project_of(path) is not None


def lock_path(top: Path) -> Path:
    return top.joinpath(*DIR, "watch.lock")


def watch_log_path(top: Path) -> Path:
    """The watcher process's output, beside its lock: status names it so a stuck board can be read."""
    return top.joinpath(*DIR, "watch.log")


def locked(held: IO[str]) -> bool:
    """Whether `held`, just opened, takes the board's lock without waiting."""
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


@contextmanager
def gated(top: Path) -> Iterator[None]:
    """Held while the board's lock is tried. A look at the lock (`watcher_running`) takes it for a moment, and
    a watcher that tried it then would find the board taken and leave; under this gate the two take turns."""
    lock = lock_path(top)
    with lock.with_name(lock.name + ".gate").open("a") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        yield


def watcher_running(top: Path) -> bool:
    """Whether a watcher holds the board's lock; a pid file would read a reused pid as one."""
    try:
        # The lock is let go before the gate is.
        with gated(top), lock_path(top).open("a") as held:
            return not locked(held)
    except OSError:
        return False


def snapshot_path(path: Path) -> Path:
    return path.with_name("snapshot.txt")


def hub_path() -> Path:
    """Where the hub is written: av's state, since it is of no one repo. A directory of its own,
    because a page's whole directory is served to its frame, and av's state holds the token."""
    return core.state_dir() / "hub" / "index.html"


def is_hub(path: Path, hub: Path | None = None) -> bool:
    """Whether a file is the hub page, in the one place `hub_path` puts it; `hub` is that place, for a
    caller asking of many files."""
    try:
        return path.samefile(hub or hub_path())
    except OSError:  # one of the two is gone: it is no page of av's then
        return False
