"""The one board's API: `board.json` and `task.json`, and the routes its client posts (`POSTS`).

Each GET takes the shell listener's handler, the page's signed id, the page's row and the rest of the
route, which is its path and never its query, and is asked only of the one board's own page. A route
is its first part alone: a longer path under one answers 404. `board.json` is `views.snapshot` over
the repos board/joined.py's `gather` collects, with the board's `rules`; `task.json` is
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

from avlib import board, deliver, kinds, registry, view_detail, views
from avlib.board import joined
from avlib.routes import board_repos
from avlib.routes.common import _Handler

# How many days the Done column keeps a closed task; it folds older ones away. The client reads it in `rules`.
DONE_DAYS = 7


def rules() -> dict[str, Any]:
    """The board's rules its client draws by, sent with every snapshot so the client restates none: the
    columns in order (views.COLUMNS), the Done window in days, and the most characters a reply holds."""
    return {"columns": list(dict.fromkeys(views.COLUMNS.values())), "done_days": DONE_DAYS, "text_cap": kinds.TEXT_CAP}


def _answer(handler: _Handler, answer: object) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "application/json")
    handler.end_headers()
    handler.wfile.write(json.dumps(answer).encode())


def board_json(handler: _Handler, signed: str, row: str, rest: str) -> None:
    """The whole board as one JSON object."""
    if rest != "/board.json":
        return handler._reject(404, "not found")
    return _answer(handler, {**views.snapshot(joined.gather()), "rules": rules()})


def _repo(key: str) -> tuple[Path, dict | None] | tuple[None, None]:
    """(project, data) of the repo `key` names, its data of the gather `board.json` is of;
    (None, None) when the key names no repo of the board, data None when its tracker cannot be read."""
    page_ids = {page_id: project for project, page_id in board.registered().items()}
    if key not in page_ids:
        return None, None
    data = next((data for found, _, data in joined.gather() if found == key), None)
    return page_ids[key], data


def task_json(handler: _Handler, signed: str, row: str, rest: str) -> None:
    """One task's JSON, for the drawer that opens on it: `?repo=<key>&bead=<id>` names it."""
    if rest != "/task.json":
        return handler._reject(404, "not found")
    query = urllib.parse.parse_qs(urllib.parse.urlparse(handler.path).query)
    project, data = _repo(query.get("repo", [""])[0])
    if project is None:
        return handler._reject(404, "not found")
    bead = query.get("bead", [""])[0]
    issue = next((i for i in (data or {}).get("issues", ()) if i["id"] == bead), None)
    if issue is None or data is None:
        return handler._reject(404, "not found")
    try:
        answer = view_detail.detail(project, issue, data)
    except (OSError, RuntimeError) as e:  # the renderer's process cannot run, as _draw answers a doc's
        return handler._reject(500, str(e))
    if answer is None:  # the task's ticket file, gone or unreadable since the kept collect named it
        return handler._reject(404, "not found")
    return _answer(handler, answer)


def _ticket(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Register the ticket file of the bead the post names as a doc page, bound to the task's session
    when one is, and answer {url} as an entry of the listener's _POSTS does. The route is of the one
    board alone: on any other page the post is refused, and a bead that names no ticket file is
    refused on the board too."""
    if not board_repos.is_board(row):
        raise ValueError("only the one board opens a task's ticket")
    project = board_repos.project(body)
    if project is None:
        raise ValueError("the post names no repo")
    data = next((data for key, _, data in joined.gather() if key == body.get("repo")), None)
    bead = body.get("bead")
    issue = next((i for i in (data or {}).get("issues", ()) if i["id"] == bead), None)
    spec = (data or {}).get("specs", {}).get(issue["spec_id"]) if issue and issue.get("spec_id") else None
    if spec is None:
        raise ValueError(f"{bead} names no ticket file")
    # Bound as a diff page is (act.view_changes): through the task's subject's session, so a comment
    # on the ticket reaches the task's agent.
    session = registry.bound(board.task_subject(project, str(bead)))
    if session:
        registry.bind(deliver.thread_key(str(spec)), session)
    return {"url": deliver.show(str(spec), None, None, None, None, None)["url"]}


# What the one board's shell posts, by route: each entry reads the page's row and the post's body and
# answers a JSON object, as an entry of the listener's _POSTS does.
POSTS: dict[str, Callable[[str, dict[str, Any]], dict[str, Any]]] = {
    "/ticket": _ticket,
}
