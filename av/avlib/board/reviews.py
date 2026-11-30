"""The review feature's rule for the board's `LABELS` (`board/state.py`): the In review label while a
review of the task runs and after one failed. `ACTIONS` holds the action entries the feature adds;
there are none yet: act has no review verb, so the board offers no Request review. A rule module
imports no `state`: `state` lists it. It imports no other board module.
"""

from __future__ import annotations

# What the key acp holds a task's reviewer under ends with (`<bead>:review`): a bead id holds no colon.
REVIEW = ":review"

# The action entries the feature adds, as `board/state.py`'s ACTIONS has them: a button word and the
# sentence beside it. They join the board's table when `state` loads; there are none yet.
ACTIONS: dict[str, tuple[str, str]] = {}


def label(i: dict, data: dict, name: str) -> str:
    """The review words of a task's chip: "reviewing" while its review runs, and the cause it failed
    with after one. The built-in labels of the task's own agent have already had their say, so what it
    waits on comes first."""
    if name != "in_review":
        return ""
    found = data["reviews"].get(i["id"])
    if not found:
        return ""
    if found.get("status") == "failed":
        return "In review, review failed" + (f": {found['cause']}" if found.get("cause") else "")
    return "In review, reviewing"

