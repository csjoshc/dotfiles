"""The three loopback listeners: their sweeps and watchers, the handover onto changed code, and `listen`,
which pairs each port with its handler. The handlers are in routes/ (api.py, shell.py, frame.py), with
what the three share in routes/common.py, what a board's shell posts in routes/board_posts.py, and what a
doc's shell reads and saves, with the `doc` event, in routes/doc_edit.py. What they do with a request for
a thread is in deliver.py.

API (7530): bearer token on every request — the fix for ah's open control plane.
Shell (7531): signed page ids are capabilities for their own thread only, and a markdown doc's for
its one file as well. A markdown doc is on 127.0.0.1; an HTML page or an app is on its own hostname,
`<page id>.localhost`, and answers under no other. Under `localhost` it answers the passkey window's
two routes alone (passkey.py).
Content (7532): what a frame loads, under that same hostname: an HTML page's directory (content.py),
or a running app, each request sent on to it (transport.py).
Client→server is POST; server→client is SSE (thread updates, doc re-renders, reloads).
State is swept at start and hourly (sweep_stale): dead sessions, pages of removed files
and quiet threads are reaped, and journals no page or binding names are deleted, as are the copies
edit.py kept of a doc before its first save, once older than 30 days.
Every board among the pages is refreshed every few minutes (sweep_boards), open or not.
When its code on disk changed and no request and no agent's turn is in flight, the server hands its
listening sockets to a process running the new code and leaves once that one serves (restart_when_idle).
It owns the agent process of each task it started (the acp package) for its life: leaving ends them, and their
tasks show Stopped until resumed. A handover first records the live ones, and the next process continues
their sessions with no prompt (reattach_agents). GET /api/tasks answers their statuses to a board's watcher.
A board with an attended task is read each minute (live_round), even if its own watcher refreshes it.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import socket
import sys
import threading
import time
from collections.abc import Callable, Sequence
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import runtime
from avlib import (
    acp,
    act,
    atomic,
    board,
    core,
    deliver,
    edit,
    harness,
    registry,
    render,
    restart,
    subjects,
    threads,
)
from avlib.act import refresher
from avlib.riddle import acts
from avlib.routes import api, board_stream, common, doc_edit, frame, shell
from avlib.routes.common import VERSION

# Stale state is reaped after this: a page of a removed file can never render again, and
# a session gone this long is not coming back for its held requests.
STALE_SECONDS = 30 * 86400
SWEEP_EVERY = 3600

# Each registered repo's snapshot.txt mtime as the watch last saw it: a watcher process or a press
# writes it, and its move is the board page's cue to collect that repo (board_stream.watched).
_SNAPSHOTS: dict[Path, float] = {}
# What the watch keeps of each page: the files it shows and a change not yet sent.
_WATCHED: dict[str, render.Watch] = {}


def _watch_pages() -> None:
    """One watch round over every page's files, each page told of its own."""
    for page_id, row in registry.load_pages().items():
        _logged(f"page {page_id}", _watch_page, page_id, row)


def _watch_page(page_id: str, row: str) -> None:
    """One watch round over a page: a moved doc mtime re-renders it; any other page's moved file or
    declared asset is sent as one reload once its files are still a round -- but never the board
    page, whose changes arrive as events; every other page, a repo's own board included, still
    reloads until the retirement tickets."""
    subject = subjects.read(row)
    if isinstance(subject, subjects.App):
        return  # no file to watch: an app's reloads are its own
    path = Path(subject.path)
    if not path.exists():
        return
    kept = _WATCHED.setdefault(page_id, render.Watch())
    try:
        if render.kind_of(path) == "doc":
            _watch_doc(page_id, path, kept)
            return
        if render.due(kept, render.showing(path)) and not board.is_hub(path):
            deliver.publish(core.sign(page_id), "reload", {})
    except OSError:
        pass


def _watch_doc(page_id: str, path: Path, kept: render.Watch) -> None:
    """A doc's page re-renders as soon as its file moves: there is no burst to wait out, and the
    render is what the reader is looking at. A render that fails puts the old time back, so the next
    round tries again (a cmark timeout passes); a first sight only records the time."""
    seen = kept.files.get(path)
    if not render.moved(kept, {path: path.stat().st_mtime}):
        return
    try:
        doc_edit.publish(page_id, path)
    except Exception:
        if seen is not None:
            kept.files[path] = seen
        raise


def watch_loop() -> None:
    """The watch, on one daemon thread: whatever ends it ends doc re-renders, snapshot events, the
    sweep and restarts while /health still answers. So each page and each part of a round that fails
    (a cmark that is missing or exits non-zero, a snapshot's settle, the sweep) is said in the log and
    costs that page or part this round only, as refresher.refresh does for a board."""
    swept = 0.0
    while not _RETIRED.is_set():
        time.sleep(1.0)
        _logged("the restart check", restart_when_idle, IDLE_WATCH)
        _logged("the restart notice", board_stream.visibility, restart.notice(), common.serving_versions())
        now = time.time()
        if now - swept >= SWEEP_EVERY:
            swept = now
            _logged("the sweep", sweep_stale, now)
        _logged("the pages", _watch_pages)
        _logged("the snapshots", _watch_snapshots)


def _logged[**P](what: str, round_: Callable[P, object], *args: P.args, **kwargs: P.kwargs) -> None:
    try:
        round_(*args, **kwargs)
    except Exception as e:  # whatever it is, the next round tries again
        print(f"av: the watch round of {what} failed: {e!r}", flush=True)

def _moved[K](seen: dict[K, float], key: K, mtime: float) -> bool:
    """Whether `key`'s watched mtime moved since the watch last recorded it in `seen`: the first
    sight only records it -- a page still being learned is no change to tell of."""
    if seen.get(key) is None:
        seen[key] = mtime
        return False
    if seen[key] == mtime:
        return False
    seen[key] = mtime
    return True


def _watch_snapshots() -> None:
    """One watch round over every registered repo's snapshot.txt: a moved mtime means a watcher
    process or a press rewrote it, the board page's cue to collect that repo (board_stream.watched).
    What the watch kept of a repo that is no longer registered goes with it."""
    found = board.registered()
    for gone in _SNAPSHOTS.keys() - found.keys():
        _SNAPSHOTS.pop(gone)
    for project in found:
        try:
            mtime = board.snapshot_path(board.page_path(project)).stat().st_mtime
        except OSError:
            continue
        if _moved(_SNAPSHOTS, project, mtime):
            board_stream.watched(project)


# Seconds between two refreshes of every board av knows. A board's own watcher ends half an hour
# after its last change, and a board no one has open has none: this is what closes a task whose pull
# request merged, or lets a quiet claim go, with no one looking.
BOARDS_EVERY = 300.0
# Seconds between two refreshes of the boards a look found attended: a board with a task whose agent
# this server holds, or whose conversation was handed to a terminal, shows a new pull request within
# the minute. `pulls.KEEP` is under this, so each round asks gh again.
LIVE_EVERY = 60.0


def sweep_boards() -> list[Path]:
    """Refresh the board of each repo that has one among av's pages, as `av board` does: the sweep's
    safe fixes, then the snapshot, which an open board collects again. The projects refreshed. A board
    whose own watcher runs is left to it and is looked at all the same (`refresher.refresh`):
    after a restart this server has read no board yet, so the minute round comes to none, and a task
    handed to a terminal there would be watched by no one. One that cannot be refreshed is said in the
    log, and the others still are."""
    done = []
    for project in board.registered():
        if _RETIRED.is_set():
            break
        if refresher.refresh(project, seen=True):
            done.append(project)
    return done


def live_round() -> None:
    """The minute round: refresh each board this server's looks found attended, as the five-minute
    round does — a board the last look read a live or a handed-off agent of. One whose own watcher
    runs keeps its pages and is looked at all the same (`refresher.refresh`), so a task handed to a
    terminal is watched once a round there too. One that cannot be refreshed is said in the log and tried again
    at the next round."""
    for project in refresher.attended():
        if _RETIRED.is_set():
            break
        refresher.refresh(project, seen=True)


def board_loop() -> None:
    """On a thread of its own: a refresh waits on bd and, once a minute at most, on gh, and the watch
    of the pages looks every second. It refreshes the boards its looks found attended every
    LIVE_EVERY, and every board every BOARDS_EVERY (sweep_boards). It ends when the process hands
    over to the next one."""
    boards = time.monotonic() + BOARDS_EVERY
    # The wake is the shorter of the two rounds: whichever a caller shortens still comes due.
    while not _RETIRED.wait(min(LIVE_EVERY, BOARDS_EVERY)):
        if time.monotonic() >= boards:
            boards = time.monotonic() + BOARDS_EVERY
            _logged("the boards sweep", sweep_boards)
        else:
            _logged("the live boards read", live_round)


def _reconciled(note: Path, thread: threads.Thread) -> None:
    """Reconcile one note's thoughts, and say it in the log if it cannot: one file must not stop the sweep."""
    try:
        acts.reconcile(note, {request.id for request in thread.unfinished()})
    except (core.Refused, OSError) as refused:
        print(f"av: could not reconcile the thoughts of {note.name}: {refused}")


def sweep_interrupted() -> int:
    """Mark requests left `working` by a crashed server as interrupted, and reconcile each riddle
    note's thoughts with what its thread still has under way: a thought waiting on a request that
    ended, or never reached the thread, is un-waited here at startup rather than only when answered.
    Journal files are keyed by a hash of the subject, so this covers registered pages."""
    rows = list(registry.load_pages().values())
    held: dict[str, threads.Thread] = {}
    for key in {deliver.thread_key(row) for row in rows}:
        try:
            held[key] = threads.Thread(key)
        except (core.Refused, OSError):
            continue  # one unreadable journal must not stop the sweep
    interrupted = sum(thread.interrupt_working() for thread in held.values())
    for row in rows:
        subject = subjects.read(row)
        thread = held.get(deliver.thread_key(row))
        if isinstance(subject, subjects.File) and thread is not None:
            _reconciled(Path(subject.path), thread)
    return interrupted


def _session_gone(session_id: str, row: dict[str, Any]) -> bool:
    pid = row.get("pid")
    if pid:
        return not core.pid_alive(pid)
    if row.get("harness") not in harness.NAMES:
        return True
    try:
        return not harness.reachable(session_id, row)
    except KeyError:
        return True  # a pid-less row deliver.reach() would read a pid out of


def sweep_stale(now: float) -> dict[str, int]:
    """Reap state nothing live uses: sessions gone past STALE_SECONDS, pages whose file
    is gone or whose thread went quiet past it, journals no page or binding names that
    went quiet past it too, and the copies kept before a doc's first save that are older than it.
    deliver.show() touches the journal when a page opens, so its mtime is the thread's last
    activity — its birth when no one has spoken on it."""
    stale = now - STALE_SECONDS
    dead = {
        sid
        for sid, row in registry.load()["sessions"].items()
        if row.get("seen", 0) < stale and _session_gone(sid, row)
    }
    subjects_dead, pages_dead = set(), set()
    for page_id, row in registry.load_pages().items():
        subject = subjects.read(row)
        if isinstance(subject, subjects.File) and not Path(subject.path).exists():
            pass  # the file's gone: the page can never render again
        else:
            journal = threads.journal_path(deliver.thread_key(row))
            if not journal.exists() or journal.stat().st_mtime >= stale:
                continue  # the file lives and the thread spoke lately or never
        pages_dead.add(page_id)
        subjects_dead.add(deliver.thread_key(row))
    registry.reap(dead, subjects_dead, pages_dead)
    for page_id in pages_dead:
        _WATCHED.pop(page_id, None)
    live = {deliver.thread_key(row) for row in registry.load_pages().values()} | set(registry.load()["files"])
    names = {threads.journal_path(key).name for key in live}
    threads_dir = core.state_dir() / "threads"
    journals = 0
    if threads_dir.is_dir():
        for f in threads_dir.iterdir():
            # One that spoke lately is kept: a request sent for a file no page shows has no page or binding yet.
            if f.is_file() and f.suffix == ".jsonl" and f.name not in names and f.stat().st_mtime < stale:
                f.unlink()
                journals += 1
    copies = edit.sweep_copies(stale)
    return {"sessions": len(dead), "pages": len(pages_dead), "journals": journals, "copies": copies}


# --- one starter at a time ----------------------------------------------------------

STARTFILE = "server.start.lock"
_STARTING = threading.Lock()


@contextlib.contextmanager
def starting():
    """One starter at a time around a spawn and its wait for health, yielding whether another starter
    held the lock first. The lock across processes is the flock; the one across this process's threads
    is the mutex, as flock does not contend between two opens of the same process on every platform.
    A starter that waited checks health again before it spawns."""
    waited = not _STARTING.acquire(blocking=False)
    if waited:
        _STARTING.acquire()
    try:
        # Inside the try: an open failure must not leave the process's mutex held forever.
        fd = os.open(core.state_dir() / STARTFILE, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                waited = True
                fcntl.flock(fd, fcntl.LOCK_EX)
            yield waited
        finally:
            os.close(fd)
    finally:
        _STARTING.release()


# --- a restart onto changed code ---------------------------------------------------

# Whether launchd owns this server (serve()'s caller says so): it then restarts the code, not this process.
_SUPERVISED = False
# The listeners of this process, as listen() left them, and whether it has handed them over.
_LISTENING: list[ThreadingHTTPServer] = []
_RETIRED = threading.Event()
# Seconds a listener waits in accept(). Two processes share each socket during a handover and both wake
# for one connection; the one that loses must come back to its loop, where it hears that it is to stop.
ACCEPT_WAIT = 0.1
# Seconds a process that stopped accepting waits before it counts: a connection it accepted last has
# sent its request by then, and is in the count.
LAST_REQUEST = 0.3
# Seconds of each look of the watch spent waiting for an idle moment, when a restart is wanted.
IDLE_WATCH = 0.5
# Seconds a handover waits for the requests it took to be answered before it leaves anyway.
DRAIN = 10.0


def in_flight() -> int:
    """Requests in flight, and agents' turns running or queued: a restart would cut either."""
    return common.flying() + acp.in_flight()


def restart_when_idle(wait: float = 0.0) -> None:
    """Hand over to a process running the code on disk, when that is not the code this one runs and no
    request and no agent's turn is in flight (`in_flight`); the watch asks every second. The next process is started on this one's
    listening sockets, and this one serves until that one says it serves: then it accepts nothing more,
    answers what it had taken, and leaves; that one continues its agents (`leave`). A start that fails is said once in the log, and this
    process stays as it was. With requests in flight it looks again for `wait` seconds, for the moment
    between two of them: pages that ask without pause would otherwise hold a restart back for good.
    A version whose start failed is tried again after restart.RETRY, not dropped for good."""
    found = restart.on_disk()
    if found == VERSION:
        restart.settled()
        return
    if found is None or not restart.may_try(found):
        return
    until = time.monotonic() + wait
    while in_flight():
        restart.waiting(found)
        if time.monotonic() >= until:
            return
        time.sleep(0.005)
    if _SUPERVISED:
        # launchd owns the restart: leave cleanly (recording the agents) and let it start the new code.
        restart.settled()
        _RETIRED.set()
        return
    # The next process takes the lock in its serving(); this one serves on if that start fails.
    core.release_server()
    reason = restart.start([httpd.socket for httpd in _LISTENING])
    if reason:
        core.claim_server()
        restart.failed(found, reason)
        print(f"av: restart onto {found} failed: {reason}; still serving {VERSION}", flush=True)
        return
    restart.settled()
    for httpd in _LISTENING:
        httpd.shutdown()  # the socket stays open: what queues on it is the next process's to accept
    time.sleep(LAST_REQUEST)
    left = drain(time.monotonic() + DRAIN)
    if left:  # a request that never ends must not keep this process here, nor the next one waiting
        print(f"av: retiring with {left} request{'' if left == 1 else 's'} unanswered after {DRAIN:.0f}s", flush=True)
    _RETIRED.set()


def drain(until: float) -> int:
    """Wait for the requests this process took to be answered, and stop at `until`: how many were left.
    A turn begun since is cut as the agents end with this process, so only requests count here."""
    while common.flying():
        if time.monotonic() >= until:
            return common.flying()
        time.sleep(0.02)
    return 0


# The agents a process that handed over held, in av's state directory: {"at": epoch seconds, "agents": acp.live()}.
RECORD = "agents.json"
_HELD = ("project", "bead", "harness", "session", "worktree")


def leave() -> None:
    """End every agent this process holds, as it leaves. After a handover the live ones are noted first, and
    their record is written once they have ended, so the next process never continues a session this one
    still has open. Leaving any other way records nothing."""
    held = acp.live() if _RETIRED.is_set() else []
    acp.end_all()
    if not held:
        return
    path = core.state_dir() / RECORD
    try:
        atomic.write(path, json.dumps({"at": time.time(), "agents": held}))
    except OSError as e:
        print(f"av: the agents were not recorded for the next process: {e}", flush=True)


def _held(path: Path) -> list[dict[str, str]]:
    """The agents a record names, the record removed. A record older than a handover's patience, or one that
    cannot be read, is said in the log and names none: it never starts an agent."""
    try:
        text = path.read_text()
    except FileNotFoundError:
        return []
    except OSError as e:
        text = f"unreadable: {e}"
    path.unlink(missing_ok=True)
    try:
        said = json.loads(text)
    except ValueError:
        said = None
    at, agents = (said.get("at"), said.get("agents")) if isinstance(said, dict) else (None, None)
    if not isinstance(agents, list) or not isinstance(at, int | float) or not all(
            isinstance(agent, dict) and all(isinstance(agent.get(k), str) and agent[k] for k in _HELD) for agent in agents):
        print(f"av: {path} could not be read; no agent was reattached", flush=True)
        return []
    if time.time() - at > restart.PATIENCE:
        print(f"av: {path} is older than a handover; no agent was reattached", flush=True)
        return []
    return agents


def _reattach(agent: dict[str, str]) -> None:
    got = act.reattach(acp.AgentSpec(Path(agent["project"]), agent["bead"], Path(agent["worktree"]), agent["harness"]),
                       agent["session"], refresher.changed)
    if isinstance(got, acp.Refusal):
        print(f"av: {agent['bead']} was not reattached ({got.said}); it shows Stopped, and Resume continues it", flush=True)


def reattach_agents(wait: float = 0.0) -> None:
    """Continue the agents the process that handed over to this one held (`leave`), each through act.reattach
    on a thread of its own, and return once each is back or refused. That process writes its record after
    this one serves, as it leaves, so a handover's next process waits up to `wait` seconds for it."""
    path = core.state_dir() / RECORD
    until = time.monotonic() + wait
    while not (held := _held(path)):
        if time.monotonic() >= until:
            return
        time.sleep(0.05)
    started = [threading.Thread(target=_reattach, args=(agent,), daemon=True) for agent in held]
    for thread in started:
        thread.start()
    for thread in started:
        thread.join()


# --- the listeners: each port and its handler -------------------------------------


def listen(inherited: Sequence[int] = ()) -> list[ThreadingHTTPServer]:
    """The three listeners, not yet serving: bound here, or on the listening sockets a server that hands
    over left open for this process, named by their file descriptors in the order of the ports. A port
    that is taken, or a descriptor that is no listener on its port, stops the server before it answers
    anything: what was opened is closed again, and the error names the port."""
    bound: list[ThreadingHTTPServer] = []
    if inherited and len(inherited) != len(core.ports()):
        raise RuntimeError(f"cannot listen on {core.HOST}:{core.api_port()}: {len(inherited)} sockets handed over")
    for i, (port, handler) in enumerate(zip(core.ports(), (api.Api, shell.Page, frame.Content), strict=True)):
        try:
            if inherited:
                httpd = ThreadingHTTPServer((core.HOST, port), handler, bind_and_activate=False)
                httpd.socket.close()
                httpd.socket = socket.socket(fileno=inherited[i])
                if httpd.socket.getsockname() != (core.HOST, port):
                    raise OSError("the socket handed over is not on it")
                httpd.server_name, httpd.server_port = core.HOST, port
            else:
                httpd = ThreadingHTTPServer((core.HOST, port), handler)
        except OSError as e:
            for earlier in bound:
                earlier.server_close()
            raise RuntimeError(f"cannot listen on {core.HOST}:{port}: {e.strerror or e}") from e
        httpd.socket.settimeout(ACCEPT_WAIT)
        httpd.daemon_threads = True
        bound.append(httpd)
    _LISTENING[:] = bound
    return bound


def serve(inherited: Sequence[int] = (), serving: Callable[[], None] = lambda: None, supervised: bool = False) -> None:
    """Serve until stopped, or until a restart handed over. `serving` is called once the listeners are bound, before they answer.
    Leaving ends every agent this process holds; a handover leaves them to the next process (`leave`).
    `supervised` says launchd owns starting and restarting this server, so a code change leaves to it."""
    global _SUPERVISED
    _SUPERVISED = supervised
    acp.host()
    # The board page's listener: every agent's activity entry is published as it lands. The live
    # round's attended boards come from what a refresh persists (`refresher.attended`), not from a
    # listener of this process, so nothing else is wired here.
    acp.listen(board_stream.activity)
    act.hooks.LOOKED.append(board_stream.looked)
    listeners = listen(inherited)
    # Told before any listener answers: it writes server.pid, which a caller that saw /health then reads.
    # A connection made meanwhile waits in the bound socket's backlog.
    serving()
    common.record_serving()
    for s in listeners:
        threading.Thread(target=s.serve_forever, daemon=True).start()
    # Taken over from a process that is still leaving: its record of the agents comes within its patience.
    threading.Thread(target=reattach_agents, args=(restart.PATIENCE if inherited else 0.0,), daemon=True).start()
    threading.Thread(target=watch_loop, daemon=True).start()
    threading.Thread(target=board_loop, daemon=True).start()
    sweep_interrupted()
    reaped = sweep_stale(time.time())
    if any(reaped.values()):
        print(
            f"av: swept {reaped['sessions']} sessions, {reaped['pages']} pages, {reaped['journals']} journals, "
            f"{reaped['copies']} copies"
        )
    try:
        _RETIRED.wait()
    except KeyboardInterrupt:
        pass
    finally:
        # The look listeners leave with the server: they are this process's, and nothing that looks
        # after it should find them still wired in.
        while board_stream.looked in act.hooks.LOOKED:
            act.hooks.LOOKED.remove(board_stream.looked)
        leave()


def serve_command(listening: Sequence[int] = (), ready: int | None = None, supervised: bool = False) -> None:
    """The server process, as `av server run` and launchd's job both start it: claim the pidfile, serve, and
    report a start failure on the ready pipe a handing-over process listens on."""
    def serving() -> None:
        # Only now, its listeners bound and about to answer: server.pid names the one that serves, and
        # the lock it holds keeps a second starter from serving too.
        if not core.claim_server():
            raise RuntimeError("another av server is already serving")
        # runtime.py is av/'s own module beside this package. Rotated after the claim, so only the one
        # serving process touches the log the others may still be writing.
        if runtime.rotate_log():
            # A rename moves the name, not our fds: they would keep writing to the rotated file.
            fresh = os.open(runtime.log_path(), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            os.dup2(fresh, 1)
            os.dup2(fresh, 2)
            os.close(fresh)
        if ready is not None:
            restart.say(ready, restart.SERVING)
        # The log says what this server serves from: a dist built from other source than this checkout's is
        # named here, where a stale bundle is found rather than in a page that renders it. After the bind,
        # so a server that never serves logs its refusal alone.
        try:
            served = runtime.web_check()
        except OSError as e:
            served = f"the board client's build could not be checked: {e}"
        if not served.startswith("ok "):
            print(f"av: {served}", file=sys.stderr)

    try:
        serve(listening, serving, supervised=supervised)
    except RuntimeError as e:
        if ready is not None:
            restart.say(ready, str(e))
        raise


def _command(argv: list[str] | None = None) -> int:
    """`python -m avlib.server`, the launchd job's entry: the same server `av server run` starts, with
    launchd as its supervisor. The job runs it from av/, so avlib is importable."""
    parser = argparse.ArgumentParser(prog="avlib.server")
    parser.add_argument("--listening", type=int, nargs=3, default=())
    parser.add_argument("--ready", type=int)
    args = parser.parse_args(argv)
    serve_command(args.listening, args.ready, supervised=True)
    return 0


if __name__ == "__main__":
    sys.exit(_command())
