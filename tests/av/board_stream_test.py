"""routes/board_stream.py: what the board page's subscribers are told when a repo's shaped data changes. Pure:
the registry and the page are stubbed, and each published event is recorded."""

import queue
import threading

import pytest
from avlib import deliver
from avlib.board import joined
from avlib.board import repos as repos_board
from avlib.routes import board_repos, board_stream, shell
from board_support import _issue, _opened, _shape, _started, _url

pytestmark = pytest.mark.pure


@pytest.fixture
def published(tmp_path, monkeypatch):
    repos = {tmp_path / "north": "north", tmp_path / "south": "south"}
    for project in repos:
        project.mkdir()
    monkeypatch.setattr(repos_board, "registered", lambda: dict(repos))
    monkeypatch.setattr(repos_board, "hub_page", lambda: "hub")
    monkeypatch.setattr(board_stream, "_LAST", {})
    monkeypatch.setattr(board_stream, "_STALE", set())
    monkeypatch.setattr(board_stream, "_FILLING", {})
    monkeypatch.setattr(board_stream, "_OPENING", set())
    sent: list[tuple[str, dict]] = []
    monkeypatch.setattr(deliver, "publish", lambda signed, event, payload: sent.append((event, payload)))
    return tmp_path, sent


def test_a_look_during_a_connections_collect_is_not_undone_by_the_older_collect(published, monkeypatch):
    root, sent = published
    north = root / "north"
    monkeypatch.setattr(repos_board, "registered", lambda: {north: "north"})
    collecting, release = threading.Event(), threading.Event()

    def collected(project):
        collecting.set()
        release.wait(5)
        return "text", _shape([_issue("aa-1", title="before")])

    monkeypatch.setattr(joined, "collected", collected)
    opened = threading.Thread(target=_opened)
    opened.start()
    assert collecting.wait(5)
    board_stream.looked(north, _shape([_issue("aa-1", title="after")]), lambda project: None)
    release.set()
    opened.join(5)
    [task] = _opened()["tasks"]
    assert task["title"] == "after"


def _shorts(sent: list[tuple[str, dict]]) -> dict[str, str]:
    return {p["task"]["uid"]: p["task"]["short"] for e, p in sent if "task" in p}


def test_a_view_already_published_is_not_changed_by_a_later_diff(published):
    """A payload put on a subscriber's queue is serialized by another thread: a later diff must not
    rewrite its `short` in place."""
    root, sent = published
    board_stream.looked(root / "north", _shape([_issue("aa-1.2")]), lambda project: None)
    payload = sent[0][1]["task"]
    assert payload["short"] == "1-2"
    board_stream.looked(root / "south", _shape([_issue("bb-1.2")]), lambda project: None)
    assert payload["short"] == "1-2", "a diff changed a view already published"


@pytest.mark.slow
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
    monkeypatch.setattr(repos_board, "registered", lambda: {north: "north"})
    monkeypatch.setattr(board_stream, "_signed", lambda: "s")
    monkeypatch.setattr(board_stream, "_LAST", {})
    monkeypatch.setattr(board_stream, "_STALE", set())
    monkeypatch.setattr(board_stream, "_FILLING", {})
    monkeypatch.setattr(board_stream, "_OPENING", set())
    monkeypatch.setattr(board_repos, "is_board", lambda subject: True)
    monkeypatch.setattr(deliver, "SUBSCRIBERS", {})
    monkeypatch.setattr(deliver, "thread_snapshot", lambda subject: {})
    return north


@pytest.mark.slow
def test_a_stream_whose_queue_fills_during_its_snapshot_ends_and_is_not_left_hanging(opening, monkeypatch):
    deliver.register_board_events(board_stream.views.EVENTS)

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


def test_a_look_during_registration_cannot_overtake_the_snapshot(opening, monkeypatch):
    registered = repos_board.registered

    def lookup():
        monkeypatch.setattr(repos_board, "registered", registered)
        board_stream.looked(opening, _shape([_issue("aa-1")]), lambda project: None)
        return registered()

    monkeypatch.setattr(repos_board, "registered", lookup)
    written = _Unread()
    _Page(written)._sse("s", "board")
    assert written.event == "snapshot"


def test_a_look_at_the_first_unlock_after_reading_views_follows_the_snapshot(opening, monkeypatch):
    def look(title):
        board_stream.looked(opening, _shape([_issue("aa-1", title=title)]), lambda project: None)

    look("before")
    q = board_stream.subscribe("s")
    lock = board_stream._LOCK
    rules = board_stream.views.rules
    ready = False

    def reading():
        nonlocal ready
        ready = True
        return rules()

    class AtUnlock:
        def __enter__(self):
            lock.acquire()

        def __exit__(self, *exc):
            nonlocal ready
            lock.release()
            if ready:
                ready = False
                look("after")

    monkeypatch.setattr(board_stream.views, "rules", reading)
    monkeypatch.setattr(board_stream, "_LOCK", AtUnlock())
    board_stream.open_stream(q)
    (first, snap), (second, change) = q.get_nowait(), q.get_nowait()
    assert (first, second) == ("snapshot", "task")
    assert snap["tasks"][0]["title"] == "before"
    assert change["task"]["title"] == "after"
    assert change["revision"] > snap["revision"]


@pytest.mark.slow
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


def test_a_look_during_collect_is_in_the_snapshot_and_only_existing_pages_get_a_diff(opening, monkeypatch):
    current = deliver.subscribe("s")
    starting = board_stream.subscribe("s")

    def collected(project):
        board_stream.looked(project, _shape([_issue("aa-1", title="after")]), lambda project: None)
        return None

    monkeypatch.setattr(joined, "collected", collected)
    board_stream.open_stream(starting)
    event, snapshot = starting.get_nowait()
    assert event == "snapshot" and starting.empty()
    assert snapshot["tasks"][0]["title"] == "after"
    assert current.get_nowait()[0] == "task"


def test_a_fallback_invalidated_on_every_attempt_reconnects_without_sending_stale_views(opening, monkeypatch):
    monkeypatch.setattr(joined, "collected", lambda project: None)

    def gather():
        board_stream.views.next_revision()
        return []

    monkeypatch.setattr(joined, "gather", gather)
    q = board_stream.subscribe("s")
    with pytest.raises(ConnectionAbortedError):
        board_stream.open_stream(q)
    assert q.empty()
    assert q not in board_stream._OPENING


def test_the_fallback_snapshot_is_gathered_outside_the_lock(opening, monkeypatch):
    """A repo's collect that fails falls back to a gather: it reads every kept snapshot text, long
    enough to hold back every look's events if it ran under the lock."""
    monkeypatch.setattr(joined, "collected", lambda project: None)
    held: list[bool] = []

    def gather():
        held.append(board_stream._LOCK.locked())
        return []

    monkeypatch.setattr(joined, "gather", gather)
    q: queue.Queue = queue.Queue()
    board_stream.open_stream(q)
    assert q.get_nowait()[0] == "snapshot"
    assert held == [False]


@pytest.mark.slow
def test_a_snapshot_that_raises_leaves_no_subscriber(opening, monkeypatch):
    monkeypatch.setattr(joined, "collected", lambda project: None)

    def gather():
        raise RuntimeError("no board")

    monkeypatch.setattr(joined, "gather", gather)
    with pytest.raises(RuntimeError):
        _Page(_Unread())._sse("s", "board")
    assert deliver.SUBSCRIBERS.get("s", []) == []


def _task_state(state: str) -> dict:
    data = _shape([_issue("aa-1", status="in_progress", **_started("task/aa-1"))])
    data["agents"] = {"aa-1": {"status": "working"}}
    if state == "in_review":
        data["pulls"] = {"aa-1": {"number": 30, "state": "open", "url": _url(30), "branch": "task/aa-1"}}
    return data


@pytest.mark.slow
def test_two_concurrent_streams_after_stale_watch_both_receive_fresh_snapshot(opening, monkeypatch):
    north = opening
    # Seed _LAST with the old working state, then mark the repo stale while nobody is subscribed.
    board_stream.looked(north, _task_state("working"), lambda project: None)
    board_stream.watched(north)

    collecting, stream2_entered, release = threading.Event(), threading.Event(), threading.Event()
    calls = 0

    def collected(project):
        nonlocal calls
        calls += 1
        collecting.set()
        release.wait(5)
        return "text", _task_state("in_review")

    real_names = joined.names
    name_calls = 0

    def names(found):
        nonlocal name_calls
        name_calls += 1
        if name_calls == 2:
            stream2_entered.set()
        return real_names(found)

    monkeypatch.setattr(joined, "collected", collected)
    monkeypatch.setattr(joined, "names", names)

    q1 = board_stream.subscribe("s")
    q2 = board_stream.subscribe("s")
    t1 = threading.Thread(target=board_stream.open_stream, args=(q1,))
    t2 = threading.Thread(target=board_stream.open_stream, args=(q2,))
    t1.start()
    assert collecting.wait(5)

    t2.start()
    assert stream2_entered.wait(5)
    # Give Stream 2 a window to race past _fill while Stream 1 is still collecting.
    t2.join(0.05)
    release.set()

    t1.join(5)
    t2.join(5)
    assert not t1.is_alive() and not t2.is_alive()
    assert calls == 1

    ev1, snap1 = q1.get_nowait()
    ev2, snap2 = q2.get_nowait()
    assert ev1 == "snapshot" and ev2 == "snapshot"
    assert [t["state"] for t in snap1["tasks"]] == ["in_review"]
    assert [t["state"] for t in snap2["tasks"]] == ["in_review"]
    assert q1.empty() and q2.empty()


@pytest.mark.slow
def test_a_failed_in_flight_collect_still_unblocks_waiting_stream(opening, monkeypatch):
    north = opening
    board_stream.looked(north, _task_state("working"), lambda project: None)
    board_stream.watched(north)

    collecting, stream2_entered, release = threading.Event(), threading.Event(), threading.Event()

    def collected(project):
        collecting.set()
        release.wait(5)
        raise RuntimeError("tracker down")

    real_names = joined.names
    name_calls = 0

    def names(found):
        nonlocal name_calls
        name_calls += 1
        if name_calls == 2:
            stream2_entered.set()
        return real_names(found)

    monkeypatch.setattr(joined, "collected", collected)
    monkeypatch.setattr(joined, "names", names)

    q1: queue.Queue = queue.Queue()
    q2: queue.Queue = queue.Queue()
    t1 = threading.Thread(target=board_stream.open_stream, args=(q1,))
    t2 = threading.Thread(target=board_stream.open_stream, args=(q2,))
    t1.start()
    assert collecting.wait(5)

    t2.start()
    assert stream2_entered.wait(5)
    t2.join(0.05)
    release.set()

    t1.join(5)
    t2.join(5)
    assert not t1.is_alive() and not t2.is_alive()
    assert q1.get_nowait()[0] == "snapshot"
    assert q2.get_nowait()[0] == "snapshot"
    assert "north" in board_stream._STALE


@pytest.mark.slow
def test_stale_fill_publishes_diff_to_already_open_subscriber_only(opening, monkeypatch):
    north = opening
    board_stream.looked(north, _task_state("working"), lambda project: None)
    already_open = deliver.subscribe("s")
    with board_stream._LOCK:
        board_stream._STALE.add("north")

    monkeypatch.setattr(joined, "collected", lambda project: ("text", _task_state("in_review")))

    fresh = board_stream.subscribe("s")
    board_stream.open_stream(fresh)

    ev, snap = fresh.get_nowait()
    assert ev == "snapshot"
    assert [t["state"] for t in snap["tasks"]] == ["in_review"]
    assert fresh.empty()

    diff_events = []
    while not already_open.empty():
        diff_events.append(already_open.get_nowait())
    assert any(payload.get("task", {}).get("state") == "in_review" for _, payload in diff_events), diff_events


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


def test_opening_does_not_bypass_event_validation_or_full_queue_removal(opening, monkeypatch):
    monkeypatch.setattr(deliver, "BACKLOG", 1)
    current = deliver.subscribe("s")
    starting = board_stream.subscribe("s")
    with pytest.raises(ValueError, match="no page listens"):
        board_stream._publish_open([("unknown", {})])
    board_stream._publish_open([("task", {"n": 1}), ("task", {"n": 2})])
    assert current.get_nowait() == ("task", {"n": 1})
    assert starting.empty()
    assert deliver.SUBSCRIBERS["s"] == [starting]


def test_restart_during_opening_is_in_the_snapshot_and_only_sent_live_to_ready_pages(opening, monkeypatch):
    monkeypatch.setattr(board_stream, "_VISIBLE", {})
    monkeypatch.setattr(repos_board, "registered", lambda: {})
    ready = deliver.subscribe("s")
    starting = board_stream.subscribe("s")
    notice = {"state": "restarting", "version": "2", "reason": "updated"}
    board_stream.visibility(notice, ["1"])
    board_stream.open_stream(starting)
    assert ready.get_nowait() == ("restart", {"restart": notice, "serving": ["1"]})
    event, data = starting.get_nowait()
    assert event == "snapshot" and data["restart"] == notice and data["serving"] == ["1"]
    assert starting.empty()
    board_stream.visibility({**notice, "state": "idle"}, ["2"])
    assert starting.get_nowait()[1]["restart"]["state"] == "idle"
