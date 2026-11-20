"""The one board's page: the files of its built client (`asset`) and the page itself (`shell`).

Each function takes the shell listener's handler, the page's signed id and the page's row; `asset`
also takes the rest of the route. Stubs: `asset` answers 404, as a file under /web/ does today, and
`shell` answers False, so the listener draws the shell it draws today. Of the routes modules it
imports only common.
"""

from __future__ import annotations

from avlib.routes.common import _Handler


def asset(handler: _Handler, signed: str, row: str, rest: str) -> None:
    """A file of the board's built client. A stub: it answers 404, as the route does today."""
    handler._reject(404, "not found")


def shell(handler: _Handler, signed: str, row: str) -> bool:
    """Answer the page's GET when the page is one this module serves; whether it was answered. A stub
    that answers False, so `do_GET` draws the shell it draws today."""
    return False
