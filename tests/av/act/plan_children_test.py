"""landing.step: a press on a child ticket of a /todo plan is refused with the state named, as for any
action a state does not offer. The child belongs to the plan's epic, whose spec is the plan's DAG."""

import pytest
from act_support import URL, Host, Tracker
from avlib.act import press
from avlib.act.landing import step

pytestmark = pytest.mark.pure


def _plan(tracker: Tracker) -> str:
    """A plan epic and the id of one ticket under it: the DAG file its spec names written first, so
    the board reads the epic as a plan's."""
    dag = tracker.project / ".agent-local" / "plan" / "p-x" / "task-sequence.md"
    dag.parent.mkdir(parents=True)
    dag.write_text("# the plan\n")
    return tracker.bd.create("the plan", kind="epic", spec_id=".agent-local/plan/p-x/task-sequence.md")


def test_a_press_on_a_plans_child_is_refused(tracker: Tracker):
    child = tracker.bd.create("one ticket", parent=_plan(tracker))
    with pytest.raises(press.Refused, match=f"^{child} is Ready now; Start is not one of its actions$"):
        step(tracker.project, "start", child)
    assert tracker.calls == []


def test_a_review_press_on_a_plans_child_is_refused(tracker: Tracker, host: Host):
    # The child tracks pull 7, so it is In review - and still the drive's, not the board's: Request
    # review is refused as Start is.
    child = tracker.bd.create("one ticket", parent=_plan(tracker), external_ref="gh-7")
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t"})
    with pytest.raises(press.Refused, match=f"^{child} is In review now; Request review is not one of its actions$"):
        step(tracker.project, "review", child)
    assert host.ran == [] and host.agents == {}

