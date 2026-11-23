"""The built client a doc's page loads: the layout of a riddle note's page, which av/runtime.py builds
with Vite from av/web and av/client into `runtime.web_dist()`.

The build's manifest names the built file of each entry and the stylesheets it imports. `entry` reads
the layout's, for the tags of a note's page (pages.doc_page), and `file` finds a file of the build for
`GET /p/<signed>/web/<file>` (routes/shell.py). Nothing is kept between two calls: a build replaces the
dist whole, and the next page is served the new one.
"""

from __future__ import annotations

import json
from pathlib import Path

import runtime

from avlib.routes import common

# The layout's key in the manifest: its entry's path from av/web.
ENTRY = "src/riddle/main.jsx"


def entry() -> dict | None:
    """The layout's entry of the build's manifest: its `file`, and its `css` when the build wrote one.
    None with no dist, no manifest, a manifest that cannot be read, no such entry, one that names no file,
    one whose `css` is not a list of names, or a name no address can carry: no client is built then, and a
    note's page says so. The page makes its tags from what is answered here as it is (pages.doc_page), and
    the manifest is a file anyone can edit: one no build writes must not reach the page, which would
    fail over it."""
    try:
        found = json.loads((runtime.web_dist() / ".vite" / "manifest.json").read_text())[ENTRY]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):  # the last: JSON nested deeper than the parser goes
        return None
    if not (isinstance(found, dict) and isinstance(found.get("file"), str) and found["file"]):
        return None
    css = found.get("css", [])
    if not (isinstance(css, list) and all(isinstance(name, str) for name in css)):
        return None
    try:
        for name in (found["file"], *css):
            name.encode()
    except UnicodeEncodeError:  # half a character: the page quotes each name into an address, which holds bytes
        return None
    return found


def file(rel: str) -> Path | None:
    """The file of the build a route names, or None for what no listener serves (common._file_in): a path
    that leaves the dist, a dot-file, which the manifest's folder is, a missing file or the dist itself."""
    return common._file_in(runtime.web_dist(), rel)
