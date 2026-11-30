"""`av board`: what a /todo plan's epic offers (`board/plans.py`). Its Start would run the plan's drive,
which act has no route for yet, so a Ready epic offers no Start; its live tickets offer nothing
themselves; a ticket in progress under an epic nobody started from the board means a drive runs outside
it, and the epic says so. Once started the epic is a task with an agent, like any other. A spec whose
path leaves the plan directory names no plan. Pure."""

from pathlib import Path

import pytest
from avlib import board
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


def test_a_plan_epic_offers_no_start():
    epic, data = _plan_board(_issue("p-1.1", deps=_CHILD), _issue("p-1.2", deps=[*_CHILD, ("p-1.1", "blocks")]))
    assert board.task_state(epic, data) == "ready"
    # act would start the epic as an ordinary task, not run the plan's drive: no Start until it can.
    assert board.actions(epic, data) == ("cancel",)
    assert board.label(epic, data, "ready") == "Ready"
    # Its tickets, ready or waiting, offer nothing: the drive moves them.
    for child in data["issues"][1:]:
        assert board.actions(child, data) == ()
    # A harness that asks for trust first offers no Trust and start in its place either.
    data["trust"] = {"codex": {"folder": "/repo"}}
    assert board.actions(epic, data) == ("cancel",)


def test_a_plan_a_drive_runs_outside_the_board_offers_no_start():
    # A ticket in progress under an epic with no run: a drive somebody started by hand holds it.
    held = _issue("p-1.1", status="in_progress", deps=_CHILD, **_started("csjoshc/x-p-1-1", av_driver="todo"))
    epic, data = _plan_board(held, _issue("p-1.2", deps=_CHILD))
    assert board.task_state(epic, data) == "ready"
    assert board.actions(epic, data) == ("cancel",)
    assert board.label(epic, data, "ready") == "Ready: a /todo drive runs it outside the board"
    # Between two tickets no child is in progress: the epic says Ready, and still offers no Start.
    epic, data = _plan_board(_issue("p-1.1", status="closed", deps=_CHILD), _issue("p-1.2", deps=_CHILD))
    assert board.actions(epic, data) == ("cancel",)
    assert board.label(epic, data, "ready") == "Ready"


def test_a_started_plan_epic_is_a_task_with_an_agent():
    # red-first: exempt preservation; a plan the board started follows its agent and its pull as any task does.
    run = _started("csjoshc/x")
    epic, data = _plan_board(_issue("p-1.1", status="in_progress", deps=_CHILD), status="in_progress", **run)
    assert (board.task_state(epic, data), board.actions(epic, data)) == ("stopped", ("resume", "reply", "diff", "terminal", "cancel"))
    data["agents"] = {"p-1": {"status": "working"}}
    assert (board.task_state(epic, data), board.actions(epic, data)) == ("working", ("reply", "diff", "terminal", "stop", "cancel"))
    # Its pull request, the plan's, is open: In review, with the Merge.
    data["pulls"] = {"p-1": {"number": 9, "state": "open", "url": _url(9)}}
    assert board.task_state(epic, data) == "in_review" and board.actions(epic, data)[0] == "merge"
    assert board.actions(data["issues"][1], data) == ()


def test_a_spec_that_leaves_the_plan_directory_names_no_plan():
    # The path starts in the plan directory and leaves it again: the file it comes to, which the project
    # holds, is no plan, however its epic spells it.
    spec = ".agent-local/plan/../../docs/other.md"
    data = _shape([_issue("p-1", issue_type="epic", spec_id=spec), _issue("p-1.1", deps=_CHILD)], ready=["p-1", "p-1.1"])
    data["specs"] = {spec: Path("/held")}
    epic, child = data["issues"]
    assert board.plan_of(epic, data) == ""
    # So its child is a task like any other, and the epic waits for it as any task with a live child does.
    assert board.actions(child, data) == ("start", "cancel") and board.actions(epic, data) == ("cancel",)
