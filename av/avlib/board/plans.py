"""The plan feature's rules for the board's `LABELS` and `OFFERS` (`board/state.py`): a task a /todo
drive runs says Working by the drive's agent (`label`), a task with live children is a plan and a
child of a plan is moved by the drive, so neither is started itself (`offers`), and `plan_of` names
the plan a bead is the epic of. `ACTIONS` holds the action entries the feature adds; there are none
yet. A rule module imports no `state`: `state` lists it. It imports no other board module.
"""

from __future__ import annotations

from pathlib import Path

from avlib import runs, sweep

# The action entries the feature adds, as `board/state.py`'s ACTIONS has them: a button word and the
# sentence beside it. They join the board's table when `state` loads; there are none yet.
ACTIONS: dict[str, tuple[str, str]] = {}


def label(i: dict, data: dict, name: str) -> str:
    """The plan words of a task's chip, or nothing when it has none: a task a /todo drive holds
    (`DRIVER`) is Working by the drive's agent, which the run record names - harness and session."""
    held = data["runs"].get(i["id"]) or {}
    if name != "working" or held.get(runs.DRIVER) != runs.TODO_DRIVE:
        return ""
    run = runs.read(i)
    agent = "" if run is None or not run.session else f"{run.harness} {run.session[:8]}".strip()
    return f"Working: /todo drive ({agent})" if agent else "Working: /todo drive"


def offers(i: dict, data: dict, name: str, so_far: tuple[str, ...]) -> tuple[str, ...]:
    """The actions a task is offered: nothing for a child of a plan, which the drive moves in every
    state; and, of a task with live children, no start: a plan is moved by its children, never started
    itself. The built-in answer for Ready is a start and then Cancel, so the first is dropped."""
    if _child_of_plan(i, data):
        return ()
    if name != "ready" or not _has_live_child(i, data):
        return so_far
    return so_far[1:]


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


def plan_of(i: dict, data: dict) -> str:
    """The plan a bead is the epic of, or nothing when it is none: an epic's `spec_id` names its DAG,
    a path under `.agent-local/plan/` the project holds (`data["specs"]`)."""
    spec = i.get("spec_id") or ""
    parts = Path(spec).parts
    if i.get("issue_type") != "epic" or len(parts) < 3 or parts[:2] != (".agent-local", "plan"):
        return ""
    return spec if spec in data["specs"] else ""
