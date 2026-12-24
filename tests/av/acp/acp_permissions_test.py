"""A permission request as the board's card (acp/permissions.py): what it offers, what it cuts or denies unshown
and when it is withdrawn, against the in-process fake agent (fake_acp.py). Pure: no process starts."""

import json

import pytest
from acp_support import start, status, until
from avlib import views
from avlib.acp import client, permissions, supervisor
from avlib.board import state as board_state
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure


def answers(fake):
    return [said for method, said in fake.seen if method == "answer"]


def detail(task):
    """The task as the board's client gets it (`views.task_view`), its agent's status as this server holds it."""
    run = {"av_worktree": str(task["worktree"]), "av_branch": "task/p-1", "av_base": "main"}
    issue = {"id": "p-1", "title": "t", "status": "in_progress", "priority": 2, "issue_type": "task", "metadata": run}
    data = board_state.shape(json.dumps(issue), "[]")
    data["agents"] = supervisor.statuses(task["project"])
    return board_state.task_state(data["issues"][0], data), views.task_view(data["issues"][0], data, "r")


def verbs(view):
    return [a["verb"] for a in view["actions"]]


def test_a_permission_request_puts_the_task_in_needs_you_with_the_request(fake, task):
    start(task, "ASK before deleting")

    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    [asked] = [entry for entry in supervisor.activity(task["project"], "p-1") if entry["kind"] == "permission"]
    assert status(task) == {"status": "waiting", "request": {
        "id": 1001, "kind": "execute", "title": "Delete the build folder", "shown": "```\nrm -rf build\n```",
        "allow": "yes", "deny": "no", "asked_at": asked["at"],
    }}
    state, view = detail(task)
    assert state == view["state"] == "needs_you"
    card = view["request"]
    assert card["wants"] == "The agent wants to run a command" and card["shown"] == "```\nrm -rf build\n```"
    assert card["asked_at"] == asked["at"]
    assert card["id"] == 1001 and {"allow", "deny"} <= set(verbs(view))
    assert answers(fake) == []


def test_the_card_shows_the_command_and_the_rest_of_its_input_in_one_fence():
    """The detail is the command, a blank line, then the rest of its input as JSON, in a fence longer
    than any backtick run inside it: the card never cuts the command it asks to run."""
    command = "echo ```three``` && echo `one`\ngit status"
    options = [
        {"optionId": "yes", "name": "Allow once", "kind": "allow_once"},
        {"optionId": "no", "name": "Reject", "kind": "reject_once"},
    ]
    card = permissions.card(1001, {
        "toolCallId": "t7", "title": "Echo the marks", "kind": "execute",
        "rawInput": {"command": command, "cwd": "/tmp"},
    }, options)
    detail = command + "\n\n" + json.dumps({"cwd": "/tmp"}, indent=2)
    assert isinstance(card, dict)
    assert card["shown"] == f"````\n{detail}\n````"
    assert card["allow"] == "yes" and card["deny"] == "no"



def test_a_detail_over_the_cap_is_cut_from_its_tail_and_keeps_the_command_and_locations():
    """Over the cap the card leaves out the tail at a block boundary and says how much, so an over-long
    input still asks a question the owner can answer: the command and the locations are never cut."""
    options = [
        {"optionId": "yes", "name": "Allow once", "kind": "allow_once"},
        {"optionId": "no", "name": "Reject", "kind": "reject_once"},
    ]
    card = permissions.card(1002, {
        "toolCallId": "t8", "title": "Push it", "kind": "execute",
        "rawInput": {"command": "git push --force", "text": "x" * 9000},
        "locations": [{"path": "/repo/a.py", "line": 3}],
    }, options)
    assert isinstance(card, dict)
    inner = card["shown"].split("\n")[1:-1]
    assert inner[0] == "git push --force" and "/repo/a.py:3" in inner
    [marker] = [line for line in inner if line.endswith(" characters not shown]")]
    assert marker.startswith("[") and inner[-1] == marker  # the marker says last what went
    assert "x" * 9000 not in card["shown"] and "\"text\"" not in card["shown"]
    assert len("\n".join(inner)) <= permissions.CARD_CAP  # the card it hands the board is inside its cap
    assert card["allow"] == "yes" and card["deny"] == "no"


def test_queued_permissions_keep_their_own_time_and_refuse_a_stale_answer(fake, task, monkeypatch):
    first_at, second_at = "2026-12-05T13:00:00+00:00", "2026-12-05T13:01:00+00:00"
    stamps = iter((first_at, second_at))
    entry = client._entry

    def stamped(kind, text=""):
        event = entry(kind, text)
        if kind == "permission" and text == fake.tool["title"]:
            event["at"] = next(stamps)
        return event

    monkeypatch.setattr(client, "_entry", stamped)
    session = start(task, "ABANDON the request")
    until("the first permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    first = status(task)["request"]["id"]
    second = fake._request(fake.process)
    until(
        "the second question is logged",
        lambda: any(event["at"] == second_at for event in supervisor.activity(task["project"], "p-1")),
    )
    card = detail(task)[1]["request"]
    assert (card["id"], card["asked_at"]) == (first, first_at)

    assert supervisor.answer(session, first, "no") is None
    card = detail(task)[1]["request"]
    assert (card["id"], card["asked_at"]) == (second, second_at)
    assert isinstance(supervisor.answer(session, first, "yes"), supervisor.Refusal)
    assert fake.answer_to(second) is None


OPTIONS = {
    "allow_once": {"optionId": "once", "name": "Allow once", "kind": "allow_once"},
    "allow_always": {"optionId": "always", "name": "Always allow", "kind": "allow_always"},
    "reject_once": {"optionId": "no", "name": "Reject", "kind": "reject_once"},
    "reject_always": {"optionId": "never", "name": "Always reject", "kind": "reject_always"},
}


def asking(monkeypatch, task, kinds):
    """A task whose agent asks with the options of `kinds`, waiting: (its fake, the request)."""
    fake = FakeAgent(options=[OPTIONS[k] for k in kinds])
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    start(task, "ASK first")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    return fake, status(task)["request"]


@pytest.mark.slow
def test_the_card_answers_once_only_and_never_always_allows(monkeypatch, task):
    try:
        fake, request = asking(monkeypatch, task, ["allow_always", "allow_once", "reject_always", "reject_once"])
        assert (request["allow"], request["deny"]) == ("once", "no")
        _, view = detail(task)
        assert [v for v in ("allow", "deny", "reply") if v in verbs(view)] == ["allow", "deny"]
        said = supervisor.answer("sess-1", request["id"], "always")
        assert isinstance(said, supervisor.Refusal) and "always" in said.said
        assert answers(fake) == [] and status(task)["status"] == "waiting"
        assert supervisor.answer("sess-1", request["id"], request["allow"]) is None
        until("the answer arrives", lambda: answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "once"}}])
        supervisor.end_all(0.5)

        # No allow_once: Deny alone answers it, and no note claims otherwise.
        fake, request = asking(monkeypatch, task, ["allow_always", "reject_once"])
        assert (request["allow"], request["deny"]) == ("", "no")
        _, view = detail(task)
        assert "allow" not in verbs(view) and "deny" in verbs(view)
        assert view["request"]["note"] == ""
        supervisor.end_all(0.5)

        # No reject_once: Deny is the remembered refusal, still a refusal.
        fake, request = asking(monkeypatch, task, ["allow_once", "allow_always", "reject_always"])
        assert (request["allow"], request["deny"]) == ("once", "never")
        assert supervisor.answer("sess-1", request["id"], request["deny"]) is None
        until("the answer arrives", lambda: answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "never"}}])
    finally:
        supervisor.end_all(0.5)


@pytest.mark.slow
@pytest.mark.parametrize("tool, why", [
    ({"title": "Run it", "kind": "execute", "rawInput": {"command": "x" * 8001}}, "its command is 8001 characters"),
    ({"title": "Look at it", "kind": "fetch", "content": [{"type": "image"}]}, "a block of type image"),
    ({"title": "Edit", "kind": "edit", "locations": [{"path": "/repo/a\nb.py"}]}, "line break or an invisible character"),
    ({"title": "Edit", "kind": "edit", "locations": [{"path": "/repo/a\u202eyp.exe"}]}, "line break or an invisible character"),
])
def test_a_request_the_board_cannot_show_whole_is_denied(monkeypatch, task, capsys, tool, why):
    fake = FakeAgent(tool={"toolCallId": "t9", **tool})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    seen = []
    try:
        start(task, "ASK to write", on_change=lambda bead: seen.append(status(task)))

        until("the agent is answered", lambda: answers(fake))
        assert answers(fake) == [{"outcome": {"outcome": "selected", "optionId": "no"}}]
        until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
        assert why in status(task)["denied"]["reason"]
        assert seen and all(s.get("status") != "waiting" for s in seen if s)
        log = capsys.readouterr().out
        assert "p-1" in log and "denied" in log and why in log
    finally:
        supervisor.end_all(0.5)


@pytest.mark.slow
def test_unshown_request_renders_with_reason(monkeypatch, task):
    """A request the board cannot draw is denied at once, and the task carries why: the owner reads
    the reason on the drawer's permission card, not only in the server's log or the activity."""
    fake = FakeAgent(tool={"toolCallId": "t9", "title": "Look at it", "kind": "fetch",
                           "content": [{"type": "image"}]})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    try:
        start(task, "ASK to look")
        until("the agent is answered", lambda: answers(fake))
        until("the turn ends", lambda: (status(task) or {}).get("status") == "idle")
        said = [entry["text"] for entry in supervisor.activity(task["project"], "p-1") if entry["kind"] == "permission"]
        assert said == ["Look at it", "denied unshown: its content holds a block of type image, which the board cannot draw as text"]
        denied = {"title": "Look at it", "reason": "its content holds a block of type image, which the board cannot draw as text",
                  "at": supervisor.activity(task["project"], "p-1")[-2]["at"]}
        assert status(task)["denied"] == denied
        assert detail(task)[1]["denied"] == denied
    finally:
        supervisor.end_all(0.5)


@pytest.mark.slow
def test_a_turn_end_or_stop_withdraws_the_open_request(fake, task):
    session = start(task, "ABANDON the request")
    until("the permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    request = status(task)["request"]
    assert detail(task)[0] == "needs_you" and detail(task)[1]["request"] is not None

    fake.release()  # the turn ends with the request never answered

    until("the turn ends", lambda: status(task) == {"status": "idle"})
    assert detail(task)[1]["request"] is None
    assert isinstance(supervisor.answer(session, request["id"], "yes"), supervisor.Refusal) and answers(fake) == []

    supervisor.send(session, "ABANDON again")
    until("the second permission shows", lambda: (status(task) or {}).get("status") == "waiting")
    assert supervisor.stop(session) is None
    assert answers(fake) == [{"outcome": {"outcome": "cancelled"}}]
    assert status(task) is None and detail(task)[1]["request"] is None
