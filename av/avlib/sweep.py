"""What on the board needs attention, and the `bd` call that fixes it.

A finding is {bead, rule, what, command}: the bead it is about ("" when it is about the tracker as a
whole), the rule that found it, one sentence saying what is wrong, and the command to run ("" when
the fix needs a decision). `findings` reports and runs nothing: the board shows the command to copy,
and `av board sweep` prints it. `apply` runs the fixes that follow from facts, through the runner
it is given, and `note_released` says on a bead that the board let it go; nothing here starts a process.

Old closed beads are handed over in two steps, each one bd call: an export of the tracker first, and
the prune only once an export holds every bead of that age as the tracker has it. A prune deletes for
good, so the board never hands one over for a bead no archive holds; `bd import <file>` brings one back.
"""

from __future__ import annotations

import shlex
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from avlib import runs

# The statuses of a bead that is not finished: deferred is set aside, and bd brings it back with
# `bd undefer` (or itself, once an --until snooze passes), so it is live, not done.
LIVE = ("open", "in_progress", "deferred")
STALE = timedelta(days=2)  # a claim with no update for this long may be dead
# How long `bd reclaim` lets a dead lease be before it takes the claim (its --older-than default): a
# reclaim asked for sooner answers 0 and releases nothing.
GRACE = timedelta(minutes=10)
OLD = timedelta(days=90)  # closed this long ago, a bead is only weight in the export
# `bd prune` deletes for good, and only with --force; without it the same call is a preview.
PRUNE = f"bd prune --older-than {OLD.days}d --force"
# The same choice with nothing deleted, answered as JSON: how many beads PRUNE would take. That is not
# every bead of that age: bd keeps a closed bead that the text of a live one names.
PREVIEW = ("prune", "--older-than", f"{OLD.days}d", "--dry-run", "--json")
# The rules whose fix needs no one's decision: the pull merged, the ticket landed, or the claim went
# quiet. A finished parent may get more children, a pull closed unmerged may have moved to another, a
# missing ticket has no one fix, and a prune deletes for good.
APPLIED = ("merged", "landed", "stale-claim")


def _age(stamp: str | None, now: datetime) -> timedelta | None:
    """How long ago bd's timestamp was, or None when it is missing or not a time."""
    try:
        then = datetime.fromisoformat(stamp or "")
    except (ValueError, TypeError):
        return None
    return now - (then if then.tzinfo else then.replace(tzinfo=UTC))


def aged(issues: list[dict], now: datetime) -> list[dict]:
    """The beads closed `OLD` ago or more: the ones PRUNE chooses from."""
    shut = ((i, _age(i.get("closed_at"), now)) for i in issues if i.get("status") not in LIVE)
    return [i for i, age in shut if age is not None and age >= OLD]


def in_the_way(bead: str, data: dict) -> list[str]:
    """What keeps bd from closing this bead: its live blockers, then its live children. bd refuses
    `bd close` while either is there (without --force), so no close is handed over until they are gone."""
    live = {i["id"] for i in data["issues"] if i.get("status") in LIVE}
    children = sorted(child for child, parent in data["parents"].items() if parent == bead and child in live)
    return [*data["blocked"].get(bead, []), *children]


def _close(bead: str, data: dict, said: str, reason: str) -> tuple[str, str]:
    """(what is wrong, the close) for a live task whose work is in; `said` and `reason` say how that is
    known. With work still open under or before it bd would refuse the close, so none is handed over
    then: closing is a decision, not one call."""
    held_by = in_the_way(bead, data)
    if held_by:
        return f"{said}, and {', '.join(held_by)} still keeps the task open.", ""
    return f"{said} and the task is not closed.", f'bd close {bead} --reason "{reason}"'


def _closing(i: dict, data: dict) -> tuple[str, str, str] | None:
    """(rule, what is wrong, the close) for a live task whose work is in, else None: its pull request
    merged, or its ticket says what landed, when the drive that built it says so (board.landed) and
    the close a landing makes did not reach the tracker."""
    bead, pull = i["id"], data["pulls"].get(i["id"])
    if pull and pull["state"] == "merged":
        return ("merged", *_close(bead, data, f"PR #{pull['number']} is merged", f"PR #{pull['number']} merged"))
    landed = data["landed"].get(i.get("spec_id") or "")
    if landed is not None:
        return ("landed", *_close(bead, data, "Its ticket landed", f"landed {landed}".strip()))
    return None


def _closed_pull(bead: str, data: dict) -> tuple[str, str, str] | None:
    """(rule, what is wrong, the close) for a live task whose pull request closed unmerged, else None.
    The close is shown, never applied: the work may have moved to another pull."""
    pull = data["pulls"].get(bead)
    if not pull or pull["state"] != "closed":
        return None
    said = f"PR #{pull['number']} closed unmerged"
    return ("closed-pull", *_close(bead, data, said, said))


def _parent_done(bead: str, data: dict, kids: list[str], live: set[str]) -> tuple[str, str, str] | None:
    """(rule, what is wrong, the close) for a live parent whose children are all closed, else None."""
    pull = data["pulls"].get(bead)
    # A parent whose pull request is open waits for the merge, and the merge closes it: `todo.py link`
    # opens a plan's epic again for that.
    if not kids or (pull and pull["state"] in ("open", "draft")) or any(k in live for k in kids):
        return None
    count = "Its one child is" if len(kids) == 1 else f"All {len(kids)} of its children are"
    return ("parent-done", f"{count} closed and the task is not.", f'bd close {bead} --reason "all children closed"')


def _missing_ticket(i: dict, data: dict) -> tuple[str, str, str] | None:
    """(rule, what is wrong, no command) for a `spec_id` naming a `.md` file the project lacks, else None."""
    spec = i.get("spec_id") or ""
    if spec.endswith(".md") and spec not in data["specs"]:
        return ("missing-ticket", f"Its ticket, {spec}, names no file in the project.", "")
    return None


def _stale(i: dict, now: datetime) -> tuple[str, str, str] | None:
    """(rule, what is wrong, the call that lets it go) for a task in progress with no update for `STALE`,
    else None. A claim carries bd's lease, and `bd reclaim` is its reaper, whoever holds the claim: a lease
    that is live means a worker still heartbeats, and one dead for less than `GRACE` is one the reaper
    would leave, so neither is a finding yet. A task with no lease (its status set by hand, an old
    tracker) has no reaper: its status and assignee are set back, which bd takes from another actor
    only with --force. A lease whose time cannot be read is a lease still, and is left alone."""
    quiet = _age(i.get("updated_at"), now)
    if i.get("status") != "in_progress" or quiet is None or quiet < STALE:
        return None
    what = f"Claimed, with no update for {quiet.days} days."
    if not i.get("lease_expires_at"):
        return "stale-claim", what, f'bd update {i["id"]} --status open --assignee "" --force'
    dead = _age(i["lease_expires_at"], now)
    return ("stale-claim", what, f"bd reclaim --id {i['id']}") if dead is not None and dead >= GRACE else None


def _reattach(i: dict, data: dict) -> tuple[str, str, str] | None:
    """(rule, what is wrong, no command) for a task whose reattach after a handover failed, else None.
    The reason is what the leaving server kept, so it survives the restart that lost the agent; a
    Resume or Try again continues the task and clears it."""
    reason = " ".join(str((data["runs"].get(i["id"]) or {}).get(runs.REATTACH_FAILED) or "").split())
    if not reason:
        return None
    # Only the sentence's own period is added: the reason is the agent's words, dots and all.
    dot = "" if reason.endswith(".") else "."
    return ("reattach-failed", f"Its agent could not be reattached: {reason}{dot}", "")


def _bead(i: dict, data: dict, kids: list[str], live: set[str], now: datetime) -> list[tuple[str, str, str]]:
    """The (rule, what is wrong, command) findings of one live bead, in the order the board lists them."""
    done = _parent_done(i["id"], data, kids, live)
    # A parent with every child closed gets parent-done's one close instead.
    closing = _closing(i, data) or (None if done else _closed_pull(i["id"], data))
    return [found for found in (_reattach(i, data), closing, _stale(i, now), done, _missing_ticket(i, data)) if found]


def _old_closed(data: dict, now: datetime) -> tuple[str, str] | None:
    """(what is wrong, the command) for the old closed beads, or None when a prune would take none. It
    counts `data["prunable"]`, bd's own count of what PRUNE would take, or every bead of that age when
    bd gave none; `data["archive"]` says where an export goes (`path`) and which export holds those
    beads now (`held`, "" for none)."""
    takes = data.get("prunable")
    old = len(aged(data["issues"], now)) if takes is None else takes
    if not old:
        return None
    said = f"{old} task{' was' if old == 1 else 's were'} closed {OLD.days} days ago or more"
    archive = data["archive"]
    if archive["held"]:
        return f"{said}, and {archive['held']} holds a copy of each.", PRUNE
    return f"{said}, and no archive holds them yet.", f"bd export -o {shlex.quote(archive['path'])}"


def findings(data: dict, now: datetime) -> list[dict]:
    """The findings over the board's shaped data, bead by bead in its order, the tracker's own last."""
    out: list[dict] = []

    def find(bead: str, rule: str, what: str, command: str = "") -> None:
        out.append({"bead": bead, "rule": rule, "what": what, "command": command})

    live = {i["id"] for i in data["issues"] if i.get("status") in LIVE}
    children: dict[str, list[str]] = {}
    for child, parent in data["parents"].items():
        children.setdefault(parent, []).append(child)
    for i in data["issues"]:
        bead = i["id"]
        # Live beads only: a closed one whose pull merged or closed, whose ticket landed or left with its
        # worktree, or whose children are all closed is nothing to act on.
        if bead not in live:
            continue
        for found in _bead(i, data, children.get(bead, []), live, now):
            find(bead, *found)
    if old := _old_closed(data, now):
        find("", "old-closed", *old)
    return out


def apply(found: list[dict], run: Callable[[list[str]], bool]) -> list[dict]:
    """Run the fix of each finding of an `APPLIED` rule that has a command; the ones bd accepted.
    `run` takes the call as argv and says whether bd took it. A refused fix stays a finding. Accepted
    is not yet done: bd answers 0 to a reclaim that released nothing (a lease renewed since the tracker
    was read, one another replica granted), which only the tracker read again tells (`note_released`).
    A task whose close bd took is not also let go: its release would run on a closed task, where the
    one for a task with no lease sets the status back to open. A close bd refused leaves the release."""
    applied: list[dict] = []
    closed: set[str] = set()
    for f in found:
        if f["rule"] not in APPLIED or not f["command"] or f["bead"] in closed or not run(shlex.split(f["command"])):
            continue
        applied.append(f)
        if f["rule"] != "stale-claim":
            closed.add(f["bead"])
    return applied


def note_released(applied: list[dict], data: dict, run: Callable[[list[str]], bool]) -> bool:
    """Say on each bead a stale-claim fix let go that the board did it; whether any note was written.
    `applied` is what `apply` returned and `data` the tracker read after it: only a bead that is open
    there was released; one still in progress, closed or gone gets no note. After the release, never
    before: a note moves the bead's update time, so one written for a release that did not happen
    would hide the quiet claim from the next sweep."""
    opened = {i["id"] for i in data["issues"] if i.get("status") == "open"}
    freed = [f["bead"] for f in applied if f["rule"] == "stale-claim" and f["bead"] in opened]
    for bead in freed:
        run(["bd", "note", bead, f"Released by the board: no update for {STALE.days} days."])
    return bool(freed)
