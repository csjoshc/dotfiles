"""The plan feature's rules for the board's `LABELS` and `OFFERS` (`board/state.py`): a task a /todo
drive runs says Working by the drive's agent (`label`); a plan's epic offers the one Start of its
plan, which runs the drive, unless a drive runs it outside the board, and the epic says so; a child
of a plan is moved by the drive, and any other task with live children by them, so neither is
started itself (`offers`); a ticket the plan cancelled is Cancelled with its reason, and offers no
Reopen (`plan_cancelled`); and `plan_of` names the plan a bead is the epic of. `ACTIONS` holds the
action entries the feature adds; there are none yet. A rule module imports no `state`: `state` lists
it. It imports no other board module.
"""

from __future__ import annotations

from pathlib import Path

from avlib import runs, sweep

# The action entries the feature adds, as `board/state.py`'s ACTIONS has them: a button word and the
# sentence beside it. They join the board's table when `state` loads; there are none yet.
ACTIONS: dict[str, tuple[str, str]] = {}
# Where a project keeps its /todo plans, from its root.
PLANS = (".agent-local", "plan")
# The close reasons /todo writes on a ticket's bead: one the plan cancelled, and a spike it answered.
# The other copy is in skills/todo/scripts/todo.py; av imports nothing from the skills folder.
PLAN_CANCEL = "Cancelled by the plan: "
SPIKE_ANSWERED = "Spike answered: "


def plan_cancelled(i: dict) -> bool:
    """Whether the bead is closed with the reason a plan that cancelled its ticket writes."""
    return (i.get("close_reason") or "").startswith(PLAN_CANCEL)


def label(i: dict, data: dict, name: str) -> str:
    """The plan words of a task's chip, or nothing when it has none: a task a /todo drive holds
    (`DRIVER`) is Working by the drive's agent, which the run record names - harness and session;
    a Ready epic of a plan a drive runs outside the board (`_driven_outside`) says that; a ticket the
    plan cancelled says why, and a spike it answered says the answer."""
    reason = i.get("close_reason") or ""
    if name == "cancelled" and reason.startswith(PLAN_CANCEL):
        return f"Cancelled: {reason.removeprefix(PLAN_CANCEL)}"
    if name == "done" and reason.startswith(SPIKE_ANSWERED):
        return f"Answered: {reason.removeprefix(SPIKE_ANSWERED)}"
    if name == "ready" and _driven_outside(i, data):
        return "Ready: a /todo drive runs it outside the board"
    held = data["runs"].get(i["id"]) or {}
    if name != "working" or held.get(runs.DRIVER) != runs.TODO_DRIVE:
        return ""
    run = runs.read(i)
    agent = "" if run is None or not run.session else f"{run.harness} {run.session[:8]}".strip()
    return f"Working: /todo drive ({agent})" if agent else "Working: /todo drive"


def offers(i: dict, data: dict, name: str, so_far: tuple[str, ...]) -> tuple[str, ...]:
    """The actions a task is offered: nothing for a child of a plan, which the drive moves in every
    state. A Ready epic of a plan keeps its start, which runs the plan's drive, with live tickets
    under it or none, unless a drive runs the plan outside the board. Any other task with live
    children offers no start: it is moved by its children, never started itself. The built-in answer
    for Ready is a start and then Cancel, so the first is dropped. A ticket its plan cancelled
    offers no Reopen either: the plan's next status would close it again."""
    if _child_of_plan(i, data) or plan_cancelled(i):
        return ()
    if name != "ready":
        return so_far
    held = _driven_outside(i, data) if plan_of(i, data) else _has_live_child(i, data)
    return so_far[1:] if held else so_far


def _driven_outside(i: dict, data: dict) -> bool:
    """Whether a drive nobody started from the board runs the plan `i` is the epic of, asked of a
    Ready epic, which the board has not started: a ticket under it is in progress."""
    if not plan_of(i, data):
        return False
    working = {x["id"] for x in data["issues"] if x.get("status") == "in_progress"}
    return any(parent == i["id"] and child in working for child, parent in data["parents"].items())


def _has_live_child(i: dict, data: dict) -> bool:
    """Whether the task is a plan: a live issue names it as parent."""
    live = {x["id"] for x in data["issues"] if x.get("status") in sweep.LIVE}
    return any(parent == i["id"] and child in live for child, parent in data["parents"].items())


def _child_of_plan(i: dict, data: dict) -> bool:
    """Whether the task is a child of a plan: its parent is a plan's epic (`plan_of`)."""
    parent = data["parents"].get(i["id"])
    if not parent:
        return False
    epic = next((x for x in data["issues"] if x["id"] == parent), None)
    return epic is not None and bool(plan_of(epic, data))


def plan_path(i: dict) -> tuple[str, ...]:
    """The parts of the path a bead names a plan by: the `spec_id` of an epic, when it is written as a
    path under the project's plan directory (`PLANS`). None for any other bead."""
    parts = Path(i.get("spec_id") or "").parts
    return parts if i.get("issue_type") == "epic" and len(parts) > 2 and parts[:2] == PLANS else ()


def plan_of(i: dict, data: dict) -> str:
    """The plan a bead is the epic of, or nothing when it is none: an epic's `spec_id` names its DAG,
    a path under `.agent-local/plan/` the project holds (`data["specs"]`). A path with `..` in it
    leaves that directory, and names no plan."""
    parts = plan_path(i)
    return i["spec_id"] if parts and ".." not in parts and i["spec_id"] in data["specs"] else ""
