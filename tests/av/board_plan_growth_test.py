"""`av board`: what the board says of a ticket a /todo plan closed. A ticket the plan cancelled is
Cancelled with the plan's reason and offers no Reopen, since the plan's next status would close it
again; a spike the plan answered is Done with its answer; any other close stays plain Done. Pure."""


from pathlib import Path

import pytest
from avlib import views
from avlib.board import plans, state
from board_support import _issue, _shape

pytestmark = pytest.mark.pure

_DAG = ".agent-local/plan/x/task-sequence.md"


def _closed(reason: str, **kw) -> dict:
    return _issue("p-2", status="closed", close_reason=reason, **kw)


def _said(task: dict, data: dict) -> tuple[str, str]:
    name = state.task_state(task, data)
    return name, state.label(task, data, name)


def test_a_ticket_its_plan_cancelled_is_cancelled_with_the_reason():
    data = _shape([_closed("Cancelled by the plan: covered by another ticket")])
    [task] = data["issues"]
    assert _said(task, data) == ("cancelled", "Cancelled: covered by another ticket")
    # The board's JSON carries the same state and words, in the Done column.
    view = views.task_view(task, data, "r")
    assert (view["state"], view["label"]) == ("cancelled", "Cancelled: covered by another ticket")


def test_an_answered_spike_says_its_answer():
    data = _shape([_closed("Spike answered: use the queue")])
    [task] = data["issues"]
    assert _said(task, data) == ("done", "Answered: use the queue")



def test_a_landed_ticket_is_still_done():
    data = _shape([_closed("landed abc1234 on a-branch")])
    [task] = data["issues"]
    assert _said(task, data) == ("done", "Done")



def test_a_task_cancelled_from_the_board_keeps_its_reopen():
    data = _shape([_closed(state.CANCEL_REASON)])
    [task] = data["issues"]
    assert _said(task, data) == ("cancelled", "Cancelled")
    assert state.actions(task, data) == ("reopen",)



def test_a_ticket_its_plan_cancelled_offers_no_reopen():
    reason = "Cancelled by the plan: dropped"
    # Under no plan.
    data = _shape([_closed(reason)])
    [task] = data["issues"]
    assert state.actions(task, data) == ()
    # Under a plan's epic.
    epic = _issue("p-1", issue_type="epic", spec_id=_DAG)
    data = _shape([epic, _closed(reason, deps=[("p-1", "parent-child")])])
    data["specs"] = {_DAG: Path("/held")}
    task = next(i for i in data["issues"] if i["id"] == "p-2")
    assert state.actions(task, data) == ()



def test_the_reasons_are_the_ones_todo_writes():
    # One copy in lib/ serves both: the board's plans and /todo's sync each import it from there.
    # link-ok: this test holds the board's re-export to that one copy.
    import plan_reasons

    assert (plans.PLAN_CANCEL, plans.SPIKE_ANSWERED) == (plan_reasons.PLAN_CANCEL, plan_reasons.SPIKE_ANSWERED)

