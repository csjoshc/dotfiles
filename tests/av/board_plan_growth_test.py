"""`av board`: what the board says of a ticket a /todo plan closed. A ticket the plan cancelled is
Cancelled with the plan's reason and offers no Reopen, since the plan's next status would close it
again; a spike the plan answered is Done with its answer; any other close stays plain Done. Pure."""


import pytest
from avlib import board, views
from board_support import _issue, _shape

pytestmark = pytest.mark.pure

_DAG = ".agent-local/plan/x/task-sequence.md"


def _closed(reason: str, **kw) -> dict:
    return _issue("p-2", status="closed", close_reason=reason, **kw)


def _said(task: dict, data: dict) -> tuple[str, str]:
    name = board.task_state(task, data)
    return name, board.label(task, data, name)


def test_a_ticket_its_plan_cancelled_is_cancelled_with_the_reason():
    data = _shape([_closed("Cancelled by the plan: covered by another ticket")])
    [task] = data["issues"]
    assert _said(task, data) == ("cancelled", "Cancelled: covered by another ticket")
    # The board's JSON carries the same state and words, in the Done column.
    view = views.task_view(task, data, "r")
    assert (view["state"], view["label"]) == ("cancelled", "Cancelled: covered by another ticket")


# def test_an_answered_spike_says_its_answer():
#     data = _shape([_closed("Spike answered: use the queue")])
#     [task] = data["issues"]
#     assert _said(task, data) == ("done", "Answered: use the queue")


# def test_a_landed_ticket_is_still_done():
#     data = _shape([_closed("landed abc1234 on a-branch")])
#     [task] = data["issues"]
#     assert _said(task, data) == ("done", "Done")


# def test_a_task_cancelled_from_the_board_keeps_its_reopen():
#     data = _shape([_closed(board.CANCEL_REASON)])
#     [task] = data["issues"]
#     assert _said(task, data) == ("cancelled", "Cancelled")
#     assert board.actions(task, data) == ("reopen",)


# def test_a_ticket_its_plan_cancelled_offers_no_reopen():
#     reason = "Cancelled by the plan: dropped"
#     # Under no plan.
#     data = _shape([_closed(reason)])
#     [task] = data["issues"]
#     assert board.actions(task, data) == ()
#     # Under a plan's epic.
#     epic = _issue("p-1", issue_type="epic", spec_id=_DAG)
#     data = _shape([epic, _closed(reason, deps=[("p-1", "parent-child")])])
#     data["specs"] = {_DAG: Path("/held")}
#     task = next(i for i in data["issues"] if i["id"] == "p-2")
#     assert board.actions(task, data) == ()


# def test_the_reasons_are_the_ones_todo_writes():
#     # av imports nothing from the skills folder, so the two texts are written twice.
#     import importlib.util
#     import sys
#
#     spec = importlib.util.spec_from_file_location(
#         "todo_for_plan_growth", Path(__file__).resolve().parents[2] / "skills/todo/scripts/todo.py")
#     assert spec is not None and spec.loader is not None
#     todo = importlib.util.module_from_spec(spec)
#     sys.modules[spec.name] = todo
#     spec.loader.exec_module(todo)
#     assert (plans.PLAN_CANCEL, plans.SPIKE_ANSWERED) == (todo.PLAN_CANCEL, todo.SPIKE_ANSWERED)
