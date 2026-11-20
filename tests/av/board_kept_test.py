"""What `routes/board_repos.py` keeps between gathers, `routes/board_api.py`'s task.json failure
path, and the seeded board's stand-in for `board.refresh`: a repo gone from the board leaves nothing
kept, a task whose ticket file cannot be read answers 404 while a renderer that cannot start does
not, and a post on the seeded board moves its snapshot. The board is the seeded one (board_seed.py),
its two repos among av's pages with the hub's own page opened over them. Not pure: a refresh writes
a spec page through cmark. A test that uses the seed ends its agents itself before it returns.
"""

import json

import pytest
from avlib import acp, board, registry, render
from board_seed import build
from opened import open_page
from server_support import own_host, page


@pytest.fixture(autouse=True)
def _end_agents():
    yield
    acp.end_all(0.5)


def _the_board() -> str:
    """The signed id of the one board's page opened through the API: its file is the one the hub writes."""
    path = board.hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html><body><p>The one board.</p></body></html>")
    return open_page(path)


def _spec_bead(seed) -> str:
    """The bead of the seeded task that names a ticket file."""
    return next(i["id"] for i in seed.repos[0].tracker.bd.beads.values() if i.get("spec_id"))


def test_an_unregistered_repo_leaves_nothing_kept(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    signed = _the_board()
    host = own_host(signed)
    assert page("GET", f"/p/{signed}/board.json", host=host)[0] == 200
    north, south = seed.repos
    reads = len(south.tracker.reads)

    # The repo's page is gone from the registry: the next gather serves the rest alone.
    registry.reap(set(), set(), {south.key})
    status, _, body = page("GET", f"/p/{signed}/board.json", host=host)
    assert status == 200
    assert [repo["key"] for repo in json.loads(body)["repos"]] == [north.key]

    # Registered again while its snapshot file is unmoved, it is read again: nothing of it was kept.
    registry.save_page(south.key, str(board.page_path(south.project)))
    status, _, body = page("GET", f"/p/{signed}/board.json", host=host)
    assert status == 200
    assert len(south.tracker.reads) > reads
    assert any(task["repo"] == south.key for task in json.loads(body)["tasks"])


def test_a_ticket_file_that_is_gone_answers_404(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    repo = seed.repos[0]
    bead = _spec_bead(seed)
    spec = next(i["spec_id"] for i in repo.tracker.bd.beads.values() if i["id"] == bead)
    signed = _the_board()
    host = own_host(signed)
    assert page("GET", f"/p/{signed}/board.json", host=host)[0] == 200

    # The file the kept collect names is gone: task.json answers 404 as for a task it cannot name.
    (repo.project / spec).unlink()
    status, _, _ = page("GET", f"/p/{signed}/task.json?repo={repo.key}&bead={bead}", host=host)

    assert status == 404


def test_a_renderer_that_cannot_start_is_not_answered_404(servers, tmp_path, monkeypatch):
    seed = build(tmp_path, monkeypatch)
    repo = seed.repos[0]
    bead = _spec_bead(seed)
    signed = _the_board()
    host = own_host(signed)
    assert page("GET", f"/p/{signed}/board.json", host=host)[0] == 200

    # The ticket file is intact but the renderer's process cannot start: task.json answers 500 as
    # the shell does for a doc it cannot render, never a 404 for a task that is there.
    def no_run(*args, **kwargs):
        raise OSError("cannot start cmark-gfm")

    monkeypatch.setattr(render.subprocess, "run", no_run)
    status, _, _ = page("GET", f"/p/{signed}/task.json?repo={repo.key}&bead={bead}", host=host)

    assert status == 500


def test_a_post_on_the_seed_moves_the_snapshot(servers, tmp_path, monkeypatch):
    # red-first: exempt the change is the seed's own refresh stand-in, a test file red_first
    # carries to base; the red run (assert 'ready' == 'cancelled') is in the ticket's log.
    seed = build(tmp_path, monkeypatch)
    repo = seed.repos[0]
    bead = seed.task("ready")
    signed = _the_board()
    host = own_host(signed)
    assert page("GET", f"/p/{signed}/board.json", host=host)[0] == 200

    status, _, body = page(
        "POST", f"/p/{signed}/act", {"repo": repo.key, "verb": "cancel", "bead": bead}, host
    )
    assert status == 200 and json.loads(body)["done"] is True

    status, _, body = page("GET", f"/p/{signed}/board.json", host=host)
    assert status == 200
    [task] = [task for task in json.loads(body)["tasks"] if task["id"] == bead]
    assert task["state"] == "cancelled"
