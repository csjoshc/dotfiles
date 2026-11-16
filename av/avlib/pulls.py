"""The repo's pull requests, as `gh` tells them, for the beads that track one.

A bead names its pull request in bd's `external_ref` as `gh-<number>`. The board's watcher polls
every 2 seconds and `gh` is a network call, so the answer is kept in a file beside the board page
and `gh` is started at most once a minute. A `gh` that is missing, fails or times out answers
nothing, and that is kept for the minute too.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

KEEP = 60.0  # seconds an answer from gh is reused
# The dot keeps the file out of the server's page reload, which sums the mtimes of the page
# directory's other files (server._dir_mtime): without it the open board would reload every minute.
CACHE = ".pulls.json"
_REF = re.compile(r"gh-(\d+)", re.I)
# gh lists 30 pull requests unless told otherwise; a bead can track an older one.
_LIST = ("pr", "list", "--state", "all", "--limit", "1000", "--json", "number,state,isDraft,url,title")


def number(ref: str | None) -> int | None:
    """The pull request an `external_ref` names, or None when it names something else."""
    found = _REF.fullmatch(ref or "")
    return int(found[1]) if found else None


def _gh(project: Path) -> str | None:
    try:
        out = subprocess.run(["gh", *_LIST], cwd=project, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def _state(pull: dict) -> str:
    state = str(pull["state"]).lower()
    return "draft" if state == "open" and pull.get("isDraft") else state


def _shape(listed: str | None) -> list[dict]:
    try:
        return [
            {"number": int(p["number"]), "state": _state(p), "url": str(p["url"])} for p in json.loads(listed or "")
        ]
    except (ValueError, TypeError, KeyError):
        return []


def read(project: Path, cache: Path, run: Callable[[Path], str | None] | None = None) -> dict[int, dict]:
    """number -> {number, state, url} for the repo's pull requests; state is open, draft, merged or closed."""
    try:
        fresh = time.time() - cache.stat().st_mtime < KEEP
        kept = json.loads(cache.read_text()) if fresh else None
    except (OSError, ValueError):
        kept = None
    if not isinstance(kept, list):
        kept = _shape((run or _gh)(project))
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(kept))
    return {p["number"]: p for p in kept}
