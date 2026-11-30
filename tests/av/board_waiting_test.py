"""What a waiting task's chip and card line say it waits on: the first live blocker by its whole id, and
how many more there are. An id cut to what follows the board's shared prefix ("north-2" read "2") is a
number to whoever reads it, and the chip then said "Waiting on 2" beside one prerequisite. Pure."""

import pytest
from avlib import board, views
from board_support import _issue, _shape

pytestmark = pytest.mark.pure


def _waiting(*blockers: tuple[str, str]) -> tuple[dict, dict]:
    """A task `north-9` that each of `blockers` (id, status) blocks, on a board of one prefix."""
    deps = [(bead, "blocks") for bead, _ in blockers]
    data = _shape([*(_issue(bead, status=status) for bead, status in blockers), _issue("north-9", deps=deps)])
    return data["by_id"]["north-9"], data


def test_one_blocker_is_named_by_its_whole_id():
    task, data = _waiting(("north-2", "open"))
    assert board.label(task, data, "waiting") == "Waiting on north-2"
    assert views.task_view(task, data, "north")["line"] == "Waiting on north-2"


def test_more_blockers_are_counted_after_the_first():
    task, data = _waiting(("north-2", "open"), ("north-3", "in_progress"), ("north-4", "open"))
    assert board.label(task, data, "waiting") == "Waiting on north-2 +2"
    assert views.task_view(task, data, "north")["line"] == "Waiting on north-2 +2"


def test_a_closed_prerequisite_blocks_nothing_and_is_not_counted():
    task, data = _waiting(("north-1", "closed"), ("north-2", "open"))
    assert board.label(task, data, "waiting") == "Waiting on north-2"
    # The drawer's Needs and the selection bar read every prerequisite: the closed one is among them.
    assert views.task_view(task, data, "north")["needs"] == ["north/north-1", "north/north-2"]
