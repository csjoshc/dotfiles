"""landing.step on a ticket its /todo plan cancelled: a Reopen of it is refused with the state named,
and a plan's Reopen opens again only the tickets its Cancel on the board closed."""

import pytest
from act_support import Tracker
from avlib.act import press
from avlib.act.landing import step
from avlib.board import state

PLAN_CANCEL = "Cancelled by the plan: covered by another ticket"


def _plan(tracker: Tracker) -> str:
    """A plan epic, its DAG file written first so the board reads the epic as a plan's."""
    dag = tracker.project / ".agent-local" / "plan" / "p-x" / "task-sequence.md"
    dag.parent.mkdir(parents=True)
    dag.write_text("# the plan\n")
    return tracker.bd.create("the plan", kind="epic", spec_id=".agent-local/plan/p-x/task-sequence.md")


@pytest.mark.pure
def test_a_press_on_a_ticket_its_plan_cancelled_is_refused(tracker: Tracker):
    bead = tracker.bd.create("one ticket")
    assert tracker.bd.run(["bd", "close", bead, "--reason", PLAN_CANCEL]) == 0
    tracker.calls.clear()
    with pytest.raises(press.Refused, match=f"^{bead} is Cancelled now; Reopen is not one of its actions$"):
        step(tracker.project, "reopen", bead)
    assert tracker.bd.beads[bead]["status"] == "closed"


def test_a_plans_reopen_leaves_what_the_plan_cancelled(tracker: Tracker):
    # Not pure: a Reopen forgets the task's run through bd's own process.
    epic = _plan(tracker)
    dropped, cancelled = (tracker.bd.create(title, parent=epic) for title in ("ticket dropped", "ticket cancelled"))
    assert tracker.bd.run(["bd", "close", dropped, "--reason", PLAN_CANCEL]) == 0
    for bead in (cancelled, epic):
        assert tracker.bd.run(["bd", "close", bead, "--reason", state.CANCEL_REASON]) == 0

    back = step(tracker.project, "reopen", epic)

    assert back.done, back.said
    assert [tracker.bd.beads[bead]["status"] for bead in (epic, cancelled, dropped)] == ["open", "open", "closed"]
    assert "Tickets of the plan that were opened again: 1." in back.said

