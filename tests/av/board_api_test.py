"""routes/board_api.py, routes/board_repos.py, board/joined.py and view_detail.py: the one board's JSON.

`board.json` is the snapshot of every registered repo, `task.json` one task's details for the drawer,
the posts in `_POSTS` read the repo's key from the body on the board page alone, and POST /ticket opens
a task's ticket file as a doc page. The board is the seeded one (board_seed.py), its two repos among
av's pages with a task in every state; the hub's own page is opened over it. Not pure: the rendered
ticket goes through cmark. A test that uses the seed ends its agents itself before it returns.
"""

import json
import os

import pytest
from avlib import kinds, registry
from avlib.board import live, paths, state
from board_seed import build, close_all
from opened import open_page
from server_support import own_host, page, refused


@pytest.fixture(autouse=True)
def _end_agents(monkeypatch):
    _ = monkeypatch  # tear down before monkeypatch unwinds so background threads join under fakes
    yield
    close_all(0.5)


def _the_board() -> str:
    """The signed id of the one board's page opened through the API: its file is the one the hub writes."""
    path = paths.hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html><body><p>The one board.</p></body></html>")
    return open_page(path)


def _task_json(signed: str, repo: str, bead: str) -> tuple[int, dict]:
    """(status, parsed body) of task.json for `bead` of the repo named `key` on the board page."""
    host = own_host(signed)
    status, _, body = page("GET", f"/p/{signed}/task.json?repo={repo}&bead={bead}", host=host)
    return status, json.loads(body) if status == 200 else {}


def _spec_bead(seed, index: int = 0) -> str:
    """The bead of the seeded task that names a ticket file."""
    return next(i["id"] for i in seed.repos[index].tracker.bd.beads.values() if i.get("spec_id"))


def test_board_json_holds_every_registered_repo(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    signed = _the_board()
    host = own_host(signed)

    status, content_type, body = page("GET", f"/p/{signed}/board.json", host=host)

    shown = json.loads(body)
    assert (status, content_type) == (200, "application/json")
    assert [r["key"] for r in shown["repos"]] == [repo.key for repo in seed.repos]
    beads = {bead for repo in seed.repos for bead in repo.tracker.bd.beads}
    assert {task["id"] for task in shown["tasks"]} == beads
    assert {task["repo"] for task in shown["tasks"]} == {repo.key for repo in seed.repos}
    # The rules the client draws by come with it, each from the module that owns it.
    assert shown["rules"] == {
        "columns": ["todo", "working", "needs_you", "in_review", "done"],
        "done_days": 7,
        "text_cap": kinds.TEXT_CAP,
    }
    # A longer path under the route's first part is not the route, on the board page either.
    assert page("GET", f"/p/{signed}/board.json/x", host=host)[0] == 404
    # On a doc page the route answers 404.
    doc = tmp_path / "doc.md"
    doc.write_text("# Doc\n")
    other = open_page(doc)
    assert page("GET", f"/p/{other}/board.json")[0] == 404


def test_board_json_carries_each_boards_last_change(servers, tmp_path, monkeypatch):
    """Each repo's entry says when its board last changed: the snapshot's mtime, which the refresh
    moves, and whether its watcher holds the board lock. A board whose snapshot was never written
    says 0."""
    seed = build(tmp_path, monkeypatch)
    signed = _the_board()
    stamps = {}
    for index, repo in enumerate(seed.repos):
        snapshot = paths.snapshot_path(paths.page_path(repo.project))
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        if index == 0:
            if not snapshot.exists():
                snapshot.write_text("")
            stamp = 1_700_000_000.0 + index
            os.utime(snapshot, (stamp, stamp))
            stamps[repo.key] = stamp
        else:
            # Never written: the entry says 0, and the header shows no age for it.
            snapshot.unlink(missing_ok=True)
            stamps[repo.key] = 0.0
    monkeypatch.setattr(paths, "watcher_running", lambda project: project == seed.repos[0].project)

    status, _, body = page("GET", f"/p/{signed}/board.json", host=own_host(signed))

    assert status == 200
    shown = {entry["key"]: entry for entry in json.loads(body)["repos"]}
    assert {key: entry["at"] for key, entry in shown.items()} == stamps
    assert {key: entry["watcher"] for key, entry in shown.items()} == {seed.repos[0].key: True, seed.repos[1].key: False}


def test_a_second_board_json_costs_no_tracker_read(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    signed = _the_board()
    host = own_host(signed)
    assert page("GET", f"/p/{signed}/board.json", host=host)[0] == 200
    reads = [len(repo.tracker.reads) for repo in seed.repos]

    assert page("GET", f"/p/{signed}/board.json", host=host)[0] == 200
    assert [len(repo.tracker.reads) for repo in seed.repos] == reads

    # Once a repo's snapshot moved, its tracker is read again; the other repo is not.
    seed.repos[0].tracker.bd.create("A new task")
    live.refresh(seed.repos[0].project)
    status, _, body = page("GET", f"/p/{signed}/board.json", host=host)
    assert status == 200
    assert len(seed.repos[0].tracker.reads) > reads[0]
    assert len(seed.repos[1].tracker.reads) == reads[1]
    assert any(task["title"] == "A new task" for task in json.loads(body)["tasks"])



def test_task_json_escapes_bead_markup(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    repo = seed.repos[0]
    bead = repo.tracker.bd.create(
        "Mangle the page", description="<script>alert(1)</script>\n\n[x](javascript:alert(1))\n"
    )
    signed = _the_board()

    status, shown = _task_json(signed, repo.key, bead)

    assert status == 200
    assert "<script>" not in shown["description_html"]
    assert "javascript:" not in shown["description_html"]
    assert "<!-- raw HTML omitted -->" in shown["description_html"]



def test_task_json_holds_ticket_and_history(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    repo = seed.repos[0]
    bd = repo.tracker.bd
    bead = _spec_bead(seed)
    assert bd.run(["bd", "update", bead, "--status", "in_progress"]) == 0
    assert bd.run(["bd", "update", bead, "--status", "open", "--assignee", "", "--force"]) == 0
    signed = _the_board()

    status, shown = _task_json(signed, repo.key, bead)

    assert status == 200
    ticket = shown["ticket"]
    assert ticket["path"] == str((repo.project / "tickets" / "seed-demo.md").resolve())
    assert "The ticket the seeded task names." in ticket["html"]
    assert [(h["field"], h["from"], h["to"]) for h in shown["history"]] == [
        ("status", "open", "in_progress"),
        ("status", "in_progress", "open"),
    ]
    assert shown["fields"]["priority"] == 2 and shown["fields"]["type"] == "task"
    # A bead without a ticket names none, and an unknown repo or bead is not found.
    assert _task_json(signed, repo.key, seed.task("ready"))[1]["ticket"] is None
    assert _task_json(signed, "no-such", bead)[0] == 404
    assert _task_json(signed, repo.key, "no-such")[0] == 404
    assert page("GET", f"/p/{signed}/task.json/x?repo={repo.key}&bead={bead}", host=own_host(signed))[0] == 404



def test_a_post_runs_in_the_repo_its_key_names(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    north, south = seed.repos
    bead = south.tracker.bd.create("Scratch the routing check")
    signed = _the_board()
    calls = [len(repo.tracker.calls) for repo in seed.repos]

    status, _, body = page(
        "POST", f"/p/{signed}/act", {"repo": south.key, "verb": "cancel", "bead": bead}, own_host(signed)
    )

    assert status == 200 and json.loads(body)["done"] is True
    assert south.tracker.calls[calls[1]:] == [
        (south.project, ["bd", "close", bead, "--reason", state.CANCEL_REASON])
    ]
    assert len(north.tracker.calls) == calls[0]



def test_a_post_with_an_unknown_repo_runs_nothing(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    signed = _the_board()
    host = own_host(signed)
    calls = [len(repo.tracker.calls) for repo in seed.repos]

    for repo in ("no-such", str(seed.repos[0].project), "/etc/passwd"):
        assert (
            refused(page("POST", f"/p/{signed}/act", {"repo": repo, "verb": "cancel", "bead": "x-1"}, host))["said"]
            == "no such repo on this board"
        ), repo

    for repo, before in zip(seed.repos, calls, strict=True):
        assert len(repo.tracker.calls) == before



def test_ticket_opens_as_a_doc_page(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    repo = seed.repos[0]
    bead = _spec_bead(seed)
    ticket = (repo.project / "tickets" / "seed-demo.md").resolve()
    signed = _the_board()
    host = own_host(signed)

    status, _, body = page("POST", f"/p/{signed}/ticket", {"repo": repo.key, "bead": bead}, host)

    answer = json.loads(body)
    assert status == 200
    # The answer is the address of a doc page whose subject is the ticket file.
    shown_signed = answer["url"].split("/p/", 1)[1].split("/")[0]
    assert registry.load_pages()[shown_signed.partition(".")[0]] == str(ticket)
    doc_status, content_type, doc = page("GET", f"/p/{shown_signed}/")
    assert (doc_status, content_type) == (200, "text/html; charset=utf-8")
    assert b"The ticket the seeded task names." in doc
    # A bead without a ticket file is refused, and the route opens nothing on a doc page.
    assert page("POST", f"/p/{signed}/ticket", {"repo": repo.key, "bead": seed.task("ready")}, host)[0] == 400
    doc_page = tmp_path / "other.md"
    doc_page.write_text("# Doc\n")
    other = open_page(doc_page)
    assert page("POST", f"/p/{other}/ticket", {"repo": repo.key, "bead": bead})[0] == 400

