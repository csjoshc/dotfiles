"""A permission request as the board's card (acp/permissions.py): what it offers, what is denied unshown and when it is
withdrawn, against the in-process fake agent (fake_acp.py). Pure: no process starts."""

import json

import pytest
from acp_support import start, status, until
from avlib import acp, board
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure


def answers(fake):
    return [said for method, said in fake.seen if method == "answer"]


def detail(task):
    """The task's side panel on the board, its agent's status as this server holds it."""
    run = {"av_worktree": str(task["worktree"]), "av_branch": "task/p-1", "av_base": "main"}
    issue = {"id": "p-1", "title": "t", "status": "in_progress", "priority": 2, "issue_type": "task", "metadata": run}
    data = board.shape(json.dumps(issue), "[]")
    data["agents"] = acp.statuses(task["project"])
    return board.task_state(data["issues"][0], data), board.panel._detail(data["issues"][0], data)


def test_a_permission_request_puts_the_task_in_needs_you_with_the_request(fake, task):
    start(task, "ASK before deleting")

    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    assert status(task) == {"status": "waiting", "request": {
        "id": 1001, "kind": "execute", "title": "Delete the build folder", "shown": "```\nrm -rf build\n```",
        "allow": "yes", "deny": "no",
    }}
    state, html = detail(task)
    assert state == "needs_you" and "Needs you" in html
    card = html[html.index('class="orch-ask"'):html.index('class="orch-actions"')]
    assert "The agent wants to run a command" in card and "<code>```\nrm -rf build\n```</code>" in card
    assert 'data-av-ask="allow" data-bead="p-1" data-request="1001"' in html
    assert 'data-av-ask="deny" data-bead="p-1" data-request="1001"' in html
    assert answers(fake) == []


OPTIONS = {
    "allow_once": {"optionId": "once", "name": "Allow once", "kind": "allow_once"},
    "allow_always": {"optionId": "always", "name": "Always allow", "kind": "allow_always"},
    "reject_once": {"optionId": "no", "name": "Reject", "kind": "reject_once"},
    "reject_always": {"optionId": "never", "name": "Always reject", "kind": "reject_always"},
}


def asking(monkeypatch, task, kinds):
    """A task whose agent asks with the options of `kinds`, waiting: (its fake, the request)."""
    fake = FakeAgent(options=[OPTIONS[k] for k in kinds])
    monkeypatch.setattr(acp, "_spawn", fake.spawn)
    start(task, "ASK first")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    return fake, status(task)["request"]


def test_the_card_answers_once_only_and_never_always_allows(monkeypatch, task):
    try:
        fake, request = asking(monkeypatch, task, ["allow_always", "allow_once", "reject_always", "reject_once"])
        assert (request["allow"], request["deny"]) == ("once", "no")
        _, html = detail(task)
        assert [v for v in ("allow", "deny", "reply") if f'data-av-ask="{v}"' in html] == ["allow", "deny"]
        said = acp.answer("sess-1", request["id"], "always")
        assert isinstance(said, acp.Refusal) and "always" in said.said
        assert answers(fake) == [] and status(task)["status"] == "waiting"
        assert acp.answer("sess-1", request["id"], request["allow"]) is None
        until("the answer arrives", lambda: answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "once"}}])
        acp.end_all(0.5)

        # No allow_once: Deny alone, and the card says where to answer it.
        fake, request = asking(monkeypatch, task, ["allow_always", "reject_once"])
        assert (request["allow"], request["deny"]) == ("", "no")
        _, html = detail(task)
        assert 'data-av-ask="allow"' not in html and 'data-av-ask="deny"' in html
        assert "This agent only offers to always allow; answer it in its terminal (Copy attach command)." in html
        acp.end_all(0.5)

        # No reject_once: Deny is the remembered refusal, still a refusal.
        fake, request = asking(monkeypatch, task, ["allow_once", "allow_always", "reject_always"])
        assert (request["allow"], request["deny"]) == ("once", "never")
        assert acp.answer("sess-1", request["id"], request["deny"]) is None
        until("the answer arrives", lambda: answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "never"}}])
    finally:
        acp.end_all(0.5)


@pytest.mark.parametrize("tool, why", [
    ({"title": "Write it", "kind": "edit", "rawInput": {"text": "x" * 8001}}, "over 8000"),
    ({"title": "Edit", "kind": "edit", "locations": [{"path": "/repo/a\nb.py"}]}, "line break or an invisible character"),
    ({"title": "Edit", "kind": "edit", "locations": [{"path": "/repo/a\u202eyp.exe"}]}, "line break or an invisible character"),
])
def test_a_request_the_board_cannot_show_whole_is_denied(monkeypatch, task, capsys, tool, why):
    fake = FakeAgent(tool={"toolCallId": "t9", **tool})
    monkeypatch.setattr(acp, "_spawn", fake.spawn)
    seen = []
    try:
        start(task, "ASK to write", on_change=lambda bead: seen.append(status(task)))

        until("the agent is answered", lambda: answers(fake))
        assert answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "no"}}]
        until("the turn ends", lambda: status(task) == {"status": "idle"})
        assert seen and all(s.get("status") != "waiting" for s in seen if s)
        log = capsys.readouterr().out
        assert "p-1" in log and "denied" in log and why in log
    finally:
        acp.end_all(0.5)


def test_a_turn_end_or_stop_withdraws_the_open_request(fake, task):
    session = start(task, "ABANDON the request")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    request = status(task)["request"]
    assert detail(task)[0] == "needs_you" and 'class="orch-ask"' in detail(task)[1]

    fake.release()  # the turn ends with the request never answered

    until("the turn ends", lambda: status(task) == {"status": "idle"})
    assert 'class="orch-ask"' not in detail(task)[1]
    assert isinstance(acp.answer(session, request["id"], "yes"), acp.Refusal) and answers(fake) == []

    acp.send(session, "ABANDON again")
    until("the second permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    assert acp.stop(session) is None
    assert answers(fake) == [{"outcome": {"outcome": "cancelled"}}]
    assert status(task) is None and 'class="orch-ask"' not in detail(task)[1]
