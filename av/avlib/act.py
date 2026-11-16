"""What the av server writes: the one `bd` call each step button of a board runs, and the merge of a
pull request a task tracks.

Every write the server makes goes through this module, and server.py only routes and checks who
asks. A call is built here from a verb of the table and a bead id the project's tracker holds, and
from nothing else: no text a page wrote is ever part of one. Each bd call is undone by its opposite
(claim by unclaim, close by reopen), which is why one press runs it with no confirmation.

A merge is not undone. `merge` runs gh's merge call only for the number the tracker's own ref names,
after reading the pull again and checking it, and server.py reaches it only from the Confirm button
of av's own panel. Nothing a page says but a bead id is part of it.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avlib import board, pulls

TIMEOUT = 15  # seconds bd is given, and git to compare two commits it holds
FETCH_TIMEOUT = 30  # seconds a fetch is given: push_gate.py's, for the same network call
MERGE_TIMEOUT = 60  # seconds gh is given to merge
SAID_CAP = 500  # characters of bd's, git's or gh's answer that reach the page
# bd wants a reason with a close; a press types none.
REASON = "Closed from the board"

_CALLS: dict[str, Callable[[str], list[str]]] = {
    "claim": lambda bead: ["bd", "update", bead, "--claim"],
    "close": lambda bead: ["bd", "close", bead, "--reason", REASON],
    "unclaim": lambda bead: ["bd", "unclaim", bead],
    "reopen": lambda bead: ["bd", "reopen", bead],
}

# What a board's shell is told (pages._client): the verbs a press may name, and the most characters
# each field of a press may hold. `detail` is what the button shows beside it; no call is built from it.
CLIENT = {"verbs": list(_CALLS), "caps": {"verb": 16, "bead": 200, "detail": 2048}}


class Refused(ValueError):
    """Nothing was written: the verb is not in the table, the tracker holds no such bead, the bead tracks
    no pull request gh can read, or a merge names no number."""


@dataclass(frozen=True)
class Answer:
    done: bool  # whether bd did it
    said: str  # what bd printed, or why it gave no answer


def _run(project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
    """Run one call in the project: its exit status and what it printed, its errors when it refused.
    The one place this module starts a process, and what tests replace. It raises what subprocess
    does; `step` and `merge` answer that."""
    out = subprocess.run(argv, cwd=project, capture_output=True, text=True, timeout=timeout)
    return out.returncode, out.stdout if out.returncode == 0 else out.stderr or out.stdout


def _bd(project: Path, argv: list[str]) -> tuple[int, str]:
    """One bd call of a step. Tests of the steps replace this, as they replace board._bd."""
    return _run(project, argv, TIMEOUT)


def _held(project: Path) -> dict[str, dict]:
    """The project's beads by id, from the tracker's export, read as the board reads it."""
    exported = board._bd(project, "export")
    try:
        rows = [json.loads(line) for line in (exported or "").splitlines() if line.strip()]
        return {row["id"]: row for row in rows if row.get("_type", "issue") == "issue"}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def step(project: Path, verb: Any, bead: Any) -> Answer:
    """Run the call of `verb` on `bead` in `project`, and answer what bd said. Raises Refused, having
    run nothing, for a verb outside the table and for a bead that is not, whole, an id the tracker
    holds: bd resolves part of an id and reads a leading dash as a flag, so it is handed neither.
    A bd that refuses, is missing or runs out of time is an answer, not an exception."""
    if not isinstance(verb, str) or verb not in _CALLS:
        raise Refused(f"a step is one of: {', '.join(_CALLS)}")
    if not isinstance(bead, str) or bead not in _held(project):
        raise Refused("the project's tracker holds no such bead")
    try:
        status, printed = _bd(project, _CALLS[verb](bead))
    except subprocess.TimeoutExpired:
        return Answer(False, f"bd did not answer within {TIMEOUT} seconds")
    except OSError as e:
        return Answer(False, f"bd could not be started: {e.strerror or e}")
    said = printed.strip()[:SAID_CAP]
    return Answer(status == 0, said or ("" if status == 0 else "bd refused and said nothing"))


def _tracked(project: Path, bead: Any) -> int:
    """The number of the pull request `bead` tracks, as the tracker says it now. Raises Refused for a
    bead that is not, whole, an id the tracker holds, and for one whose ref names no pull request."""
    held = _held(project)
    if not isinstance(bead, str) or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    ref = held[bead].get("external_ref")
    number = pulls.number(ref if isinstance(ref, str) else None)
    if number is None:
        raise Refused(f"{bead} tracks no pull request")
    return number


def pull_of(project: Path, bead: Any) -> dict:
    """The pull request `bead` tracks, as gh shows it now (pulls.one): what the panel shows before a
    merge. Raises Refused for a bead `_tracked` refuses, and when gh cannot read the pull."""
    number = _tracked(project, bead)
    pull = pulls.one(project, number)
    if pull is None:
        raise Refused(f"gh could not read pull request #{number}")
    return pull


def _stopped(project: Path, pull: dict) -> str:
    """Why the pull request `pull` (pulls.one) is not merged now, or "" when every check holds: it is open, not a
    draft, gh calls it mergeable, and its head contains its base. The last is asked of git after a
    fetch of both, the base into its remote-tracking ref as any fetch leaves it and the head into no
    ref at all: no branch of the checkout moves. A check that could not be made stops the merge too."""
    number = pull["number"]
    if pull["state"] != "open":
        return f"pull request #{number} is {'a draft' if pull['state'] == 'draft' else pull['state']}."
    if pull["mergeable"] == "UNKNOWN":
        return f"GitHub has not yet said whether pull request #{number} can merge; try again in a moment."
    if pull["mergeable"] != "MERGEABLE":
        return f"GitHub says pull request #{number} is not mergeable ({pull['mergeable'].lower()})."
    base, tip = pull["base"], f"refs/remotes/origin/{pull['base']}"
    fetch = ["git", "fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{base}:{tip}", f"refs/pull/{number}/head"]
    timeout = FETCH_TIMEOUT
    try:
        status, printed = _run(project, fetch, timeout)
        if status:
            failed = f"the fetch of {base} and pull request #{number} failed: {printed.strip()[:SAID_CAP]}"
            return f"{failed}. Whether it contains its base could not be checked."
        timeout = TIMEOUT
        status, printed = _run(project, ["git", "merge-base", "--is-ancestor", tip, pull["head"]], timeout)
    except subprocess.TimeoutExpired:
        return f"git did not answer within {timeout} seconds, so whether it contains its base could not be checked."
    except OSError as e:
        return f"git could not be started ({e.strerror or e}), so whether it contains its base could not be checked."
    if status == 1:
        return f"pull request #{number} does not contain its base, {base}: bring its branch up to date first."
    if status:
        failed = f"git could not compare pull request #{number} with {base}: {printed.strip()[:SAID_CAP]}"
        return f"{failed}. Whether it contains its base could not be checked."
    return ""


def merge(project: Path, bead: Any, number: Any) -> Answer:
    """Merge the pull request `bead` tracks, for a Confirm in av's panel that showed pull request
    `number`. Everything is read again now, and gh's merge call runs only when all of it holds: the
    bead's ref still names that number, and `_stopped` finds nothing. The call is for that number
    alone, as a merge commit, and pinned to the head commit the checks read: after a push in between,
    gh merges nothing. Raises Refused, having read nothing from gh, for a bead `_tracked` refuses and a
    number that is not a positive whole number. Any other outcome is an answer that says what
    happened: the check that failed, gh's own error, or the result."""
    if type(number) is not int or number < 1:
        raise Refused("a merge names the number of the pull request the panel showed")
    tracked = _tracked(project, bead)
    if tracked != number:
        return Answer(False, f"Nothing merged: the task now tracks another pull request, #{tracked}, not #{number}.")
    pull = pulls.one(project, number)
    if pull is None:
        return Answer(False, f"Nothing merged: gh could not read pull request #{number}, so it could not be checked.")
    if stopped := _stopped(project, pull):
        return Answer(False, f"Nothing merged: {stopped}")
    try:
        call = ["gh", *pulls.MERGE, str(number), "--merge", "--match-head-commit", pull["head"]]
        status, printed = _run(project, call, MERGE_TIMEOUT)
    except subprocess.TimeoutExpired:
        unknown = f"it is not known whether pull request #{number} merged"
        return Answer(False, f"gh did not answer within {MERGE_TIMEOUT} seconds, so {unknown}: look at it before trying again.")
    except OSError as e:
        return Answer(False, f"Not merged. gh could not be started: {e.strerror or e}")
    said = printed.strip()[:SAID_CAP]
    return Answer(True, said or f"Merged pull request #{number}") if status == 0 else Answer(False, f"Not merged. gh said: {said or 'nothing'}")
