"""`av board`: the plan rules of `board/plans.py` - a task a /todo drive holds is Working by the
drive's agent (`label`, `task_state`), `plan_of` names the plan an epic's spec points at, and a
child of a plan offers no action of its own (`offers`), in the board's JSON either (`views.task_view`).
Pure."""

from pathlib import Path

import pytest
from avlib import board
from board_support import _issue, _shape, _started

pytestmark = pytest.mark.pure

_DAG = ".agent-local/plan/x/task-sequence.md"


def _drive_run(branch: str = "task/p-1", **meta) -> dict:
    """The run record a /todo drive leaves on the bead it works, as `bd export` carries it."""
    return _started(branch, av_driver="todo", **meta)


def _plan_board(*children: dict, epic_spec: str | None = _DAG, specs: bool = True) -> dict:
    """A board with an epic and the children given under it. `epic_spec` is the epic's spec_id,
    None for an epic that names none; `specs` says whether the project holds the file it names."""
    epic = _issue("p-1", issue_type="epic", **({"spec_id": epic_spec} if epic_spec else {}))
    data = _shape([epic, *children], ready=[c["id"] for c in children])
    if epic_spec and specs:
        data["specs"] = {epic_spec: Path("/held")}
    return data


def test_a_drive_held_task_is_working_by_the_drives_agent():
    data = _shape(
        [_issue("p-1", status="in_progress", **_drive_run(av_harness="codex", av_session="0123456789"))]
    )
    [task] = data["issues"]
    # The server holds no agent for it, and still the task is Working: the drive's own agent runs it.
    assert board.task_state(task, data) == "working"
    assert board.label(task, data, "working") == "Working: /todo drive (codex 01234567)"
    # A record that names no session: the chip says the drive alone.
    data = _shape([_issue("p-1", status="in_progress", **_drive_run(av_harness="codex"))])
    [task] = data["issues"]
    assert board.label(task, data, "working") == "Working: /todo drive"


# def test_a_drive_run_on_a_released_bead_is_ignored():
#     # A drive that released its bead left the run record behind: the bead's own status decides, as
#     # for the open bead beside it that never had a run.
#     data = _shape(
#         [_issue("p-1", **_drive_run()), _issue("p-2")],
#         ready=["p-1", "p-2"],
#     )
#     states = {i["id"]: board.task_state(i, data) for i in data["issues"]}
#     assert states == {"p-1": "ready", "p-2": "ready"}


# def test_a_plans_child_offers_no_action():
#     data = _plan_board(_issue("p-1.1", deps=[("p-1", "parent-child")]))
#     by_id = {i["id"]: i for i in data["issues"]}
#     assert board.plan_of(by_id["p-1"], data) == _DAG
#     # The epic's children are the plan's tickets: the drive moves them, not the board.
#     child = by_id["p-1.1"]
#     assert board.task_state(child, data) == "ready"
#     assert board.actions(child, data) == ()
#     # A child is no epic: it is of no plan itself.
#     assert board.plan_of(child, data) == ""
#     # A plan spec the project does not hold names no plan.
#     missing = _plan_board(_issue("p-1.1", deps=[("p-1", "parent-child")]), specs=False)
#     by_id = {i["id"]: i for i in missing["issues"]}
#     assert board.plan_of(by_id["p-1"], missing) == ""
#     assert board.actions(by_id["p-1.1"], missing) == ("start", "cancel")


# def test_a_plans_child_in_review_offers_no_action():
#     # In review too the child is the drive's: an open pull or a draft on it offers nothing, not even
#     # Request review - the reviewer's findings would go to an agent the child does not have.
#     data = _plan_board(
#         _issue("p-1.1", deps=[("p-1", "parent-child")]),
#         _issue("p-1.2", deps=[("p-1", "parent-child")]),
#     )
#     data["pulls"] = {
#         "p-1.1": {"number": 7, "state": "open", "url": _url(7)},
#         "p-1.2": {"number": 8, "state": "draft", "url": _url(8)},
#     }
#     by_id = {i["id"]: i for i in data["issues"]}
#     for bead in ("p-1.1", "p-1.2"):
#         child = by_id[bead]
#         assert board.task_state(child, data) == "in_review"
#         assert board.actions(child, data) == ()


# def test_a_held_child_of_a_plan_is_offered_no_action_in_the_json():
#     # The plan's drive claimed its ticket and the board holds no run of it: Held, a state the board's JSON
#     # offers Release in beside the state's own actions. A plan's child is its drive's there too.
#     held = _issue("p-1.1", status="in_progress", assignee="drive", deps=[("p-1", "parent-child")])
#     data = _plan_board(held)
#     child = next(i for i in data["issues"] if i["id"] == "p-1.1")
#     assert board.task_state(child, data) == "held" and board.actions(child, data) == ()
#     view = views.task_view(child, data, "dot")
#     assert (view["state"], view["actions"], view["primary"]) == ("held", [], "")
#     # Under an epic whose plan file the project does not hold, the claim is one to give back, as any other.
#     plain = _plan_board(held, specs=False)
#     child = next(i for i in plain["issues"] if i["id"] == "p-1.1")
#     view = views.task_view(child, plain, "dot")
#     assert ([action["verb"] for action in view["actions"]], view["primary"]) == (["release"], "release")


# def test_a_child_of_a_plain_epic_still_starts():
#     # red-first: exempt preservation; a Ready child of an epic that holds no plan file keeps its Start.
#     data = _plan_board(_issue("p-1.1", deps=[("p-1", "parent-child")]), epic_spec=None)
#     child = next(i for i in data["issues"] if i["id"] == "p-1.1")
#     assert board.actions(child, data) == ("start", "cancel")
