"""The plan feature's rules for the board's `LABELS` and `OFFERS` (`board/state.py`): a task with
live children is a plan, so it gets no Start of its own (`offers`), and `plan_of` names the plan a
bead is the epic of, a stub until a feature fills it. `ACTIONS` holds the action entries the feature
adds; there are none yet. A rule module imports no `state`: `state` lists it. It imports no other
board module.
"""

from __future__ import annotations

from avlib import sweep

# The action entries the feature adds, as `board/state.py`'s ACTIONS has them: a button word and the
# sentence beside it. They join the board's table when `state` loads; there are none yet.
ACTIONS: dict[str, tuple[str, str]] = {}


def label(i: dict, data: dict, name: str) -> str:
    """The plan words of a task's chip, or nothing when it has none: no plan label rule speaks yet."""
    return ""


def offers(i: dict, data: dict, name: str, so_far: tuple[str, ...]) -> tuple[str, ...]:
    """The actions a task is offered, minus the start of a task with live children: a plan is moved
    by its children, never started itself. The built-in answer for Ready is a start and then Cancel,
    so the first is dropped."""
    if name != "ready" or not _has_live_child(i, data):
        return so_far
    return so_far[1:]


def _has_live_child(i: dict, data: dict) -> bool:
    """Whether the task is a plan: a live issue names it as parent."""
    live = {x["id"] for x in data["issues"] if x.get("status") in sweep.LIVE}
    return any(parent == i["id"] and child in live for child, parent in data["parents"].items())


def plan_of(i: dict, data: dict) -> str:
    """The plan a bead is the epic of, or nothing when it is none: a stub until a feature fills it."""
    return ""
