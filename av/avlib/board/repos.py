"""The repos av knows (`registered`) and the one board's page (`hub_page`, `write_hub`).

A repo's own board page row is the one record that av knows it: its page id is the repo's key on the
one board — what `board.json`, a post's `repo` and a `#repo=` filter name it by — and it is stable
across restarts and handovers. The hub's file is the one board's subject; its page is kept at one
address, so a link or a per-repo board's redirect lands on the same page. Neither file holds the
board: the client draws it from `board.json`, and each file is the one line `RECORD`, there because
the page registry needs a file for each page. Of the board's modules it imports only paths.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from avlib import core, registry, subjects
from avlib.board.paths import DIR, hub_path, is_hub, is_page

# What a board's page file and the hub's file hold: the page registry's subject, never a page.
RECORD = "This file registers a page of av's one board, which av board opens; it holds no board.\n"


def registered() -> dict[Path, str]:
    """project -> the page id its board was last opened under, for each board page among av's pages
    whose file is still there. The page id is the repo's key on the one board: `board.json`, a post's
    `repo` and a `#repo=` filter name it. The page registry is the list: no second one is kept."""
    return {project: page_id for project, (page_id, path) in _rows().boards.items() if path.is_file()}


def key_of(project: Path) -> str | None:
    """`registered()`'s page id for `project`, any spelling of it, or None: what an agent's every
    streamed chunk asks, so only that one board's file is looked at."""
    rows = _rows()
    found = rows.real.get(os.path.realpath(project))
    if found is None:
        return None
    page_id, path = rows.boards[found]
    return page_id if path.is_file() else None


def hub_page() -> str | None:
    """The page id of the one board's page: the registry row the hub's file was last opened under,
    when the file is still there. Like a board, it is one page, kept at one address by `_kept_page`,
    so a link or a per-repo board's redirect keeps its one target."""
    hub = hub_path()
    try:
        held = hub.stat()
    except OSError:  # no hub file: no row can be its page
        return None
    rows = _rows()
    at = (held.st_dev, held.st_ino)
    if at not in rows.hubs:
        found = None
        for page_id, path in rows.files:
            if is_hub(path, hub):
                found = page_id  # a later row is a later opening
        rows.hubs.clear()  # one hub file at a time: a moved one leaves nothing behind
        rows.hubs[at] = found
    return rows.hubs[at]


@dataclass
class _Rows:
    """What the page registry's rows say."""

    files: list[tuple[str, Path]]  # (page id, path) of each row whose subject is a file
    boards: dict[Path, tuple[str, Path]]  # project -> (page id, page file) of its board's last row
    real: dict[str, Path]  # each board's project by its real path
    hubs: dict[tuple[int, int], str | None] = field(default_factory=dict)  # the hub's page, by its file


# The registry's rows while pages.json has not moved: an agent's every streamed chunk asks `key_of` and
# `hub_page`, and parsing the file and asking every row each time cost milliseconds. Keyed on the
# file's identity, mtime and size; registry.load_pages stays the one reader of the file. Whether a
# board's file is still there is asked each time: its removal does not touch the registry.
_CACHED: tuple[tuple, _Rows] | None = None


def _rows() -> _Rows:
    global _CACHED
    path = core.page_ids_path()
    try:
        st = path.stat()
        key: tuple = (str(path), st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        key = (str(path),)
    if _CACHED is not None and _CACHED[0] == key:
        return _CACHED[1]
    files = [
        (page_id, Path(subject.path))
        for page_id, row in registry.load_pages().items()
        if isinstance(subject := subjects.read(row), subjects.File)
    ]
    # A later row is a later opening; every row of one project names the same page file.
    boards = {path.parents[len(DIR)]: (page_id, path) for page_id, path in files if is_page(path)}
    rows = _Rows(files, boards, {os.path.realpath(project): project for project in boards})
    _CACHED = (key, rows)
    return rows


def write_hub() -> Path:
    """Write the hub's file, the one board's subject, and answer its path."""
    path = hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text() != RECORD:
        path.write_text(RECORD)
    return path
