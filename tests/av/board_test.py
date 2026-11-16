"""`av board`: shaping a bd snapshot and rendering it as a page. Pure."""

import json
import os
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


def _lanes(data):
    return {name: [(i["id"], indent) for i, indent in cards] for name, cards in board.groups(data)}


def test_groups_split_lanes_and_sort_by_priority():
    issues = [
        _issue("p-3", status="in_progress"),
        _issue("p-2", priority=1),
        _issue("p-1", priority=2),
        _issue("p-9", status="closed"),
        _issue("p-4"),
    ]
    lanes = _lanes(_shape(issues, ready=["p-2", "p-1"]))
    assert lanes["In progress"] == [("p-3", 0)]
    # Ready is the bd-ready subset of open, priority first.
    assert lanes["Ready"] == [("p-2", 0), ("p-1", 0)]
    assert lanes["Waiting"] == [("p-4", 0)]
    assert lanes["Closed"] == [("p-9", 0)]


def test_layers_count_the_longest_chain_before_an_issue():
    edges = [("a", "b", "blocks"), ("b", "c", "blocks"), ("a", "c", "blocks"), ("e", "e.1", "parent-child")]
    assert board.layers({"a", "b", "c", "e", "e.1", "z"}, edges) == {"a": 0, "b": 1, "c": 2, "e": 0, "e.1": 1, "z": 0}


def test_layers_end_on_a_cycle():
    assert set(board.layers({"a", "b"}, [("a", "b", "blocks"), ("b", "a", "blocks")]).values()) == {0, 1}


def test_a_lane_runs_in_dependency_order_with_children_under_their_parent():
    issues = [
        # Priority alone would put p-late first; it waits on p-first, so it follows.
        _issue("p-late", priority=0, deps=[("p-first", "blocks")]),
        _issue("p-first", priority=3),
        _issue("p-epic.2", deps=[("p-epic", "parent-child")]),
        _issue("p-epic.1", priority=1, deps=[("p-epic", "parent-child")]),
        _issue("p-epic", priority=3),
        # Its parent is in another lane: listed at the lane's edge, not indented under nothing.
        _issue("p-run.1", deps=[("p-run", "parent-child")]),
        _issue("p-run", status="in_progress"),
    ]
    lanes = _lanes(_shape(issues, ready=["p-first", "p-epic", "p-epic.1", "p-epic.2", "p-run.1"]))
    assert lanes["Ready"] == [("p-epic", 0), ("p-epic.1", 1), ("p-epic.2", 1), ("p-first", 0), ("p-run.1", 0)]
    assert lanes["Waiting"] == [("p-late", 0)]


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
    assert '<i style="--p:50%"></i>1/2' in board.page(data, "proj")


def test_graph_places_what_runs_first_on_the_left_and_names_nodes_by_bead():
    issues = [
        _issue("p-1", title="first"),
        _issue("p-2", deps=[("p-1", "blocks")]),
        _issue("p-2.1", deps=[("p-2", "parent-child")]),
        _issue("p-old", status="closed"),
    ]
    html = board.graph(_shape(issues, ready=["p-1"]))
    step = board._W + board._GX
    for bead, column in (("p-1", 0), ("p-2", 1), ("p-2.1", 2)):
        assert f'name="{bead}" href="#b-{bead}" style="left:{column * step}px;top:0px"' in html
    # A closed issue nothing live touches is history, not order.
    assert "p-old" not in html
    assert html.count('class="e-blocks"') == 1 and html.count('class="e-part"') == 1
    assert 'class="node st-ready"' in html and 'class="node st-blocked"' in html


def test_graph_is_left_out_when_nothing_depends_on_anything():
    assert board.graph(_shape([_issue("p-1"), _issue("p-2")])) == ""


def test_a_card_links_its_ticket_file_and_refresh_writes_that_page(tmp_path: Path, monkeypatch):
    (tmp_path / "tickets").mkdir()
    (tmp_path / "tickets" / "one.md").write_text("# One\n\n<script>x</script>\n")
    issues = [
        _issue("p-1", spec_id="tickets/one.md"),
        _issue("p-2", spec_id="../outside.md"),
        _issue("p-3", spec_id="gh-9"),
    ]
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    monkeypatch.setattr(board, "_bd", lambda project, *args: answers[args[0]])
    monkeypatch.setattr(board.render, "render_markdown", lambda path: "<h1>One</h1>")
    page = board.refresh(tmp_path, tmp_path / "out" / "index.html")
    assert page is not None
    html = page.read_text()
    assert '<a href="spec-tickets-one.html">tickets/one.md</a>' in html
    # A spec that names no markdown file inside the project is shown, not linked.
    assert "<b>ticket</b> ../outside.md" in html and "<b>ticket</b> gh-9" in html
    spec = (page.parent / "spec-tickets-one.html").read_text()
    assert "<h1>One</h1>" in spec and 'href="index.html#b-p-1"' in spec

    # An edit to the ticket file moves the snapshot; a spec no issue names any more loses its page.
    snapshot = lambda: (board.collect(tmp_path) or ("",))[0]  # noqa: E731
    before = snapshot()
    os.utime(tmp_path / "tickets" / "one.md", ns=(1, 1))
    assert snapshot() != before
    answers["export"] = json.dumps(_issue("p-1"))
    board.refresh(tmp_path, page)
    assert not (page.parent / "spec-tickets-one.html").exists()


def test_page_names_cards_by_bead_id_for_the_pick_gesture():
    data = _shape([_issue("p-1", title="exempt orphans")], ready=["p-1"])
    html = board.page(data, "proj")
    assert '<details class="card st-ready" name="p-1" id="b-p-1">' in html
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
    assert "blocked by p-9" in html and "← p-9" in html and "st-blocked" in html


def test_page_folds_closed_lane():
    data = _shape([_issue("p-1"), _issue("p-2", status="closed")], ready=["p-1"])
    html = board.page(data, "proj")
    assert '<details class="fold"><summary>Closed' in html and 'lane l-ready"><h2>Ready' in html


def test_snapshot_path_lives_next_to_the_page(tmp_path: Path):
    snap = board.page_path(tmp_path)
    assert snap.name == "index.html" and board.snapshot_path(snap).name == "snapshot.txt"
