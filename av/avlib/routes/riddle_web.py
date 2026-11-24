"""The built client a doc's page loads: the layout of a riddle note's page, which av/runtime.py builds
with Vite from av/web and av/client into `runtime.web_dist()`.

The build's manifest names the built file of each entry and the stylesheets it imports. `entry` reads
the layout's, for the tags of a note's page (pages.doc_page), and `file` finds a file the layout loads for
`GET /p/<signed>/web/<file>` on a page that is not the board's (routes/shell.py). Nothing is kept between two calls: a build replaces the
dist whole, and the next page is served the new one.
"""

from __future__ import annotations

from pathlib import Path

import runtime

from avlib import web_manifest
from avlib.routes import common

# The layout's key in the manifest: its entry's path from av/web.
ENTRY = "src/riddle/main.jsx"


def entry() -> dict | None:
    """The layout's entry of the build's manifest: its `file`, and its `css` when the build wrote one, or
    None when no client is built, and a note's page says so (web_manifest.entry). The page makes its tags
    from what is answered here as it is (pages.doc_page)."""
    return web_manifest.entry(runtime.web_dist(), ENTRY)


def _reached() -> set[str]:
    """The files the layout's entry loads (web_manifest.reached). The board's entry shares the dist, and its
    files are the board's to serve."""
    return web_manifest.reached(runtime.web_dist(), ENTRY)


def file(rel: str) -> Path | None:
    """The file of the build a route names, or None for what no listener serves (common._file_in): a file
    the layout's entry does not load, a path that leaves the dist, a dot-file, which the manifest's folder
    is, a missing file or the dist itself."""
    if rel not in _reached():
        return None
    return common._file_in(runtime.web_dist(), rel)
