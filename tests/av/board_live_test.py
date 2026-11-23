"""`av board`: keeping a page live (`board/live.py`), refresh and the watcher. Pure."""

import json
import os
import re
import threading
import time
from html import unescape
from pathlib import Path

import pytest
from avlib import board, pulls
from board_support import _answers, _issue, _started

pytestmark = pytest.mark.pure


def test_refresh_swaps_the_page_so_a_reader_of_the_old_one_keeps_a_whole_page(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.refresh(tmp_path)
    assert page is not None
    old = page.read_text()
    with page.open() as reader:
        answers["export"] = json.dumps(_issue("p-1", title="second name"))
        board.refresh(tmp_path)
        assert reader.read() == old
    assert "second name" in page.read_text()
    assert sorted(p.name for p in page.parent.iterdir()) == ["index.html", "snapshot.txt"]


def test_a_refresh_that_failed_to_write_the_page_is_done_again(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.refresh(tmp_path)
    assert page is not None
    answers["export"] = json.dumps(_issue("p-1", title="second name"))
    with monkeypatch.context() as broken:
        broken.setattr(board.view, "page", lambda *args, **kwargs: 1 / 0)
        with pytest.raises(ZeroDivisionError):
            board.refresh(tmp_path)
    board.refresh(tmp_path)
    assert "second name" in page.read_text()


def test_the_watcher_ends_once_nothing_changed_for_the_idle_limit(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.refresh(tmp_path)
    assert page is not None
    answers["export"] = json.dumps(_issue("p-1", title="second name"))
    # Returning at all is the point: the page file is still there.
    board.watch(tmp_path, poll=0.01, idle=0.2)
    assert "second name" in page.read_text()


def test_the_watcher_outlives_a_read_it_cannot_use(tmp_path: Path, monkeypatch, capsys):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.refresh(tmp_path)
    assert page is not None
    reads = iter(["not json\n", json.dumps({"title": "no id"}), json.dumps(_issue("p-1", title="second name"))])
    good = answers["ready"]
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: next(reads, None) if args[0] == "export" else good)
    board.watch(tmp_path, poll=0.01, idle=0.2)
    assert "second name" in page.read_text()
    assert capsys.readouterr().err.count("av board: refresh failed") == 2


def test_a_board_has_one_watcher_and_a_live_pid_is_not_one(tmp_path: Path, monkeypatch):
    # red-first: exempt preservation; the watcher reads refresh in board.live now, so the test replaces it there.
    _answers(monkeypatch, _issue("p-1"))
    page = board.refresh(tmp_path)
    assert page is not None
    # What a watcher killed long ago left behind, were its pid since given to this process.
    (page.parent / "watch.pid").write_text(str(os.getpid()))
    assert not board.watch_running(tmp_path)
    first = threading.Thread(target=board.watch, args=(tmp_path,), kwargs={"poll": 0.01, "idle": 60})
    first.start()
    try:
        while first.is_alive() and not board.watch_running(tmp_path):
            time.sleep(0.01)
        assert board.watch_running(tmp_path)
        # The second finds the board taken and leaves at once, far inside its own idle limit.
        second = threading.Thread(target=board.watch, args=(tmp_path,), kwargs={"poll": 0.01, "idle": 60})
        second.start()
        second.join(5)
        assert not second.is_alive() and first.is_alive()
    finally:
        # A refresh under way when the page goes writes it again, and the watcher goes on: the page goes
        # until the watcher has seen it gone, and no later refresh writes it.
        monkeypatch.setattr(board.live, "refresh", lambda project, path=None, now=None: path)
        end = time.monotonic() + 5
        while first.is_alive() and time.monotonic() < end:
            page.unlink(missing_ok=True)
            first.join(0.05)
    assert not board.watch_running(tmp_path)


def test_a_look_at_the_lock_never_turns_away_a_watcher_that_is_starting(tmp_path: Path, monkeypatch):
    # A look at the lock took it for a moment, and a watcher that tried it then found the board taken and left.
    _answers(monkeypatch, _issue("p-1"))
    page = board.refresh(tmp_path)
    assert page is not None
    real, held = board.live._locked, threading.Event()

    def slow(handle):
        got = real(handle)
        if threading.current_thread().name == "look":
            held.set()
            time.sleep(0.3)  # the look holds the lock while the watcher starts
        return got

    monkeypatch.setattr(board.live, "_locked", slow)
    look = threading.Thread(target=board.watch_running, args=(tmp_path,), name="look")
    look.start()
    assert held.wait(5)
    watcher = threading.Thread(target=board.watch, args=(tmp_path,), kwargs={"poll": 0.01, "idle": 60})
    watcher.start()
    try:
        look.join(5)
        watcher.join(0.3)
        assert watcher.is_alive()
    finally:
        monkeypatch.setattr(board.live, "refresh", lambda project, path=None, now=None: path)
        end = time.monotonic() + 5
        while watcher.is_alive() and time.monotonic() < end:
            page.unlink(missing_ok=True)
            watcher.join(0.05)


def test_the_watcher_runs_the_av_py_of_this_checkout(tmp_path: Path, monkeypatch):
    """Every other test replaces `ensure_watcher`, so only this one would see it name a script that is not there."""
    # red-first: exempt preservation; the watcher's command named this av.py before the move too, with no test to see it.
    import runtime

    started: list[list[str]] = []
    monkeypatch.setattr(board.live.subprocess, "Popen", lambda argv, **given: started.append(argv))
    monkeypatch.setattr(runtime, "interpreter", lambda: "/venv/bin/python")
    board.ensure_watcher(tmp_path)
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

    monkeypatch.setattr(board.inputs, "_bd", read)
    page = board.refresh(tmp_path)
    assert page is not None
    assert 'bd close p-1 --reason "all children closed"' in unescape(page.read_text())
    assert calls == [("export",), ("ready", "--json")]


def test_the_watcher_reads_agent_status_from_the_server(tmp_path: Path, monkeypatch, listeners):
    # This process stands for the watcher (acp is not hosting), and its listeners for the server holding the agent.
    from avlib import acp, core
    from fake_acp import FakeAgent

    fake = FakeAgent()
    monkeypatch.setattr(acp, "_spawn", fake.spawn)
    answers = {"export": json.dumps(_issue("p-1", status="in_progress", **_started("task/p-1"))), "ready": "[]"}
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: answers[args[0]])
    monkeypatch.setattr(pulls, "_gh", lambda project: "[]")
    start_listeners, stop_listeners = listeners
    start_listeners()
    core.token()

    def state() -> str:
        page = board.refresh(tmp_path)
        assert page is not None
        found = re.search(r'id="r-all-p-1".*?data-state="([a-z_]+)"', page.read_text(), re.S)
        return found[1] if found else ""

    try:
        acp.start(tmp_path, "p-1", tmp_path, "WAIT on the tests", "devin")
        end = time.monotonic() + 5
        while acp.held(tmp_path).get("p-1", {}).get("status") != "working" and time.monotonic() < end:
            time.sleep(0.005)
        assert state() == "working"
        stop_listeners()
        assert state() == "stopped"
    finally:
        acp.end_all(0.5)


def test_two_writers_of_one_page_each_swap_in_a_whole_page(tmp_path: Path, monkeypatch):
    """The first writer's swap waits until the second's is done: with one shared temp name the
    second took the first's text away and the first swap found no file."""
    from avlib.board import live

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
