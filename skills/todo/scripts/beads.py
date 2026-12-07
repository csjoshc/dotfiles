"""The beads a /todo drive leaves behind: one function per step, each saying whether it happened.

The only place /todo builds a `bd` call. The projection is one-way: markdown tickets stay the record
of a drive, and nothing here reads a bead to learn a ticket's state. `look` reads beads for the other
question only: which of them a step did not reach. A step that did not happen is an answer, never an
exception, so a drive goes on without its beads when `bd` is missing or refuses.

Every step takes its runner first: the arguments after `bd` in, (True, what bd printed) or
(False, why not) out. `runner` is the real one; fake_beads.py is a tracker in memory that is one too.
The module reads no clock: the caller passes the project, the time and every text.
Calls checked against bd 1.3.4; test_beads.py runs them on the installed `bd`.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Runner = Callable[[list[str]], tuple[bool, str]]

TIMEOUT = 15
# The metadata key a touch writes its time to.
TOUCHED = "todo_touched"
PR_HEAD = "todo_pr_head"
# lib/ beside skills/ holds the run record's names the board reads back; skills/ may not import av.
_LIB = str(Path(__file__).resolve().parents[3] / "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)
import run_record  # noqa: E402  # link-ok: /todo and the board share one copy of the run record's names

RUN_KEYS = run_record.RUN_KEYS
DRIVER = run_record.DRIVER
TODO_DRIVE = run_record.TODO_DRIVE
# What `bd create --silent` prints: the tracker's prefix, a hash or number, and one `.n` per parent above.
BEAD_ID = re.compile(r"[A-Za-z0-9_]+(-[A-Za-z0-9]+)+(\.\d+)*")


@dataclass(frozen=True)
class Step:
    happened: bool
    bead: str = ""  # the bead the step made, found or changed
    reason: str = ""  # why it did not happen, in one line: bd's own words where it gave any


@dataclass(frozen=True)
class Seen:
    happened: bool
    beads: dict[str, dict] = field(default_factory=dict)  # bead id -> what the tracker holds of it
    reason: str = ""


def runner(project: Path) -> Runner:
    """The runner that starts `bd` in `project`."""

    def run(args: list[str]) -> tuple[bool, str]:
        try:
            out = subprocess.run(["bd", *args], cwd=project, capture_output=True, text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            return False, f"bd gave no answer in {TIMEOUT} s"
        except OSError as err:
            return False, f"bd did not start: {err}"
        except UnicodeDecodeError:
            return False, "bd's answer was not text"
        if out.returncode:
            said = [line.strip() for line in (out.stderr + out.stdout).splitlines() if line.strip()]
            return False, said[0] if said else f"bd exited {out.returncode}"
        return True, out.stdout

    return run


def epic(run: Runner, dag: str, title: str) -> Step:
    """The plan's epic bead, the one whose `spec_id` is the DAG path: found, or made when there is none."""
    ok, text = run(["list", "--spec", dag, "--all", "--json"])  # --all: a closed epic is still the plan's
    if not ok:
        return Step(False, reason=text)
    try:
        # --spec matches by prefix, so it also returns the epic of a plan whose path starts with this one.
        found = [b["id"] for b in json.loads(text) if b["spec_id"] == dag and b["issue_type"] == "epic"]
    except (ValueError, TypeError, KeyError):
        # No epic is made on an answer that cannot be read: the plan may have one, and would get a second.
        return Step(False, reason="bd list printed no list of beads")
    if found:
        return Step(True, found[0])
    return _made(run(["create", title, "-t", "epic", "--spec-id", dag, "--silent"]))


def ticket(run: Runner, epic_bead: str, ticket_file: str, title: str) -> Step:
    """A new bead under the epic that names the ticket file as its `spec_id`."""
    return _made(run(["create", title, "--parent", epic_bead, "--spec-id", ticket_file, "--silent"]))


def look(run: Runner, ids: list[str]) -> Seen:
    """What the tracker holds of these beads, in one read: each one's status, notes, parent and the
    pull request it tracks, closed ones included. An id the tracker does not hold is left out, and no
    id is no call. --limit 0: bd lists 50 unless told, and a plan can have more tickets."""
    if not ids:
        return Seen(True)
    ok, text = run(["list", "--id", ",".join(ids), "--all", "--limit", "0", "--json"])
    if not ok:
        return Seen(False, reason=text)
    try:
        return Seen(True, {row["id"]: row for row in json.loads(text) if row["status"]})
    except (ValueError, TypeError, KeyError):
        return Seen(False, reason="bd list printed no list of beads")


def children(run: Runner, epic: str) -> Seen:
    """The beads under the plan's epic, closed ones included: each one's title, type, status, spec,
    metadata and links. --limit 0 as in look: a plan can have more tickets than bd lists."""
    ok, text = run(["list", "--parent", epic, "--all", "--limit", "0", "--json"])
    if not ok:
        return Seen(False, reason=text)
    try:
        return Seen(True, {row["id"]: row for row in json.loads(text) if row["status"]})
    except (ValueError, TypeError, KeyError):
        return Seen(False, reason="bd list printed no list of beads")


def depend(run: Runner, bead: str, on: str) -> Step:
    """`bead` waits on `on`: the `blocks` edge the board reads. bd answers the same way for an edge
    that already exists, so the step is idempotent."""
    return _did(bead, run(["dep", "add", bead, on]))


def claim(run: Runner, bead: str) -> Step:
    return _did(bead, run(["update", bead, "--claim"]))


def note(run: Runner, bead: str, text: str) -> Step:
    return _did(bead, run(["note", bead, text]))


def release(run: Runner, bead: str) -> Step:
    return _did(bead, run(["unclaim", bead]))


# The refusal bd 1.3.4 prints for a close of a bead that an open bead still blocks: the one
# refusal a second ask with --force answers. Any other refusal (open children, a locked
# tracker) stands as printed.
BLOCKED_CLOSE = re.compile(r"cannot close blocked issue: .+ is blocked by \[")


def close(run: Runner, bead: str, reason: str, *, force_blocked: bool = True) -> Step:
    did = _did(bead, run(["close", bead, "--reason", reason]))
    if force_blocked and not did.happened and BLOCKED_CLOSE.search(did.reason):
        did = _did(bead, run(["close", bead, "--reason", reason, "--force"]))
    return did


def reopen(run: Runner, bead: str) -> Step:
    """Open again a bead that was closed; one that is open stays so, and the step happened."""
    return _did(bead, run(["reopen", bead]))


def link(run: Runner, bead: str, pull: int, checkpoint: str = "") -> Step:
    """Link the pull and its local head checkpoint in the same update."""
    ref = f"gh-{pull}"
    metadata = ["--set-metadata", f"{PR_HEAD}={ref}:{checkpoint}"] if checkpoint else []
    return _did(bead, run(["update", bead, "--external-ref", ref, *metadata]))


def retitle(run: Runner, bead: str, title: str) -> Step:
    return _did(bead, run(["update", bead, "--title", title]))


def retype(run: Runner, bead: str, kind: str) -> Step:
    return _did(bead, run(["update", bead, "--type", kind]))


def undepend(run: Runner, bead: str, on: str) -> Step:
    """Drop the `blocks` edge from `bead` to `on`; bd answers a missing edge the same way, so the
    step is idempotent like `depend`."""
    return _did(bead, run(["dep", "remove", bead, on]))


def mark(run: Runner, bead: str, pairs: list[tuple[str, str]]) -> Step:
    """Each key=value pair of bead metadata in one update, one --set-metadata per pair."""
    args = [part for key, value in pairs for part in ("--set-metadata", f"{key}={value}")]
    return _did(bead, run(["update", bead, *args]))


def touch(run: Runner, bead: str, at: str) -> Step:
    """Renew the holder's node-local lease and publish the touch time for the board."""
    renewed = _did(bead, run(["heartbeat", bead]))
    if not renewed.happened:
        return renewed
    return _did(bead, run(["update", bead, "--set-metadata", f"{TOUCHED}={at}"]))


def run_pairs(worktree: str, branch: str, base: str, harness: str, session: str) -> list[tuple[str, str]]:
    """A run's key=value pairs, in the record's order: worktree, branch and the branch the work was
    cut from; the harness and its session only when the caller knows them (a status run outside an
    agent session writes the run without them); and `av_driver=todo`, which names the drive the
    bead's holder on the board."""
    pairs = [pair for pair in zip(RUN_KEYS, (worktree, branch, base, harness, session), strict=True) if pair[1]]
    return [*pairs, (DRIVER, TODO_DRIVE)]


def record_run(run: Runner, bead: str, worktree: str, branch: str, base: str, harness: str, session: str) -> Step:
    """The one record of who holds this ticket: the worktree and branch its builder works in, the
    feature branch they were cut from, and the drive's session when its environment names one. A key
    at a time beside what others keep on the bead (todo_touched), never --metadata, which would wipe
    them. The record stays when the bead is let go: the board reads it only of a bead in progress."""
    return mark(run, bead, run_pairs(worktree, branch, base, harness, session))


def record_differs(held: dict | None, worktree: str, branch: str, base: str, harness: str, session: str) -> bool:
    """Whether the bead `look` read (`held`, its row or None when the tracker holds none) disagrees
    with this run: a pair record_run would write that the bead's metadata does not hold as written.
    A harness or session unknown here is never a disagreement: a status outside an agent's session
    cannot say who holds the bead, so it leaves the record's word on it."""
    meta = held.get("metadata") if isinstance(held, dict) else {}
    kept = {key: _meta_text(value) for key, value in meta.items()} if isinstance(meta, dict) else {}
    return any(kept.get(key) != value for key, value in run_pairs(worktree, branch, base, harness, session))


def _meta_text(value: Any) -> str:
    """A metadata value as the text it was written as: bd types a value that reads as a JSON scalar
    as one (a session id of digits comes back a number), so the comparison takes it back to text."""
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value)


def _did(bead: str, answer: tuple[bool, str]) -> Step:
    ok, text = answer
    return Step(True, bead) if ok else Step(False, reason=text)


def _made(answer: tuple[bool, str]) -> Step:
    """One create call sets the spec with the bead: a bead made without its spec could not be found again."""
    ok, text = answer
    if not ok:
        return Step(False, reason=text)
    if not BEAD_ID.fullmatch(text.strip()):
        return Step(False, reason=f"bd create printed no bead id: {text.strip()[:80]!r}")
    return Step(True, text.strip())
