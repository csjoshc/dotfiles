"""What the shell route tests share: a batch posted as the page's shell posts it, the ask an old board
refuses, and the theme a served page carries. No test lives here."""

import http.client
import json

from avlib import core
from server_support import as_the_shell, page, tags


def post_batch(signed: str, requests: object) -> int:
    """The status of a batch posted to the page's shell as its own page posts one."""
    c = http.client.HTTPConnection(core.HOST, core.page_port())
    c.request("POST", f"/p/{signed}/request", json.dumps({"requests": requests}), as_the_shell())
    r = c.getresponse()
    r.read()
    return r.status


def ask(verb: str = "claim", bead: str = "p-1", detail: str = "bd update p-1 --claim") -> dict:
    return {"kind": "ask", "text": "Start it", "args": {"verb": verb, "bead": bead, "detail": detail}}


def served_theme(shell: tuple[str, str]) -> str:
    """The theme a shell page is served with, read where the palette reads it: `data-av-theme` on the root
    element. "" when the page carries none, and so follows the system."""
    signed, host = shell
    status, _, body = page("GET", f"/p/{signed}/", host=host)
    assert status == 200
    roots = tags(body.decode(), "html")
    assert len(roots) <= 1
    return roots[0].get("data-av-theme", "") if roots else ""


def choose(shell: tuple[str, str], theme: object, headers: dict | None = None) -> int:
    signed, host = shell
    return page("POST", f"/p/{signed}/theme", {"theme": theme}, host, headers)[0]
