"""Where a board's files live: a project's board page and what is written beside it, a task's brief,
and the hub. It says where each is and whether a file is one, and imports no other board module.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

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


def snapshot_path(path: Path) -> Path:
    return path.with_name("snapshot.txt")


def hub_path() -> Path:
    """Where the hub is written: av's state, since it is of no one repo. A directory of its own,
    because a page's whole directory is served to its frame, and av's state holds the token."""
    return core.state_dir() / "hub" / "index.html"


def is_hub(path: Path) -> bool:
    """Whether a file is the hub page, in the one place `hub_path` puts it."""
    try:
        return path.samefile(hub_path())
    except OSError:  # one of the two is gone: it is no page of av's then
        return False


# Temporary: kept for the HTML board (view/panel) until it retires in the wiring step.
_DIR = DIR


def spec_page_name(spec: str) -> str:
    return "spec-" + re.sub(r"[^A-Za-z0-9]+", "-", spec.rsplit(".", 1)[0]).strip("-") + ".html"


def month_page_name(month: str) -> str:
    return f"done-{month}.html"
