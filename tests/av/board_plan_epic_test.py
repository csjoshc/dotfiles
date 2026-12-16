"""`av board`: what a /todo plan's epic offers (`board/plans.py`). Its Start runs the plan's drive, so
a Ready epic keeps it with live tickets under it, which offer nothing themselves; a ticket in progress
under an epic nobody started from the board means a drive runs outside it, and then the epic offers no
Start and says so. Once started the epic is a task with an agent, like any other. A spec whose path
leaves the plan directory names no plan. Pure."""

from pathlib import Path

import pytest
from avlib.board import plans, state
from board_support import _issue, _shape, _started, _url

pytestmark = pytest.mark.pure

_DAG = ".agent-local/plan/x/task-sequence.md"
_CHILD = [("p-1", "parent-child")]


def _plan_board(*children: dict, **epic: object) -> tuple[dict, dict]:
    """(the plan's epic, the board): the epic `p-1`, whose spec is a DAG the project holds, and the
    tickets given under it."""
    issues = [_issue("p-1", issue_type="epic", spec_id=_DAG, **epic), *children]
    data = _shape(issues, ready=[i["id"] for i in issues if i["status"] == "open"])
    data["specs"] = {_DAG: Path("/held")}
    return data["issues"][0], data


def test_a_plan_epic_offers_one_start():
    epic, data = _plan_board(_issue("p-1.1", deps=_CHILD), _issue("p-1.2", deps=[*_CHILD, ("p-1.1", "blocks")]))
    assert state.task_state(epic, data) == "ready"
    assert state.actions(epic, data) == ("start", "cancel")
    assert state.label(epic, data, "ready") == "Ready"
    # The Start is the plan's one: its tickets, ready or waiting, offer nothing.
    for child in data["issues"][1:]:
        assert state.actions(child, data) == ()
    # A harness that asks for trust first: Trust and start stands in Start's place, as on a task.
    data["trust"] = {"codex": {"folder": "/repo"}}
    assert state.actions(epic, data) == ("trust_start", "cancel")


def test_an_epic_and_its_tickets_wait_for_the_local_plan_files():
    epic, data = _plan_board(_issue("p-1.1", deps=_CHILD))
    child = data["issues"][1]
    saved = data["specs"]
    data["specs"] = {}

    assert state.label(epic, data, "ready") == "Plan files unavailable in this checkout"
    assert state.actions(epic, data) == state.actions(child, data) == ()
    epic["status"] = "in_progress"
    epic["assignee"] = "other-host"
    assert state.task_state(epic, data) == "held"
    assert state.label(epic, data, "held") == "Plan files unavailable in this checkout"
    assert state.actions(epic, data) == ()
    epic["status"] = "open"
    data["pulls"] = {epic["id"]: {"state": "open"}}
    assert state.actions(epic, data) == ()

    data["pulls"] = {}
    data["specs"] = saved
    assert state.actions(epic, data) == ("start", "cancel")
    assert state.actions(child, data) == ()


def test_a_plan_a_drive_runs_outside_the_board_offers_no_start():
    # A ticket in progress under an epic with no run: a drive somebody started by hand holds it.
    held = _issue("p-1.1", status="in_progress", deps=_CHILD, **_started("csjoshc/x-p-1-1", av_driver="todo"))
    epic, data = _plan_board(held, _issue("p-1.2", deps=_CHILD))
    assert state.task_state(epic, data) == "ready"
    assert state.actions(epic, data) == ("cancel",)
    assert state.label(epic, data, "ready") == "Ready: a /todo drive runs it outside the board"
    # Between two tickets no child is in progress: the epic offers its Start again.
    epic, data = _plan_board(_issue("p-1.1", status="closed", deps=_CHILD), _issue("p-1.2", deps=_CHILD))
    assert state.actions(epic, data) == ("start", "cancel")
    assert state.label(epic, data, "ready") == "Ready"



def test_a_started_plan_epic_is_a_task_with_an_agent():
    # red-first: exempt preservation; a plan the board started follows its agent and its pull as any task does.
    run = _started("csjoshc/x")
    epic, data = _plan_board(_issue("p-1.1", status="in_progress", deps=_CHILD), status="in_progress", **run)
    assert (state.task_state(epic, data), state.actions(epic, data)) == ("stopped", ("resume", "reply", "diff", "open", "terminal", "cancel"))
    data["agents"] = {"p-1": {"status": "working"}}
    assert (state.task_state(epic, data), state.actions(epic, data)) == ("working", ("reply", "diff", "open", "terminal", "stop", "cancel"))
    # Its pull request, the plan's, is open: In review, with the Merge.
    data["pulls"] = {"p-1": {"number": 9, "state": "open", "url": _url(9)}}
    assert state.task_state(epic, data) == "in_review" and state.actions(epic, data)[0] == "merge"
    assert state.actions(data["issues"][1], data) == ()



def test_a_spec_that_leaves_the_plan_directory_names_no_plan():
    # The path starts in the plan directory and leaves it again: the file it comes to, which the project
    # holds, is no plan, however its epic spells it.
    spec = ".agent-local/plan/../../docs/other.md"
    data = _shape([_issue("p-1", issue_type="epic", spec_id=spec), _issue("p-1.1", deps=_CHILD)], ready=["p-1", "p-1.1"])
    data["specs"] = {spec: Path("/held")}
    epic, child = data["issues"]
    assert plans.plan_of(epic, data) == ""
    # So its child is a task like any other, and the epic waits for it as any task with a live child does.
    assert state.actions(child, data) == ("start", "cancel") and state.actions(epic, data) == ("cancel",)

