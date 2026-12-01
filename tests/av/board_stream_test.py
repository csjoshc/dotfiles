"""routes/board_stream.py: what the board page's subscribers are told when a repo's shaped data changes. Pure:
the registry and the page are stubbed, and each published event is recorded."""

import threading

import pytest
from avlib import board, deliver
from avlib.board import joined
from avlib.routes import board_stream
from board_support import _issue, _shape

pytestmark = pytest.mark.pure


@pytest.fixture
def published(tmp_path, monkeypatch):
    repos = {tmp_path / "north": "north", tmp_path / "south": "south"}
    for project in repos:
        project.mkdir()
    monkeypatch.setattr(board, "registered", lambda: dict(repos))
    monkeypatch.setattr(board, "hub_page", lambda: "hub")
    monkeypatch.setattr(board_stream, "_LAST", {})
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(deliver, "publish", lambda signed, event, payload: sent.append((event, payload)))
    return tmp_path, sent


def test_a_look_during_a_connections_collect_is_not_undone_by_the_older_collect(published, monkeypatch):
    root, sent = published
    north = root / "north"
    monkeypatch.setattr(board, "registered", lambda: {north: "north"})
    collecting, release = threading.Event(), threading.Event()

    def collected(project):
        collecting.set()
        release.wait(5)
        return "text", _shape([_issue("aa-1", title="before")])

    monkeypatch.setattr(joined, "collected", collected)
    opened = threading.Thread(target=board_stream.snapshot)
    opened.start()
    assert collecting.wait(5)
    board_stream.looked(north, _shape([_issue("aa-1", title="after")]), lambda project: None)
    release.set()
    opened.join(5)
    [task] = board_stream.snapshot()["tasks"]
    assert task["title"] == "after"


def _shorts(sent: list[tuple[str, dict]]) -> dict[str, str]:
    return {p["task"]["uid"]: p["task"]["short"] for e, p in sent if "task" in p}


def test_a_short_another_repo_now_shares_is_told_for_both_repos_cards(published):
    root, sent = published
    board_stream.looked(root / "north", _shape([_issue("aa-1.2")]), lambda project: None)
    assert _shorts(sent) == {"north/aa-1.2": "1-2"}
    sent.clear()
    board_stream.looked(root / "south", _shape([_issue("bb-1.2")]), lambda project: None)
    assert _shorts(sent) == {"south/bb-1.2": "bb-1-2", "north/aa-1.2": "aa-1-2"}
    sent.clear()
    # The collision gone, the north card's short goes back, and its subscribers hear it.
    board_stream.looked(root / "south", _shape([_issue("bb-7")]), lambda project: None)
    assert _shorts(sent) == {"south/bb-7": "7", "north/aa-1.2": "1-2"}
    sent.clear()
    board_stream.looked(root / "north", _shape([_issue("aa-1.2")]), lambda project: None)
    assert sent == []
