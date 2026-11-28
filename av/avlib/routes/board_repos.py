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
    (`board.hub_path()`). A repo's own board page is not: its GET redirects here (board_web._moved)."""
    subject = subjects.read(row)
    return isinstance(subject, subjects.File) and board.is_hub(Path(subject.path))


def gather() -> list[tuple[str, str, dict | None]]:
    """One (key, name, data) for each repo of `board.registered()`: the rows the one board's snapshot
    is built from. The key is the page id the repo's own board is registered under. The name is the
    repo directory's name, with its parent's name in front when two repos share one (`work/app` and
    `home/app`). The data is what `board.collect` shaped, or None when the tracker cannot be read —
    and, while the snapshot file the refresh keeps says the same text, the data of the collect that
    text is of: a gather whose repos have not moved costs no bd call. A repo whose board left the
    page registry keeps nothing: its entry is dropped here."""
    found = board.registered()
    names = _names(found)
    for gone in _KEPT.keys() - found.keys():
        _KEPT.pop(gone, None)  # a second gather can see the same repo gone
    return [
        (key, names[project], got[1] if (got := _collected(project)) else None)
        for project, key in found.items()
    ]


# Each repo's collected data while its snapshot file still says the same text: the refresh writes the
# file with the raw text of the collect the page is of, so the file's text is the version of the data.
_KEPT: dict[Path, tuple[str, dict]] = {}


def _collected(project: Path) -> tuple[str, dict] | None:
    """`board.collect` for `project`, or the collect the snapshot file already names. A read that fails
    keeps nothing, so a tracker that comes back is read again."""
    try:
        text = board.snapshot_path(board.page_path(project)).read_text()
    except OSError:
        text = None
    kept = _KEPT.get(project)
    if text is not None and kept is not None and kept[0] == text:
        return kept
    try:
        got = board.collect(project)
    # A bd answer that does not parse is this repo's alone, as in `board.watch`: the others still
    # show, and the failure is said in the log as the watch's is.
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"av: the board of {project} was not collected: {e!r}", flush=True)
        got = None
    if got is None:
        _KEPT.pop(project, None)
        return None
    if text is not None:
        _KEPT[project] = (text, got[1])
    return got


def _names(projects: dict[Path, str]) -> dict[Path, str]:
    """Each repo's name on the one board: its directory's name, told apart by its parent's name when
    another repo's is the same."""
    shared = Counter(project.name for project in projects)
    return {
        project: project.name if shared[project.name] == 1 else f"{project.parent.name}/{project.name}"
        for project in projects
    }


def project(body: dict[str, Any]) -> Path | None:
    """The project a post on the one board names: `repo` in its body is the key `registered` gave the
    repo's board page. A post that names none answers None, refused as a post on no board is; a key
    that names no registered repo raises ValueError, which the listener answers as 400."""
    key = body.get("repo")
    if key is None:
        return None
    for path, page_id in board.registered().items():
        if key == page_id:
            return path
    raise ValueError("no such repo on this board")
