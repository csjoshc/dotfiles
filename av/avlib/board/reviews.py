"""The review feature's rules for the board's `LABELS` and `OFFERS` (`board/state.py`): none speaks
yet (`label` answers nothing, `offers` answers what it was given), and `ACTIONS` holds the action
entries the feature adds; there are none yet. A rule module imports no `state`: `state` lists it.
It imports no other board module.
"""

from __future__ import annotations

# The action entries the feature adds, as `board/state.py`'s ACTIONS has them: a button word and the
# sentence beside it. They join the board's table when `state` loads; there are none yet.
ACTIONS: dict[str, tuple[str, str]] = {}


def label(i: dict, data: dict, name: str) -> str:
    """The review words of a task's chip: no review label rule speaks yet."""
    return ""


def offers(i: dict, data: dict, name: str, so_far: tuple[str, ...]) -> tuple[str, ...]:
    """The actions a task is offered, unchanged: no review offer rule speaks yet."""
    return so_far
