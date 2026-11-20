"""The repos av knows (`registered`) and the one board's page (`hub_page`, `_hub_url`, `write_hub`).

A repo's own board page row is the one record that av knows it: its page id is the repo's key on the
one board — what `board.json`, a post's `repo` and a `#repo=` filter name it by — and it is stable
across restarts and handovers. The hub's file is the one board's subject; its page is kept at one
address, so a link or a per-repo board's redirect lands on the same page. `write_hub` still writes
the file's HTML until the HTML hub is retired. Of the board's modules it imports only paths, inputs
and view.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from avlib import content, registry, subjects
from avlib.board.inputs import collect
from avlib.board.paths import _DIR, hub_path, is_hub, is_page, page_path
from avlib.board.view import hub


def registered() -> dict[Path, str]:
    """project -> the page id its board was last opened under, for each board page among av's pages
    whose file is still there. The page id is the repo's key on the one board: `board.json`, a post's
    `repo` and a `#repo=` filter name it. The page registry is the list: no second one is kept."""
    found: dict[Path, str] = {}
    for page_id, row in registry.load_pages().items():
        subject = subjects.read(row)
        if isinstance(subject, subjects.File) and is_page(path := Path(subject.path)) and path.is_file():
            found[path.parents[len(_DIR)]] = page_id  # a later row is a later opening
    return found


def hub_page() -> str | None:
    """The page id of the one board's page: the registry row the hub's file was last opened under,
    when the file is still there. Like a board, it is one page, kept at one address by `_kept_page`,
    so a link or a per-repo board's redirect keeps its one target."""
    found = None
    for page_id, row in registry.load_pages().items():
        subject = subjects.read(row)
        if isinstance(subject, subjects.File) and is_hub(Path(subject.path)):
            found = page_id  # a later row is a later opening
    return found


def _hub_url() -> str:
    """The one board's address, when its page — the hub's file's — is among av's pages: the link the
    boards' pages carry back to it. "" when it is not."""
    page_id = hub_page()
    return content.page_url(page_id, str(hub_path())) if page_id else ""


def write_hub() -> Path:
    """`av board --all` without the opening: write the hub page — the one board's subject — over
    every board among av's pages, each linked by the page that board already has, and answer its
    path."""
    repos = []
    for project, page_id in registered().items():
        got = collect(project)
        url = content.page_url(page_id, str(page_path(project)))
        repos.append({"project": project, "url": url, "data": got[1] if got else None})
    path = hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(hub(repos, datetime.now(UTC)))
    return path
