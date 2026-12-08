"""The repo's pull requests, as `gh` tells them, for the beads that track one.

A bead names its pull request in bd's `external_ref` as `gh-<number>`, or the board finds it by the
head branch its run record names (board.tracked_pulls). The board's watcher polls
every 2 seconds and `gh` is a network call, so the answer is kept in a file beside the board page
and `gh` is started at most about once a minute. A `gh` that is missing, fails or times out answers
nothing, and that is kept as long too.
"""

from __future__ import annotations

import json
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from avlib import atomic

# Seconds an answer from gh is reused: under the server's live round, so an answer one round wrote
# is not reused by the next.
KEEP = 55.0
# The dot keeps the file out of the server's page reload, which sums the mtimes of the page
# directory's other files (server._dir_mtime): without it the open board would reload every minute.
CACHE = ".pulls.json"
_REF = re.compile(r"gh-(\d+)", re.I)
# gh lists 30 pull requests unless told otherwise; a bead can track an older one.
_LIST = ("pr", "list", "--state", "all", "--limit", "1000", "--json", "number,state,isDraft,url,title,headRefName")
# What is read of one pull request: what the panel shows before a merge, and what a merge is checked by.
_FIELDS = "number,title,state,isDraft,mergeable,baseRefName,headRefOid,url,statusCheckRollup"
# The longest check name the panel shows of one.
CHECK_NAME = 100
# What a check came to in one word: a completed run's conclusions, and the older statuses' states.
_PASSED = ("SUCCESS", "NEUTRAL", "SKIPPED")
_RUNNING = ("PENDING", "EXPECTED", "QUEUED", "IN_PROGRESS", "WAITING", "REQUESTED")
# The words of gh's merge call. Only act/landing.py builds that call, and only for a Confirm in av's own panel.
MERGE = ("pr", "merge")
# gh's answer is data from the network, and three of its fields become part of a git or gh call or
# name the repo in the panel: the pull's address, its base branch and its head commit.
URL = re.compile(r"https://[^/\s]+/([^/\s]+/[^/\s]+)/pull/(\d+)")
_BRANCH = re.compile(r"[^-\s:^~?*\[\\][^\s:^~?*\[\\]*")
_COMMIT = re.compile(r"[0-9a-f]{40}([0-9a-f]{24})?")


def is_branch(text: str) -> bool:
    """Whether `text` is, whole, a branch name as this module takes one from gh."""
    return _BRANCH.fullmatch(text) is not None


def is_commit(text: str) -> bool:
    """Whether `text` is, whole, a commit id as gh gives one."""
    return _COMMIT.fullmatch(text) is not None


def number(ref: str | None) -> int | None:
    """The pull request an `external_ref` names, or None when it names something else."""
    found = _REF.fullmatch(ref or "")
    return int(found[1]) if found else None


def _run(project: Path, args: tuple[str, ...]) -> str | None:
    try:
        out = subprocess.run(["gh", *args], cwd=project, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def _gh(project: Path) -> str | None:
    return _run(project, _LIST)


def _view(project: Path, number: int) -> str | None:
    return _run(project, ("pr", "view", str(number), "--json", _FIELDS))


def _state(pull: dict) -> str:
    state = str(pull["state"]).lower()
    return "draft" if state == "open" and pull.get("isDraft") else state


def _shape(listed: str | None) -> list[dict]:
    """gh's list as kept: each pull's number, state and URL, and its head branch as `branch` when that
    is a branch name. The branch is what a task's run record is matched by; a pull whose branch is
    not a name is kept without one, so it is found by number alone."""
    try:
        return [
            {"number": int(p["number"]), "state": _state(p), "url": str(p["url"])}
            | ({"branch": head} if isinstance(head := p.get("headRefName"), str) and _BRANCH.fullmatch(head) else {})
            for p in json.loads(listed or "")
        ]
    except (ValueError, TypeError, KeyError):
        return []


def read(project: Path, cache: Path, run: Callable[[Path], str | None] | None = None) -> dict[int, dict]:
    """number -> {number, state, url, branch} for the repo's pull requests; state is open, draft, merged or
    closed, and `branch` is there when gh named a head branch (`_shape`)."""
    try:
        fresh = time.time() - cache.stat().st_mtime < KEEP
        kept = json.loads(cache.read_text()) if fresh else None
    except (OSError, ValueError):
        kept = None
    if not isinstance(kept, list):
        kept = _shape((run or _gh)(project))
        cache.parent.mkdir(parents=True, exist_ok=True)
        atomic.write(cache, json.dumps(kept))
    return {p["number"]: p for p in kept}


def now(project: Path, run: Callable[[Path], str | None] | None = None) -> dict[int, dict] | None:
    """number -> {number, state, url, branch}, asked of gh now, never from the cache: what a turn's
    end is checked against, since a pull request the turn opened is not in `read`'s kept answer.
    None when gh fails or answers anything else than a list."""
    listed = (run or _gh)(project)
    try:
        listed_pulls = json.loads(listed or "")
    except ValueError:
        return None
    return {p["number"]: p for p in _shape(listed)} if isinstance(listed_pulls, list) else None


def _check_state(check: dict) -> str:
    """What one check of gh's rollup came to: pass, fail, or pending while it still runs."""
    if check.get("__typename") == "StatusContext" or "state" in check:
        state = str(check.get("state", "")).upper()
        return "pass" if state == "SUCCESS" else "pending" if state in _RUNNING else "fail"
    if str(check.get("status", "")).upper() != "COMPLETED":
        return "pending"
    return "pass" if str(check.get("conclusion", "")).upper() in _PASSED else "fail"


def _checks(rollup: object) -> list[dict]:
    """gh's status checks as {name, state}, state pass, fail or pending. An entry gh did not shape is
    left out, and a pull with no rollup has no checks. Every check is kept: the merge preflight gates
    on this list, so a display limit here would hide a failure from the guard."""
    if not isinstance(rollup, list):
        return []
    kept = []
    for check in rollup:
        if not isinstance(check, dict):
            continue
        name = check.get("name", check.get("context"))
        if not isinstance(name, str) or not name.strip():
            continue
        kept.append({"name": name.strip()[:CHECK_NAME], "state": _check_state(check)})
    return kept


def one(project: Path, number: int, run: Callable[[Path, int], str | None] | None = None) -> dict | None:
    """One pull request as gh shows it now: {repo, base, number, title, state, mergeable, head, checks},
    or None when gh fails or answers anything else than that pull. `state` is as in `read`;
    `mergeable` is gh's own word (MERGEABLE, CONFLICTING or UNKNOWN); `head` is the commit at the tip of
    its branch; `checks` is `_checks` of its status checks. Never kept: a merge is checked against this
    answer, so each read asks gh."""
    try:
        pull = json.loads((run or _view)(project, number) or "")
        url, base, head = URL.fullmatch(pull["url"]), pull["baseRefName"], pull["headRefOid"]
        texts = (pull["title"], pull["mergeable"], pull["state"])
        if pull["number"] != number or not url or int(url[2]) != number or not all(isinstance(t, str) for t in texts):
            return None
        if not _BRANCH.fullmatch(base) or not _COMMIT.fullmatch(head):
            return None
        return {
            "repo": url[1],
            "base": base,
            "number": number,
            "title": pull["title"],
            "state": _state(pull),
            "mergeable": pull["mergeable"],
            "head": head,
            "checks": _checks(pull.get("statusCheckRollup")),
        }
    except (ValueError, TypeError, KeyError):
        return None
