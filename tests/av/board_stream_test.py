"""routes/board_stream.py: what the board page's subscribers are told when a repo's shaped data changes. Pure:
the registry and the page are stubbed, and each published event is recorded."""

import queue
import threading

import pytest
from avlib import board, deliver
from avlib.board import joined
from avlib.routes import board_repos, board_stream, shell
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


class _Page(shell.Page):
    """The board page's stream handler with no socket: its headers go nowhere and its events to `wfile`."""

    def __init__(self, wfile):
        self._counted = False
        self.wfile = wfile

    def send_response(self, code, message=None):
        pass

    def send_header(self, keyword, value):
        pass

    def end_headers(self):
        pass


@pytest.fixture
def opening(tmp_path, monkeypatch):
    """One registered repo, north, whose board page is subscribed as "s"; no repo kept yet."""
    north = tmp_path / "north"
    north.mkdir()
    monkeypatch.setattr(board, "registered", lambda: {north: "north"})
    monkeypatch.setattr(board_stream, "_signed", lambda: "s")
    monkeypatch.setattr(board_stream, "_LAST", {})
    monkeypatch.setattr(board_stream, "_STALE", set())
    monkeypatch.setattr(board_repos, "is_board", lambda subject: True)
    monkeypatch.setattr(deliver, "SUBSCRIBERS", {})
    monkeypatch.setattr(deliver, "thread_snapshot", lambda subject: {})
    return north


def test_a_stream_whose_queue_fills_during_its_snapshot_ends_and_is_not_left_hanging(opening, monkeypatch):
    def collected(project):
        for n in range(deliver.BACKLOG + 1):  # more events than an open page may have waiting
            deliver.publish("s", "task", {"task": {"n": n}})
        return "text", _shape([_issue("aa-1")])

    monkeypatch.setattr(joined, "collected", collected)
    stream = threading.Thread(target=_Page(_Unread())._sse, args=("s", "board"), daemon=True)
    stream.start()
    stream.join(5)
    assert not stream.is_alive(), "the stream hung on a full queue instead of ending, for the page to connect again"
    assert deliver.SUBSCRIBERS.get("s", []) == []


def test_a_look_while_a_stream_opens_reaches_the_page_after_the_snapshot(opening, monkeypatch):
    north = opening
    monkeypatch.setattr(joined, "collected", lambda project: ("text", _shape([_issue("aa-1", title="before")])))
    look = threading.Thread(target=board_stream.looked, args=(north, _shape([_issue("aa-1", title="after")]), lambda project: None))

    class Held(queue.Queue):
        """A look starts as the snapshot is put: one that can come between them is given the time to."""

        def put(self, item, block=True, timeout=None):
            if item[0] == "snapshot":
                look.start()
                look.join(0.5)
            super().put(item, block, timeout)

    held: list[queue.Queue] = []

    def subscribe(signed):
        held.append(Held(deliver.BACKLOG))
        deliver.SUBSCRIBERS.setdefault(signed, []).append(held[0])
        return held[0]

    monkeypatch.setattr(deliver, "subscribe", subscribe)
    written = _Unread(look)
    _Page(written)._sse("s", "board")
    told = [written.event, *(event for event, _ in held[0].queue)]
    assert "task" in told, told
    assert told.index("snapshot") < told.index("task"), told


def test_a_snapshot_that_raises_leaves_no_subscriber(opening, monkeypatch):
    monkeypatch.setattr(joined, "collected", lambda project: None)

    def gather():
        raise RuntimeError("no board")

    monkeypatch.setattr(joined, "gather", gather)
    with pytest.raises(RuntimeError):
        _Page(_Unread())._sse("s", "board")
    assert deliver.SUBSCRIBERS.get("s", []) == []


class _Unread:
    """A page that hangs up at the first event: the event is kept, and the write waits for `look` to end."""

    def __init__(self, look: threading.Thread | None = None):
        self.look, self.event = look, ""

    def write(self, data: bytes) -> None:
        if self.look is not None:
            self.look.join(5)
        self.event = data.decode().split("\n", 1)[0].removeprefix("event: ")
        raise BrokenPipeError

    def flush(self) -> None:
        pass
