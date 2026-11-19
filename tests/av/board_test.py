"""`av board`: shaping a bd snapshot and rendering it as a page. Pure."""

import json
import os
import re
import threading
import time
from datetime import UTC, datetime, timedelta
from html import escape, unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest
from avlib import acp, act, board, pulls, render, sweep, terminal
from fake_bd import FakeBd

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


def _order(data, ids=None):
    ids = ids or {i["id"] for i in data["issues"]}
    return [(i["id"], indent) for i, indent in board.ordered(data, ids)]


def _started(branch: str, **meta: str) -> dict:
    """The run record a start from the board leaves in a bead's metadata, as `bd export` carries it."""
    return {"metadata": {"av_worktree": f"/work/{branch}", "av_branch": branch, "av_base": "main", "todo_touched": "x", **meta}}


def _url(number: int) -> str:
    return f"https://github.com/o/r/pull/{number}"


def _asking(command: str = "rm -rf build", **tool) -> dict:
    """A live agent waiting on a permission request for an execute of `command`, as acp draws its card."""
    options = [{"optionId": "y", "kind": "allow_once"}, {"optionId": "n", "kind": "reject_once"}]
    request = acp.card(7, {"title": "Run it", "kind": "execute", "rawInput": {"command": command}, **tool}, options)
    assert isinstance(request, dict)
    return {"status": "waiting", "request": request}


def _every_state() -> dict:
    """A board with one task in each row of the state table: bead id -> the state it is in."""
    issues = [
        _issue("p-ready"),
        _issue("p-starting", status="in_progress", **_started("task/starting")),
        _issue("p-blocked", deps=[("p-ready", "blocks")]),
        _issue("p-deferred", status="deferred", defer_until="2026-12-01T00:00:00Z"),
        _issue("p-held", status="in_progress", assignee="drive"),
        _issue("p-working", status="in_progress", **_started("task/working")),
        _issue("p-terminal", status="in_progress", **_started("task/terminal", av_terminal="copied")),
        _issue("p-asks", status="in_progress", **_started("task/asks")),
        _issue("p-idle", status="in_progress", **_started("task/idle")),
        _issue("p-failed", status="in_progress", **_started("task/failed")),
        _issue("p-stopped", status="in_progress", **_started("task/stopped")),
        _issue("p-review", status="in_progress", **_started("task/review")),
        _issue("p-draft", status="in_progress", external_ref="gh-12", **_started("task/draft")),
        _issue("p-landed", status="closed", close_reason="landed 0a1b2c3 on feat/x", closed_at="2026-11-10T00:00:00Z"),
        _issue("p-closed", status="closed", close_reason="Closed from the board", closed_at="2026-11-10T00:00:00Z"),
        _issue("p-cancelled", status="closed", close_reason=board.CANCEL_REASON, closed_at="2026-11-10T00:00:00Z"),
    ]
    data = _shape(issues, ready=["p-ready"])
    data["agents"] = {
        "p-starting": {"status": "starting"},
        "p-working": {"status": "working", "detail": "running the tests"},
        "p-asks": _asking(),
        "p-idle": {"status": "idle"},
        "p-failed": {"status": "failed", "cause": "the login expired"},
        "p-review": {"status": "working"},
    }
    data["pulls"] = {
        "p-review": {"number": 30, "state": "open", "url": _url(30), "branch": "task/review"},
        "p-draft": {"number": 12, "state": "draft", "url": _url(12)},
    }
    return data


def _states(data: dict) -> dict[str, str]:
    return {i["id"]: board.task_state(i, data) for i in data["issues"]}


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


def _named(attrs: str) -> str:
    """A button's accessible name, from its attributes."""
    found = re.search(r' aria-label="([^"]+)"', attrs)
    assert found, attrs
    return found[1]


def _bar(html: str) -> list[tuple[str, bool, str, str]]:
    """The action bar of a side panel as a reader meets it: (action, filled, what the button reads, the
    sentence beside it), in order."""
    found = re.findall(
        r'<div class="orch-action"><button class="orch-copy( orch-primary)?" type="button" '
        r'data-av-ask="([a-z_]+)" data-bead="[^"]+"([^>]*)>(<svg .*?</svg>|[^<]+)</button>'
        r'<p class="orch-effect" id="[^"]+">([^<]+)</p></div>',
        html,
    )
    # An icon's button reads as its accessible name.
    named = [(action, filled, _named(attrs) if inner.startswith("<svg") else inner, effect) for filled, action, attrs, inner, effect in found]
    return [(action, bool(filled), unescape(label), unescape(effect)) for action, filled, label, effect in named]


def _detail_of(data: dict, bead: str) -> str:
    return board.panel._detail(next(i for i in data["issues"] if i["id"] == bead), data)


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
        "p-review": [("merge", True, "Merge"), ("diff", False, "View changes"), ("reply", False, "Reply"), copy, ("cancel", False, "Cancel")],
        "p-draft": [("diff", False, "View changes"), ("reply", False, "Reply"), ("resume", False, "Resume"), ("cancel", False, "Cancel")],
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
    assert board.actions(next(i for i in data["issues"] if i["id"] == "p-review"), data) == ("merge", "diff", "reply", "terminal", "cancel")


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
    assert "Waiting" not in _detail_of(data, "p-1")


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


def test_needs_you_offers_allow_and_deny_only_for_a_permission():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1"))])
    [task] = data["issues"]
    data["agents"] = {"p-1": _asking("git push origin task/p-1")}
    asked = board.actions(task, data)
    assert asked[:2] == ("allow", "deny") and "reply" not in asked
    data["agents"] = {"p-1": {"status": "waiting"}}
    assert board.actions(task, data)[0] == "reply"
    assert [(action, filled) for action, filled, _, _ in _bar(_detail_of(data, "p-1"))][0] == ("reply", True)


def test_in_review_still_offers_what_the_tasks_agent_needs():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_session="s-1"))])
    [task] = data["issues"]
    data["pulls"] = {"p-1": {"number": 30, "state": "open", "url": _url(30), "branch": "task/p-1"}}
    # Its agent asks a permission after the pull opened: the card and its answers are there, and no Reply talks past it.
    data["agents"] = {"p-1": _asking("git push origin task/p-1")}
    assert board.task_state(task, data) == "in_review"
    assert board.actions(task, data) == ("allow", "deny", "merge", "diff", "terminal", "cancel")
    detail = _detail_of(data, "p-1")
    assert 'aria-label="Permission request"' in detail and "git push origin task/p-1" in detail
    assert [(action, filled) for action, filled, _, _ in _bar(detail)][:3] == [("allow", True), ("deny", True), ("merge", True)]
    assert '<span class="orch-chip-text">In review, its agent asks a permission</span>' in detail
    # Its agent failed: Try again is there, as on a Failed task, in place of a Reply nothing would read.
    data["agents"] = {"p-1": {"status": "failed", "cause": "the login expired"}}
    assert board.actions(task, data) == ("merge", "diff", "try_again", "cancel")
    assert '<span class="orch-chip-text">In review, its agent failed: the login expired</span>' in _detail_of(data, "p-1")
    # An agent that works, or none: as before.
    data["agents"] = {"p-1": {"status": "working"}}
    assert board.actions(task, data) == ("merge", "diff", "reply", "terminal", "cancel")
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
    assert board.actions(task, data) == ("merge", "diff", "reply", "resume", "terminal", "cancel")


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
    views = board.runs(_shape(issues))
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
    assert '<progress max="2" value="1"></progress><span class="orch-mono">1 / 2 done</span>' in board.page(data, "proj")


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


def test_ids_are_shown_without_the_prefix_they_all_share():
    assert _shape([_issue("proj-a1"), _issue("proj-b2.1")])["prefix"] == "proj-"
    # Two prefixes, or an id with none: every id is shown whole.
    assert _shape([_issue("proj-a1"), _issue("other-b2")])["prefix"] == ""
    assert _shape([_issue("proj-a1"), _issue("plain")])["prefix"] == ""
    assert board.parts._code("proj-a1", "proj-") == '<code translate="no" title="proj-a1">a1</code>'


def test_the_done_view_lists_the_last_closed_first_and_no_more_than_it_shows(monkeypatch):
    issues = [_issue("p-live")] + [
        _issue(f"p-{n}", status="closed", closed_at=f"2026-11-{n:02d}T00:00:00Z") for n in range(1, 6)
    ]
    monkeypatch.setattr(board.state, "DONE_SHOWN", 3)
    data = _shape(issues)
    assert board.runs(data)[-1] == ("done", "Done", {"p-5", "p-4", "p-3"})
    html = board.view._view(data, "done", "Done", {"p-5", "p-4", "p-3"}, hidden=False)
    assert [html.index(f'data-task="p-{n}"') for n in (5, 4, 3)] == sorted(html.index(f'data-task="p-{n}"') for n in (5, 4, 3))
    assert "last 3 of 5" in html and "orch-board" not in html
    # Nothing closed, or nothing live: the one list there is says it all.
    assert [run for run, _, _ in board.runs(_shape([_issue("p-1")]))] == ["all"]
    assert [run for run, _, _ in board.runs(_shape([_issue("p-1", status="closed")]))] == ["all"]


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
    assert [(run, sorted(ids)) for run, _, ids in board.runs(data)] == [("done", ["p-4", "p-5", "p-live"])]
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


def test_a_view_with_no_tasks_says_how_to_add_one():
    assert "No tasks here." in board.page(_shape([]), "proj")


def test_snapshot_path_lives_next_to_the_page(tmp_path: Path):
    snap = board.page_path(tmp_path)
    assert snap.name == "index.html" and board.snapshot_path(snap).name == "snapshot.txt"


def _tracked(tmp_path: Path, monkeypatch, issues, listed):
    """board.collect over these issues with gh answering `listed`; the calls to gh are returned too."""
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    calls: list[Path] = []

    def gh(project):
        calls.append(project)
        return json.dumps(listed)

    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    monkeypatch.setattr(pulls, "_gh", gh)
    got = board.collect(tmp_path, tmp_path / "out" / "index.html")
    assert got is not None
    return got[0], got[1], calls


def _pull(number, state="OPEN", draft=False, head=None):
    listed = {"number": number, "state": state, "isDraft": draft, "url": f"https://github.com/o/r/pull/{number}", "title": "t"}
    return listed | ({"headRefName": head} if head else {})


def test_gh_is_not_asked_when_no_bead_tracks_a_pull(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1"), _issue("p-2", external_ref="jira-9"), _issue("p-3", external_ref="gh-x")]
    _, data, calls = _tracked(tmp_path, monkeypatch, issues, [_pull(417)])
    assert calls == [] and data["pulls"] == {}
    assert not (tmp_path / "out").exists()


def test_details_link_the_pull_a_bead_tracks_and_say_its_state(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", external_ref="gh-417"), _issue("p-2", external_ref="GH-12")]
    _, data, calls = _tracked(tmp_path, monkeypatch, issues, [_pull(417, "MERGED"), _pull(12, draft=True)])
    assert calls == [tmp_path]
    assert data["pulls"]["p-1"] == {"number": 417, "state": "merged", "url": "https://github.com/o/r/pull/417"}
    by_id = {i["id"]: i for i in data["issues"]}
    link = '<dt>Tracks</dt><dd><a href="https://github.com/o/r/pull/{0}" target="_blank" rel="noopener">PR #{0}' + board.parts._icon("out") + "</a> {1}</dd>"
    assert link.format(417, "merged") in board.panel._detail(by_id["p-1"], data)
    assert link.format(12, "draft") in board.panel._detail(by_id["p-2"], data)


def test_a_pull_that_merges_moves_the_snapshot(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", external_ref="gh-417")]
    before, _, _ = _tracked(tmp_path, monkeypatch, issues, [_pull(417)])
    # Within the minute gh is not asked again, and the same answer is the same snapshot.
    assert _tracked(tmp_path, monkeypatch, issues, [_pull(417, "MERGED")])[0] == before
    old = (tmp_path / "out" / ".pulls.json").stat().st_mtime - 61
    os.utime(tmp_path / "out" / ".pulls.json", (old, old))
    after, data, _ = _tracked(tmp_path, monkeypatch, issues, [_pull(417, "MERGED")])
    assert after != before and data["pulls"]["p-1"]["state"] == "merged"


def test_a_ref_gh_does_not_know_is_shown_as_written(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", external_ref="gh-999"), _issue("p-2", external_ref="jira-9")]
    _, data, _ = _tracked(tmp_path, monkeypatch, issues, [_pull(417)])
    by_id = {i["id"]: i for i in data["issues"]}
    assert "<dt>Tracks</dt><dd><code>gh-999</code></dd>" in board.panel._detail(by_id["p-1"], data)
    assert "<dt>Tracks</dt><dd><code>jira-9</code></dd>" in board.panel._detail(by_id["p-2"], data)
    # Data shaped without collect (no gh answer at all) renders the same way.
    bare = _shape(issues)
    assert "<dt>Tracks</dt><dd><code>gh-999</code></dd>" in board.panel._detail(bare["issues"][0], bare)


def _collected(tmp_path: Path, monkeypatch, issues, now, listed=(), takes=None):
    """board.collect at `now` over these issues, gh answering `listed`: (snapshot text, data). `takes` is how
    many beads bd says a prune would delete; with none given, bd has no answer to that."""
    answers: dict[str, str | None] = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    answers["prune"] = None if takes is None else json.dumps({"prune_count": takes} if takes else {"pruned_count": 0})
    answers["where"] = None  # bd names no tracker elsewhere: the project's own
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    monkeypatch.setattr(pulls, "_gh", lambda project: json.dumps(list(listed)))
    got = board.collect(tmp_path, tmp_path / "out" / "index.html", now)
    assert got is not None
    return got


_NOON = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


def test_a_board_with_nothing_to_sweep_has_no_attention_view(tmp_path: Path, monkeypatch):
    issues = [
        _issue("p-1", status="in_progress", updated_at="2026-11-16T09:00:00Z"),
        _issue("p-2", status="closed", closed_at="2026-11-10T00:00:00Z"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON)
    assert data["findings"] == []
    assert [run for run, _, _ in board.runs(data)] == ["all", "done"]
    assert "Needs attention" not in board.page(data, "proj")


def test_a_ticket_has_landed_when_its_stage_says_complete(tmp_path: Path):
    tickets = {
        # As `todo.py land` leaves a ticket: both fields in its frontmatter, quoted.
        "a.md": '---\nid: A\nStage: "COMPLETE"\nLanded: "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567 on feat/x"\n---\n\n## Scope\n',
        # Mid-landing: the commit is on the feature branch and the ticket is not complete yet.
        "b.md": '---\nid: B\nStage: "BUILD"\nLanded: "0a1b2c3 on feat/x"\n---\n',
        # Complete with nothing said to have landed (a gate's PASS), bare as spec writes a field.
        "c.md": "---\nid: C\nStage: COMPLETE\n---\n",
        # The words below the frontmatter are prose, not fields.
        "d.md": '---\nid: D\nStage: "NEW"\n---\n\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x"\n',
        "e.md": 'Stage: "COMPLETE"\n',
        # What landed becomes part of a command a reader copies: only a commit and a branch name are taken.
        "f.md": '---\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x`touch /tmp/owned`"\n---\n',
        # Its task is closed: the file is not even read.
        "g.md": '---\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x"\n---\n',
    }
    for name, text in tickets.items():
        (tmp_path / name).write_text(text)
    issues = [_issue(f"p-{name[0]}", spec_id=name, **({"status": "closed"} if name == "g.md" else {})) for name in tickets]
    issues.append(_issue("p-gone", spec_id="gone.md"))
    assert board.landed(board.spec_files(tmp_path, issues), issues) == {
        "a.md": "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567 on feat/x",
        "c.md": "",
        "f.md": "",
    }


def test_the_board_reads_a_landing_as_todo_writes_it(tmp_path: Path):
    # The two fields are todo.py's to write. Its own writer makes the ticket here, so a change to how
    # it writes them fails this test before a landed ticket's task stops closing.
    import importlib.util
    import sys

    spec = importlib.util.spec_from_file_location("todo_for_the_board", Path(__file__).resolve().parents[2] / "skills/todo/scripts/todo.py")
    assert spec is not None and spec.loader is not None
    todo = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = todo
    spec.loader.exec_module(todo)
    source = "---\nid: A\ntitle: A\nStage: NEW\nDepends-On: []\nFiles:\n  - action: MODIFY\n    path: source.py\n---\n## Scope\nTest\n"
    ticket = todo.Ticket("A", tmp_path / "a.md", todo.parse_ticket(source), text=source)
    landed = "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567 on feat/x"
    ticket.path.write_text(todo.updated_text(ticket, {"Landed": landed, "Stage": todo.Stage.COMPLETE}))
    issues = [_issue("p-1", spec_id="a.md")]
    assert board.landed(board.spec_files(tmp_path, issues), issues) == {"a.md": landed}


def test_the_attention_view_lists_each_finding_with_its_fix(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; the claim here now carries the lease bd gives one, and its fix is the reclaim as before.
    issues = [
        _issue("p-1", title="ship it", external_ref="gh-417"),
        _issue("p-2", title="<held>", status="in_progress", updated_at="2026-11-10T00:00:00Z", lease_expires_at="2026-11-10T00:05:00Z"),
        _issue("p-3"),
    ]
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON, [_pull(417, "MERGED")])
    views = board.runs(data)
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


def _old_closed(tmp_path: Path, monkeypatch, issues, takes=None) -> dict:
    """The old-closed finding over these issues at noon, or {} when there is none."""
    _, data = _collected(tmp_path, monkeypatch, issues, _NOON, takes=takes)
    return next((f for f in data["findings"] if f["rule"] == "old-closed"), {})


def test_old_beads_are_exported_to_a_file_before_their_prune_is_handed_over(tmp_path: Path, monkeypatch):
    old = _issue("p-1", status="closed", closed_at="2026-01-01T00:00:00Z", comment_count=1)
    issues = [_issue("p-live"), old]
    archive = tmp_path / ".agent-local" / "archive" / "beads"
    found = _old_closed(tmp_path, monkeypatch, issues, takes=1)
    # The path is said from the project, where the command is run, and its directory is there: bd makes none.
    assert found["command"] == "bd export -o .agent-local/archive/beads/2026-11-16.jsonl" and archive.is_dir()
    assert sorted(archive.iterdir()) == []

    # What `bd export -o` writes there holds the bead as the tracker has it: the prune is handed over.
    (archive / "2026-11-16.jsonl").write_text("".join(json.dumps(i) + "\n" for i in issues))
    found = _old_closed(tmp_path, monkeypatch, issues, takes=1)
    assert found["command"] == "bd prune --older-than 90d --force" and "2026-11-16.jsonl" in found["what"]

    # The bead changed since that export: it is exported again, to a file of its own. An export is never
    # written over: an earlier one may hold beads a prune has deleted since.
    found = _old_closed(tmp_path, monkeypatch, [_issue("p-live"), {**old, "comment_count": 2}], takes=1)
    assert found["command"] == "bd export -o .agent-local/archive/beads/2026-11-16-2.jsonl"
    # A file there that is no export of bd's holds nothing.
    (archive / "2026-11-16-2.jsonl").write_text("not json\n")
    found = _old_closed(tmp_path, monkeypatch, issues, takes=1)
    assert found["command"] == "bd export -o .agent-local/archive/beads/2026-11-16-3.jsonl"


def test_from_a_worktree_the_export_goes_to_the_checkout_that_holds_the_tracker(tmp_path: Path, monkeypatch):
    # A linked worktree has no tracker of its own: bd reads the main checkout's. An export kept in the
    # worktree would go when the worktree does, with the beads a prune had deleted since.
    main, worktree = tmp_path / "main", tmp_path / "worktree"
    (main / ".git").mkdir(parents=True)
    # A repo that commits `.beads` has that directory in every worktree; bd still reads the main checkout's.
    (worktree / ".beads").mkdir(parents=True)
    issues = [_issue("p-live"), _issue("p-1", status="closed", closed_at="2026-01-01T00:00:00Z")]
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]", "prune": json.dumps({"prune_count": 1})}
    answers["where"] = json.dumps({"path": str(main / ".agent-local" / "beads")})
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    got = board.collect(worktree, worktree / "out" / "index.html", _NOON)
    assert got is not None
    [found] = got[1]["findings"]
    kept = main / ".agent-local" / "archive" / "beads"
    assert found["command"] == f"bd export -o {kept / '2026-11-16.jsonl'}" and kept.is_dir()
    assert not (worktree / ".agent-local").exists()
    # An export there holds the bead: the prune follows, as in the tracker's own checkout.
    (kept / "2026-11-16.jsonl").write_text("".join(json.dumps(i) + "\n" for i in issues))
    got = board.collect(worktree, worktree / "out" / "index.html", _NOON)
    assert got is not None
    [found] = got[1]["findings"]
    assert found["command"] == "bd prune --older-than 90d --force"


def test_bd_is_asked_what_a_prune_would_take_only_when_a_bead_is_old_enough(tmp_path: Path, monkeypatch):
    calls: list[tuple[str, ...]] = []
    old = _issue("p-1", status="closed", closed_at="2026-01-01T00:00:00Z")
    answers = {"export": json.dumps(_issue("p-live")), "ready": "[]", "prune": json.dumps({"pruned_count": 0})}

    def read(_project: Path, *args: str) -> str:
        calls.append(args)
        return answers[args[0]]

    monkeypatch.setattr(board.inputs, "_bd", read)
    assert board.collect(tmp_path, tmp_path / "out" / "index.html", _NOON) is not None
    assert calls == [("export",), ("ready", "--json")]
    # One bead of that age: bd says how many a prune would take, by the preview that deletes nothing.
    answers["export"] = "\n".join(json.dumps(i) for i in (_issue("p-live"), old))
    got = board.collect(tmp_path, tmp_path / "out" / "index.html", _NOON)
    assert calls[2:] == [("export",), ("ready", "--json"), ("prune", "--older-than", "90d", "--dry-run", "--json")]
    # None: a live bead names the old one, so bd keeps it, and there is nothing to hand over or to make.
    assert got is not None and got[1]["findings"] == []
    assert not (tmp_path / ".agent-local" / "archive").exists()


def test_a_finding_that_time_creates_moves_the_snapshot(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", status="in_progress", updated_at="2026-11-15T12:00:00Z")]
    before, data = _collected(tmp_path, monkeypatch, issues, _NOON)
    assert data["findings"] == []
    # bd says the same an hour on, and so does the snapshot.
    assert _collected(tmp_path, monkeypatch, issues, _NOON + timedelta(hours=1))[0] == before
    after, data = _collected(tmp_path, monkeypatch, issues, _NOON + timedelta(days=1))
    assert after != before and [f["rule"] for f in data["findings"]] == ["stale-claim"]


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


class _Rows(HTMLParser):
    """The hub's table as the reader sees it: per body row, the text of each cell and the links in the row."""

    def __init__(self):
        super().__init__()
        self.rows: list[dict] = []
        self.body = self.cell = False

    def handle_starttag(self, tag, attrs):
        if tag == "tbody":
            self.body = True
        elif self.body and tag == "tr":
            self.rows.append({"cells": [], "links": []})
        elif self.body and tag == "td":
            self.rows[-1]["cells"].append("")
            self.cell = True
        elif self.body and tag == "a":
            self.rows[-1]["links"].append(dict(attrs))

    def handle_endtag(self, tag):
        if tag == "tbody":
            self.body = False
        elif tag == "td":
            self.cell = False

    def handle_data(self, data):
        if self.body and self.cell:
            self.rows[-1]["cells"][-1] += data


def _hub_rows(html: str) -> list[dict]:
    parser = _Rows()
    parser.feed(html)
    return parser.rows


WRITTEN = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
NORTH_URL, SOUTH_URL = "http://p-north.localhost:7531/p/n.sig/", "http://p-south.localhost:7531/p/s.sig/"


def _north() -> dict:
    """A repo with a task in some of the states, two waiting and two done, and one finding."""
    data = _shape(
        [
            _issue("n-run", status="in_progress", updated_at="2026-02-27T09:30:00Z"),
            _issue("n-work", status="in_progress", **_started("task/work")),
            _issue("n-stop", status="in_progress", **_started("task/stop")),
            _issue("n-go", updated_at="2026-02-20T00:00:00Z"),
            _issue("n-stuck", deps=[("n-go", "blocks")]),
            _issue("n-later", status="deferred"),
            _issue("n-done", status="closed", updated_at="2026-01-05T00:00:00Z"),
            _issue("n-gone", status="closed"),
            _issue("n-cancel", status="closed", close_reason=board.CANCEL_REASON),
        ],
        ready=["n-go"],
    )
    data["agents"] = {"n-work": {"status": "working"}}
    data["findings"] = [{"bead": "n-run", "rule": "stale-claim", "what": "Claimed.", "command": "bd reclaim --id n-run"}]
    return data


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


def test_the_hub_keeps_the_one_page_opening_gave_it(tmp_path: Path):
    """The registry row the hub was opened under is its page, as a board's is: `_kept_page` answers
    it for the hub's file, so the address a link back carries never changes."""
    from avlib import content, registry

    assert board.hub_page() is None
    board.hub_path().parent.mkdir(parents=True)
    board.hub_path().write_text("<p>Boards</p>")
    registry.save_page("doc", str(tmp_path / "notes.html"))
    registry.save_page("app", "app:http://localhost:5173 " + str(tmp_path))
    # No row of the hub's file yet.
    assert board.hub_page() is None
    registry.save_page("hub", str(board.hub_path()))
    assert board.hub_page() == "hub"
    assert board.repos._hub_url() == content.page_url("hub", str(board.hub_path()))
    # A stale row of a hub file that is gone is no page.
    board.hub_path().unlink()
    assert board.hub_page() is None


def test_write_hub_writes_the_page_of_every_board_among_avs_pages(tmp_path: Path, monkeypatch):
    """`write_hub` is `av board --all` without the opening: the same rows over the boards av knows."""
    from avlib import core, registry

    _answers(monkeypatch, _issue("p-1", status="closed"))
    board.page_path(tmp_path).parent.mkdir(parents=True)
    board.page_path(tmp_path).write_text("<p>board</p>")
    registry.save_page("b", str(board.page_path(tmp_path)))
    written = board.write_hub()
    assert written == board.hub_path()
    [row] = _hub_rows(written.read_text())
    assert row["cells"][0] == tmp_path.name
    [link] = row["links"]
    assert f"/p/{core.sign('b')}/" in link["href"] and "target" not in link


def test_the_hub_is_no_board_page_and_has_a_directory_of_its_own(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
    path = board.hub_path()
    assert not board.is_page(path)
    # The content port serves a page's whole directory: the hub's holds no state file of av's.
    assert path.parent != tmp_path / "state" and path.is_relative_to(tmp_path / "state")


def test_registered_boards_are_read_from_the_page_registry(tmp_path: Path, monkeypatch):
    from avlib import registry

    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
    north, south, gone = (tmp_path / name for name in ("north", "south", "gone"))
    for project in (north, south):
        board.page_path(project).parent.mkdir(parents=True)
        board.page_path(project).write_text("<p>board</p>")
    (tmp_path / "notes.html").write_text("<p>notes</p>")
    registry.save_page("old", str(board.page_path(north)))
    registry.save_page("doc", str(tmp_path / "notes.html"))
    registry.save_page("app", "app:http://localhost:5173 " + str(north))
    registry.save_page("lost", str(board.page_path(gone)))
    registry.save_page("south", str(board.page_path(south)))
    registry.save_page("new", str(board.page_path(north)))
    # One per repo whose page file is there, by the page it was last opened under.
    assert board.registered() == {north: "new", south: "south"}


def _answers(monkeypatch, *issues):
    """bd's two answers, held in a dict a test changes to move the data on."""
    answers = {"export": "\n".join(json.dumps(i) for i in issues), "ready": "[]"}
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    return answers


def test_refresh_swaps_the_page_so_a_reader_of_the_old_one_keeps_a_whole_page(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.refresh(tmp_path)
    assert page is not None
    old = page.read_text()
    with page.open() as reader:
        answers["export"] = json.dumps(_issue("p-1", title="second name"))
        board.refresh(tmp_path)
        assert reader.read() == old
    assert "second name" in page.read_text()
    assert sorted(p.name for p in page.parent.iterdir()) == ["index.html", "snapshot.txt"]


def test_a_refresh_that_failed_to_write_the_page_is_done_again(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.refresh(tmp_path)
    assert page is not None
    answers["export"] = json.dumps(_issue("p-1", title="second name"))
    with monkeypatch.context() as broken:
        broken.setattr(board.view, "page", lambda *args, **kwargs: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            board.refresh(tmp_path)
    board.refresh(tmp_path)
    assert "second name" in page.read_text()


def test_the_watcher_ends_once_nothing_changed_for_the_idle_limit(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.refresh(tmp_path)
    assert page is not None
    answers["export"] = json.dumps(_issue("p-1", title="second name"))
    # Returning at all is the point: the page file is still there.
    board.watch(tmp_path, poll=0.01, idle=0.2)
    assert "second name" in page.read_text()


def test_the_watcher_outlives_a_read_it_cannot_use(tmp_path: Path, monkeypatch, capsys):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.refresh(tmp_path)
    assert page is not None
    reads = iter(["not json\n", json.dumps({"title": "no id"}), json.dumps(_issue("p-1", title="second name"))])
    good = answers["ready"]
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: next(reads, None) if args[0] == "export" else good)
    board.watch(tmp_path, poll=0.01, idle=0.2)
    assert "second name" in page.read_text()
    assert capsys.readouterr().err.count("av board: refresh failed") == 2


def test_a_board_has_one_watcher_and_a_live_pid_is_not_one(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; the watcher reads refresh in board.live now, so the test replaces it there.
    _answers(monkeypatch, _issue("p-1"))
    page = board.refresh(tmp_path)
    assert page is not None
    # What a watcher killed long ago left behind, were its pid since given to this process.
    (page.parent / "watch.pid").write_text(str(os.getpid()))
    assert not board.watch_running(tmp_path)
    first = threading.Thread(target=board.watch, args=(tmp_path,), kwargs={"poll": 0.01, "idle": 60})
    first.start()
    try:
        while first.is_alive() and not board.watch_running(tmp_path):
            time.sleep(0.01)
        assert board.watch_running(tmp_path)
        # The second finds the board taken and leaves at once, far inside its own idle limit.
        second = threading.Thread(target=board.watch, args=(tmp_path,), kwargs={"poll": 0.01, "idle": 60})
        second.start()
        second.join(5)
        assert not second.is_alive() and first.is_alive()
    finally:
        # A refresh under way when the page goes writes it again, and the watcher goes on: the page goes
        # until the watcher has seen it gone, and no later refresh writes it.
        monkeypatch.setattr(board.live, "refresh", lambda project, path=None, now=None: path)
        end = time.monotonic() + 5
        while first.is_alive() and time.monotonic() < end:
            page.unlink(missing_ok=True)
            first.join(0.05)
    assert not board.watch_running(tmp_path)


def test_the_watcher_runs_the_av_py_of_this_checkout(tmp_path: Path, monkeypatch):
    """Every other test replaces `ensure_watcher`, so only this one would see it name a script that is not there."""
    # red-first: exempt preservation; the watcher's command named this av.py before the move too, with no test to see it.
    import runtime

    started: list[list[str]] = []
    monkeypatch.setattr(board.live.subprocess, "Popen", lambda argv, **given: started.append(argv))
    monkeypatch.setattr(runtime, "interpreter", lambda: "/venv/bin/python")
    board.ensure_watcher(tmp_path)
    [[interpreter, script, *arguments]] = started
    assert interpreter == "/venv/bin/python"
    assert Path(script) == Path(__file__).resolve().parents[2] / "av" / "av.py" and Path(script).is_file()
    assert arguments == ["board", "--watch", str(tmp_path)]


def test_a_refresh_runs_no_fix_for_a_finding_that_needs_a_decision(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1"), _issue("p-1.1", status="closed", deps=[("p-1", "parent-child")]))
    calls: list[tuple[str, ...]] = []
    # red-first: exempt the board ran no fix before either; this holds the new refresh to the two safe rules
    # Only the two reads have an answer: a write that reached the tracker would raise here.

    def read(_project: Path, *args: str) -> str:
        calls.append(args)
        return answers[args[0]]

    monkeypatch.setattr(board.inputs, "_bd", read)
    page = board.refresh(tmp_path)
    assert page is not None
    assert 'bd close p-1 --reason "all children closed"' in unescape(page.read_text())
    assert calls == [("export",), ("ready", "--json")]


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


def test_the_watcher_reads_agent_status_from_the_server(tmp_path: Path, monkeypatch, listeners):
    # This process stands for the watcher (acp is not hosting), and its listeners for the server holding the agent.
    from avlib import acp, core
    from fake_acp import FakeAgent

    fake = FakeAgent()
    monkeypatch.setattr(acp, "_spawn", fake.spawn)
    answers = {"export": json.dumps(_issue("p-1", status="in_progress", **_started("task/p-1"))), "ready": "[]"}
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    monkeypatch.setattr(pulls, "_gh", lambda project: "[]")
    start_listeners, stop_listeners = listeners
    start_listeners()
    core.token()

    def state() -> str:
        page = board.refresh(tmp_path)
        assert page is not None
        found = re.search(r'id="r-all-p-1".*?data-state="([a-z_]+)"', page.read_text(), re.S)
        return found[1] if found else ""

    try:
        acp.start(tmp_path, "p-1", tmp_path, "WAIT on the tests", "devin")
        end = time.monotonic() + 5
        while acp.held(tmp_path).get("p-1", {}).get("status") != "working" and time.monotonic() < end:
            time.sleep(0.005)
        assert state() == "working"
        stop_listeners()
        assert state() == "stopped"
    finally:
        acp.end_all(0.5)
