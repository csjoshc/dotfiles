"""What the av server writes: the one `bd` call each step button of a board runs.

Every write the server makes goes through this module, and server.py only routes and checks who
asks. A call is built here from a verb of the table and a bead id the project's tracker holds, and
from nothing else: no text a page wrote is ever part of one. Each call is undone by its opposite
(claim by unclaim, close by reopen), which is why one press runs it with no confirmation.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avlib import board

TIMEOUT = 15  # seconds bd is given
SAID_CAP = 500  # characters of bd's answer that reach the page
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
    """Nothing ran: the verb is not in the table, or the tracker holds no such bead."""


@dataclass(frozen=True)
class Answer:
    done: bool  # whether bd did it
    said: str  # what bd printed, or why it gave no answer


def _bd(project: Path, argv: list[str]) -> tuple[int, str]:
    """Run one call in the project: bd's exit status and what it printed, its errors when it refused.
    Tests replace this, as they replace board._bd. It raises what subprocess does; `step` answers that."""
    out = subprocess.run(argv, cwd=project, capture_output=True, text=True, timeout=TIMEOUT)
    return out.returncode, out.stdout if out.returncode == 0 else out.stderr or out.stdout


def _held(project: Path) -> set[str]:
    """The ids of the project's beads, from the tracker's export, read as the board reads it."""
    exported = board._bd(project, "export")
    try:
        rows = [json.loads(line) for line in (exported or "").splitlines() if line.strip()]
        return {row["id"] for row in rows if row.get("_type", "issue") == "issue"}
    except (ValueError, TypeError, KeyError, AttributeError):
        return set()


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
