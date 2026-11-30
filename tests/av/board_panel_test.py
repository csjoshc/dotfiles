"""`av board`: one task's side panel (`board/panel.py`), its facts and relations, the permission card and
the action bar. Pure."""

import re
from datetime import UTC, datetime
from html import escape, unescape
from pathlib import Path

import pytest
from avlib import acp, act, board, pulls, terminal
from board_support import (
    _NOON,
    _asking,
    _bar,
    _collected,
    _detail_of,
    _every_state,
    _issue,
    _pull,
    _shape,
    _started,
    _states,
    _tracked,
    _url,
)
from fake_bd import FakeBd

pytestmark = pytest.mark.pure


# A few words of each action's sentence (board.ACTIONS), so a sentence beside the wrong button is caught.
_SAYS = {
    "start": "worktree and branch",
    "trust_start": "trust",
    "reply": "as a message",
    "diff": "diff of the task's branch",
    "allow": "permission request",
    "deny": "permission request",
    "terminal": "Copies the command",
    "stop": "The worktree, branch and any PR stay",
    "resume": "with its history",
    "try_again": "the message that failed is kept",
    "merge": "merges the PR",
    "review": "Starts a reviewer agent",
    "cancel": "keeps the branch",
    "reopen": "back to Stopped",
}


def test_each_state_offers_only_its_actions_and_says_what_each_changes():
    data = _every_state()
    bars = {bead: _bar(_detail_of(data, bead)) for bead in _states(data)}
    offered = {bead: [(action, filled, label) for action, filled, label, _ in bar] for bead, bar in bars.items()}
    copy = ("terminal", False, "Copy attach command")
    working = [("reply", True, "Reply"), ("diff", False, "View changes"), copy, ("stop", False, "Stop"), ("cancel", False, "Cancel")]
    stopped = [("resume", True, "Resume"), ("reply", False, "Reply"), ("diff", False, "View changes"), copy, ("cancel", False, "Cancel")]
    assert offered == {
        "p-ready": [("start", True, "Start"), ("cancel", False, "Cancel")],
        "p-starting": [("cancel", False, "Cancel")],
        "p-blocked": [("cancel", False, "Cancel")],
        "p-deferred": [("cancel", False, "Cancel")],
        "p-held": [],
        "p-working": working,
        "p-terminal": stopped,
        "p-asks": [("allow", True, "Allow"), ("deny", True, "Deny"), *working[1:]],
        "p-idle": working,
        "p-failed": [("try_again", True, "Try again"), ("diff", False, "View changes"), ("cancel", False, "Cancel")],
        "p-stopped": stopped,
        # A draft has no Merge: GitHub does not merge one.
        "p-review": [("merge", True, "Merge"), ("diff", False, "View changes"), ("review", False, "Request review"), ("reply", False, "Reply"), copy, ("cancel", False, "Cancel")],
        "p-draft": [("diff", False, "View changes"), ("review", False, "Request review"), ("reply", False, "Reply"), ("resume", False, "Resume"), ("cancel", False, "Cancel")],
        "p-landed": [],
        "p-closed": [],
        "p-cancelled": [("reopen", True, "Reopen")],
    }
    # Merge is its own button, unchanged: it opens av's panel, and names the bead alone.
    assert '<button class="orch-copy orch-primary" type="button" data-av-ask="merge" data-bead="p-review" aria-label="' in _detail_of(data, "p-review")
    # Each button stands beside its own sentence, and no other button is in the panel.
    for bead, bar in bars.items():
        assert all(_SAYS[action] in effect for action, _, _, effect in bar), bead
        assert _detail_of(data, bead).count("data-av-ask=") == len(bar), bead
    # The sentence is the button's description to a reader that hears it.
    assert 'data-av-ask="start" data-bead="p-ready" aria-describedby="e-p-ready-start">Start</button><p class="orch-effect" id="e-p-ready-start">' in _detail_of(data, "p-ready")
    assert board.actions(next(i for i in data["issues"] if i["id"] == "p-review"), data) == ("merge", "diff", "review", "reply", "terminal", "cancel")


def test_a_task_whose_branch_has_an_open_pull_is_in_review(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", status="in_progress", **_started("task/p-1")), _issue("p-2", **_started("task/p-2"))]
    listed = [
        _pull(29, "CLOSED", head="task/p-1"),
        _pull(30, head="task/p-1"),
        _pull(31, head="task/other"),
        # Two closed pulls of one branch and no open one: the newest is the task's.
        _pull(40, "CLOSED", head="task/p-2"),
        _pull(41, "MERGED", head="task/p-2"),
    ]
    _, data, calls = _tracked(tmp_path, monkeypatch, issues, listed)
    assert calls == [tmp_path]
    assert {bead: pull["number"] for bead, pull in data["pulls"].items()} == {"p-1": 30, "p-2": 41}
    task = data["issues"][0]
    assert board.task_state(task, data) == "in_review"
    link = f'<dt>Pull request</dt><dd><a href="{_url(30)}" target="_blank" rel="noopener">PR #30' + board.parts._icon("out") + "</a> open</dd>"
    assert link in _detail_of(data, "p-1")


def test_an_external_ref_wins_over_the_branchs_pull(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; a ref named the task's pull before a branch could, and it still wins over one.
    issues = [
        _issue("p-1", status="in_progress", external_ref="gh-417", **_started("task/p-1")),
        # A ref gh does not know still wins: the branch's pull is not taken in its place.
        _issue("p-2", status="in_progress", external_ref="gh-999", **_started("task/p-2")),
    ]
    _, data, _ = _tracked(tmp_path, monkeypatch, issues, [_pull(417, "MERGED"), _pull(30, head="task/p-1"), _pull(31, head="task/p-2")])
    assert {bead: pull["number"] for bead, pull in data["pulls"].items()} == {"p-1": 417}
    assert "PR #417" in _detail_of(data, "p-1") and "PR #30" not in _detail_of(data, "p-1")


def test_only_the_boards_cancel_reason_reads_as_cancelled():
    issues = [
        _issue("p-cancelled", status="closed", close_reason=board.CANCEL_REASON),
        _issue("p-landed", status="closed", close_reason="landed 0a1b2c3 on feat/x"),
    ]
    data = _shape(issues)
    assert _states(data) == {"p-cancelled": "cancelled", "p-landed": "done"}
    assert _bar(_detail_of(data, "p-cancelled")) == [("reopen", True, "Reopen", board.ACTIONS["reopen"][1])]
    assert "<button" not in _detail_of(data, "p-landed").split('<p class="orch-facts">')[1]


def test_a_done_task_with_a_merged_pull_links_it_and_offers_nothing():
    data = _shape([_issue("p-1", status="closed", close_reason="PR #41 merged", **_started("task/p-1"))])
    data["pulls"] = {"p-1": {"number": 41, "state": "merged", "url": _url(41), "branch": "task/p-1"}}
    detail = _detail_of(data, "p-1")
    assert board.task_state(data["issues"][0], data) == "done"
    assert f'<a href="{_url(41)}" target="_blank" rel="noopener">PR #41' in detail
    assert "data-av-ask" not in detail


def test_a_task_held_outside_the_board_offers_nothing():
    data = _shape([_issue("p-1", status="in_progress", assignee="todo-drive")])
    [task] = data["issues"]
    assert board.task_state(task, data) == "held" and board.actions(task, data) == ()
    detail = _detail_of(data, "p-1")
    assert '<span class="orch-chip-text">Held by todo-drive</span>' in detail
    assert "data-av-ask" not in detail


def test_in_review_still_offers_what_the_tasks_agent_needs():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_session="s-1"))])
    [task] = data["issues"]
    data["pulls"] = {"p-1": {"number": 30, "state": "open", "url": _url(30), "branch": "task/p-1"}}
    # Its agent asks a permission after the pull opened: the card and its answers are there, and no Reply talks past it.
    data["agents"] = {"p-1": _asking("git push origin task/p-1")}
    assert board.task_state(task, data) == "in_review"
    assert board.actions(task, data) == ("allow", "deny", "merge", "diff", "review", "terminal", "cancel")
    detail = _detail_of(data, "p-1")
    assert 'aria-label="Permission request"' in detail and "git push origin task/p-1" in detail
    assert [(action, filled) for action, filled, _, _ in _bar(detail)][:3] == [("allow", True), ("deny", True), ("merge", True)]
    assert '<span class="orch-chip-text">In review, its agent asks a permission</span>' in detail
    # Its agent failed: Try again is there, as on a Failed task, in place of a Reply nothing would read.
    data["agents"] = {"p-1": {"status": "failed", "cause": "the login expired"}}
    assert board.actions(task, data) == ("merge", "diff", "review", "try_again", "cancel")
    assert '<span class="orch-chip-text">In review, its agent failed: the login expired</span>' in _detail_of(data, "p-1")
    # An agent that works, or none: as before.
    data["agents"] = {"p-1": {"status": "working"}}
    assert board.actions(task, data) == ("merge", "diff", "review", "reply", "terminal", "cancel")
    assert '<span class="orch-chip-text">In review</span>' in _detail_of(data, "p-1")


def test_reply_is_offered_where_the_table_offers_it():
    # red-first: exempt preservation; the hand-off is now a run record with no agent, which base reads as Stopped too: test_a_handed_off_task_shows_copy_and_resume pins the change.
    data = _every_state()
    bars = {bead: _bar(_detail_of(data, bead)) for bead in _states(data)}
    replies = {bead: filled for bead, bar in bars.items() for action, filled, _, _ in bar if action == "reply"}
    # Working, Needs you while no permission is asked, In review (a draft too) and Stopped: filled where the agent
    # waits for it, or works on, and outlined where something else moves the task on.
    assert replies == {"p-working": True, "p-terminal": False, "p-idle": True, "p-stopped": False, "p-review": False,
                       "p-draft": False}
    # A Stopped task's Resume says that a Reply resumes it too, with the reply as the agent's next message.
    [resume] = [effect for action, _, _, effect in bars["p-stopped"] if action == "resume"]
    assert "A Reply also resumes it" in resume and "next message" in resume


def test_a_handed_off_task_shows_copy_and_resume():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_session="s-1", av_terminal="copied"))])
    [task] = data["issues"]

    detail = _detail_of(data, "p-1")

    assert board.task_state(task, data) != "working" and "Working" not in detail
    assert 'title="Handed to a terminal"' in detail
    bar = {action: (filled, label, effect) for action, filled, label, effect in _bar(detail)}
    assert bar["terminal"][1] == "Copy attach command" and bar["resume"][:2] == (True, "Resume")
    assert "stop" not in bar
    # Resume takes the conversation back, which two writers would break.
    assert "quit it in the terminal first" in bar["resume"][2]
    # The copy action is a clipboard icon, named and titled for a reader and a pointer.
    [button] = re.findall(r'<button [^>]*data-av-ask="terminal"[^>]*>.*?</button>', detail)
    assert 'aria-label="Copy attach command"' in button and 'title="Copy attach command"' in button and "<svg" in button
    # In review, it keeps both: the pull's Merge does not take the conversation back.
    data["pulls"] = {"p-1": {"number": 30, "state": "open", "url": _url(30), "branch": "task/p-1"}}
    assert board.actions(task, data) == ("merge", "diff", "review", "reply", "resume", "terminal", "cancel")


def test_copy_attach_command_says_why_it_is_disabled(tmp_path: Path, monkeypatch):
    bd = FakeBd(datetime(2026, 11, 16, 12, 0, tzinfo=UTC))
    run = {"av_worktree": str(tmp_path / ".worktrees" / "x"), "av_branch": "task/x", "av_base": "main", "av_session": "s-1"}
    codex = bd.create("on codex", metadata={**run, "av_harness": "codex"})
    devin = bd.create("on devin", metadata={**run, "av_harness": "devin"})
    for bead in (codex, devin):
        assert bd.run(f"bd update {bead} --status in_progress") == 0
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: bd.answer(project, *args))
    monkeypatch.setattr(board.inputs, "_fix", lambda project, argv: bd.run(argv) == 0)
    monkeypatch.setattr(act.press, "_bd", lambda project, argv: (bd.run(argv), ""))
    monkeypatch.setattr(pulls, "_gh", lambda project: "[]")
    monkeypatch.setattr(acp, "offers", lambda project: {})
    monkeypatch.setattr(acp, "statuses", lambda project: {codex: {"status": "working"}, devin: {"status": "working"}})
    released: list[str] = []
    monkeypatch.setattr(acp, "release", released.append)
    no_resume = "devin has no command that continues this conversation in a terminal"

    def offered() -> dict[str, tuple[bool, str]]:
        """Each task's Copy attach command as the board draws it: (disabled, the sentence beside it)."""
        got = board.collect(tmp_path)
        assert got is not None
        html = {i["id"]: board.panel._detail(i, got[1]) for i in got[1]["issues"]}
        out = {}
        for bead, detail in html.items():
            button = re.search(r'<button [^>]*data-av-ask="terminal"[^>]*>.*?<p class="orch-effect"[^>]*>([^<]+)</p>', detail)
            assert button is not None
            out[bead] = (" disabled" in button[0].split(">")[0], unescape(button[1]))
        return out

    # Codex continues its conversation in any terminal, with no Rex; devin has no command for it.
    monkeypatch.setattr(terminal, "available", lambda: terminal.NEEDS)
    assert offered() == {codex: (False, board.ACTIONS["terminal"][1]), devin: (True, f"{no_resume}.")}
    with pytest.raises(act.Refused, match=f"^{no_resume}$"):
        act.step(tmp_path, "terminal", devin)
    assert released == []


def test_the_card_shows_the_request_exactly_with_invisible_characters_named():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1"))])
    command = "echo safe\u202e ;rm -rf ~ \u200b ```` done"
    data["agents"] = {"p-1": _asking(command)}

    detail = _detail_of(data, "p-1")

    card = re.search(r'<section class="orch-ask" aria-label="Permission request">(.*?)</section>', detail, re.S)
    assert card is not None and detail.index('class="orch-ask"') < detail.index('class="orch-actions"')
    assert "<h3>The agent wants to run a command</h3>" in card[1]
    drawn = re.search(r'<pre class="orch-ask-shown"><code>(.*?)</code></pre>', card[1], re.S)
    assert drawn is not None
    shown = unescape(drawn[1])
    assert shown == "`````\necho safe⟨U+202E⟩ ;rm -rf ~ ⟨U+200B⟩ ```` done\n`````"
    assert "\u202e" not in detail and "\u200b" not in detail
    # An unknown kind is said in the agent's own title, its invisible characters named too.
    data["agents"] = {"p-1": _asking("ls", kind="think", title="Look\u200baround")}
    assert "<h3>The agent asks: Look⟨U+200B⟩around</h3>" in _detail_of(data, "p-1")


def test_start_reads_trust_and_start_when_the_folder_needs_trust():
    data = _shape([_issue("p-1"), _issue("p-2", metadata={"av_harness": "claude"})])
    one, two = data["issues"]
    primary = lambda bead: _bar(_detail_of(data, bead))[0][:3]  # noqa: E731
    assert primary("p-1") == ("start", True, "Start")
    data["trust"] = {"codex": {"folder": "/work"}}
    # The default harness is Codex: an offer for it is the task's.
    assert primary("p-1") == ("trust_start", True, "Trust and start")
    assert board.actions(one, data) == ("trust_start", "cancel")
    # A task whose harness is another is offered Start: the offer is not for its harness.
    assert primary("p-2") == ("start", True, "Start")
    data["trust"] = {"claude": {"folder": "/work"}}
    assert primary("p-1") == ("start", True, "Start") and board.actions(two, data)[0] == "trust_start"


def test_a_failed_attempt_leaves_a_task_with_no_run_ready_and_its_detail_says_why():
    # `todo.py record` leaves `FAILED:`/`BLOCKED:` as the bead's last note and releases it. The board's
    # own Failed is its agent failing; a drive's failed attempt leaves the task Ready, and says so.
    why = "FAILED: the push gate found a stale unit"
    issues = [_issue("p-fail", title="ship it", notes=f"ran it\n{why}"), _issue("p-noted", notes="FAILED: old news\npicked it up again")]
    data = _shape(issues, ready=["p-fail", "p-noted"])
    assert _states(data) == {"p-fail": "ready", "p-noted": "ready"}
    detail = _detail_of(data, "p-fail")
    assert f"<dt>Last attempt</dt><dd><code>{escape(why)}</code></dd>" in detail
    # The full notes stay in the Notes field; the entry repeats only the marker line.
    assert f"<h3>Notes</h3><p>ran it\n{escape(why)}</p>" in detail
    # A note after the marker is the newer word.
    assert "Last attempt" not in _detail_of(data, "p-noted")


def test_details_show_what_a_task_is_part_of_depends_on_and_is_required_by():
    issues = [
        _issue("p-9.1", title="child", deps=[("p-9", "parent-child"), ("p-8", "blocks")]),
        _issue("p-9", title="epic", issue_type="epic"),
        _issue("p-8"),
    ]
    data = _shape(issues, ready=["p-9", "p-8"])
    by_id = {i["id"]: i for i in data["issues"]}
    child, blocker = board.panel._detail(by_id["p-9.1"], data), board.panel._detail(by_id["p-8"], data)
    ref = '<button class="orch-ref" type="button" data-task="{}">'
    assert "<dt>Part of</dt><dd>" + ref.format("p-9") in child
    assert "<dt>Depends on</dt><dd>" + ref.format("p-8") in child and 'data-state="waiting"' in child
    assert "<dt>Required by</dt><dd>" + ref.format("p-9.1") in blocker
    # The row's chip names the blockers too, and nothing at the row's end repeats them.
    page = board.page(data, "proj")
    assert '<span class="orch-chip-text">Waiting on 8</span>' in page and "orch-side-note\">needs" not in page
    # A relation with nothing in it takes no row.
    assert "Depends on" not in blocker and "Required by" not in child


def test_details_say_when_a_task_last_moved():
    # red-first: exempt preservation; the times were shown before the step commands left the panel.
    issues = [
        _issue("p-run", status="in_progress", started_at="2026-11-02T00:00:00Z", updated_at="2026-11-03T00:00:00Z"),
        _issue("p-done", status="closed", closed_at="2026-11-04T00:00:00Z"),
    ]
    data = _shape(issues)
    by_id = {i["id"]: i for i in data["issues"]}
    running = board.panel._detail(by_id["p-run"], data)
    # The last move of a held task is marked, so the page can flag one that has gone quiet.
    assert 'Updated <span class="orch-stale" hidden>' in running
    assert '<time class="ago" datetime="2026-11-03T00:00:00Z" data-running>' in running
    # One time a task: its last move, which for a closed one is when it closed.
    assert 'Closed <time class="ago" datetime="2026-11-04T00:00:00Z">' in board.panel._detail(by_id["p-done"], data)


def test_details_link_the_pull_a_bead_tracks_and_say_its_state(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", external_ref="gh-417"), _issue("p-2", external_ref="GH-12")]
    _, data, calls = _tracked(tmp_path, monkeypatch, issues, [_pull(417, "MERGED"), _pull(12, draft=True)])
    assert calls == [tmp_path]
    assert data["pulls"]["p-1"] == {"number": 417, "state": "merged", "url": "https://github.com/o/r/pull/417"}
    by_id = {i["id"]: i for i in data["issues"]}
    link = '<dt>Tracks</dt><dd><a href="https://github.com/o/r/pull/{0}" target="_blank" rel="noopener">PR #{0}' + board.parts._icon("out") + "</a> {1}</dd>"
    assert link.format(417, "merged") in board.panel._detail(by_id["p-1"], data)
    assert link.format(12, "draft") in board.panel._detail(by_id["p-2"], data)


def test_a_ref_gh_does_not_know_is_shown_as_written(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", external_ref="gh-999"), _issue("p-2", external_ref="jira-9")]
    _, data, _ = _tracked(tmp_path, monkeypatch, issues, [_pull(417)])
    by_id = {i["id"]: i for i in data["issues"]}
    assert "<dt>Tracks</dt><dd><code>gh-999</code></dd>" in board.panel._detail(by_id["p-1"], data)
    assert "<dt>Tracks</dt><dd><code>jira-9</code></dd>" in board.panel._detail(by_id["p-2"], data)
    # Data shaped without collect (no gh answer at all) renders the same way.
    bare = _shape(issues)
    assert "<dt>Tracks</dt><dd><code>gh-999</code></dd>" in board.panel._detail(bare["issues"][0], bare)


def test_a_merge_button_is_offered_for_an_open_pull_and_carries_the_bead_only(tmp_path: Path, monkeypatch):
    live = {"status": "in_progress", "updated_at": "2026-11-16T09:00:00Z"}
    issues = [
        _issue("p-open", external_ref="gh-417", **live),
        _issue("p-draft", external_ref="gh-12", **live),
        _issue("p-merged", external_ref="gh-9", **live),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON, [_pull(417), _pull(12, draft=True), _pull(9, "MERGED")])
    merges: dict[str, list[tuple[dict, str]]] = {}
    for issue in data["issues"]:
        found = re.findall(r'<button ([^>]*data-av-ask="merge"[^>]*)>([^<]*)</button>', board.panel._detail(issue, data))
        merges[issue["id"]] = [(dict(re.findall(r'([\w-]+)="([^"]*)"', attributes)), text) for attributes, text in found]
    assert merges["p-draft"] == merges["p-merged"] == []
    [(held, text)] = merges["p-open"]
    assert text == "Merge"
    # The verb and the bead, and nothing that names a pull: no address, no number, no command.
    assert {name: value for name, value in held.items() if name.startswith("data-")} == {"data-av-ask": "merge", "data-bead": "p-open"}
    assert not any(part in value for value in held.values() for part in ("http", "417", "gh"))
