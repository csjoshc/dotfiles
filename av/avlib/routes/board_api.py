"""The one board's API: `board.json` and `task.json`, and the routes its client posts (`POSTS`).

Each GET takes the shell listener's handler, the page's signed id, the page's row and the rest of the
route, which is its path and never its query, and is asked only of the one board's own page. A route
is its first part alone: a longer path under one answers 404. `board.json` is `views.snapshot` over
the repos board/joined.py's `gather` collects, with the board's rules (`views.rules`); `task.json` is
`view_detail.detail` of the task the query names (`?repo=<key>&bead=<id>`), looked up in the same
gather, so a repeat of either route reads no tracker. `POSTS` is keyed by route as the listener's
`_POSTS` is and is read when a post arrives; a
route of it is found on every page, so each one checks the page is the one board's itself. Of the
routes modules it imports only common and board_repos.
"""

from __future__ import annotations

import json
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import core, deliver, view_detail, views
from avlib.board import joined, paths, repos, state
from avlib.routes import board_repos
from avlib.routes.common import Handler


def _answer(handler: Handler, answer: object) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json")
    handler.end_headers()
    handler.wfile.write(json.dumps(answer).encode())


def board_json(handler: Handler, signed: str, row: str, rest: str) -> None:
    """The whole board as one JSON object."""
    if rest != "/board.json":
        return handler._reject(404, "not found")
    rows = joined.gather()
    # The held count on a handed task's delivery, read here where `deliver` is already read:
    # `collect` names the harness and the thread, so no new reader joins the board's collect.
    for _, _, data in rows:
        if data is not None:
            deliver.fill_delivery(data)
    snapshot = {**views.snapshot(rows), "rules": views.rules()}
    # When each repo's board last changed, and whether its watcher keeps it current: the refresh
    # writes the snapshot whole, so its mtime is the age the header shows, and a stopped watcher
    # leaves both behind for the reader to see. The lock check lives in paths, already read here.
    registered = {page_id: project for project, page_id in repos.registered().items()}
    for entry in snapshot["repos"]:
        project = registered.get(entry["key"])
        entry["at"] = _mtime(paths.snapshot_path(paths.page_path(project))) if project else 0.0
        entry["watcher"] = bool(project and paths.watcher_running(project))
    # The sequence of the views last published: a fetch older than an event already applied is dropped.
    return _answer(handler, {**snapshot, "revision": views.revision()})


def _mtime(path: Path) -> float:
    """The file's mtime in epoch seconds, or 0 when it has never been written."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _repo(key: str) -> tuple[Path, dict | None] | tuple[None, None]:
    """(project, data) of the repo `key` names, its data of the gather `board.json` is of;
    (None, None) when the key names no repo of the board, data None when its tracker cannot be read."""
    page_ids = {page_id: project for project, page_id in repos.registered().items()}
    if key not in page_ids:
        return None, None
    return page_ids[key], joined.data_of(key)


def task_json(handler: Handler, signed: str, row: str, rest: str) -> None:
    """One task's JSON, for the drawer that opens on it: `?repo=<key>&bead=<id>` names it."""
    if rest != "/task.json":
        return handler._reject(404, "not found")
    query = urllib.parse.parse_qs(urllib.parse.urlparse(handler.path).query)
    project, data = _repo(query.get("repo", [""])[0])
    if project is None:
        return handler._reject(404, "not found")
    bead = query.get("bead", [""])[0]
    issue = state.issue_of(data, bead)
    if issue is None or data is None:
        return handler._reject(404, "not found")
    # A renderer that cannot run is av's failure: the shared handler logs it and answers 500.
    answer = view_detail.detail(project, issue, data)
    if answer is None:  # the task's ticket file, gone or unreadable since the kept collect named it
        return handler._reject(404, "not found")
    return _answer(handler, answer)


def _ticket(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Register the ticket file of the bead the post names as a doc page, bound to the task's session
    when one is, and answer {url} as an entry of the listener's _POSTS does. The route is of the one
    board alone: on any other page the post is refused, and a bead that names no ticket file is
    refused on the board too."""
    if not board_repos.is_board(row):
        raise core.Refused("only the one board opens a task's ticket")
    project = board_repos.project(body)
    if project is None:
        raise core.Refused("the post names no repo")
    data = joined.data_of(body.get("repo") or "")
    bead = body.get("bead")
    issue = state.issue_of(data, bead)
    spec = (data or {}).get("specs", {}).get(issue["spec_id"]) if issue and issue.get("spec_id") else None
    if spec is None:
        raise core.Refused(f"{bead} names no ticket file")
    url, _ = deliver.show_bound(spec, paths.task_subject(project, str(bead)))
    return {"url": url}


# What the one board's shell posts, by route: each entry reads the page's row and the post's body and
# answers a JSON object, as an entry of the listener's _POSTS does.
POSTS: dict[str, Callable[[str, dict[str, Any]], dict[str, Any]]] = {
    "/ticket": _ticket,
}
