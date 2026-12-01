"""What the one board's routes share: which page is its (`is_board`) and the project a post on it
names (`project`). The repos it gathers are board/joined.py's. It imports no other routes module.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from avlib import board, core, subjects


def is_board(row: str) -> bool:
    """Whether a page's row is the one board's: its subject is the file the hub writes
    (`board.hub_path()`). A repo's own board page is `board_posts._is_board`'s; keep the two apart."""
    subject = subjects.read(row)
    return isinstance(subject, subjects.File) and board.is_hub(Path(subject.path))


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
    raise core.Refused("no such repo on this board")
