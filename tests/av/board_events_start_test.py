"""The board's event stream as a connection opens and as the server goes: what `open_stream`'s snapshot — the
answer `Page._sse` sends first — holds when a repo's snapshot.txt moved while nobody was subscribed,
what a repo's first look after a snapshot publishes, what a collect the tracker did not answer does
to the kept views, and what a repo no longer registered or a stopped server leaves behind.

The fakes are the seeded board's (tests/av/board_seed.py): the repos' trackers in memory, the started
tasks' agents in-process. `server._watch_snapshots` is the round that sees a moved snapshot.txt;
`act.hooks.LOOKED` is the list `serve()` appends its look listener to.
"""

import os
import queue
import threading
from pathlib import Path

import pytest

# link-ok: the modules under test — this file is their unit
from avlib import core, deliver, registry, server
from avlib.acp import supervisor
from avlib.act import hooks
from avlib.board import inputs, live, paths

# link-ok: the module under test — this file is its unit
from avlib.routes import board_stream
from board_seed import build, close_all
from board_support import _opened


@pytest.fixture(autouse=True)
def _end_agents(monkeypatch):
    _ = monkeypatch  # tear down before monkeypatch unwinds so background threads join under fakes
    yield
    close_all(0.5)
    supervisor.listen(None)
    board_stream._LAST.clear()
    board_stream._STALE.clear()
    server._SNAPSHOTS.clear()
    deliver.SUBSCRIBERS.clear()


def _board_page() -> str:
    """The board page among av's pages: the hub's file written once and registered, as `av board`
    leaves it. Answers the page's signed id."""
    path = paths.hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html><body>The board.</body></html>")
    registry.save_page("the-board", str(path))
    return core.sign("the-board")


def _looks(seed, monkeypatch: pytest.MonkeyPatch) -> None:
    """Have the board's reads measure from each repo's own time, as the seed's wraps do, with
    `live.refresh` also passing a look's `seen` through, which the seed's wrap of it drops."""
    real_refresh = getattr(live.refresh, "__wrapped__", live.refresh)
    real_collect = inputs.collect

    def repo_of(project):
        real_project = Path(os.path.realpath(project))
        return next(r for r in seed.repos if real_project.is_relative_to(r.project.resolve()))

    def refresh(project, path=None, now=None, seen=None):
        return real_refresh(project, path, now or repo_of(project).tracker.bd.now, seen=seen)

    def collect(project, page=None, now=None):
        return real_collect(project, page, now or repo_of(project).tracker.bd.now)

    monkeypatch.setattr(live, "refresh", refresh)
    monkeypatch.setattr(inputs, "collect", collect)


def _unchanged(project: Path) -> None:
    """The `changed` a look is handed: nothing it is told asks for another refresh."""


def _settled(seed) -> None:
    """Publish nothing, but leave the board's last-published views at the board as it is now,
    as the looks the seed made would have. A real refresh first: the sweep's fixes (a stale claim
    released) are part of the state a look shapes."""
    for repo in seed.repos:
        told: list[dict] = []
        live.refresh(repo.project, now=repo.tracker.bd.now, seen=told.append)
        assert len(told) == 1
        board_stream.looked(repo.project, told[0], _unchanged)


def _events(q: queue.Queue) -> list[tuple]:
    """Every event the subscriber's queue holds now, without blocking."""
    found = []
    while True:
        try:
            found.append(q.get_nowait())
        except queue.Empty:
            return found


def test_a_new_connection_sees_what_moved_while_nobody_listened(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seed = build(tmp_path, monkeypatch)
    _looks(seed, monkeypatch)
    _board_page()
    _settled(seed)
    north = seed.repos[0]
    calls: list[Path] = []
    real = inputs.collect

    def collect(project, *args, **kwargs):
        calls.append(project)
        return real(project, *args, **kwargs)

    monkeypatch.setattr(inputs, "collect", collect)

    bead = north.tracker.bd.create("Filed while nobody listened")
    live.refresh(north.project)  # as a watcher process leaves it: the page and snapshot rewritten
    board_stream.watched(north.project)  # the watch saw snapshot.txt move; nobody subscribed
    assert calls == []  # a move with nobody listening still costs no collect at the time it moves

    snap = _opened()  # the stream's opening answer to a new connection

    assert calls == [north.project]  # collected once, now that there is someone to tell
    assert f"{north.key}/{bead}" in {view["uid"] for view in snap["tasks"]}


def test_a_first_look_after_a_snapshot_sends_no_burst(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seed = build(tmp_path, monkeypatch, repos=1, tasks=80)
    signed = _board_page()
    q = deliver.subscribe(signed)
    snap = _opened()  # the connection's opening snapshot
    assert len(snap["tasks"]) == 80

    repo = seed.repos[0]
    told: list[dict] = []
    # The real refresh: the seed's wrap of it takes no `now` or `seen`.
    real_refresh = getattr(live.refresh, "__wrapped__", live.refresh)
    real_refresh(repo.project, now=repo.tracker.bd.now, seen=told.append)
    [data] = told
    board_stream.looked(repo.project, data, _unchanged)  # the repo's first look: nothing changed

    assert _events(q) == []
    assert q in deliver.SUBSCRIBERS[signed]  # no burst of events overflowed its queue



def test_no_answer_from_the_tracker_removes_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seed = build(tmp_path, monkeypatch)
    _looks(seed, monkeypatch)
    signed = _board_page()
    _settled(seed)
    q = deliver.subscribe(signed)
    north = seed.repos[0]
    kept = dict(board_stream._LAST[north.key]["tasks"])

    monkeypatch.setattr(inputs, "collect", lambda *args, **kwargs: None)  # bd does not answer
    board_stream.watched(north.project)

    assert _events(q) == []
    assert board_stream._LAST[north.key]["tasks"] == kept



def test_an_unregistered_repo_leaves_nothing_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seed = build(tmp_path, monkeypatch)
    _looks(seed, monkeypatch)
    _board_page()
    _settled(seed)
    north = seed.repos[0]
    server._watch_snapshots()  # the watch's first round records each repo's snapshot mtime
    assert north.key in board_stream._LAST and north.project in server._SNAPSHOTS

    registry.reap(set(), set(), {north.key})  # the repo's board page is no longer registered
    server._watch_snapshots()
    _opened()

    assert north.project not in server._SNAPSHOTS
    assert north.key not in board_stream._LAST
    assert north.key not in board_stream._STALE



@pytest.mark.pure
def test_a_stopped_server_leaves_no_look_listener(monkeypatch: pytest.MonkeyPatch):
    retired = threading.Event()
    monkeypatch.setattr(server, "_RETIRED", retired)
    monkeypatch.setattr(server, "listen", lambda inherited=(): [])
    monkeypatch.setattr(server, "watch_loop", lambda: None)
    monkeypatch.setattr(server, "board_loop", lambda: None)
    monkeypatch.setattr(server, "sweep_interrupted", lambda: 0)
    monkeypatch.setattr(server, "sweep_stale", lambda now: {})
    # serve() makes this process the agents' host (supervisor.host); a later test's process is not.
    monkeypatch.setattr(supervisor, "_HOST", supervisor._HOST)
    before = list(hooks.LOOKED)

    server.serve(serving=retired.set)  # started, and stopped the moment it serves

    assert hooks.LOOKED == before



def test_reconnect_retries_an_unanswered_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seed = build(tmp_path, monkeypatch)
    _looks(seed, monkeypatch)
    _board_page()
    _settled(seed)
    north = seed.repos[0]
    bead = north.tracker.bd.create("Filed while offline")
    live.refresh(north.project)
    board_stream.watched(north.project)

    with monkeypatch.context() as away:
        away.setattr(inputs, "collect", lambda *args, **kwargs: None)
        _opened()

    assert f"{north.key}/{bead}" in {view["uid"] for view in _opened()["tasks"]}

