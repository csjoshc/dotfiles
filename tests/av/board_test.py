"""`av board`: shaping a bd snapshot and rendering it as a page. Pure."""

import json
from pathlib import Path

import pytest
from avlib import board

pytestmark = pytest.mark.pure


def _issue(i, title="t", status="open", priority=2, deps=(), **kw):
    return {
        "id": i,
        "title": title,
        "status": status,
        "priority": priority,
        "issue_type": "task",
        **({"dependencies": [{"depends_on_id": d[0], "type": d[1]} for d in deps]} if deps else {}),
        **kw,
    }


def _shape(issues, ready=()):
    """board.shape over the two bd answers: export's JSONL, then `bd ready --json`."""
    exported = "\n".join(json.dumps(i) for i in issues)
    return board.shape(exported, json.dumps([{"id": r} for r in ready]))


def test_shape_reads_export_and_ready():
    data = _shape([_issue("p-1"), _issue("p-2", status="closed")], ready=["p-1"])
    assert data["ready"] == {"p-1"}
    assert [i["id"] for i in data["issues"]] == ["p-1", "p-2"]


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


def test_groups_split_lanes_and_sort_by_priority():
    issues = [
        _issue("p-3", status="in_progress"),
        _issue("p-2", priority=1),
        _issue("p-1", priority=2),
        _issue("p-9", status="closed"),
        _issue("p-4"),
    ]
    lanes = dict(board.groups(issues, ready={"p-2", "p-1"}))
    assert [i["id"] for i in lanes["In progress"]] == ["p-3"]
    # Ready is the bd-ready subset of open, priority first.
    assert [i["id"] for i in lanes["Ready"]] == ["p-2", "p-1"]
    assert [i["id"] for i in lanes["Waiting"]] == ["p-4"]
    assert [i["id"] for i in lanes["Closed"]] == ["p-9"]


def test_page_names_cards_by_bead_id_for_the_pick_gesture():
    data = _shape([_issue("p-1", title="exempt orphans")], ready=["p-1"])
    html = board.page(data, "proj")
    assert '<details class="card s-open" name="p-1" id="b-p-1">' in html
    # The summary names the card for a comment's description; the id is in it.
    assert '<span class="id">p-1</span><span class="title">exempt orphans</span>' in html


def test_page_escapes_issue_text():
    data = _shape([_issue("p-1", title='<script>alert("x")</script>', description="<img>")])
    html = board.page(data, "proj")
    assert "<script>alert" not in html and "&lt;script&gt;" in html and "&lt;img&gt;" in html


def test_page_shows_blockers_and_parent():
    issues = [_issue("p-9.1", title="child", deps=[("p-9", "parent-child"), ("p-9", "blocks")]), _issue("p-9", title="epic", issue_type="epic")]
    data = _shape(issues, ready=["p-9"])
    html = board.page(data, "proj")
    assert "blocked by p-9" in html and "← p-9" in html and "s-blocked" in html


def test_page_folds_closed_lane():
    data = _shape([_issue("p-1"), _issue("p-2", status="closed")], ready=["p-1"])
    html = board.page(data, "proj")
    assert '<details class="fold"><summary>Closed' in html and 'lane l-ready"><h2>Ready' in html


def test_snapshot_path_lives_next_to_the_page(tmp_path: Path):
    snap = board.page_path(tmp_path)
    assert snap.name == "index.html" and board.snapshot_path(snap).name == "snapshot.txt"
