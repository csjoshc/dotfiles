"""The sync hook: what the tracker still owes the plan after status settles each ticket's bead.

todo.py's settle_beads loads this file by path and calls settle() once, handed the helper module, the
plan's facts, the tracker's runner and what its one look read. Nothing here is imported from todo.
A stub until its ticket fills it in: nothing is owed yet.
"""

from typing import Any


def settle(helper: Any, facts: Any, run: Any, seen: Any) -> None:
    pass
