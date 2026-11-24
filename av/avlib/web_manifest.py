"""The one reader of a build's Vite manifest: the entry a page's tags are made of, and the files an entry loads.

The manifest is a file anyone can edit. What no build writes reads as no build: `entry` answers None and
`reached` nothing, never an error a page would fail over. Each call reads the file again, since a build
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


def reached(dist: Path, key: str) -> set[str]:
    """The files the entry under `key` loads: its own, its stylesheets and assets, and those of every chunk
    it imports, now or on demand."""
    manifest = _manifest(dist) or {}
    files: set[str] = set()
    seen: set[str] = set()
    keys = [key]
    while keys:
        key = keys.pop()
        chunk = manifest.get(key) if key not in seen else None
        seen.add(key)
        if not isinstance(chunk, dict):
            continue
        if isinstance(chunk.get("file"), str):
            files.add(chunk["file"])
        files.update(_names(chunk, "css") + _names(chunk, "assets"))
        keys += _names(chunk, "imports") + _names(chunk, "dynamicImports")
    return files


def _names(chunk: dict, field: str) -> list[str]:
    """The names a chunk's field lists: what is no name is left out."""
    found = chunk.get(field, [])
    return [name for name in found if isinstance(name, str)] if isinstance(found, list) else []
