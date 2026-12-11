"""What a waiting task's chip and card line say it waits on: its first live blocker, plus " +N" for the
others. Same-repo blockers drop the task's own prefix unless the short id is all digits (so "north-2"
is never read "2" as a count); another repo's blocker keeps its full id. Pure."""

import pytest
from avlib import views
from avlib.board import state
from board_support import _issue, _shape

pytestmark = pytest.mark.pure


def _waiting(task_id: str, *blockers: tuple[str, str]) -> tuple[dict, dict]:
    """A task `task_id` that each of `blockers` (id, status) blocks."""
    deps = [(bead, "blocks") for bead, _ in blockers]
    data = _shape([*(_issue(bead, status=status) for bead, status in blockers), _issue(task_id, deps=deps)])
    return data["by_id"][task_id], data


def test_same_repo_non_digit_short_id_drops_the_tasks_prefix():
    task, data = _waiting("dotfiles-900", ("dotfiles-839.6", "open"))
    assert state.label(task, data, "waiting") == "Waiting on 839.6"
    assert views.task_view(task, data, "dotfiles")["line"] == "Waiting on 839.6"


@pytest.mark.slow
def test_multiple_blockers_with_short_first_id_count_the_rest():
    task, data = _waiting("dotfiles-900", ("dotfiles-839.6", "open"), ("other-12", "open"))
    assert state.label(task, data, "waiting") == "Waiting on 839.6 +1"
    assert views.task_view(task, data, "dotfiles")["line"] == "Waiting on 839.6 +1"


@pytest.mark.slow
def test_all_digits_short_id_keeps_its_whole_id():
    task, data = _waiting("north-9", ("north-2", "open"))
    assert state.label(task, data, "waiting") == "Waiting on north-2"
    assert views.task_view(task, data, "north")["line"] == "Waiting on north-2"


@pytest.mark.slow
def test_more_blockers_are_counted_after_an_all_digits_first():
    task, data = _waiting("north-9", ("north-2", "open"), ("north-3", "in_progress"), ("north-4", "open"))
    assert state.label(task, data, "waiting") == "Waiting on north-2 +2"
    assert views.task_view(task, data, "north")["line"] == "Waiting on north-2 +2"


@pytest.mark.slow
def test_other_repo_blocker_keeps_its_full_id():
    task, data = _waiting("dotfiles-900", ("other-12", "open"))
    assert state.label(task, data, "waiting") == "Waiting on other-12"
    assert views.task_view(task, data, "dotfiles")["line"] == "Waiting on other-12"


@pytest.mark.slow
def test_a_closed_prerequisite_blocks_nothing_and_is_not_counted():
    task, data = _waiting("north-9", ("north-1", "closed"), ("north-2", "open"))
    assert state.label(task, data, "waiting") == "Waiting on north-2"
    # The drawer's Needs and the selection bar read every prerequisite: the closed one is among them.
    assert views.task_view(task, data, "north")["needs"] == ["north/north-1", "north/north-2"]
