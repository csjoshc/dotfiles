"""The review feature's rules for the board's `LABELS` and `OFFERS` (`board/state.py`), and the action
entry it adds (`ACTIONS`): `review` ("Request review"), the In review label while a review of the task
runs and after one failed, and the action's offer while none runs. A rule module imports no `state`:
`state` lists it. It imports no other board module.
"""

from __future__ import annotations

# What the key acp holds a task's reviewer under ends with (`<bead>:review`): a bead id holds no colon.
REVIEW = ":review"

# The action entries the feature adds, as `board/state.py`'s ACTIONS has them: a button word and the
# sentence beside it. They join the board's table when `state` loads.
ACTIONS: dict[str, tuple[str, str]] = {
    "review": (
        "Request review",
        "Starts a reviewer agent on the pull request, in a worktree of its own detached at the pull's head. "
        "It posts its findings as review comments; when its turn ends, the task's agent is told to fix them.",
    ),
}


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


def offers(i: dict, data: dict, name: str, so_far: tuple[str, ...]) -> tuple[str, ...]:
    """Request review joins a task In review, right after View changes, while no review of it runs;
    a failed one does not hold the offer back."""
    if name != "in_review":
        return so_far
    found = data["reviews"].get(i["id"])
    if found and found.get("status") != "failed":
        return so_far
    at = so_far.index("diff") + 1 if "diff" in so_far else len(so_far)
    return (*so_far[:at], "review", *so_far[at:])
