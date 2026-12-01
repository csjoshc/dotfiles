"""The one board's page: the files of its built client (`asset`), the page itself (`shell`), and the
302 a per-repo board's page now answers with (`_moved`, ahead of the framed page it would draw).

Each function takes the shell listener's handler, the page's signed id and the page's row; `asset`
also takes the rest of the route. The page is the shell document itself, holding the built client —
no frame — under a CSP that names only this origin; the client's files come from `runtime.web_dist()`
under the page's /web/ route, never from the page's directory, which is agent-writable. Of the routes
modules it imports only common and board_repos.
"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path

import runtime

from avlib import board, content, deliver, pages, subjects
from avlib.routes import board_repos
from avlib.routes.common import MIME, _file_in, _Handler, theme

# What the board page alone may load: this origin's scripts, styles and images (and data: images), its
# connections, and no object, base or framing of it. The shell's own stylesheet is inline, which the
# style rule's unsafe-inline is for. No form posts anywhere, which default-src does not say: the panel's
# one form is sent by script.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"
)

ENTRY = "src/main.jsx"  # the client's entry point, the key its Vite manifest holds it under


def _entry() -> dict | None:
    """The built client's entry of the dist's Vite manifest — its `file` and its `css` — or None when
    there is no dist, no manifest or no entry in it."""
    try:
        manifest = json.loads((runtime.web_dist() / ".vite" / "manifest.json").read_text())
    except (OSError, ValueError):
        return None
    entry = manifest.get(ENTRY)
    if not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
        return None
    return entry


def asset(handler: _Handler, signed: str, row: str, rest: str) -> None:
    """A file of the board's built client, under the page's /web/ route. A path that leaves the dist,
    a dot-file in it, a missing file and /web/ itself are refused, as `_file_in` refuses them; `stamp`
    is the build's own line, sent as text the browser never keeps."""
    if not rest.startswith("/web/"):
        return handler._reject(404, "not found")
    target = _file_in(runtime.web_dist(), rest[len("/web/") :])
    if target is None:
        return handler._reject(404, "not found")
    handler.send_response(200)
    if target.name == "stamp":
        handler.send_header("Content-Type", "text/plain")
        # The page reads it to tell a newer client was built; a kept answer would hide the new build.
        handler.send_header("Cache-Control", "no-store")
    else:
        handler.send_header("Content-Type", MIME.get(target.suffix.lower(), "application/octet-stream"))
        # SVG can carry script; serve every file of the dist as an unattached resource.
        handler.send_header("Content-Security-Policy", "sandbox")
    handler.end_headers()
    handler.wfile.write(target.read_bytes())


def shell(handler: _Handler, signed: str, row: str) -> bool:
    """Answer the page's GET when the page is the one board's or a per-repo board's; whether it was
    answered. With no built client — no dist, or a manifest without the entry — the page says how to
    build it."""
    if _moved(handler, row):
        return True
    if not board_repos.is_board(row):
        return False
    entry = _entry()
    if entry is None:
        handler._reject(503, "The board's client is not built: run dt up av-runtime")
        return True
    # `av board --no-chat` asks for the page without its panel, as a doc's or framed page's shell reads it.
    query = urllib.parse.parse_qs(urllib.parse.urlparse(handler.path).query)
    chat = query.get("chat", ["on"])[0] != "off"
    handler.send_response(200)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Security-Policy", CSP)
    handler.send_header("Referrer-Policy", "same-origin")
    handler.end_headers()
    handler.wfile.write(pages.board_page(signed, theme(), entry, chat).encode())
    return True


def _moved(handler: _Handler, row: str) -> bool:
    """302 a per-repo board's page to the one board, filtered to the repo's key — the page id this
    page's own row is registered under, which `board.json` names the repo by. With no page of the one
    board yet, this GET makes it first, as `av board --all` does: the hub's file is written, then its
    page registered. The posts a page already open can file keep answering under its own routes."""
    subject = subjects.read(row)
    if not isinstance(subject, subjects.File):
        return False
    project = board.project_of(Path(subject.path))
    if project is None:
        return False
    page_id = board.hub_page()
    if page_id is None:
        board.write_hub()
        url = deliver.show(deliver.canonical(str(board.hub_path())), None, None, None, None, None)["url"]
    else:
        url = content.page_url(page_id, str(board.hub_path()))
    # A repo no longer registered — its board file is gone — lands on the one board whole.
    key = board.registered().get(project)
    handler.send_response(302)
    handler.send_header("Location", f"{url}#repo={key}" if key else url)
    handler.end_headers()
    return True
