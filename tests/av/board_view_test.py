"""`av board`: the pages (`board/view.py`), the board with its views, graph, table, tabs and Needs
attention, the month and ticket pages, and the hub's HTML. Pure."""

import json
import os
import re
from datetime import UTC, datetime, timedelta
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest
from avlib import board, render, sweep
from board_support import (
    _NOON,
    _answers,
    _collected,
    _detail_of,
    _every_state,
    _hub_rows,
    _issue,
    _north,
    _pull,
    _shape,
    _started,
)

pytestmark = pytest.mark.pure


def test_the_board_offers_no_claim_close_or_unclaim_button():
    # red-first: exempt preservation; no task button outside the table, now beside the header's New task.
    data = _every_state()
    html = board.page(data, "proj")
    asked = {verb for verb, _, _ in _asks(html)}
    # No finding on this board, so no fix's close either.
    assert data["findings"] == [] and not asked & {"claim", "unclaim", "close"}
    assert "--claim" not in html and "bd unclaim" not in html and "bd close" not in html and "bd reopen" not in html
    assert "Open session" not in html
    # Every action is one of the table's, or the header's New task, and the copy menu keeps the id alone.
    assert asked <= {*board.ACTIONS, board.NEW_TASK}
    assert re.findall(r'data-copy="([^"]*)"', html) == [i["id"] for i in data["issues"] if f'id="b-{i["id"]}"' in html]


def test_a_tasks_state_is_the_same_on_its_node_its_row_and_its_detail():
    issues = [
        _issue("p-1", title="first"),
        _issue("p-2", deps=[("p-1", "blocks")]),
        _issue("p-3", status="in_progress", deps=[("p-1", "blocks")], **_started("task/p-3")),
    ]
    data = _shape(issues, ready=["p-1"])
    data["agents"] = {"p-3": {"status": "working", "detail": "editing board.py"}}
    ids = {"p-1", "p-2", "p-3"}
    graph, table = board.view._graph(data, "all", ids), board.view._table(data, "all", board.ordered(data, ids))
    chip = r'data-state="([a-z_]+)" title="[^"]*">.*?<span class="orch-chip-text">([^<]+)</span>'

    def said(html: str, opened: str) -> tuple[str, str]:
        found = re.search(re.escape(opened) + ".*?" + chip, html, re.S)
        assert found, opened
        return found[1], unescape(found[2])

    expected = {"p-1": ("ready", "Ready"), "p-2": ("waiting", "Waiting on 1"), "p-3": ("working", "Working: editing board.py")}
    for bead, shown in expected.items():
        assert said(graph, f'id="n-all-{bead}"') == shown
        assert said(table, f'id="r-all-{bead}"') == shown
        assert said(_detail_of(data, bead), '<p class="orch-facts">') == shown


def test_a_live_parent_gets_a_view_of_everything_under_it():
    issues = [
        _issue("p-1", title="thread one"),
        _issue("p-1.1", status="closed", deps=[("p-1", "parent-child")]),
        _issue("p-1.2", deps=[("p-1", "parent-child")]),
        _issue("p-1.2.1", deps=[("p-1.2", "parent-child")]),
        _issue("p-2", status="closed"),
        _issue("p-2.1", status="closed", deps=[("p-2", "parent-child")]),
        _issue("p-3"),
    ]
    views = board.tabs(_shape(issues))
    # `all` is what is live and what touches it; a finished thread is history and gets no view.
    assert views[0] == ("all", "All tasks", {"p-1", "p-1.1", "p-1.2", "p-1.2.1", "p-3"})
    assert views[1] == ("p-1", "thread one", {"p-1", "p-1.1", "p-1.2", "p-1.2.1"})
    # What is closed is still found: the last view lists it.
    assert views[2:] == [("done", "Done", {"p-1.1", "p-2", "p-2.1"})]
    html = board.page(_shape(issues), "proj")
    assert 'data-run="p-1" data-title="thread one" data-initial="p-1" data-done="1" data-total="4" hidden>' in html
    # Its tab is one line: the short id, a title that is cut when long with the whole of it in `title`,
    # and how many of its tasks are closed.
    assert '<a class="orch-run" data-run="p-1" href="#run=p-1" title="thread one">' in html
    assert '<span class="orch-run-title">thread one</span><span class="orch-count orch-mono">1/4</span>' in html


def test_a_board_with_one_view_has_no_tabs():
    assert "orch-nav" not in board.page(_shape([_issue("p-1")]), "proj").split("</style>")[1]


def test_graph_puts_what_runs_first_in_the_first_column_and_names_nodes_by_bead():
    issues = [
        _issue("p-1", title="first"),
        _issue("p-2", deps=[("p-1", "blocks")]),
        _issue("p-2.1", deps=[("p-2", "parent-child")]),
        _issue("p-3", deps=[("p-1", "blocks")]),
    ]
    data = _shape(issues, ready=["p-1"])
    html = board.view._graph(data, "all", {"p-1", "p-2", "p-2.1", "p-3"})
    for bead, column, row in (("p-1", 0, 0), ("p-2", 1, 0), ("p-3", 1, 1), ("p-2.1", 2, 0)):
        assert f'id="n-all-{bead}" name="{bead}" data-task="{bead}" data-col="{column}" data-row="{row}"' in html
    # The script draws the edges: the page says which, and whether one blocks or is a part.
    edges = json.loads(unescape(html.split('data-edges="')[1].split('"')[0]))
    assert sorted(edges) == [["p-1", "p-2", "blocks"], ["p-1", "p-3", "blocks"], ["p-2", "p-2.1", "part"]]
    assert 'data-state="ready"' in html and 'data-state="waiting"' in html


def test_graph_says_so_when_nothing_depends_on_anything():
    html = board.view._graph(_shape([_issue("p-1"), _issue("p-2")]), "all", {"p-1", "p-2"})
    assert "orch-node" not in html and "No dependencies between these tasks." in html


def test_the_details_link_the_ticket_file_and_refresh_writes_that_page(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; the test imports render itself, which the board package no longer does.
    (tmp_path / "tickets").mkdir()
    (tmp_path / "tickets" / "one.md").write_text("# One\n\n<script>x</script>\n")
    issues = [
        _issue("p-1", spec_id="tickets/one.md"),
        _issue("p-2", spec_id="../outside.md"),
        _issue("p-3", spec_id="gh-9"),
    ]
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>One</h1>")
    page = board.refresh(tmp_path, tmp_path / "out" / "index.html")
    assert page is not None
    html = page.read_text()
    assert '<a href="spec-tickets-one.html" title="tickets/one.md"><code translate="no">one.md</code></a>' in html
    # A spec that names no markdown file inside the project is shown, not linked.
    assert "<dd><code>../outside.md</code></dd>" in html and "<dd><code>gh-9</code></dd>" in html
    spec = (page.parent / "spec-tickets-one.html").read_text()
    assert "<h1>One</h1>" in spec and 'href="index.html#task=p-1"' in spec

    # An edit to the ticket file moves the snapshot; a spec no issue names any more loses its page.
    snapshot = lambda: (board.collect(tmp_path) or ("",))[0]  # noqa: E731
    before = snapshot()
    os.utime(tmp_path / "tickets" / "one.md", ns=(1, 1))
    assert snapshot() != before
    answers["export"] = json.dumps(_issue("p-1"))
    board.refresh(tmp_path, page)
    assert not (page.parent / "spec-tickets-one.html").exists()


def test_page_names_a_node_a_row_and_the_details_by_bead_id_for_the_pick_gesture():
    issues = [_issue("p-1", title="exempt orphans"), _issue("p-2", deps=[("p-1", "blocks")])]
    html = board.page(_shape(issues, ready=["p-1"]), "proj")
    assert 'id="n-all-p-1" name="p-1"' in html and 'id="r-all-p-1" name="p-1"' in html
    assert '<article class="orch-detail" id="b-p-1" name="p-1" data-task="p-1" hidden>' in html
    # The row names the task for a comment's description; the id is in it.
    assert '<code translate="no" title="p-1">1</code><span class="orch-row-title">exempt orphans</span>' in html


def test_page_escapes_issue_text():
    data = _shape([_issue("p-1", title='<script>alert("x")</script>', description="<img>")])
    html = board.page(data, "proj")
    assert "<script>alert" not in html and "&lt;script&gt;" in html and "&lt;img&gt;" in html


def _panels(html: str) -> set[str]:
    """The tasks a page holds the details of."""
    return set(re.findall(r'<article class="orch-detail" id="b-([^"]+)"', html))


def _listed(html: str) -> list[str]:
    """The tasks a page lists, in its order."""
    return re.findall(r'<button class="orch-row-task"[^>]* data-task="([^"]+)"', html)


def _done_issues(**more):
    """One live task and five closed ones, three in November and two in October; `more` adds fields by bead."""
    closed = [("p-5", "2026-11-05"), ("p-4", "2026-11-04"), ("p-3", "2026-11-03"), ("p-2", "2026-10-02"), ("p-1", "2026-10-01")]
    return [_issue("p-live")] + [_issue(b, status="closed", closed_at=f"{day}T00:00:00Z", **more.get(b.replace("-", "_"), {})) for b, day in closed]


def _done_board(tmp_path: Path, monkeypatch, shown=3, **more) -> Path:
    """The board of `_done_issues` as refresh writes it in the November they closed in, its Done view
    listing `shown` of the five: the page."""
    monkeypatch.setattr(board.state, "DONE_SHOWN", shown)
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>ticket</h1>")
    _answers(monkeypatch, *_done_issues(**more))
    page = board.refresh(tmp_path, tmp_path / "out" / "index.html", _NOON)
    assert page is not None
    return page


def test_the_page_holds_the_details_of_the_tasks_it_lists_and_of_no_other(tmp_path: Path, monkeypatch):
    # A closed task the Done view no longer lists has no row to open it from: its details were weight alone.
    assert _panels(_done_board(tmp_path, monkeypatch).read_text()) == {"p-live", "p-5", "p-4", "p-3"}


def test_what_the_done_view_leaves_out_is_on_a_page_for_the_month_it_closed_in(tmp_path: Path, monkeypatch):
    page = _done_board(tmp_path, monkeypatch)
    done = page.read_text().split('<div class="orch-view" data-run="done"')[1].split("</section>")[0]
    # The view says what it leaves out and links the latest month; a month page lists its month, the last closed first.
    assert "last 3 of 5" in done and '<a class="orch-copy" href="done-2026-11.html">Browse by month</a>' in done
    november, october = (page.with_name(f"done-2026-{month}.html").read_text() for month in ("11", "10"))
    assert _listed(november) == ["p-5", "p-4", "p-3"] and _panels(november) == {"p-5", "p-4", "p-3"}
    assert _listed(october) == ["p-2", "p-1"] and _panels(october) == {"p-2", "p-1"}
    # A month page names every month, with the one it shows marked, and the way back to the board's Done view.
    assert '<a class="orch-run" href="done-2026-11.html">Nov 2026<span class="orch-count orch-mono">3</span></a>' in october
    assert '<a class="orch-run" href="done-2026-10.html" aria-current="page">Oct 2026<span class="orch-count orch-mono">2</span></a>' in october
    assert 'href="index.html#run=done"' in october and "<title>proj board</title>" not in october

    # A month nothing closed in any more loses its page, and a Done view that lists all that is closed needs none.
    reopened = [{**i, "status": "open"} if i["id"] in ("p-1", "p-2") else i for i in _done_issues()]
    _answers(monkeypatch, *reopened)
    board.refresh(tmp_path, page, _NOON)
    assert sorted(f.name for f in page.parent.glob("done-*.html")) == []
    assert "done-2026" not in page.read_text()


def test_with_nothing_live_the_board_lists_no_more_than_the_done_view_does(monkeypatch):
    # Every task closed: the one list of them all grew with every task the tracker ever held.
    monkeypatch.setattr(board.state, "DONE_SHOWN", 3)
    data = _shape([{**i, "status": "closed", "closed_at": "2026-11-06T00:00:00Z"} if i["id"] == "p-live" else i for i in _done_issues()])
    assert [(run, sorted(ids)) for run, _, ids in board.tabs(data)] == [("done", ["p-4", "p-5", "p-live"])]
    assert _panels(board.page(data, "proj")) == {"p-live", "p-5", "p-4"}


def test_the_boards_header_offers_new_task_once():
    data = _every_state()
    html = board.page(data, "proj")
    mast = html.split('<div class="orch-mast">', 1)[1].split('<div class="orch-layout">', 1)[0]
    # One New task button, in the header, that opens the panel's New task section: it names no task.
    assert [ask for ask in _asks(html) if ask[0] == board.NEW_TASK] == [(board.NEW_TASK, board.NEW_BEAD, "")]
    assert _asks(mast) == [(board.NEW_TASK, board.NEW_BEAD, "")]
    assert ">New task</button>" in mast


def test_a_month_page_offers_no_action_and_still_hands_over_the_id(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; a month page never ran a step, and its id was always there to copy.
    # The shell takes a press from the board's own file alone (capture.js takesAsk): a button here would run nothing.
    october = _done_board(tmp_path, monkeypatch).with_name("done-2026-10.html").read_text()
    assert 'data-av-ask="' not in october and 'data-copy="p-1"' in october


def test_a_task_named_from_another_page_is_linked_where_it_is_listed(tmp_path: Path, monkeypatch):
    (tmp_path / "tickets").mkdir()
    (tmp_path / "tickets" / "old.md").write_text("# Old\n")
    (tmp_path / "tickets" / "new.md").write_text("# New\n")
    page = _done_board(
        tmp_path, monkeypatch,
        p_1={"spec_id": "tickets/old.md"},
        p_5={"spec_id": "tickets/new.md"},
        p_3={"deps": [("p-1", "parent-child")]},
        p_2={"deps": [("p-1", "parent-child"), ("p-5", "blocks")]},
    )
    ref = '<a class="orch-ref" href="{}#task={}">'
    board_html, october = page.read_text(), page.with_name("done-2026-10.html").read_text()
    # On the board, a task's parent the Done view left out is a link to the month that lists it, not a button that opens nothing.
    assert "<dt>Part of</dt><dd>" + ref.format("done-2026-10.html", "p-1") in board_html
    # On a month page, a task of the same month is chosen in place, and one the board lists is a link to the board.
    assert '<dt>Part of</dt><dd><button class="orch-ref" type="button" data-task="p-1">' in october
    assert "<dt>Depends on</dt><dd>" + ref.format("index.html", "p-5") in october
    # A ticket's page leads back to its task where that task is listed.
    assert 'href="done-2026-10.html#task=p-1"' in page.with_name("spec-tickets-old.html").read_text()
    assert 'href="index.html#task=p-5"' in page.with_name("spec-tickets-new.html").read_text()


def test_a_view_with_no_tasks_says_how_to_add_one():
    assert "No tasks here." in board.page(_shape([]), "proj")


def test_a_board_with_nothing_to_sweep_has_no_attention_view(tmp_path: Path, monkeypatch):
    issues = [
        _issue("p-1", status="in_progress", updated_at="2026-11-16T09:00:00Z"),
        _issue("p-2", status="closed", closed_at="2026-11-10T00:00:00Z"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON)
    assert data["findings"] == []
    assert [run for run, _, _ in board.tabs(data)] == ["all", "done"]
    assert "Needs attention" not in board.page(data, "proj")


def test_the_attention_view_lists_each_finding_with_its_fix(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; the claim here now carries the lease bd gives one, and its fix is the reclaim as before.
    issues = [
        _issue("p-1", title="ship it", external_ref="gh-417"),
        _issue("p-2", title="<held>", status="in_progress", updated_at="2026-11-10T00:00:00Z", lease_expires_at="2026-11-10T00:05:00Z"),
        _issue("p-3"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON, [_pull(417, "MERGED")])
    views = board.tabs(data)
    assert [run for run, _, _ in views] == ["all", "attention"]
    assert views[1] == ("attention", "Needs attention", {"p-1", "p-2"})
    html = board.page(data, "proj")
    assert html.index('<div class="orch-view" data-run="all"') < html.index('<div class="orch-view" data-run="attention"')
    # The tab counts the findings.
    assert '<span>Needs attention</span><span class="orch-count orch-mono">2</span>' in html
    view = html.split('<div class="orch-view" data-run="attention"')[1].split('<div class="orch-view"')[0].split("</aside>")[0]
    assert view.count('<li class="orch-row orch-finding">') == 2  # one row a finding
    # A row's task is a button that selects it, as in the other lists, and its command is copied by one press.
    assert 'id="r-attention-p-1" name="p-1" data-task="p-1" aria-pressed="false"' in view
    assert '<span class="orch-row-title">&lt;held&gt;</span>' in view
    merged = 'bd close p-1 --reason "PR #417 merged"'
    assert f'data-copy="{escape(merged)}"' in view and 'data-copy="bd reclaim --id p-2"' in view
    assert "orch-board" not in view


def test_a_finding_with_no_bead_or_no_command_still_gets_a_row(tmp_path: Path, monkeypatch):
    issues = [
        _issue("p-1", spec_id="tickets/gone.md"),
        _issue("p-2", status="closed", closed_at="2026-01-01T00:00:00Z"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON)
    assert [(f["bead"], f["rule"]) for f in data["findings"]] == [("p-1", "missing-ticket"), ("", "old-closed")]
    view = board.view._view(data, "attention", "Needs attention", {"p-1"}, hidden=False)
    # One copy button: the missing ticket has no command, and the old beads have no task to select.
    assert view.count("data-copy=") == 1 and 'data-copy="bd export -o .agent-local/archive/beads/2026-11-16.jsonl"' in view
    assert view.count('class="orch-row-task"') == 1


def _asks(html: str) -> list[tuple[str, str, str]]:
    """The ask buttons of a piece of the page, as (verb, bead, detail), in document order."""
    found: list[tuple[str, str, str]] = []

    class Buttons(HTMLParser):
        def handle_starttag(self, tag, attrs):
            held = dict(attrs)
            if "data-av-ask" in held:
                assert tag == "button" and held["type"] == "button"
                found.append((held["data-av-ask"] or "", held.get("data-bead") or "", held.get("data-detail") or ""))

    Buttons().feed(html)
    return found


def _buttons(html: str) -> list[tuple[str, str, str]]:
    """The ask buttons of a piece of the page as a user meets them: (verb, what it reads, its label)."""
    found = re.findall(r'<button [^>]*data-av-ask="([^"]+)"[^>]*aria-label="([^"]*)">([^<]*)</button>', html)
    return [(verb, text, unescape(label)) for verb, label, text in found]


def test_a_fix_button_says_what_it_runs(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; the claim here now carries the lease bd gives one, and its fix is the reclaim as before.
    issues = [
        _issue("p-run", status="in_progress", updated_at="2026-11-10T00:00:00Z", lease_expires_at="2026-11-10T00:05:00Z", external_ref="gh-417"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON, [_pull(417)])
    # A merge runs nothing by itself: the panel shows the pull, and its Confirm merges.
    assert _buttons(board.panel._detail(data["issues"][0], data))[0] == ("merge", "Merge", "Merge the pull request of p-run: the panel asks you to confirm")
    # A fix on a Needs attention row runs its own verb: a reclaim, because only it releases a claim
    # another actor holds.
    view = board.view._view(data, "attention", "Needs attention", set(), hidden=False)
    assert _buttons(view) == [("reclaim", "Reclaim", "Reclaim p-run: runs bd now")]


def test_a_task_with_an_open_pull_has_a_filled_merge_button_in_its_row_and_its_details(tmp_path: Path, monkeypatch):
    live = {"status": "in_progress", "updated_at": "2026-11-16T09:00:00Z"}
    issues = [_issue("p-open", external_ref="gh-417", **live), _issue("p-draft", external_ref="gh-12", **live), _issue("p-none", **live)]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON, [_pull(417), _pull(12, draft=True)])
    table = board.view._table(data, "all", board.ordered(data, {i["id"] for i in data["issues"]}))
    rows = dict(re.findall(r'<li class="orch-row">.*?data-task="([^"]+)"(.*?)</li>', table, re.S))
    button = re.compile(r'<button class="orch-copy orch-primary" type="button" data-av-ask="merge" data-bead="([^"]+)"[^>]*>Merge</button>')
    # Only the row whose pull can be merged has the button, and it is the filled one: the action of the row.
    assert {bead: button.findall(row) for bead, row in rows.items()} == {"p-open": ["p-open"], "p-draft": [], "p-none": []}
    by_id = {i["id"]: i for i in data["issues"]}
    assert button.findall(board.panel._detail(by_id["p-open"], data)) == ["p-open"]
    # Still the bead and nothing that names a pull: the server finds it by the tracker's own ref.
    assert "417" not in button.findall(rows["p-open"])[0]
    # In the graph the task with something to merge is marked on its node, and a draft is marked as one.
    graph = board.view._graph({**data, "edges": [("p-open", "p-none", "blocks"), ("p-draft", "p-none", "blocks")]}, "all", set(by_id))
    assert '<span class="orch-pull orch-pull-ready" title="PR #417, ready to merge">PR #417 · merge</span>' in graph
    assert '<span class="orch-pull" title="PR #12, a draft">PR #12 · draft</span>' in graph and graph.count('class="orch-pull') == 2


def test_only_findings_with_a_safe_fix_offer_an_ask(tmp_path: Path, monkeypatch):
    issues = [
        _issue("p-1", external_ref="gh-417"),
        _issue("p-2", status="in_progress", updated_at="2026-11-10T00:00:00Z", lease_expires_at="2026-11-10T00:05:00Z"),
        _issue("p-3"),
        _issue("p-3.1", status="closed", closed_at="2026-01-01T00:00:00Z", deps=[("p-3", "parent-child")]),
        _issue("p-4", spec_id="tickets/gone.md"),
        # In progress with no lease on it: bd's reclaim never takes it, so its fix is another call and another verb.
        _issue("p-5", status="in_progress", updated_at="2026-11-10T00:00:00Z"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON, [_pull(417, "MERGED")])
    assert [f["rule"] for f in data["findings"]] == ["merged", "stale-claim", "parent-done", "missing-ticket", "stale-claim", "old-closed"]
    view = board.view._view(data, "attention", "Needs attention", set(), hidden=False)
    assert _asks(view) == [
        ("close", "p-1", 'bd close p-1 --reason "PR #417 merged"'),
        ("reclaim", "p-2", "bd reclaim --id p-2"),
        ("close", "p-3", 'bd close p-3 --reason "all children closed"'),
        ("release", "p-5", 'bd update p-5 --status open --assignee "" --force'),
    ]


def test_the_attention_view_keeps_the_boards_completion(tmp_path: Path, monkeypatch):
    issues = [
        _issue("p-1", status="in_progress", updated_at="2026-11-10T00:00:00Z"),
        _issue("p-2", deps=[("p-3", "blocks")]),
        _issue("p-3", status="closed", closed_at="2026-11-10T00:00:00Z"),
        _issue("p-4"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON)
    assert len(data["findings"]) == 1
    html = board.page(data, "proj")
    counts = {}
    for view in html.split('<div class="orch-view" ')[1:]:
        head = view.split(">")[0]
        counts[head.split('data-run="')[1].split('"')[0]] = (
            head.split('data-done="')[1].split('"')[0],
            head.split('data-total="')[1].split('"')[0],
        )
    # One of four is done; the one finding is no count of tasks.
    assert counts["all"] == counts["attention"] == ("1", "4")


WRITTEN = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
NORTH_URL, SOUTH_URL = "http://p-north.localhost:7531/p/n.sig/", "http://p-south.localhost:7531/p/s.sig/"


_HEADS = ["repo", "ready", "starting", "waiting", "held", "working", "needs you", "failed", "stopped", "in review", "done", "cancelled", "findings"]
_NORTH = ["north", "1", "0", "2", "1", "1", "0", "0", "1", "0", "2", "1", "1"]


def test_the_hub_lists_each_repo_with_counts_and_a_link_to_its_board():
    south = _shape([_issue("s-1", updated_at="2026-02-28T08:00:00Z"), _issue("s-2")], ready=["s-1", "s-2"])
    html = board.hub(
        [
            {"project": Path("/work/north"), "url": NORTH_URL, "data": _north()},
            {"project": Path("/work/south"), "url": SOUTH_URL, "data": south},
        ],
        WRITTEN,
    )
    north_row, south_row = _hub_rows(html)
    # Repo, then the states as the head names them, in the order a task lives through them, then findings.
    assert [h.lower() for h in _texts(html, "th")[:13]] == _HEADS
    assert north_row["cells"][:13] == _NORTH
    assert south_row["cells"][:13] == ["south", "2", *["0"] * 11]
    # The last update of any bead in the repo, as a time the page words.
    assert 'datetime="2026-02-27T09:30:00Z"' in html and 'datetime="2026-02-28T08:00:00Z"' in html
    for row, url in ((north_row, NORTH_URL), (south_row, SOUTH_URL)):
        [link] = row["links"]
        # A plain link to another of av's pages: a click is the shell's to follow in the same tab.
        assert link["href"] == url and "target" not in link
    # When it was written, and no button that asks: the hub is no board page.
    assert f'datetime="{WRITTEN.isoformat()}"' in html
    assert "data-av-ask" not in html


def _texts(html: str, tag: str) -> list[str]:
    """The text of every `tag` element, in page order."""
    found: list[str] = []

    class Reader(HTMLParser):
        depth = 0

        def handle_starttag(self, name, attrs):
            if name == tag:
                found.append("")
                self.depth += 1

        def handle_endtag(self, name):
            if name == tag:
                self.depth -= 1

        def handle_data(self, data):
            if self.depth:
                found[-1] += data

    Reader().feed(html)
    return [text.strip() for text in found]


def test_the_hub_keeps_a_repo_whose_tracker_cannot_be_read():
    html = board.hub(
        [
            {"project": Path("/work/broken"), "url": SOUTH_URL, "data": None},
            {"project": Path("/work/north"), "url": NORTH_URL, "data": _north()},
        ],
        WRITTEN,
    )
    broken, north_row = _hub_rows(html)
    assert broken["cells"][0] == "broken"
    assert "could not be read" in broken["cells"][1]
    assert [link["href"] for link in broken["links"]] == [SOUTH_URL]
    assert north_row["cells"][:13] == _NORTH
    assert [link["href"] for link in north_row["links"]] == [NORTH_URL]


def test_the_hub_escapes_repo_names():
    name = '<img src=x onerror="alert(1)">'
    html = board.hub([{"project": Path("/work/a&b") / name, "url": NORTH_URL + "?a=1&b=<2>", "data": _north()}], WRITTEN)
    assert "<img" not in html and "&b=<2>" not in html and "/work/a&b" not in html
    [row] = _hub_rows(html)
    # The parser hands back what was escaped: the name as it is on disk, the address as it was given.
    assert row["cells"][0] == name
    assert row["links"][0]["href"] == NORTH_URL + "?a=1&b=<2>"
    assert escape(str(Path("/work/a&b") / name)) in html


def test_the_board_and_its_month_and_ticket_pages_link_back_to_the_hub(tmp_path: Path, monkeypatch):
    """Each page a board holds carries a link to the hub's address when `refresh` has one to pass —
    the hub is among av's pages — and no link when it is not."""
    # red-first: exempt preservation; the test imports render itself, which the board package no longer does.
    hub = "http://hub-id.localhost:7531/p/h.sig/"
    data = _shape([_issue("p-1"), _issue("p-2", status="closed", closed_at="2026-11-05T00:00:00Z")])
    boards = f'<a class="orch-run" href="{hub}">'
    for html in (board.page(data, "proj", hub=hub), board.page(data, "proj", month="2026-11", hub=hub)):
        assert boards in html and ">Boards</a>" in html
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>ticket</h1>")
    spec = tmp_path / "spec.md"
    spec.write_text("# t\n")
    ticket = board.spec_page("spec.md", spec, ["p-1"], hub=hub)
    assert f'href="{hub}"' in ticket and ">Boards</span></a>" in ticket
    # No hub among av's pages: no link is drawn.
    assert "Boards" not in board.page(data, "proj") and "Boards" not in board.page(data, "proj", month="2026-11")
    assert "Boards" not in board.spec_page("spec.md", spec, ["p-1"])


def test_the_quiet_mark_and_the_sweep_share_one_threshold(monkeypatch):
    # red-first: exempt preservation; the test imports sweep itself, which the board package no longer does.
    held = _shape([_issue("p-1", status="in_progress", updated_at="2026-11-16T09:00:00Z")])
    held["findings"] = []
    mark = 'hasAttribute("data-running") && s >= {}'
    assert mark.format(2 * 86400) in board.page(held, "proj") and "no update in 2 days or more" in board.page(held, "proj")
    monkeypatch.setattr(sweep, "STALE", timedelta(days=3))
    html = board.page(held, "proj")
    assert mark.format(3 * 86400) in html and "no update in 3 days or more" in html
    assert mark.format(2 * 86400) not in html and "2 days" not in html
