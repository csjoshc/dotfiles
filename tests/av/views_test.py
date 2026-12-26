"""`avlib.views`: the JSON view of a board's shaped data the new client reads. Pure."""


import json

import pytest
from avlib import views
from avlib.board import state
from board_support import _asking, _every_state, _issue, _shape, _started, _url

pytestmark = pytest.mark.pure


def test_a_working_task_shows_its_agent_and_column():
    data = _shape(
        [_issue("p-1", status="in_progress", **_started("task/p-1", av_harness="codex", av_session="0be3f9aa"))]
    )
    [task] = data["issues"]
    data["agents"] = {"p-1": {"status": "working", "detail": "running the tests"}}
    view = views.task_view(task, data, "dot")
    assert view["state"] == state.task_state(task, data) == "working"
    assert view["column"] == "working"
    assert view["agent"] == {"harness": "codex", "session": "0be3f9aa", "label": "codex · 0be3"}


def test_a_claim_outside_the_board_offers_release():
    data = _shape([_issue("p-1", status="in_progress", assignee="drive")])
    [task] = data["issues"]
    view = views.task_view(task, data, "dot")
    assert view["state"] == "held"
    assert view["label"] == "Claimed outside the board"
    assert view["primary"] == "release"
    [release] = [a for a in view["actions"] if a["verb"] == "release"]
    assert release["disabled"] == ""
    # Its claim carries a live lease: bd's reaper, not one press, lets it go.
    task["lease_expires_at"] = "2026-11-20T07:00:00Z"
    [release] = [a for a in views.task_view(task, data, "dot")["actions"] if a["verb"] == "release"]
    assert release["disabled"]



def test_the_event_names_and_columns_are_fixed():
    assert views.EVENTS == ("snapshot", "task", "agent", "permission", "removed", "repo", "activity", "epics", "restart")
    assert set(views.COLUMNS) == set(state._STATES)
    assert set(views.COLUMNS.values()) == {"todo", "working", "needs_you", "in_review", "done"}



def test_a_permission_request_makes_answer_primary():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_session="s1"))])
    [task] = data["issues"]
    data["agents"] = {"p-1": _asking()}
    view = views.task_view(task, data, "dot")
    assert view["state"] == "needs_you" and view["column"] == "needs_you"
    assert view["primary"] == "answer"
    assert view["request"]["id"] == 7
    assert view["request"]["allow"] == "y" and view["request"]["deny"] == "n"
    assert {"allow", "deny"} <= {a["verb"] for a in view["actions"]}



def test_dependencies_include_done_tasks():
    data = _shape(
        [
            _issue("p-dep", status="closed", close_reason="landed"),
            _issue("p-task", deps=[("p-dep", "blocks")]),
        ]
    )
    views_by_id = {v["id"]: v for v in (views.task_view(i, data, "dot") for i in data["issues"])}
    assert views_by_id["p-task"]["needs"] == ["dot/p-dep"]
    assert views_by_id["p-dep"]["dependents"] == ["dot/p-task"]



def test_a_task_view_carries_priority_labels_ready_and_live_blockers():
    data = _shape(
        [
            _issue("p-blocker"),
            _issue("p-blocker-2"),
            _issue("p-done", status="closed", close_reason="landed"),
            _issue(
                "p-task",
                priority=1,
                labels=["ticket", "new"],
                deps=[("p-blocker", "blocks"), ("p-blocker-2", "blocks"), ("p-done", "blocks")],
            ),
        ],
        ready=["p-blocker"],
    )
    by_id = {i["id"]: i for i in data["issues"]}
    view = views.task_view(by_id["p-task"], data, "dot")
    assert view["priority"] == 1
    assert view["labels"] == ["ticket", "new"]
    assert view["ready"] is False
    # A closed prerequisite is no blocker: only the two live tasks count.
    assert view["blocked"] == 2
    assert view["blocked_by"] == "dot/p-blocker"
    assert views.task_view(by_id["p-blocker"], data, "dot")["ready"] is True


def test_short_ids_stay_unique_across_repos():
    one = _shape([_issue("aa-1.2"), _issue("aa-9.3")])
    two = _shape([_issue("bb-1.2")])
    snap = views.snapshot([("north", "North", one), ("south", "South", two)])
    short = {v["uid"]: v["short"] for v in snap["tasks"]}
    # "1-2" would name two cards: both keep their full ids, dots as hyphens.
    assert short["north/aa-1.2"] == "aa-1-2" and short["south/bb-1.2"] == "bb-1-2"
    assert short["north/aa-9.3"] == "9-3"



def _epic_board() -> dict:
    return _shape(
        [
            _issue("p-tour", title="Onboarding tour"),
            _issue("p-step", deps=[("p-tour", "parent-child")]),
        ]
    )


def test_epics_join_across_repos_by_title():
    one = _epic_board()
    two = _shape(
        [
            _issue("q-tour", title="onboarding tour "),
            _issue("q-step", deps=[("q-tour", "parent-child")]),
            _issue("q-done", status="closed", deps=[("q-tour", "parent-child")]),
        ]
    )
    snap = views.snapshot([("north", "North", one), ("south", "South", two)])
    [epic] = snap["epics"]
    assert epic["repos"] == ["north", "south"] and epic["uids"] == ["north/p-tour", "south/q-tour"]
    assert epic["done"] == 1 and epic["total"] == 3



def test_an_epic_names_its_own_beads():
    one = _epic_board()
    two = _shape(
        [
            _issue("q-solo", title="Solo flight"),
            _issue("q-kid", deps=[("q-solo", "parent-child")]),
            _issue("q-tour", title="ONBOARDING TOUR"),
            _issue("q-step", deps=[("q-tour", "parent-child")]),
        ]
    )
    three = _shape([_issue("r-tour", title="Onboarding tour"), _issue("r-step", deps=[("r-tour", "parent-child")])])
    snap = views.snapshot([("north", "North", one), ("south", "South", two), ("east", "East", three)])
    by_title = {e["title"]: e for e in snap["epics"]}
    assert by_title["Solo flight"]["uids"] == ["south/q-solo"]
    joined = by_title["Onboarding tour"]
    assert joined["repos"] == ["north", "south", "east"]
    assert joined["uids"] == ["north/p-tour", "south/q-tour", "east/r-tour"]
    is_epic = {v["uid"]: v["is_epic"] for v in snap["tasks"]}
    assert all(is_epic[u] for e in snap["epics"] for u in e["uids"])
    # An epic bead heads its lane: its own view names no epic.
    assert {v["id"] for v in snap["tasks"] if not v["epic"]} >= {"p-tour", "q-solo", "q-tour", "r-tour"}



def test_the_activity_line_is_short_and_clean():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1"))])
    [task] = data["issues"]
    command = "a" * 100 + "\n" + "b" * 100 + "\n" + "c" * 98
    assert len(command) == 300 and "\n" in command
    data["agents"] = {"p-1": {"status": "working", "kind": "execute", "detail": command}}
    assert views.line(data["agents"]["p-1"]) == "Running a command"
    assert "\n" not in views.task_view(task, data, "dot")["line"]
    # A plan step names no kind: its own text, cut to one line of 60 ending in an ellipsis.
    step = "B" * 100
    data["agents"] = {"p-1": {"status": "working", "detail": step}}
    got = views.task_view(task, data, "dot")["line"]
    assert len(got) == 60 and got.endswith("…") and got[:-1] == step[:59]



def test_an_unreadable_repo_does_not_hide_the_others():
    one = _shape([_issue("n-1"), _issue("n-2")])
    snap = views.snapshot([("north", "North", one), ("south", "South", None)])
    [north, south] = snap["repos"]
    assert south == {"key": "south", "name": "South", "error": "Its tracker could not be read", "findings": []}
    assert north["error"] == ""
    assert {v["uid"] for v in snap["tasks"]} == {"north/n-1", "north/n-2"}



def test_findings_carry_their_fix_verb():
    data = _shape([_issue("n-run", status="in_progress", assignee="x")])
    data["findings"] = [
        {
            "bead": "n-run",
            "rule": "stale-claim",
            "what": "Claimed, with no update for 7 days.",
            "command": 'bd update n-run --status open --assignee "" --force',
        },
        {
            "bead": "",
            "rule": "old-closed",
            "what": "3 tasks were closed 90 days ago or more, and no archive holds them yet.",
            "command": "bd export -o .agent-local/archive/beads/2026-11-20.jsonl",
        },
    ]
    [repo] = views.snapshot([("north", "North", data)])["repos"]
    assert repo["findings"] == [
        {
            "uid": "north/n-run",
            "rule": "stale-claim",
            "what": "Claimed, with no update for 7 days.",
            "command": 'bd update n-run --status open --assignee "" --force',
            "verb": "release",
        },
        {
            "uid": "",
            "rule": "old-closed",
            "what": "3 tasks were closed 90 days ago or more, and no archive holds them yet.",
            "command": "bd export -o .agent-local/archive/beads/2026-11-20.jsonl",
            "verb": "",
        },
    ]



def test_every_state_has_one_column(monkeypatch):
    data = _every_state()
    columns = {"todo", "working", "needs_you", "in_review", "done"}
    for i in data["issues"]:
        view = views.task_view(i, data, "dot")
        assert view["column"] in columns
        json.dumps(view)
    # A handed-off task is stopped yet sits in working: its conversation still runs.
    assert (
        views.task_view(next(i for i in data["issues"] if i["id"] == "p-terminal"), data, "dot")["column"] == "working"
    )
    monkeypatch.setattr(state, "task_state", lambda i, data: "unheard-of")
    with pytest.raises(KeyError):
        views.task_view(data["issues"][0], data, "dot")



def test_a_permission_card_notes_only_a_card_with_no_answer_to_press():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_session="s1"))])
    [task] = data["issues"]

    def view(allow, deny):
        data["agents"] = {"p-1": {"status": "waiting", "request": {
            "id": 7, "kind": "execute", "title": "Run it", "shown": "rm -rf build", "allow": allow, "deny": deny,
        }}}
        return views.task_view(task, data, "dot")

    assert view("y", "n")["request"]["note"] == ""
    assert view("y", "")["request"]["note"] == ""
    # Deny alone is an answer to press: no note may claim only an always-allow is offered.
    assert view("", "n")["request"]["note"] == ""
    # Neither to press: the note says so beside the Reply the drawer now offers for that case.
    neither = view("", "")
    assert neither["request"]["note"] == (
        "This agent offers no Allow or Deny the board can send; Reply waits for its next turn, "
        "or answer it in its terminal (Copy attach command)."
    )
    assert "reply" in {a["verb"] for a in neither["actions"]}


def test_a_handed_task_view_carries_the_channel_and_held_when_filled():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_terminal="copied", av_session="s1"))])
    [task] = data["issues"]
    data["delivery"] = {"p-1": {"harness": "codex", "subject": "/x.md"}}
    unfilled = views.task_view(task, data, "dot")["handoff"]
    assert unfilled["channel"] == "the codex queue" and "held" not in unfilled
    # The attach command rides along, so the handed card shows it inline.
    assert unfilled["command"] == "(cd '/work/task/p-1' && codex resume s1)"
    data["delivery"]["p-1"]["held"] = 0
    assert views.task_view(task, data, "dot")["handoff"]["held"] == 0


def test_a_permission_request_in_review_makes_answer_primary():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_session="s1"))])
    [task] = data["issues"]
    data["pulls"] = {"p-1": {"number": 30, "state": "open", "url": _url(30)}}
    data["agents"] = {"p-1": _asking()}
    view = views.task_view(task, data, "dot")
    assert view["state"] == "in_review" and view["column"] == "in_review"
    assert view["primary"] == "answer"
    assert view["request"]["id"] == 7
    assert {"allow", "deny"} <= {a["verb"] for a in view["actions"]}
    assert view["pr"] == {"number": 30, "url": _url(30), "state": "open"}



def test_the_view_carries_the_beads_own_fields():
    data = _shape(
        [
            _issue(
                "p-1",
                title="Shape the contract",
                description="First line.\nSecond line.\n",
                spec_id="tickets/x.md",
                created_at="2026-11-01T00:00:00Z",
                updated_at="2026-11-02T00:00:00Z",
            ),
            _issue("p-2", status="closed", close_reason="done by hand", closed_at="2026-11-03T00:00:00Z"),
        ],
        ready=["p-1"],
    )
    data["specs"] = {"tickets/x.md": "/tmp/x.md"}
    [view, done] = (views.task_view(i, data, "dot") for i in data["issues"])
    assert view["summary"] == "First line.\nSecond line." and len(view["summary"]) <= 280
    assert view["ticket"] is True
    assert view["created"] == "2026-11-01T00:00:00Z" and view["updated"] == "2026-11-02T00:00:00Z"
    assert view["closed"] is None and view["close_reason"] is None and view["pr"] is None
    assert done["closed"] == "2026-11-03T00:00:00Z" and done["close_reason"] == "done by hand"
    assert done["ticket"] is False



def test_a_waiting_label_names_a_blocker_of_its_own_repo_by_its_short_id():
    # One tracker holding two prefixes shares none, so the label cannot lean on the shared one: a
    # blocker with the task's own prefix drops it, one of another repo keeps its full id.
    data = _shape(
        [
            _issue("dotfiles-839.6"),
            _issue("other-12"),
            _issue("dotfiles-900", deps=[("dotfiles-839.6", "blocks"), ("other-12", "blocks")]),
        ]
    )
    assert data["prefix"] == ""
    task = next(i for i in data["issues"] if i["id"] == "dotfiles-900")
    view = views.task_view(task, data, "dotfiles")
    assert view["state"] == "waiting"
    assert view["label"] == view["line"] == "Waiting on 839.6 +1"



def test_a_blocker_of_a_repo_whose_prefix_starts_with_the_tasks_keeps_its_full_id():
    data = _shape(
        [
            _issue("dot-7"),
            _issue("dot-files-3"),
            _issue("dot-5", deps=[("dot-7", "blocks"), ("dot-files-3", "blocks")]),
        ]
    )
    task = next(i for i in data["issues"] if i["id"] == "dot-5")
    assert views.task_view(task, data, "dot")["label"] == "Waiting on dot-7 +1"



def test_a_hyphenated_prefix_gives_the_card_and_the_waiting_label_the_same_short_id():
    # bd prefixes may hold a hyphen; both the card and the label split an id on its last '-'.
    data = _shape([_issue("web-app-b1.2"), _issue("web-app-a3f2", deps=[("web-app-b1.2", "blocks")])])
    assert data["prefix"] == "web-app-"
    task = next(i for i in data["issues"] if i["id"] == "web-app-a3f2")
    view = views.task_view(task, data, "web")
    assert view["short"] == "a3f2"
    assert view["label"] == "Waiting on b1.2"



def test_substate_names_handed_and_behind_stopped_tasks():
    data = _shape(
        [
            _issue("p-handed", status="in_progress", **_started("task/handed", av_terminal="copied")),
            _issue("p-behind", status="in_progress", **_started("task/behind", av_behind="42")),
            _issue("p-stopped", status="in_progress", **_started("task/stopped")),
            _issue("p-working", status="in_progress", **_started("task/working", av_behind="42")),
            _issue("p-ready"),
        ]
    )
    data["agents"] = {"p-working": {"status": "working"}}
    got = {i["id"]: views.task_view(i, data, "dot")["substate"] for i in data["issues"]}
    assert got == {
        "p-handed": "handed",
        "p-behind": "behind",
        "p-stopped": "",
        "p-working": "",
        "p-ready": "",
    }



def test_an_exhausted_task_names_its_count_and_last_message():
    data = _shape([_issue("p-1", status="in_progress", **_started("task/p-1", av_continues="3"))])
    [task] = data["issues"]
    data["agents"] = {"p-1": {"status": "idle", "message": "Half of it is done."}}

    view = views.task_view(task, data, "dot")

    assert view["label"] == "Needs you, continues exhausted (3): Half of it is done."
    assert view["line"] == "Continues exhausted (3): Half of it is done."
