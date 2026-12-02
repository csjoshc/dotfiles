"""The board's view of a task a `/todo` drive holds. A dispatch leaves the run's worktree, branch,
base, harness and session on the ticket's bead, with the drive's mark beside them; the view reads
that record back as the task's agent, whoever wrote it. Every key is taken by name from `avlib.runs`
(`RUN_KEYS`, `DRIVER`, `TODO_DRIVE`): a literal here would hide the drift this file exists to catch.
Pure."""


import pytest
from avlib import runs, views
from board_support import _issue, _shape

pytestmark = pytest.mark.pure


def _dispatched(bead: str, session: str = "abcd1234") -> dict:
    """An in-progress bead as a `/todo` dispatch leaves it: claimed by the drive, each set field of
    the run under the key `runs` declares for it, and the drive's mark beside them."""
    run = runs.Run(f"/work/{bead}", "todo/drive", "main", harness="claude", session=session)
    fields = vars(run)
    metadata = {key: fields[key.removeprefix("av_")] for key in runs.RUN_KEYS if fields[key.removeprefix("av_")]}
    metadata[runs.DRIVER] = runs.TODO_DRIVE
    return _issue(bead, status="in_progress", assignee="todo", metadata=metadata)


def _view_of(issue: dict, data: dict) -> dict:
    return views.task_view(issue, data, "dot")


def test_a_todo_holder_shows_on_the_board():
    data = _shape([_dispatched("p-1")])
    [task] = data["issues"]
    view = _view_of(task, data)
    assert view["agent"] == {"harness": "claude", "session": "abcd1234", "label": "claude · abcd"}


# def test_a_drive_held_task_is_not_a_claim_outside_the_board():
#     data = _shape([_dispatched("p-1")])
#     [task] = data["issues"]
#     view = _view_of(task, data)
#     # The state word is the state model's to say; the view adds the agent and keeps the claim actions.
#     assert view["label"] != "Claimed outside the board"
#     assert "release" not in {a["verb"] for a in view["actions"]}


# def test_a_claim_with_no_record_still_offers_release():
#     data = _shape([_issue("p-1", status="in_progress", assignee="todo")])
#     [task] = data["issues"]
#     view = _view_of(task, data)
#     assert view["label"] == "Claimed outside the board"
#     assert "release" in {a["verb"] for a in view["actions"]}


# def test_a_record_with_no_session_names_no_agent():
#     data = _shape([_dispatched("p-1", session="")])
#     [task] = data["issues"]
#     view = _view_of(task, data)
#     assert view["agent"] is None
#     json.dumps(view)
