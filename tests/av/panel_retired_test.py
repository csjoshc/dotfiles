"""av's panel after the old board's flows left it. No shell holds a Start, Cancel, Merge, passkey, Reply or
New task section, tells its client of a step or says its frame holds a board: the board's own client runs
those flows. What the shell's checks kept out, the server refuses alone: a step whose verb, bead or
request is over its cap, and a board's post made on a page that is no board. In-process servers (the
`servers` fixture in conftest.py), no subprocess; the request helpers are in server_support.py, and Bd, Gh
and board_page are in server_doubles_support.py."""

import json
from typing import Any

import pytest
from avlib import core, deliver, pages, threads
from avlib.board import paths
from avlib.routes import board_api, shell
from fake_bd import answer_reads
from opened import open_page
from routes_board_posts_test import _the_board
from server_doubles_support import Bd, board_page
from server_support import carried, comment, own_host, page, refused, tags

pytestmark = pytest.mark.pure

ADDRESS = "http://1f0e.localhost:7532/report.html"
# The ids of the panel's sections for a board's task, and of the harness picker one of them held.
RETIRED = ("av-merge", "av-passkey", "av-start-task", "av-cancel-task", "av-reply-task", "av-new-task", "av-harness")


def sections(html: str) -> list[str]:
    """The id of each `section` element of a page, in document order."""
    return [held.get("id") or "" for held in tags(html, "section")]


def test_the_panel_has_no_board_sections():
    shells = {
        "an HTML page": pages.framed_page("report.html", ADDRESS, "s.ig", pages.ShellOpts()),
        "an app": pages.framed_page("app", ADDRESS, "s.ig", pages.ShellOpts(app=True)),
        "a doc": pages.doc_page("t", "<p>hi</p>", "s.ig", pages.ShellOpts()),
        "the board": pages.board_page("s.ig", "", {"file": "assets/index.js"}),
    }
    for what, html in shells.items():
        # The drafts are the panel's one section: nothing of a task's Start, Cancel, Merge, Reply or New task.
        assert sections(html) == ["av-drafts"], what
        # Neither the markup nor the stylesheet names one of them.
        assert [name for name in RETIRED if name in html] == [], what
        # The client is told of requests alone: no step the server runs, and no cap of a press.
        assert set(carried(html)) == {"limits", "labels", "summaries"}, what
        # No frame says it holds a board.
        assert not any("data-board" in frame for frame in tags(html, "iframe")), what


def test_step_fields_are_still_capped(servers, tmp_path, monkeypatch):
    bd = Bd(monkeypatch)
    # The tracker holds a bead of 200 characters and one of 201, so only the cap can refuse the longer one.
    at_the_cap, over = "b" * 200, "b" * 201
    exported = "".join(json.dumps({"_type": "issue", "id": bead}) + "\n" for bead in ("p-1", at_the_cap, over))
    # contract: av/avlib/tracker.py, read(project, *args) -> str | None: bd's output, here of `bd export`.
    answer_reads(monkeypatch, lambda project, *args: exported if args == ("export",) else None)
    project = tmp_path / "proj"
    signed = open_page(board_page(project))
    hub, key = _the_board(), signed.partition(".")[0]

    def post(body: dict) -> tuple[int, str]:
        status, kind, answer = page("POST", f"/p/{hub}/act", {**body, "repo": key}, own_host(hub))
        return status, json.loads(answer)["said"].strip() if kind == "application/json" else answer.decode().strip()

    no_request = "an Allow or a Deny names the permission request the card showed"
    status, said = post({"verb": "x" * 17, "bead": "p-1"})
    assert status == 400 and said.startswith("a step is one of: close, reclaim, release, start,")
    assert post({"verb": "reclaim", "bead": over}) == (400, "the project's tracker holds no such bead")
    assert post({"verb": "allow", "bead": "p-1", "request": "r" * 201}) == (400, no_request)
    assert bd.calls == []
    # A request of 200 characters passes the cap, and the task is read for it: this tracker answers no more.
    assert post({"verb": "allow", "bead": "p-1", "request": "r" * 200}) == (400, "the project's tracker could not be read")
    # A bead of 200 characters that the tracker holds runs its step.
    assert post({"verb": "reclaim", "bead": at_the_cap})[0] == 200
    assert bd.calls == [(project, ["bd", "reclaim", "--id", at_the_cap])]



# Each post of a board that names a bead, with what else its body holds.
NAMES_A_BEAD: dict[str, dict[str, Any]] = {
    "act": {"verb": "reclaim"},
    "start-plan": {},
    "cancel-plan": {},
    "reply": {"text": "Delete the build folder."},
    "diff": {},
    "pull": {},
    "merge": {"number": 7, "ticket": "t" * 43},
}


@pytest.mark.parametrize("bead", ["p-2", "p", "p-1 --force", " p-1", "--force", "", None, 5, ["p-1"], "b" * 201])
def test_a_bead_the_tracker_does_not_hold_is_refused_on_every_post_of_a_board(servers, tmp_path, monkeypatch, bead):
    # red-first: exempt preservation; the shell cut the bead of a press to its shape before any post, and
    # the server's own refusal had a test only for a step and for the read of a pull.
    bd = Bd(monkeypatch)
    # A tracker that answers: the refusal is of the bead, found missing by the read of the task's state.
    exported = json.dumps({"_type": "issue", "id": "p-1"}) + "\n"
    answer_reads(monkeypatch, lambda project, *args: {("export",): exported, ("ready", "--json"): "[]"}.get(args))
    signed = open_page(board_page(tmp_path / "proj"))
    hub, key = _the_board(), signed.partition(".")[0]
    for route, more in NAMES_A_BEAD.items():
        answer = page("POST", f"/p/{hub}/{route}", {"bead": bead, "repo": key, **more}, own_host(hub))
        assert refused(answer)["said"] == "the project's tracker holds no such bead", route
    assert bd.calls == []



# What a board's client posts besides a step and a merge, each with why a page that is no board is refused it.
BOARD_POSTS = {
    "start-plan": ({"bead": "p-1"}, "only a board page starts or cancels a task"),
    "cancel-plan": ({"bead": "p-1"}, "only a board page starts or cancels a task"),
    "reply": ({"bead": "p-1", "text": "Delete the build folder."}, "only a board page replies to a task's agent"),
    "diff": ({"bead": "p-1"}, "only a board page shows a task's changes"),
    "create": ({"title": "Rename the parser", "details": "", "harness": ""}, "only a board page creates a task"),
    "create-plan": ({}, "only a board page creates a task"),
    "register": ({"ticket": "t" * 43}, "only a board page merges a pull request"),
}


def test_a_boards_post_is_refused_on_a_page_that_is_not_a_board(servers, tmp_path, monkeypatch):
    # red-first: exempt preservation; the shell's panel opened these sections on a board's page alone, and
    # the server's own refusal of every other page had a test only for a step and a merge.
    bd = Bd(monkeypatch)
    report = tmp_path / "report.html"
    report.write_text("<html><body><p>Sales rose.</p></body></html>")
    beside = paths.page_path(tmp_path / "proj").with_name("spec-x.html")
    beside.parent.mkdir(parents=True)
    beside.write_text("<html><body><p>Not a board.</p></body></html>")
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n")
    for subject in (report, beside, doc):
        signed = open_page(subject)
        host = None if subject == doc else own_host(signed)
        # The page is there and takes what any page may: the refusals below are of the board's posts.
        assert page("POST", f"/p/{signed}/request", comment("kept", selection="x"), host)[0] == 200
        journal = threads.journal_path(deliver.canonical(str(subject)))
        written = journal.read_bytes()
        for route, (body, reason) in BOARD_POSTS.items():
            assert refused(page("POST", f"/p/{signed}/{route}", body, host))["said"] == reason, (subject.name, route)
        # Nothing was filed on the page's thread, and bd was asked for nothing.
        assert journal.read_bytes() == written
    assert bd.calls == []



def test_no_post_route_takes_a_post_made_from_a_frame(servers, tmp_path, monkeypatch):
    # red-first: exempt preservation; the listener checks who posts before it looks a route up. Each route
    # had a test of its own, but the read before a Start and the registration of a passkey.
    bd = Bd(monkeypatch)
    signed = open_page(board_page(tmp_path / "proj"))
    host = own_host(signed)
    # What a browser says of a post a script of the framed page makes: the frame's origin, on the same site.
    from_a_frame = {"Origin": f"http://{host.partition(':')[0]}:{core.content_port()}", "Sec-Fetch-Site": "same-site"}
    routes = {"/request", *shell._POSTS, *board_api.POSTS}
    # Every post the board's client makes for a task is among them.
    assert routes >= {"/act", "/start-plan", "/cancel-plan", "/reply", "/diff", "/create", "/create-plan", "/pull", "/merge", "/register"}
    for route in sorted(routes):
        status, _, said = page("POST", f"/p/{signed}{route}", {"bead": "p-1", "verb": "reclaim"}, host, from_a_frame)
        assert status == 403 and said.decode().startswith("only the page's own shell"), route
    assert bd.calls == []
    # The same step from the one board's own shell runs, naming its repo.
    hub = _the_board()
    assert page("POST", f"/p/{hub}/act", {"bead": "p-1", "verb": "reclaim", "repo": signed.partition(".")[0]}, own_host(hub))[0] == 200 and len(bd.calls) == 1

