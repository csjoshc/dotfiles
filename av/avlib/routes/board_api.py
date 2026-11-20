"""The one board's API: `board.json` and `task.json`, and the routes its client posts (`POSTS`).

Each function takes the shell listener's handler, the page's signed id, the page's row and the rest
of the route. The two GETs are stubs that answer 404, as their routes do today on every page, until
the board's API fills them. `POSTS` is keyed by route as the listener's `_POSTS` is and is read when
a post arrives, so a route added later is found; it is empty until then. Of the routes modules it
imports only common.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from avlib.routes.common import _Handler


def board_json(handler: _Handler, signed: str, row: str, rest: str) -> None:
    """The whole board as one JSON object. A stub: it answers 404, as the route does today."""
    handler._reject(404, "not found")


def task_json(handler: _Handler, signed: str, row: str, rest: str) -> None:
    """One task's JSON, for the drawer that opens on it. A stub: it answers 404, as the route does today."""
    handler._reject(404, "not found")


# What the one board's shell posts, by route: each entry reads the page's row and the post's body and
# answers a JSON object, as an entry of the listener's _POSTS does.
POSTS: dict[str, Callable[[str, dict[str, Any]], dict[str, Any]]] = {}
