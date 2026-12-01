"""`av board`: the state model (`board/state.py`), which shapes a bd snapshot, says the state a task is in
and the actions it offers, and orders the tasks into views. Pure."""

import pytest
from avlib import board, views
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
    return [(i["id"], indent) for i, indent in board.ordered(data, ids)]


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
    assert board.task_state(data["issues"][0], data) == "working"
    # The task it depends on is reopened: p-1 now waits on a live blocker.
    issues = [_issue("p-1", status="in_progress", deps=[("p-2", "blocks")], **_started("task/p-1")), _issue("p-2")]
    data = _shape(issues)
    data["agents"] = {"p-1": {"status": "working"}}
    assert data["blocked"] == {"p-1": ["p-2"]}
    [task, _] = data["issues"]
    assert board.task_state(task, data) == "working"
    assert {"stop", "reply"} <= set(board.actions(task, data))
    assert "Waiting" not in views.task_view(task, data, "r")["label"]


def test_needs_you_offers_allow_and_deny_only_for_a_permission():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1"))])
    [task] = data["issues"]
    data["agents"] = {"p-1": _asking("git push origin task/p-1")}
    asked = board.actions(task, data)
    assert asked[:2] == ("allow", "deny") and "reply" not in asked
    data["agents"] = {"p-1": {"status": "waiting"}}
    assert board.actions(task, data)[0] == "reply"
    assert views.task_view(task, data, "r")["primary"] == "reply"


def test_layers_count_the_longest_chain_before_an_issue():
    edges = [("a", "b", "blocks"), ("b", "c", "blocks"), ("a", "c", "blocks"), ("e", "e.1", "parent-child")]
    assert board.layers({"a", "b", "c", "e", "e.1", "z"}, edges) == {"a": 0, "b": 1, "c": 2, "e": 0, "e.1": 1, "z": 0}


def test_layers_end_on_a_cycle():
    assert set(board.layers({"a", "b"}, [("a", "b", "blocks"), ("b", "a", "blocks")]).values()) == {0, 1}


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


def test_progress_counts_closed_children_or_ticked_boxes():
    issues = [
        _issue("p-1"),
        _issue("p-1.1", status="closed", deps=[("p-1", "parent-child")]),
        _issue("p-1.2", deps=[("p-1", "parent-child")]),
        _issue("p-2", acceptance_criteria="- [x] one\n- [ ] two\n* [X] three\nnot a box [ ]"),
        _issue("p-3", description="no boxes"),
    ]
    data = _shape(issues)
    by_id = {i["id"]: i for i in data["issues"]}
    assert board.progress(by_id["p-1"], data) == (1, 2)
    assert board.progress(by_id["p-2"], data) == (2, 3)
    assert board.progress(by_id["p-3"], data) is None


def test_ids_are_shown_without_the_prefix_they_all_share():
    assert _shape([_issue("proj-a1"), _issue("proj-b2.1")])["prefix"] == "proj-"
    # Two prefixes, or an id with none: every id is shown whole.
    assert _shape([_issue("proj-a1"), _issue("other-b2")])["prefix"] == ""
    assert _shape([_issue("proj-a1"), _issue("plain")])["prefix"] == ""
    data = _shape([_issue("proj-a1")])
    assert views.task_view(data["issues"][0], data, "r")["short"] == "a1"


def test_the_done_view_lists_the_last_closed_first_and_no_more_than_it_shows(monkeypatch):
    issues = [_issue("p-live")] + [
        _issue(f"p-{n}", status="closed", closed_at=f"2026-11-{n:02d}T00:00:00Z") for n in range(1, 6)
    ]
    monkeypatch.setattr(board.state, "DONE_SHOWN", 3)
    data = _shape(issues)
    assert board.tabs(data)[-1] == ("done", "Done", {"p-5", "p-4", "p-3"})
    # Nothing closed, or nothing live: the one list there is says it all.
    assert [run for run, _, _ in board.tabs(_shape([_issue("p-1")]))] == ["all"]
    assert [run for run, _, _ in board.tabs(_shape([_issue("p-1", status="closed")]))] == ["all"]
