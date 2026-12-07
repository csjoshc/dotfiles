"""The one reader of a build's Vite manifest: the entry a page's tags are made of.

The manifest is a file anyone can edit. What no build writes reads as no build: `entry` answers None,
never an error a page would fail over. Each call reads the file again, since a build
replaces the dist whole. The caller names the dist (runtime.web_dist()) and its entry's key.
"""

from __future__ import annotations

import json
from pathlib import Path


def _manifest(dist: Path) -> dict | None:
    try:
        found = json.loads((dist / ".vite" / "manifest.json").read_text())
    except (OSError, ValueError, RecursionError):  # the last: JSON nested deeper than the parser goes
        return None
    return found if isinstance(found, dict) else None


def entry(dist: Path, key: str) -> dict | None:
    """The manifest's entry under `key`: its `file`, and its `css` when the build wrote one. None with no
    manifest, one that cannot be read, no such entry, one that names no file, one whose `css` is not a list
    of names, or a name no address can carry."""
    found = (_manifest(dist) or {}).get(key)
    if not (isinstance(found, dict) and isinstance(found.get("file"), str) and found["file"]):
        return None
    css = found.get("css", [])
    if not (isinstance(css, list) and all(isinstance(name, str) for name in css)):
        return None
    try:
        for name in (found["file"], *css):
            name.encode()
    except UnicodeEncodeError:  # half a character: a page quotes each name into an address, which holds bytes
        return None
    return found
