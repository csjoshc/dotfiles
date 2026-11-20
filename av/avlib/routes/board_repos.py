"""What the one board's routes share: which page is its (`is_board`), the repos it gathers (`gather`)
and the project a post on it names (`project`). It imports no other routes module.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from avlib import board, subjects


def is_board(row: str) -> bool:
    """Whether a page's row is the one board's: its subject is the file the hub writes
    (`board.hub_path()`). A repo's own board page is `board_posts._is_board`'s; keep the two apart."""
    subject = subjects.read(row)
    return isinstance(subject, subjects.File) and board.is_hub(Path(subject.path))


def gather() -> list[tuple[str, str, dict | None]]:
    """One (key, name, data) for each repo of `board.registered()`: the rows the one board's snapshot
    is built from. The key is the page id the repo's own board is registered under. The name is the
    repo directory's name, with its parent's name in front when two repos share one (`work/app` and
    `home/app`). The data is what `board.collect` shaped, or None when the tracker cannot be read."""
    found = board.registered()
    names = _names(found)
    return [
        (key, names[project], got[1] if (got := board.collect(project)) else None)
        for project, key in found.items()
    ]


def _names(projects: dict[Path, str]) -> dict[Path, str]:
    """Each repo's name on the one board: its directory's name, told apart by its parent's name when
    another repo's is the same."""
    shared = Counter(project.name for project in projects)
    return {
        project: project.name if shared[project.name] == 1 else f"{project.parent.name}/{project.name}"
        for project in projects
    }


def project(body: dict[str, Any]) -> Path | None:
    """The project a post on the one board names, when its body can name one. A stub: it answers None
    until the board's API reads the repo's key, so a post on the one board is refused as it is today."""
    return None
