"""What on the board needs attention, and the `bd` call that fixes it.

A finding is {bead, rule, what, command}: the bead it is about ("" when it is about the tracker as a
whole), the rule that found it, one sentence saying what is wrong, and the command to run ("" when
the fix needs a decision). `findings` reports and runs nothing: the board shows the command to copy,
and `av board sweep` prints it. `apply` runs the two fixes that follow from facts, through the runner
it is given; nothing here starts a process.

Old closed beads are handed over in two steps, each one bd call: an export of the tracker first, and
the prune only once an export holds every bead of that age as the tracker has it. A prune deletes for
good, so the board never hands one over for a bead no archive holds; `bd import <file>` brings one back.
"""

from __future__ import annotations

import shlex
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

# The statuses of a bead that is not finished: deferred is set aside, and bd brings it back with
# `bd undefer` (or itself, once an --until snooze passes), so it is live, not done.
LIVE = ("open", "in_progress", "deferred")
STALE = timedelta(days=2)  # a claim with no update for this long may be dead
OLD = timedelta(days=90)  # closed this long ago, a bead is only weight in the export
# `bd prune` deletes for good, and only with --force; without it the same call is a preview.
PRUNE = f"bd prune --older-than {OLD.days}d --force"
# The same choice with nothing deleted, answered as JSON: how many beads PRUNE would take. That is not
# every bead of that age: bd keeps a closed bead that the text of a live one names.
PREVIEW = ("prune", "--older-than", f"{OLD.days}d", "--dry-run", "--json")
# The rules whose fix needs no one's decision: the pull merged, or the claim went quiet. A finished
# parent may get more children, a missing ticket has no one fix, and a prune deletes for good.
APPLIED = ("merged", "stale-claim")


def _age(stamp: str | None, now: datetime) -> timedelta | None:
    """How long ago bd's timestamp was, or None when it is missing or not a time."""
    try:
        then = datetime.fromisoformat(stamp or "")
    except ValueError:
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

    status = {i["id"]: i.get("status") for i in data["issues"]}
    children: dict[str, list[str]] = {}
    for child, parent in data["parents"].items():
        children.setdefault(parent, []).append(child)
    for i in data["issues"]:
        bead, live = i["id"], i.get("status") in LIVE
        pull = data["pulls"].get(bead)
        if live and pull and pull["state"] == "merged":
            number = pull["number"]
            held_by = in_the_way(bead, data)
            if held_by:
                # Merged with work still open under or before it: closing is a decision, not one call.
                find(bead, "merged", f"PR #{number} is merged, and {', '.join(held_by)} still keeps the task open.")
            else:
                find(bead, "merged", f"PR #{number} is merged and the task is not closed.", f'bd close {bead} --reason "PR #{number} merged"')
        quiet = _age(i.get("updated_at"), now)
        # A live lease means a worker still heartbeats: quiet is not abandoned then, and reclaim could
        # not act on it. A claim whose export carries no lease (old tracker, hand-set status) is dead.
        dead = _age(i.get("lease_expires_at"), now)
        if i.get("status") == "in_progress" and quiet is not None and quiet >= STALE and (dead is None or dead >= timedelta(0)):
            find(bead, "stale-claim", f"Claimed, with no update for {quiet.days} days.", f"bd reclaim --id {bead}")
        kids = children.get(bead, [])
        if live and kids and not any(status[k] in LIVE for k in kids):
            count = "Its one child is" if len(kids) == 1 else f"All {len(kids)} of its children are"
            find(bead, "parent-done", f"{count} closed and the task is not.", f'bd close {bead} --reason "all children closed"')
        spec = i.get("spec_id") or ""
        # Live beads only: a closed one whose ticket left with its worktree is nothing to act on.
        if live and spec.endswith(".md") and spec not in data["specs"]:
            find(bead, "missing-ticket", f"Its ticket, {spec}, names no file in the project.")
    if old := _old_closed(data, now):
        find("", "old-closed", *old)
    return out


def apply(found: list[dict], run: Callable[[list[str]], bool]) -> list[dict]:
    """Run the fix of each `merged` and `stale-claim` finding that has a command; the ones bd accepted.
    `run` takes the call as argv and says whether bd did it. A refused fix stays a finding."""
    applied = []
    for f in found:
        if f["rule"] not in APPLIED or not f["command"] or not run(shlex.split(f["command"])):
            continue
        if f["rule"] == "stale-claim":
            # After the release, never before: a note moves the bead's update time, so one written
            # ahead of a refused release would hide the quiet claim from the next sweep.
            run(["bd", "note", f["bead"], f"Released by the board: no update for {STALE.days} days."])
        applied.append(f)
    return applied
