"""`av board`: the state model (`board/state.py`), which shapes a bd snapshot, says the state a task is in
and the actions it offers, and orders the tasks. Pure."""

import pytest
from avlib import views
from avlib.board import state
from board_support import _asking, _every_state, _issue, _shape, _started, _states

pytestmark = pytest.mark.pure


def test_shape_reads_export_and_ready():
    data = _shape([_issue("p-1"), _issue("p-2", status="closed")], ready=["p-1"])
    assert data["ready"] == {"p-1"}
    assert [i["id"] for i in data["issues"]] == ["p-1", "p-2"]


def test_shape_builds_the_lookups_each_task_reads_once():
    # Every task's view reads its row, its children and its blocks edges: shape holds them, so a board of
    # n tasks is not n scans of every issue.
    data = _shape([
        _issue("p-1", issue_type="epic"),
        _issue("p-2", deps=[("p-1", "parent-child")]),
        _issue("p-3", deps=[("p-1", "parent-child"), ("p-2", "blocks")]),
        _issue("p-4", status="closed", deps=[("p-3", "blocks"), ("p-9", "blocks")]),
    ])
    assert data["by_id"]["p-3"] is data["issues"][2]
    assert data["children"] == {"p-1": ["p-2", "p-3"]}
    # Closed ends count; one the tracker does not hold is no edge.
    assert data["prerequisites"] == {"p-3": ["p-2"], "p-4": ["p-3"]}
    assert data["dependents"] == {"p-2": ["p-3"], "p-3": ["p-4"]}



def test_shape_skips_non_issue_export_lines():
    data = _shape([{"_type": "label", "id": "x"}, _issue("p-1")])
    assert [i["id"] for i in data["issues"]] == ["p-1"]



def test_shape_reads_blocks_and_parent_deps():
    data = _shape(
        [
            _issue("p-1", deps=[("p-9", "blocks")]),
            _issue("p-1.1", deps=[("p-1", "parent-child"), ("p-2", "blocks")]),
            _issue("p-2", status="closed"),
            _issue("p-9"),
        ]
    )
    # A dep on a closed issue isn't a blocker; parent-child names the parent, not a block.
    assert data["blocked"] == {"p-1": ["p-9"]}
    assert data["parents"] == {"p-1.1": "p-1"}



def _order(data, ids=None):
    ids = ids or {i["id"] for i in data["issues"]}
    return [(i["id"], indent) for i, indent in state.ordered(data, ids)]


def test_task_state_follows_the_state_table():
    # red-first: exempt preservation; the hand-off is now a run record with no agent, which base reads as Stopped too: test_a_handed_off_task_shows_copy_and_resume pins the change.
    assert _states(_every_state()) == {
        "p-ready": "ready",
        "p-starting": "starting",
        "p-blocked": "waiting",
        "p-deferred": "waiting",
        # In progress with no run record: a /todo drive or an agent using bd holds it.
        "p-held": "held",
        "p-working": "working",
        # Handed to a terminal: no agent of the server runs it, whatever runs it there.
        "p-terminal": "stopped",
        "p-asks": "needs_you",
        # Its turn ended and the process runs: it waits for an answer.
        "p-idle": "needs_you",
        "p-failed": "failed",
        # Started from the board, no agent now: stopped, or the server restarted.
        "p-stopped": "stopped",
        # An open pull wins over the agent that still runs, and a draft is in review too.
        "p-review": "in_review",
        "p-draft": "in_review",
        # Only the board's own cancel reads as cancelled: any other close is done.
        "p-landed": "done",
        "p-closed": "done",
        "p-cancelled": "cancelled",
    }



def test_a_started_task_keeps_its_run_state_when_it_gains_a_blocker():
    issues = [_issue("p-1", status="in_progress", **_started("task/p-1")), _issue("p-2", status="closed")]
    data = _shape(issues)
    data["agents"] = {"p-1": {"status": "working"}}
    assert state.task_state(data["issues"][0], data) == "working"
    # The task it depends on is reopened: p-1 now waits on a live blocker.
    issues = [_issue("p-1", status="in_progress", deps=[("p-2", "blocks")], **_started("task/p-1")), _issue("p-2")]
    data = _shape(issues)
    data["agents"] = {"p-1": {"status": "working"}}
    assert data["blocked"] == {"p-1": ["p-2"]}
    [task, _] = data["issues"]
    assert state.task_state(task, data) == "working"
    assert {"stop", "reply"} <= set(state.actions(task, data))
    assert "Waiting" not in views.task_view(task, data, "r")["label"]



def test_needs_you_offers_allow_and_deny_only_for_a_permission():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1"))])
    [task] = data["issues"]
    data["agents"] = {"p-1": _asking("git push origin task/p-1")}
    asked = state.actions(task, data)
    assert asked[:2] == ("allow", "deny") and "reply" not in asked
    data["agents"] = {"p-1": {"status": "waiting"}}
    assert state.actions(task, data)[0] == "reply"
    assert views.task_view(task, data, "r")["primary"] == "reply"



def test_done_offers_reopen_like_cancelled():
    data = _shape([_issue("p-landed", status="closed"), _issue("p-cancelled", status="closed", close_reason=state.CANCEL_REASON)])
    landed, cancelled = data["issues"]
    assert state.task_state(landed, data) == "done"
    assert state.actions(landed, data) == ("reopen",)
    assert views.task_view(landed, data, "r")["primary"] == "reopen"
    assert state.actions(cancelled, data) == ("reopen",)


def test_a_merged_done_offers_no_reopen():
    # Merge clean-up deletes a started task's branch, so Reopen would strand it open in Stopped.
    # The sweep's merged close reason and a merged pull in the shaped data say it merged; a manual
    # close, a cancel and a task that never started keep their Reopen.
    by_reason = _issue("p-by-reason", status="closed", close_reason="PR #7 merged", **_started("task/p-by-reason"))
    by_pull = _issue("p-by-pull", status="closed", **_started("task/p-by-pull"))
    never = _issue("p-never", status="closed")
    cancelled = _issue("p-cancelled", status="closed", close_reason=state.CANCEL_REASON, **_started("task/p-cancelled"))
    manual = _issue("p-manual", status="closed", close_reason="Closed from the board", **_started("task/p-manual"))
    data = _shape([by_reason, by_pull, never, cancelled, manual])
    data["pulls"] = {"p-by-pull": {"number": 9, "state": "merged", "url": "https://github.com/o/r/pull/9",
                                   "branch": "task/p-by-pull"}}
    assert state.actions(by_reason, data) == ()
    assert state.actions(by_pull, data) == ()
    assert state.actions(never, data) == ("reopen",)
    assert state.actions(cancelled, data) == ("reopen",)
    assert state.actions(manual, data) == ("reopen",)


def test_layers_count_the_longest_chain_before_an_issue():
    edges = [("a", "b", "blocks"), ("b", "c", "blocks"), ("a", "c", "blocks"), ("e", "e.1", "parent-child")]
    assert state.layers({"a", "b", "c", "e", "e.1", "z"}, edges) == {"a": 0, "b": 1, "c": 2, "e": 0, "e.1": 1, "z": 0}



def test_layers_end_on_a_cycle():
    assert set(state.layers({"a", "b"}, [("a", "b", "blocks"), ("b", "a", "blocks")]).values()) == {0, 1}



def test_tasks_run_in_dependency_order_with_children_under_their_parent():
    issues = [
        # Priority alone would put p-late first; it waits on p-first, so it follows.
        _issue("p-late", priority=0, deps=[("p-first", "blocks")]),
        _issue("p-first", priority=3),
        _issue("p-epic.2", deps=[("p-epic", "parent-child")]),
        _issue("p-epic.1", priority=1, deps=[("p-epic", "parent-child")]),
        _issue("p-epic", priority=3),
    ]
    data = _shape(issues)
    assert _order(data) == [("p-epic", 0), ("p-epic.1", 1), ("p-epic.2", 1), ("p-first", 0), ("p-late", 0)]
    # Its parent is not among the issues named: listed at the edge, not indented under nothing.
    assert _order(data, {"p-epic.1", "p-first"}) == [("p-first", 0), ("p-epic.1", 0)]



def test_ids_are_shown_without_the_prefix_they_all_share():
    assert _shape([_issue("proj-a1"), _issue("proj-b2.1")])["prefix"] == "proj-"
    # Two prefixes, or an id with none: every id is shown whole.
    assert _shape([_issue("proj-a1"), _issue("other-b2")])["prefix"] == ""
    assert _shape([_issue("proj-a1"), _issue("plain")])["prefix"] == ""
    data = _shape([_issue("proj-a1")])
    assert views.task_view(data["issues"][0], data, "r")["short"] == "a1"



def test_an_exhausted_continue_chip_carries_its_count_and_last_message():
    issue = _issue("p-1", status="in_progress", **_started("task/1", av_continues="3"))
    data = _shape([issue])
    data["agents"] = {"p-1": {"status": "idle", "message": "Half of it is done."}}

    assert state.label(issue, data, "needs_you") == "Needs you, continues exhausted (3): Half of it is done."

    # One continue left, or a question open, or the agent not idle: no exhaustion chip.
    data["agents"]["p-1"]["status"] = "working"
    assert state.label(issue, data, "needs_you") == "Needs you"
    data["agents"]["p-1"]["status"] = "idle"
    issue["metadata"]["av_asked"] = "true"
    assert state.label(issue, data, "needs_you") == "Needs you"


def test_a_silent_turn_offers_still_working():
    issue = _issue("p-1", status="in_progress", **_started("task/1"))
    data = _shape([issue])
    data["agents"] = {"p-1": {"status": "waiting", "silent": 20, "detail": "No word from the agent for 20 minutes"}}

    assert "still" in state.actions(issue, data)

    # Idle, or asking a permission: the offer is not there, only the reply or the card's answers.
    data["agents"] = {"p-1": {"status": "idle"}}
    assert "still" not in state.actions(issue, data)
