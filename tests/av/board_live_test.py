"""`av board`: keeping a page live (`board/live.py`), refresh and the watcher. Pure."""

import io
import json
import os
import threading
import time
from pathlib import Path

import pytest
from avlib import deliver, pulls, views
from avlib.acp import client, supervisor
from avlib.board import joined, live, paths
from avlib.board import repos as repos_board
from avlib.board import state as board_state
from avlib.routes import board_api, board_stream
from avlib.routes.common import Handler
from board_support import _answers, _issue, _opened, _shape, _started
from fake_bd import answer_reads

pytestmark = pytest.mark.pure


def test_a_refresh_that_failed_to_write_the_snapshot_is_done_again(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = live.refresh(tmp_path)
    assert page is not None
    answers["export"] = json.dumps(_issue("p-1", title="second name"))
    with monkeypatch.context() as broken:
        broken.setattr(live, "_write", lambda *args: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            live.refresh(tmp_path)
    assert "second name" not in paths.snapshot_path(page).read_text()
    live.refresh(tmp_path)
    assert "second name" in paths.snapshot_path(page).read_text()


def test_the_watcher_ends_once_nothing_changed_for_the_idle_limit(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = live.refresh(tmp_path)
    assert page is not None
    answers["export"] = json.dumps(_issue("p-1", title="second name"))
    # Returning at all is the point: the page file is still there.
    live.watch(tmp_path, poll=0.01, idle=0.2)
    assert "second name" in paths.snapshot_path(page).read_text()



def test_the_watcher_outlives_a_read_it_cannot_use(tmp_path: Path, monkeypatch, capsys):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = live.refresh(tmp_path)
    assert page is not None
    reads = iter(["not json\n", json.dumps({"title": "no id"}), json.dumps(_issue("p-1", title="second name"))])
    good = answers["ready"]
    answer_reads(monkeypatch, lambda project, *args: next(reads, None) if args[0] == "export" else good)
    live.watch(tmp_path, poll=0.01, idle=0.2)
    assert "second name" in paths.snapshot_path(page).read_text()
    assert capsys.readouterr().err.count("av board: refresh failed") == 2



def test_a_board_has_one_watcher_and_a_live_pid_is_not_one(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; the watcher reads refresh in board.live now, so the test replaces it there.
    _answers(monkeypatch, _issue("p-1"))
    page = live.refresh(tmp_path)
    assert page is not None
    # What a watcher killed long ago left behind, were its pid since given to this process.
    (page.parent / "watch.pid").write_text(str(os.getpid()))
    assert not live.watch_running(tmp_path)
    first = threading.Thread(target=live.watch, args=(tmp_path,), kwargs={"poll": 0.01, "idle": 60})
    first.start()
    try:
        while first.is_alive() and not live.watch_running(tmp_path):
            time.sleep(0.01)
        assert live.watch_running(tmp_path)
        # The second finds the board taken and leaves at once, far inside its own idle limit.
        second = threading.Thread(target=live.watch, args=(tmp_path,), kwargs={"poll": 0.01, "idle": 60})
        second.start()
        second.join(5)
        assert not second.is_alive() and first.is_alive()
    finally:
        # A refresh under way when the page goes writes it again, and the watcher goes on: the page goes
        # until the watcher has seen it gone, and no later refresh writes it.
        monkeypatch.setattr(live, "refresh", lambda project, path=None, now=None: path)
        end = time.monotonic() + 5
        while first.is_alive() and time.monotonic() < end:
            page.unlink(missing_ok=True)
            first.join(0.05)
    assert not live.watch_running(tmp_path)



def test_a_look_at_the_lock_never_turns_away_a_watcher_that_is_starting(tmp_path: Path, monkeypatch):
    # A look at the lock took it for a moment, and a watcher that tried it then found the board taken and left.
    _answers(monkeypatch, _issue("p-1"))
    page = live.refresh(tmp_path)
    assert page is not None
    real, held = live._locked, threading.Event()

    def slow(handle):
        got = real(handle)
        if threading.current_thread().name == "look":
            held.set()
            time.sleep(0.3)  # the look holds the lock while the watcher starts
        return got

    monkeypatch.setattr(live, "_locked", slow)
    look = threading.Thread(target=live.watch_running, args=(tmp_path,), name="look")
    look.start()
    assert held.wait(5)
    watcher = threading.Thread(target=live.watch, args=(tmp_path,), kwargs={"poll": 0.01, "idle": 60})
    watcher.start()
    try:
        look.join(5)
        watcher.join(0.3)
        assert watcher.is_alive()
    finally:
        monkeypatch.setattr(live, "refresh", lambda project, path=None, now=None: path)
        end = time.monotonic() + 5
        while watcher.is_alive() and time.monotonic() < end:
            page.unlink(missing_ok=True)
            watcher.join(0.05)



def test_the_watcher_runs_the_av_py_of_this_checkout(tmp_path: Path, monkeypatch):
    """Every other test replaces `ensure_watcher`, so only this one would see it name a script that is not there."""
    # red-first: exempt preservation; the watcher's command named this av.py before the move too, with no test to see it.
    import runtime

    started: list[list[str]] = []
    monkeypatch.setattr(live.subprocess, "Popen", lambda argv, **given: started.append(argv))
    monkeypatch.setattr(runtime, "interpreter", lambda: "/venv/bin/python")
    live.ensure_watcher(tmp_path)
    [[interpreter, script, *arguments]] = started
    assert interpreter == "/venv/bin/python"
    assert Path(script) == Path(__file__).resolve().parents[2] / "av" / "av.py" and Path(script).is_file()
    assert arguments == ["board", "--watch", str(tmp_path)]



def test_a_refresh_runs_no_fix_for_a_finding_that_needs_a_decision(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1"), _issue("p-1.1", status="closed", deps=[("p-1", "parent-child")]))
    calls: list[tuple[str, ...]] = []
    # red-first: exempt the board ran no fix before either; this holds the new refresh to the two safe rules
    # Only the two reads have an answer: a write that reached the tracker would raise here.

    def read(_project: Path, *args: str) -> str:
        calls.append(args)
        return answers[args[0]]

    answer_reads(monkeypatch, read)
    seen: list[dict] = []
    assert live.refresh(tmp_path, seen=seen.append) is not None
    assert [f["command"] for f in seen[0]["findings"]] == ['bd close p-1 --reason "all children closed"']
    assert calls == [("export",), ("ready", "--json")]



def test_the_watcher_reads_agent_status_from_the_server(tmp_path: Path, monkeypatch, listeners):
    # This process stands for the watcher (acp is not hosting), and its listeners for the server holding the agent.
    from avlib import core
    from fake_acp import FakeAgent

    fake = FakeAgent()
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    answers = {"export": json.dumps(_issue("p-1", status="in_progress", **_started("task/p-1"))), "ready": "[]"}
    answer_reads(monkeypatch, lambda project, *args: answers[args[0]])
    monkeypatch.setattr(pulls, "_gh", lambda project: "[]")
    start_listeners, stop_listeners = listeners
    start_listeners()
    core.token()

    def state() -> str:
        seen: list[dict] = []
        assert live.refresh(tmp_path, seen=seen.append) is not None
        return board_state.task_state(seen[0]["issues"][0], seen[0])

    try:
        supervisor.start(client.AgentSpec(tmp_path, "p-1", tmp_path, "opencode"), "WAIT on the tests")
        end = time.monotonic() + 5
        while supervisor.held(tmp_path).get("p-1", {}).get("status") != "working" and time.monotonic() < end:
            time.sleep(0.005)
        assert state() == "working"
        stop_listeners()
        assert state() == "stopped"
    finally:
        supervisor.end_all(0.5)



def test_two_writers_of_one_page_each_swap_in_a_whole_page(tmp_path: Path, monkeypatch):
    """The first writer's swap waits until the second's is done: with one shared temp name the
    second took the first's text away and the first swap found no file."""
    page = tmp_path / "index.html"
    swapped = threading.Event()
    real = os.replace
    first = threading.Lock()

    def replace(src, dst):
        if first.acquire(blocking=False):
            assert swapped.wait(5), "the second writer never swapped"
        else:
            real(src, dst)
            swapped.set()
            return
        real(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    errors: list[BaseException] = []

    def write(text: str) -> None:
        try:
            live._write(page, text)
        except BaseException as error:  # noqa: BLE001 - the test reports what a writer raised
            errors.append(error)

    one = threading.Thread(target=write, args=("a" * 1000,))
    one.start()
    while not first.locked():
        time.sleep(0.001)
    write("b" * 1000)
    one.join(5)
    assert errors == []
    assert page.read_text() == "a" * 1000
    assert [p.name for p in tmp_path.iterdir()] == ["index.html"]


def test_refetch_on_stream_open(tmp_path: Path, monkeypatch):
    """A stream that opens collects a repo whose snapshot.txt moved while nobody was subscribed:
    the opening snapshot is refetched, not the views kept from before the move (`_STALE`/`_fill`)."""
    north = tmp_path / "north"
    north.mkdir()
    monkeypatch.setattr(repos_board, "registered", lambda: {north: "north"})
    monkeypatch.setattr(board_stream, "_signed", lambda: "s")
    monkeypatch.setattr(board_stream, "_LAST", {})
    monkeypatch.setattr(board_stream, "_STALE", set())
    monkeypatch.setattr(board_stream, "_FILLING", {})
    monkeypatch.setattr(board_stream, "_OPENING", set())
    monkeypatch.setattr(deliver, "_BOARD_EVENTS", ())
    titles = iter(["first name", "second name"])
    monkeypatch.setattr(joined, "collected", lambda project: ("text", _shape([_issue("aa-1", title=next(titles))])))

    assert _opened()["tasks"][0]["title"] == "first name"
    # The watcher wrote the snapshot while no page was subscribed: `watched` records the move.
    board_stream._STALE.add("north")
    assert _opened()["tasks"][0]["title"] == "second name"
    assert "north" not in board_stream._STALE


class _BoardHandler(Handler):
    """A board.json handler with no socket: its answer's bytes are kept for the test to read."""

    def __init__(self):
        self.sent = io.BytesIO()
        self.wfile = self.sent

    def send_response(self, code, message=None):
        self.code = code

    def send_header(self, *args):
        pass

    def end_headers(self):
        pass

    def _reject(self, code, msg):
        raise AssertionError(f"board.json rejected: {code} {msg}")


def test_watcher_staleness_shown_in_header(monkeypatch):
    """The header shows the staleness the page can know: App's stream state (down, and a newer
    build stamp after a reopen) passed into Header's notices. The board watcher process itself
    (`live.watch_running`, the snapshot.txt mtime) is sent by no payload a header notice could
    arrive by today. This pins the exact key sets of every such route - the event names, the
    snapshot's top-level and per-repo keys, board.json's keys, the opening snapshot's keys
    (snapshot plus rules/revision plus the `_VISIBLE` spread) and `_VISIBLE`'s own - so a
    watcher state added by any of them, under any name, fails here until the header shows it
    and this test is updated with it, rather than passing under a claim nothing displays."""
    src = Path(__file__).resolve().parents[2] / "av/web/src"
    header = (src / "components/Header.jsx").read_text()
    app = (src / "App.jsx").read_text()
    assert 'id="conn-status"' in header and 'id="board-stale"' in header
    assert 'role="status"' in header and 'aria-live="polite"' in header
    assert "down={down}" in app and "stale={stale}" in app

    assert set(views.EVENTS) == {
        "snapshot", "task", "agent", "permission", "removed", "repo", "activity", "epics", "restart",
    }
    assert set(views.snapshot([])) == {"version", "repos", "tasks", "epics"}
    assert set(views.snapshot([("r1", "north", None)])["repos"][0]) == {"key", "name", "error", "findings"}

    monkeypatch.setattr(joined, "gather", lambda: [])
    handler = _BoardHandler()
    board_api.board_json(handler, "signed", "row", "/board.json")
    assert set(json.loads(handler.sent.getvalue())) == {"version", "repos", "tasks", "epics", "rules", "revision"}

    assert set(board_stream._VISIBLE) == {"restart", "serving"}
    assert set(board_stream._VISIBLE["restart"]) == {"state", "version", "reason"}
    monkeypatch.setattr(repos_board, "registered", lambda: {})
    monkeypatch.setattr(board_stream, "_LAST", {})
    monkeypatch.setattr(board_stream, "_STALE", set())
    assert set(_opened()) == {
        "version", "repos", "tasks", "epics", "rules", "revision", "restart", "serving",
    }

