"""server.py, the listeners' life: a page's directory watched for changes, a page that takes no event dropped, a
stale page swept, and the handover onto changed code, which waits for a step or a merge in flight. The routes of
the three listeners are in routes_*_test.py. In-process servers (the `servers` fixture in conftest.py), no
subprocess; the request helpers are in server_support.py, and Bd, Gh and board_page are in
server_doubles_support.py."""

import argparse
import fcntl
import http.client
import json
import os
import queue
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import acp, board, core, deliver, passkey, registry, restart, server, threads
from fake_bd import answer_writes
from opened import open_page
from server_doubles_support import STEP, Bd, Gh, board_page
from server_support import address, health, own_host, page, show, window

import av

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures

pytestmark = pytest.mark.pure


def _told(monkeypatch, *page_ids: str) -> dict[str, queue.Queue]:
    """One queue per page, standing in for the shell that listens to it: what the watch publishes."""
    told: dict[str, queue.Queue] = {}
    for page_id in page_ids:
        told[page_id] = queue.Queue()
        monkeypatch.setitem(deliver.SUBSCRIBERS, core.sign(page_id), [told[page_id]])
    return told


def _reloads(waiting: queue.Queue) -> list[str]:
    """The events waiting in `waiting`, drained: each is (event, payload)."""
    got = []
    while not waiting.empty():
        got.append(waiting.get_nowait()[0])
    return got


def test_per_file_watch_debounces(tmp_path, monkeypatch):
    """Two pages, each its own file: a change to one reloads only it, and a burst on it is one reload."""
    one, two = tmp_path / "one.html", tmp_path / "two.html"
    one.write_text("<p>one</p>")
    two.write_text("<p>two</p>")
    registry.save_page("a", str(one))
    registry.save_page("b", str(two))
    told = _told(monkeypatch, "a", "b")
    server._watch_pages()  # the first sight only records each file
    assert _reloads(told["a"]) == _reloads(told["b"]) == []

    os.utime(one, (10, 10))
    server._watch_pages()
    assert _reloads(told["a"]) == []  # still settling: no reload yet
    server._watch_pages()
    assert _reloads(told["a"]) == ["reload"]
    assert _reloads(told["b"]) == []

    for when in (20, 21, 22):  # a burst, one round each
        os.utime(one, (when, when))
        server._watch_pages()
        assert _reloads(told["a"]) == []
    server._watch_pages()
    assert _reloads(told["a"]) == ["reload"]
    assert _reloads(told["b"]) == []


def test_build_dir_excluded_from_watch(tmp_path, monkeypatch):
    """A build directory's churn is no change to the page that shows it, even the script it names
    there; the page's own file still reloads it."""
    site = tmp_path / "site"
    (site / "build").mkdir(parents=True)
    page = site / "index.html"
    page.write_text('<script src="build/app.js"></script>')
    built = site / "build" / "app.js"
    built.write_text("one")
    registry.save_page("built", str(page))
    told = _told(monkeypatch, "built")
    server._watch_pages()

    for change in range(4):
        built.write_text(f"change {change}")
        os.utime(built, (change + 1, change + 1))
        server._watch_pages()
        server._watch_pages()
        assert _reloads(told["built"]) == []

    os.utime(page, (50, 50))
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["built"]) == ["reload"]


def test_a_page_watches_the_files_it_declares_and_no_other(tmp_path, monkeypatch):
    """A file the page loads is watched, with the page; one beside it that it does not load is not."""
    site = tmp_path / "site"
    site.mkdir()
    (site / "style.css").write_text("p {}")
    (site / "unread.txt").write_text("not loaded")
    page = site / "report.html"
    page.write_text('<link rel="stylesheet" href="style.css">')
    registry.save_page("styled", str(page))
    told = _told(monkeypatch, "styled")
    server._watch_pages()

    os.utime(site / "unread.txt", (10, 10))
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["styled"]) == []

    os.utime(site / "style.css", (20, 20))
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["styled"]) == ["reload"]


def test_a_diff_pages_asset_copy_is_watched_and_its_going_is_a_reload(tmp_path, monkeypatch):
    """The binary a diff page copies beside itself is part of what it shows: its change reloads the
    page, and so does its removal."""
    page = tmp_path / "diff-main.html"
    page.write_text("<p>a diff</p>")
    asset = tmp_path / "diff-main-asset-0.png"
    asset.write_bytes(b"one")
    registry.save_page("diff", str(page))
    told = _told(monkeypatch, "diff")
    server._watch_pages()

    (tmp_path / "another-page.html").write_text("<p>another</p>")
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["diff"]) == []  # a file beside it, not one it shows

    os.utime(asset, (10, 10))
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["diff"]) == ["reload"]

    asset.unlink()
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["diff"]) == ["reload"]


def test_pages_sharing_one_file_each_reload_it(tmp_path, monkeypatch):
    """Attribution is by file: pages bound to the same file reload together when it changes."""
    page = tmp_path / "shared.html"
    page.write_text("<p>shared</p>")
    registry.save_page("a", str(page))
    registry.save_page("b", str(page))
    told = _told(monkeypatch, "a", "b")
    server._watch_pages()
    os.utime(page, (10, 10))
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["a"]) == _reloads(told["b"]) == ["reload"]


def test_a_page_inside_a_build_directory_is_still_watched(tmp_path, monkeypatch):
    """The exclusion is for build directories below a page, not above it: a page the build wrote
    is watched by its own file."""
    page = tmp_path / "dist" / "index.html"
    page.parent.mkdir()
    page.write_text("<p>built page</p>")
    registry.save_page("in-build", str(page))
    told = _told(monkeypatch, "in-build")
    server._watch_pages()
    os.utime(page, (10, 10))
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["in-build"]) == ["reload"]


def test_a_declared_asset_is_watched_by_its_path_whatever_it_names(tmp_path, monkeypatch):
    """A page names an asset with a query or a fragment; the file is the path, watched once."""
    site = tmp_path / "site"
    site.mkdir()
    (site / "style.css").write_text("p {}")
    page = site / "report.html"
    page.write_text('<link rel="stylesheet" href="style.css?v=2#top">')
    registry.save_page("query", str(page))
    told = _told(monkeypatch, "query")
    server._watch_pages()
    os.utime(site / "style.css", (10, 10))
    server._watch_pages()
    server._watch_pages()
    assert _reloads(told["query"]) == ["reload"]


def test_a_doc_rerenders_at_once_and_is_not_debounced(tmp_path, monkeypatch):
    """A doc's change is a re-render, not a reload of a frame: it is sent in the round it is seen."""
    doc = tmp_path / "note.md"
    doc.write_text("# Note\n")
    registry.save_page("doc", str(doc))
    rendered = []
    monkeypatch.setattr(server.doc_edit, "publish", lambda page_id, path: rendered.append(page_id))
    server._watch_pages()
    os.utime(doc, (10, 10))
    server._watch_pages()
    assert rendered == ["doc"]


def test_a_page_that_takes_no_event_is_dropped_and_keeps_no_more_of_them():
    waiting: queue.Queue = queue.Queue(deliver.BACKLOG)
    deliver.SUBSCRIBERS["asleep"] = [waiting]
    for _ in range(deliver.BACKLOG + 5):
        deliver.publish("asleep", "doc", {"html": "<p>x</p>"})
    assert "asleep" not in deliver.SUBSCRIBERS and waiting.qsize() == deliver.BACKLOG



def test_unsubscribe_removes_empty_key_from_subscribers():
    signed = "closed-page"
    q1 = deliver.subscribe(signed)
    q2 = deliver.subscribe(signed)
    deliver.unsubscribe(signed, q1)
    assert deliver.SUBSCRIBERS[signed] == [q2]
    deliver.unsubscribe(signed, q2)
    assert signed not in deliver.SUBSCRIBERS
    # Unsubscribing an already-removed queue is a safe no-op.
    deliver.unsubscribe(signed, q2)
    assert signed not in deliver.SUBSCRIBERS



def test_a_board_whose_page_was_reaped_gets_an_address_that_then_holds(servers, tmp_path):
    path = board_page(tmp_path / "proj")
    first = show(servers, path)
    # Its thread quiet for longer than a page is kept: the sweep drops the page's row.
    server.sweep_stale(threads.journal_path(deliver.canonical(str(path))).stat().st_mtime + server.STALE_SECONDS + 1)
    assert registry.load_pages() == {}
    second = show(servers, path)
    assert second["id"] != first["id"] and second["url"] != first["url"]
    assert address(show(servers, path)) == address(second)
    assert list(registry.load_pages()) == [second["id"].partition(".")[0]]



# --- a restart onto changed code: what holds it back --------------------------------


@pytest.fixture()
def starts(monkeypatch):
    """The starts of a next process, each as the ports of the listeners it was handed. None is started: the
    one in a test fails, so the listeners of the test go on serving."""
    made: list[list[int]] = []

    def start(listening):
        made.append([held.getsockname()[1] for held in listening])
        return "a test starts no process"

    # contract: av/avlib/restart.py, start(listening sockets) -> None once the next process serves, or why it failed.
    monkeypatch.setattr(restart, "start", start)
    monkeypatch.setattr(server, "_REFUSED", None)
    return made


@pytest.fixture()
def changed(monkeypatch, starts):
    """Code on disk that is not what this process runs, with `starts`."""
    # contract: av/avlib/restart.py, on_disk() -> str | None: the version of the code on disk now.
    monkeypatch.setattr(restart, "on_disk", lambda: "changed")
    return starts


def test_a_server_whose_code_did_not_change_starts_no_restart(servers, starts):
    for _ in range(3):
        server.restart_when_idle()
    assert starts == []
    assert health()[0] == 200



def _the_board() -> str:
    """The signed id of the one board's page, opened over the hub file."""
    path = board.hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("<html><body><p>The one board.</p></body></html>")
    return open_page(path)


def held_press(route, body, signed):
    """A press posted to a board's shell on a thread of its own: (the thread, its answers)."""
    answers: list[tuple] = []
    press = threading.Thread(target=lambda: answers.append(page("POST", f"/p/{signed}/{route}", body, own_host(signed))))
    press.start()
    return press, answers


def test_a_restart_waits_for_a_step_in_flight_and_its_answer(servers, tmp_path, monkeypatch, changed, capsys):
    Bd(monkeypatch)
    running, finish = threading.Event(), threading.Event()

    def bd(project, argv):
        running.set()
        assert finish.wait(10)
        return 0, "claimed p-1\n"

    answer_writes(monkeypatch, bd)
    signed = open_page(board_page(tmp_path / "proj"))
    server.restart_when_idle()
    assert len(changed) == 1  # idle: the changed code is tried, and that version is not tried again
    monkeypatch.setattr(server, "_REFUSED", None)
    hub, key = _the_board(), signed.partition(".")[0]
    press, answers = held_press("act", {**STEP, "repo": key}, hub)
    assert running.wait(10)
    server.restart_when_idle()
    assert len(changed) == 1 and server.in_flight() == 1
    finish.set()
    press.join(10)
    assert answers[0][0] == 200 and json.loads(answers[0][2]) == {"done": True, "said": "claimed p-1"}
    server.restart_when_idle()
    assert changed[1:] == [list(core.ports())]
    # The start failed: the log says so once, and that version is left alone.
    server.restart_when_idle()
    assert len(changed) == 2
    said = [line for line in capsys.readouterr().out.splitlines() if "failed" in line]
    assert len(said) == 2 and "a test starts no process" in said[1] and server.VERSION in said[1]



def test_a_restart_waits_for_a_merge_at_its_passkey(servers, tmp_path, monkeypatch, changed):
    gh = Gh(monkeypatch)
    waiting = threading.Event()
    awaited = passkey.awaited

    def wait(ticket):
        waiting.set()
        return awaited(ticket)

    # contract: av/avlib/passkey.py, awaited(ticket) -> the passkey window's answer, or None once the challenge expired.
    monkeypatch.setattr(passkey, "awaited", wait)
    signed = open_page(board_page(tmp_path / "proj"))
    hub, key = _the_board(), signed.partition(".")[0]
    confirmed = gh.confirm(hub, answer=None, repo=key)
    press, answers = held_press("merge", confirmed, hub)
    assert waiting.wait(10)
    server.restart_when_idle()
    assert changed == [] and gh.merges() == []
    # The owner uses their passkey in the window.
    assert window("POST", confirmed["ticket"], make_fixtures.assertion(confirmed["ticket"], origin=passkey.origin(), count=1))[0] == 200
    press.join(10)
    # The merge ran, and so did what follows it: the question of where the checkout to fast-forward is.
    assert answers[0][0] == 200 and json.loads(answers[0][2])["done"] is True
    assert gh.calls[-1][1] == ["git", "worktree", "list", "--porcelain"]
    server.restart_when_idle()
    assert len(changed) == 1



def test_an_open_event_stream_does_not_hold_a_restart_back(servers, tmp_path, changed):
    signed = open_page(board_page(tmp_path / "proj"))
    sse = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    sse.request("GET", f"/p/{signed}/events", headers={"Host": own_host(signed)})
    stream = sse.getresponse()
    assert stream.status == 200 and stream.fp.readline().startswith(b"event: thread")
    server.restart_when_idle()
    assert len(changed) == 1
    sse.close()



def test_serving_is_told_before_any_listener_answers(monkeypatch: pytest.MonkeyPatch):
    """`serving` writes server.pid: a caller that sees /health and then reads the pid must find it
    written. Each listener here answers the moment its thread starts, as a fast one does."""
    told: list[str] = []

    class Listener:
        def serve_forever(self) -> None:
            told.append("answered")

    real = threading.Thread

    def started_at_once(**kwargs):
        # A listener's thread runs at its start, inline; any other thread is a real one.
        target = kwargs["target"]
        if getattr(target, "__name__", "") != "serve_forever":
            return real(**kwargs)
        return type("Inline", (), {"start": lambda self: target()})()

    retired = threading.Event()
    monkeypatch.setattr(server, "_RETIRED", retired)
    monkeypatch.setattr(server, "listen", lambda inherited=(): [Listener(), Listener(), Listener()])
    for quiet in ("watch_loop", "board_loop", "reattach_agents"):
        monkeypatch.setattr(server, quiet, lambda *args: None)
    monkeypatch.setattr(server, "sweep_interrupted", lambda: 0)
    monkeypatch.setattr(server, "sweep_stale", lambda now: {})
    # serve() makes this process the agents' host (acp.host); a later test's process is not.
    monkeypatch.setattr(acp, "_HOST", acp._HOST)
    monkeypatch.setattr(server.threading, "Thread", started_at_once)

    def serving() -> None:
        told.append("serving")
        retired.set()

    server.serve(serving=serving)

    assert told == ["serving", "answered", "answered", "answered"]



def test_a_failing_page_or_round_costs_that_round_and_the_watch_goes_on(tmp_path, monkeypatch, capsys):
    """The watch is one daemon thread: a page whose render raises, a sweep or a snapshot round that
    raises is said in the log, and the other pages and the next round still run. The failing page is
    tried again next round though its file has not moved since (a cmark timeout passes)."""
    files = {name: tmp_path / f"{name}.md" for name in ("broken", "fine")}
    for name, file in files.items():
        file.write_text(f"# {name}\n")
        registry.save_page(name, str(file))
    published: list[str] = []
    broke = False

    def publish(page_id: str, path: Path) -> None:
        nonlocal broke
        if page_id == "broken" and not broke:
            broke = True
            raise RuntimeError("cmark-gfm not found")
        published.append(page_id)

    def fails(*args: object) -> None:
        raise OSError("gone mid-round")

    rounds = 0
    retired = threading.Event()

    def look(wait: float) -> None:
        nonlocal rounds
        rounds += 1
        if rounds > 3:
            retired.set()
        for name, file in files.items():  # fine moves each round, broken in the first two only
            if name == "fine" or rounds <= 2:
                os.utime(file, (rounds, rounds))

    monkeypatch.setattr(server, "_RETIRED", retired)
    monkeypatch.setattr(server, "restart_when_idle", look)
    monkeypatch.setattr(server.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(server.doc_edit, "publish", publish)
    monkeypatch.setattr(server, "sweep_stale", fails)
    monkeypatch.setattr(server, "_watch_snapshots", fails)
    server.watch_loop()
    # The first of four rounds only records each file's time; broken fails in round 2, renders in 3.
    assert sorted(published) == ["broken", "fine", "fine", "fine"]
    log = capsys.readouterr().out
    assert "broken" in log and "cmark-gfm not found" in log and "gone mid-round" in log



def test_a_handover_leaves_when_the_drain_deadline_passes(monkeypatch, capsys):
    """A request that never ends must not keep the old process here after its deadline, nor hold the
    next process from serving."""
    now = [100.0]
    retired = threading.Event()
    monkeypatch.setattr(server, "_RETIRED", retired)
    monkeypatch.setattr(server, "_LISTENING", [SimpleNamespace(socket=None, shutdown=lambda: None)])
    monkeypatch.setattr(server, "in_flight", lambda: 0)
    monkeypatch.setattr(server.restart, "on_disk", lambda: "next")
    monkeypatch.setattr(server.restart, "start", lambda sockets: None)
    monkeypatch.setattr(server.common, "flying", lambda: 2)
    monkeypatch.setattr(server.time, "monotonic", lambda: now[0])
    sleeps = 0

    def slept(seconds: float) -> None:
        nonlocal sleeps
        sleeps += 1
        assert sleeps <= 10, "the handover drained for good"
        now[0] += 5

    monkeypatch.setattr(server.time, "sleep", slept)
    server.restart_when_idle()
    assert retired.is_set()
    assert "retiring with 2 requests unanswered" in capsys.readouterr().out


def test_the_drain_waits_for_the_requests_the_handover_took(monkeypatch):
    flying = iter([1, 1, 0])
    monkeypatch.setattr(server.common, "flying", lambda: next(flying, 0))
    monkeypatch.setattr(server.time, "monotonic", lambda: 0.0)
    monkeypatch.setattr(server.time, "sleep", lambda seconds: None)
    assert server.drain(10.0) == 0


def test_a_failing_board_round_is_logged_and_the_loop_goes_on(monkeypatch, capsys):
    """A boards sweep or a live read that raises is said in the log and the loop's next round still
    runs."""
    retired = threading.Event()
    calls: list[str] = []

    def fails() -> None:
        calls.append("failed")
        raise OSError("gone mid-round")

    def fine() -> None:
        calls.append("fine")
        retired.set()

    clock = iter([10, 0, 400, 400])
    monkeypatch.setattr(server, "_RETIRED", retired)
    monkeypatch.setattr(server.time, "monotonic", lambda: next(clock, 400))
    monkeypatch.setattr(server, "live_round", fails)
    monkeypatch.setattr(server, "sweep_boards", fine)
    server.board_loop()

    assert calls == ["failed", "fine"]
    assert "gone mid-round" in capsys.readouterr().out


def test_a_waiting_thought_whose_thread_ended_is_reconciled_on_boot(tmp_path, monkeypatch):
    # A server that died left a request `working` and a thought waiting on it: boot interrupts the
    # request and clears the wait, so the thought is not stranded until someone answers it.
    from avlib.riddle import store

    note = tmp_path / "plan.md"
    note.write_bytes(b"---\nriddle:\n---\n\nOne entry serves every user.\n")
    registry.save_page("p", str(note))
    thread = threads.Thread(str(note))
    request = thread.add_request("chat", "Why one entry?", rid="r1")
    thread.mark_delivered([request.id])
    thread.phase([request.id], "start")
    store.write(note, lambda held: {"version": 1, "thoughts": [
        {"id": 1, "quote": None, "lines": "", "state": "open",
         "messages": [{"by": "you", "text": "Why one entry?", "request": "r1", "call": "chat", "waiting": True}]},
    ]})

    retired = threading.Event()
    retired.set()  # serve() answers and returns
    monkeypatch.setattr(server, "_RETIRED", retired)
    monkeypatch.setattr(server, "listen", lambda inherited=(): [])
    for quiet in ("watch_loop", "board_loop", "reattach_agents"):
        monkeypatch.setattr(server, quiet, lambda *args: None)
    monkeypatch.setattr(server, "sweep_stale", lambda now: {})
    monkeypatch.setattr(acp, "_HOST", acp._HOST)
    server.serve()

    assert threads.Thread(str(note)).requests["r1"].status == "interrupted"
    [message] = store.read(note)[0]["thoughts"][0]["messages"]
    assert "waiting" not in message


# --- one owner: the server lock, the status fields, and who restarts -------------------


def test_server_log_rotation_cap(tmp_path, monkeypatch):
    """A log past its cap moves to .1 at the start of the next server; the path status prints is the
    one launchd keeps writing, and a log under the cap is left alone."""
    import runtime

    monkeypatch.setattr(runtime, "log_path", lambda: tmp_path / "server.log")
    log = runtime.log_path()
    log.write_text("x" * (runtime.LOG_CAP + 1))
    runtime.rotate_log()
    assert runtime.log_path() == log
    assert not log.exists()
    assert log.with_name("server.log.1").stat().st_size == runtime.LOG_CAP + 1
    log.write_text("small")
    runtime.rotate_log()
    assert log.read_text() == "small"


def test_one_server_holds_the_lock_for_its_life():
    """A second open of the lock is refused while the first holds it: the lock is what makes one server."""
    assert core.claim_server()
    try:
        assert core.read_pid() == os.getpid()
        fd = os.open(core.state_dir() / core.LOCKFILE, os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
    finally:
        core.release_server()


def test_server_status_json_fields(monkeypatch, capsys):
    """status --json keeps each fact in its own field: the supervisor's pid is not the serving pid."""
    (core.pidfile()).write_text("4242\n")
    monkeypatch.setattr(core, "pid_alive", lambda pid: pid == 4242)
    monkeypatch.setattr(av.runtime, "supervised", lambda: True)
    monkeypatch.setattr(av.runtime, "job_pid", lambda: 4100)
    monkeypatch.setattr(av.runtime, "venv_gap", lambda: None)
    monkeypatch.setattr(av, "running_version", lambda: "abc123")

    av.cmd_server(argparse.Namespace(action="status", json=True))
    got = json.loads(capsys.readouterr().out)

    assert got == {
        "supervisor_pid": 4100,
        "serving_pid": 4242,
        "owner": "launchd",
        "version": "abc123",
        "runtime": {"venv": str(av.runtime.venv()), "missing": None},
        "ports": {"api": core.api_port(), "page": core.page_port(), "content": core.content_port()},
        "state_dir": str(core.state_dir()),
        "log": str(core.state_dir() / "server.log"),
    }
    # Without a supervisor the server is the one ensure() spawned, and no pid stands for launchd.
    monkeypatch.setattr(av.runtime, "supervised", lambda: False)
    av.cmd_server(argparse.Namespace(action="status", json=True))
    got = json.loads(capsys.readouterr().out)
    assert (got["owner"], got["supervisor_pid"], got["serving_pid"]) == ("spawn", None, 4242)


def test_ensure_single_flight_under_contention(monkeypatch):
    """Two ensure() calls race on a stopped server: the start lock lets one spawn, and the other finds
    it answering; the pid it records is one whole number."""
    spawns: list[int] = []
    healthy = threading.Event()

    class Started:
        def __init__(self, argv, **kwargs):
            spawns.append(os.getpid())
            core.record_pid(os.getpid())
            threading.Timer(0.2, healthy.set).start()

    monkeypatch.setattr(av.subprocess, "Popen", Started)
    monkeypatch.setattr(av, "healthy", lambda: healthy.is_set())

    racers = [threading.Thread(target=av.ensure) for _ in range(2)]
    for racer in racers:
        racer.start()
    for racer in racers:
        racer.join(10)

    assert spawns == [os.getpid()]
    assert core.read_pid() == os.getpid()


def test_a_supervised_restart_is_left_to_launchd(monkeypatch):
    """Under launchd the server does not hand over to a second process: it leaves, and launchd starts
    the new code."""
    retired = threading.Event()
    monkeypatch.setattr(server, "_RETIRED", retired)
    monkeypatch.setattr(server, "_SUPERVISED", True)
    monkeypatch.setattr(server, "_REFUSED", None)
    monkeypatch.setattr(server.restart, "on_disk", lambda: "changed")
    monkeypatch.setattr(server.restart, "start", lambda listening: pytest.fail("a handover under launchd"))

    server.restart_when_idle()

    assert retired.is_set()

