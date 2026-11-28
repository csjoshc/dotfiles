"""routes/joined.py: what the joined board's own page posts, a Reply to one task of a registered repo, taken
from that page's shell alone and on the hub alone. In-process servers (the `servers` fixture in conftest.py)."""

import json

import pytest
from avlib import act, board
from opened import open_page
from server_support import board_page, own_host, page

pytestmark = pytest.mark.pure


@pytest.fixture()
def joined(servers, tmp_path, monkeypatch):
    """The hub's signed id, the signed id of the one repo board it joins, that board's project, and the
    replies act was handed."""
    project = tmp_path / "north"
    repo = open_page(board_page(project))
    hub = board.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text("<html>Existing board hub</html>")
    calls: list[tuple] = []

    def reply(project, bead, text, changed):
        calls.append((project, bead, text))
        return {"done": True, "said": "Sent"}

    monkeypatch.setattr(act, "reply", reply)
    return open_page(hub), repo, project, calls


def test_a_reply_reaches_the_registered_repository_it_names(joined):
    # red-first: exempt preservation; pins the joined board's Reply route as it shipped, which this change does not alter.
    hub, repo, project, calls = joined
    key = repo.partition(".")[0]
    body = {"repo": key, "bead": "p-1", "text": "Please continue"}
    status, _, answer = page("POST", f"/p/{hub}/joined/reply", body, own_host(hub))
    assert (status, json.loads(answer)) == (200, {"done": True, "said": "Sent"})
    assert [(p.resolve(), bead, text) for p, bead, text in calls] == [(project.resolve(), "p-1", "Please continue")]


def test_a_reply_naming_no_registered_repository_is_refused(joined):
    # red-first: exempt preservation; pins the joined board's Reply route as it shipped, which this change does not alter.
    hub, _, _, calls = joined
    for repo in ("unknown", None, ["north"]):
        status, _, reason = page("POST", f"/p/{hub}/joined/reply", {"repo": repo, "bead": "p-1", "text": "x"}, own_host(hub))
        assert (status, reason.decode().strip()) == (400, "no such repo on this board"), repo
    assert calls == []


def test_a_reply_is_taken_from_the_hubs_own_shell_on_the_hub_alone(joined):
    # red-first: exempt preservation; pins the joined board's Reply route as it shipped, which this change does not alter.
    hub, repo, _, calls = joined
    body = {"repo": repo.partition(".")[0], "bead": "p-1", "text": "x"}
    for headers in ({"Origin": None}, {"Sec-Fetch-Site": "same-site"}, {"Content-Type": "text/plain"}):
        assert page("POST", f"/p/{hub}/joined/reply", body, own_host(hub), headers)[0] == 403, headers
    status, _, reason = page("POST", f"/p/{repo}/joined/reply", body, own_host(repo))
    assert (status, reason.decode().strip()) == (400, "only the joined board replies")
    assert calls == []
