"""Markdown rendering via cmark-gfm (Brewfile). Raw HTML stays escaped — a rendered
doc can be read by the agent's audience but its markup never runs in the page."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

EXTENSIONS = ("table", "strikethrough", "autolink", "tasklist", "footnotes")


def kind_of(path: Path) -> str:
    if path.suffix.lower() in (".html", ".htm"):
        return "page"
    if path.suffix.lower() in (".md", ".markdown", ".mdown", ".txt"):
        return "doc"
    raise ValueError(f"av: {path} is neither markdown nor html")


def render_markdown(path: Path) -> str:
    cmark = shutil.which("cmark-gfm")
    if not cmark:
        raise RuntimeError("cmark-gfm not found (brew install cmark-gfm on the Mac, apt install cmark-gfm on Linux)")
    args = [cmark, *(x for e in EXTENSIONS for x in ("-e", e)), str(path)]
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout
