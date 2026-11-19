"""The three loopback listeners. What they do with a request for a thread is in deliver.py.

API (7530): bearer token on every request — the fix for ah's open control plane.
Shell (7531): signed page ids are capabilities for their own thread only. A markdown doc is on
127.0.0.1; an HTML page or an app is on its own hostname, `<page id>.localhost`, and answers under
no other. Under `localhost` it answers the passkey window's two routes alone (passkey.py).
Content (7532): what a frame loads, under that same hostname: an HTML page's directory (content.py),
or a running app, each request sent on to it (transport.py).
Client→server is POST; server→client is SSE (thread updates, doc re-renders, reloads).
State is swept at start and hourly (sweep_stale): dead sessions, pages of removed files
and quiet threads are reaped, and journals no page or binding names are deleted.
Every board among the pages is refreshed every few minutes (sweep_boards), open or not.
When its code on disk changed and no request and no agent's turn is in flight, the server hands its
listening sockets to a process running the new code and leaves once that one serves (restart_when_idle).
It owns the agent process of each task it started (acp.py) for its life: leaving ends them, and their
tasks show Stopped until resumed. A handover first records the live ones, and the next process continues
their sessions with no prompt (reattach_agents). GET /api/tasks answers their statuses to a board's watcher.
"""

from __future__ import annotations

import io
import json
import os
import queue
import socket
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, cast

from avlib import (
    acp,
    act,
    board,
    content,
    core,
    deliver,
    harness,
    kinds,
    pages,
    passkey,
    proxy,
    registry,
    render,
    restart,
    subjects,
    threads,
    transport,
)

# The page client: plain files, served as they are under /p/<signed>/client/ on the shell port and
# under content.PREFIX on the content port.
CLIENT = Path(__file__).resolve().parents[1] / "client"

# --- watchers: doc mtime -> re-render; page dir mtime -> reload -------------------

_WATCHED: dict[str, float] = {}


def _dir_mtime(path: Path) -> float:
    total = path.stat().st_mtime
    for child in path.iterdir():
        if child.name.startswith("."):
            continue
        if child.is_file():
            total += child.stat().st_mtime
        elif not child.is_symlink():  # a linked directory can lead back here, and the walk would not end
            total += _dir_mtime(child)
    return total


# Stale state is reaped after this: a page of a removed file can never render again, and
# a session gone this long is not coming back for its held requests.
STALE_SECONDS = 30 * 86400
SWEEP_EVERY = 3600


def watch_loop() -> None:
    swept = 0.0
    while not _RETIRED.is_set():
        time.sleep(1.0)
        restart_when_idle(IDLE_WATCH)
        now = time.time()
        if now - swept >= SWEEP_EVERY:
            swept = now
            sweep_stale(now)
        for page_id, row in registry.load_pages().items():
            subject = subjects.read(row)
            if isinstance(subject, subjects.App):
                continue  # no file to watch: an app's reloads are its own
            path = Path(subject.path)
            if not path.exists():
                continue
            try:
                if render.kind_of(path) == "doc":
                    mtime = path.stat().st_mtime
                    if _WATCHED.get(page_id) is None:
                        _WATCHED[page_id] = mtime
                    elif _WATCHED[page_id] != mtime:
                        _WATCHED[page_id] = mtime
                        deliver.publish(core.sign(page_id), "doc", {"html": render.render_markdown(path)})
                else:
                    mtime = _dir_mtime(path.parent)
                    if _WATCHED.get(page_id) is None:
                        _WATCHED[page_id] = mtime
                    elif _WATCHED[page_id] != mtime:
                        _WATCHED[page_id] = mtime
                        deliver.publish(core.sign(page_id), "reload", {})
            except OSError:
                continue


# Seconds between two refreshes of every board av knows. A board's own watcher ends half an hour
# after its last change, and a board no one has open has none: this is what closes a task whose pull
# request merged, or lets a quiet claim go, with no one looking.
BOARDS_EVERY = 300.0


def sweep_boards() -> list[Path]:
    """Refresh the board of each repo that has one among av's pages, as `av board` does: the sweep's
    safe fixes, then the page, which reloads where it is open. The hub goes with them: its counts are
    of what the round left, so it is written again while it is among av's pages. The projects
    refreshed. A board whose own watcher runs is left to it, which looks every two seconds. One that
    cannot be refreshed is said in the log, and the others still are."""
    done = []
    for project in board.registered():
        if _RETIRED.is_set():
            break
        try:
            if board.watch_running(project):
                continue
            if board.refresh(project) is None:
                raise OSError("bd gave no answer")
            done.append(project)
        except Exception as e:  # noqa: BLE001 - whatever it is, the next round tries this board again
            print(f"av: the board of {project} was not refreshed: {e!r}", flush=True)
    if board.hub_page() is not None:
        try:
            board.write_hub()
        except Exception as e:  # whatever it is, the next round writes it again
            print(f"av: the hub was not refreshed: {e!r}", flush=True)
    return done


# Projects whose board an agent's change is refreshing, and those changed again meanwhile.
_REFRESHING: set[Path] = set()
_AGAIN: set[Path] = set()
_REFRESH = threading.Lock()


def board_changed(project: Path) -> None:
    """An agent's status in `project` changed (acp's on_change): refresh its board at once, on a thread of
    its own, so the agent's messages are read meanwhile. Changes during a refresh make one more, not one
    each. A board whose watcher runs is left to it: the watcher asks for statuses every two seconds."""
    with _REFRESH:
        if project in _REFRESHING:
            _AGAIN.add(project)
            return
        _REFRESHING.add(project)
    threading.Thread(target=_refresh_board, args=(project,), daemon=True).start()


def _refresh_board(project: Path) -> None:
    while True:
        try:
            if not board.watch_running(project):
                board.refresh(project)
        except Exception as e:  # whatever it is, the next change or round refreshes it again
            print(f"av: the board of {project} was not refreshed: {e!r}", flush=True)
        with _REFRESH:
            if project not in _AGAIN:
                _REFRESHING.discard(project)
                return
            _AGAIN.discard(project)


def board_loop() -> None:
    """On a thread of its own: a refresh waits on bd and, once a minute at most, on gh, and the watch
    of the pages looks every second. It ends when the process hands over to the next one."""
    while not _RETIRED.wait(BOARDS_EVERY):
        sweep_boards()


def sweep_interrupted() -> int:
    """Mark requests left `working` by a crashed server as interrupted. Journal files
    are keyed by a hash of the subject, so this covers registered pages."""
    keys = {deliver.thread_key(row) for row in registry.load_pages().values()}
    return sum(threads.Thread(key).interrupt_working() for key in keys)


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
    is gone or whose thread went quiet past it, and journals no page or binding names that
    went quiet past it too.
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
    return {"sessions": len(dead), "pages": len(pages_dead), "journals": journals}


# --- HTTP handlers ---------------------------------------------------------------


def _host_ok(handler: BaseHTTPRequestHandler, port: int) -> bool:
    return handler.headers.get("Host", "") == f"{core.HOST}:{port}"


def _frame_address(signed: str, at: str) -> str:
    """Where the shell of a framed page loads its frame from: the path `at` on the content port, under
    the page's own hostname. For an HTML page that is its file, for an app the route it was opened at.
    The same hostname keeps the page's cookies with it; the other port puts the frame on another
    origin than its shell, so it cannot script the shell or post as it."""
    page_id = signed.rpartition(".")[0]
    return f"http://{content.hostname(page_id)}:{core.content_port()}{at}"


def _from_its_shell(handler: BaseHTTPRequestHandler) -> bool:
    """Whether a POST to a page's filing, step, merge or theme endpoint is one the page's own shell made.
    Page.do_POST asks after the Host header was found to be the shell's own, so the shell's origin is
    http://<that host>.
    A browser sets Origin and Sec-Fetch-Site itself, and no script can change them: a page in a frame,
    on the shell's hostname but another port, sends another Origin and `same-site`. A form or a beacon
    can post to another origin unasked, but never as JSON. A missing header is a refusal, not a pass."""
    headers = handler.headers
    return (
        headers.get_content_type() == "application/json"
        and headers.get("Origin") == f"http://{headers.get('Host')}"
        and headers.get("Sec-Fetch-Site") == "same-origin"
    )


# The theme the user chose with the panel's toggle, for every page: one word in a file of the state
# directory. A doc is on 127.0.0.1 and each HTML page or app on a hostname of its own, so no store of
# the browser is shared by all of them, and the server, which serves every shell, holds the choice.
THEMES = ("light", "dark")


def theme_path() -> Path:
    return core.state_dir() / "theme"


def theme() -> str:
    """The chosen theme, light or dark, or "" when none is: no file, or one that holds anything else."""
    try:
        held = theme_path().read_text().strip()
    except (OSError, ValueError):
        return ""
    return held if held in THEMES else ""


def _choose(body: dict[str, Any]) -> dict[str, Any]:
    """Keep the theme a shell posted, for every page served from now on; "" forgets the choice. Raises
    ValueError, having changed nothing, for anything else. No page is told: an open one takes the
    choice at its next load."""
    chosen = body.get("theme")
    if chosen == "":
        theme_path().unlink(missing_ok=True)
    elif isinstance(chosen, str) and chosen in THEMES:
        theme_path().write_text(chosen)
    else:
        raise ValueError(f'a theme is one of: {", ".join(THEMES)}, or "" for none')
    return {"theme": chosen}


# Bytes of a POST body read into memory: a full turn of full-length requests in four-byte characters, and
# room for their arguments.
BODY_CAP = 4 * kinds.TURN_CAP * kinds.TEXT_CAP * 2


def _body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    """The JSON object a POST carries; no body reads as an empty one. A list, a string or a number is
    refused here, where both origins read a body, so no handler indexes a value that is not an object."""
    length = int(handler.headers.get("Content-Length") or 0)
    if not length:
        return {}
    if not 0 < length <= BODY_CAP:
        raise ValueError(f"a body holds at most {BODY_CAP} bytes")
    body = json.loads(handler.rfile.read(length))
    if not isinstance(body, dict):
        raise ValueError("the body must be a JSON object")
    return body


MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".css": "text/css",
    ".js": "text/javascript",
    ".json": "application/json",
    ".webp": "image/webp",
}


def _file_in(root: Path, rel: str) -> Path | None:
    """The file a URL path names under `root`, for every listener that serves files: it must resolve
    to inside the root, so a symlink that leaves it is refused, be a file, and have no dot-file in its path."""
    target = (root / urllib.parse.unquote(rel)).resolve()
    if not str(target).startswith(str(root.resolve()) + "/") or not target.is_file():
        return None
    if any(part.startswith(".") for part in target.relative_to(root.resolve()).parts):
        return None
    return target


# --- a restart onto changed code ---------------------------------------------------

# The version of the code this process runs: read once, here, as the code is loaded.
VERSION = restart.version()
# A version whose start failed. It is not tried again; a further change of the code is another version.
_REFUSED: str | None = None
# The listeners of this process, as listen() left them, and whether it has handed them over.
_LISTENING: list[ThreadingHTTPServer] = []
_RETIRED = threading.Event()
# Requests in flight: read from their first byte, and not yet answered in full. An event stream and a
# request forwarded to an app leave the count when they begin: they can last for hours.
_FLYING = 0
_FLIGHT = threading.Lock()
# Seconds a listener waits in accept(). Two processes share each socket during a handover and both wake
# for one connection; the one that loses must come back to its loop, where it hears that it is to stop.
ACCEPT_WAIT = 0.1
# Seconds a process that stopped accepting waits before it counts: a connection it accepted last has
# sent its request by then, and is in the count.
LAST_REQUEST = 0.3
# Seconds of each look of the watch spent waiting for an idle moment, when a restart is wanted.
IDLE_WATCH = 0.5


def _flight(by: int) -> None:
    global _FLYING
    with _FLIGHT:
        _FLYING += by


def in_flight() -> int:
    """Requests in flight, and agents' turns running or queued: a restart would cut either."""
    return _FLYING + acp.in_flight()


def restart_when_idle(wait: float = 0.0) -> None:
    """Hand over to a process running the code on disk, when that is not the code this one runs and no
    request and no agent's turn is in flight (`in_flight`); the watch asks every second. The next process is started on this one's
    listening sockets, and this one serves until that one says it serves: then it accepts nothing more,
    answers what it had taken, and leaves; that one continues its agents (`leave`). A start that fails is said once in the log, and this
    process stays as it was. With requests in flight it looks again for `wait` seconds, for the moment
    between two of them: pages that ask without pause would otherwise hold a restart back for good."""
    global _REFUSED
    found = restart.on_disk()
    if found in (None, VERSION, _REFUSED):
        return
    until = time.monotonic() + wait
    while in_flight():
        if time.monotonic() >= until:
            return
        time.sleep(0.005)
    reason = restart.start([httpd.socket for httpd in _LISTENING])
    if reason:
        _REFUSED = found
        print(f"av: restart onto {found} failed: {reason}; still serving {VERSION}", flush=True)
        return
    for httpd in _LISTENING:
        httpd.shutdown()  # the socket stays open: what queues on it is the next process's to accept
    time.sleep(LAST_REQUEST)
    while _FLYING:  # the requests it took; a turn begun since is cut as the agents end with this process
        time.sleep(0.02)
    _RETIRED.set()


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
        path.with_suffix(".tmp").write_text(json.dumps({"at": time.time(), "agents": held}))
        os.replace(path.with_suffix(".tmp"), path)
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
    got = act.reattach(Path(agent["project"]), agent["bead"], agent["harness"], agent["session"],
                       Path(agent["worktree"]), board_changed)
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


class _Handler(BaseHTTPRequestHandler):
    """What the three listeners share: no request log, av's marker on every answer, a refusal in
    plain text, and the count of requests in flight."""

    _counted = False

    def log_message(self, *args: Any) -> None:
        pass

    def handle_one_request(self) -> None:
        # In flight from the first byte, not from the connection: a browser opens connections it sends
        # nothing on. Until after the last write, not the handler's return: the threads are daemons, and
        # a process that left with one mid-answer would cut it.
        # peek, not a read of the socket: what a client sent ahead on a kept connection is in rfile already.
        cast(io.BufferedReader, self.rfile).peek(1)
        self._counted = True
        _flight(1)
        try:
            super().handle_one_request()
        finally:
            self._uncount()

    def _uncount(self) -> None:
        """Take this request out of the count: it is answered, or it is one a restart does not wait for."""
        if self._counted:
            self._counted = False
            _flight(-1)

    def end_headers(self) -> None:
        # Every answer passes here, a refusal of the base class included: an app page whose upstream
        # turns out to be a listener of av is told so by this header, and is not forwarded.
        self.send_header(proxy.MARKER, "1")
        super().end_headers()

    def _reject(self, code: int, msg: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(msg.encode())


class Api(_Handler):
    def _ok(self, data: Any) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def _guard(self) -> bool:
        if not _host_ok(self, core.api_port()):
            self._reject(403, "bad host")
            return False
        if not core.check_bearer(self.headers.get("Authorization")):
            self._reject(401, "unauthorized")
            return False
        return True

    def do_GET(self) -> None:
        if not self._guard():
            return
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        try:
            if parsed.path == "/health":
                return self._ok({"ok": True, "version": VERSION})
            if parsed.path == "/api/pending":
                return self._ok({"requests": deliver.pending(deliver.thread_of({name: values[0] for name, values in qs.items()}))})
            if parsed.path == "/api/agents":
                block = qs.get("block", [""])[0]
                data = registry.load()
                return self._ok(
                    {
                        "sessions": [
                            {
                                "id": sid,
                                "cwd": data["sessions"].get(sid, {}).get("cwd"),
                                "seen": data["sessions"].get(sid, {}).get("seen"),
                            }
                            for sid in registry.sessions_in(block)
                        ]
                    }
                )
            if parsed.path == "/api/threads":
                return self._ok({"threads": deliver.thread_rows()})
            if parsed.path == "/api/tasks":
                return self._ok(acp.held(qs["project"][0]))
            return self._reject(404, "not found")
        except (KeyError, IndexError, ValueError) as e:
            return self._reject(400, str(e))

    def do_POST(self) -> None:
        if not self._guard():
            return
        parsed = urllib.parse.urlparse(self.path)
        try:
            body = _body(self)
            if parsed.path == "/api/show":
                return self._ok(
                    deliver.show(
                        deliver.row_of(body),
                        body.get("harness"),
                        body.get("session_id"),
                        body.get("rex_block"),
                        body.get("pid"),
                        body.get("agent"),
                        body.get("config_dir"),
                        deliver.route_of(body["url"]) if "url" in body else "/",
                    )
                )
            if parsed.path == "/api/request":
                return self._ok(
                    deliver.submit_request(deliver.thread_of(body), body["kind"], body["text"], body.get("args"), body.get("replyTo"))
                )
            if parsed.path == "/api/respond":
                deliver.respond(deliver.thread_of(body), body["phase"], body.get("ids") or [], body.get("text"))
                return self._ok({})
            if parsed.path == "/api/hook":
                notices = deliver.handle_hook(
                    body.get("event", ""),
                    harness.check(body.get("harness")),
                    body.get("session_id", ""),
                    body.get("rex_block"),
                    body.get("cwd"),
                    body.get("pid"),
                    body.get("socket"),
                    body.get("config_dir"),
                )
                return self._ok({"notices": notices})
            if parsed.path == "/api/send":
                return self._ok(self._send(body))
            return self._reject(404, "not found")
        except (KeyError, ValueError) as e:
            return self._reject(400, str(e))
        except OSError as e:
            return self._reject(502, str(e))

    def _send(self, body: dict[str, Any]) -> dict[str, Any]:
        """`av message send`: a comment into a file's thread, or a plain message to a
        pane's agent (what a fresh plugin would call)."""
        text = body.get("text", "")
        if not text:
            raise ValueError("send: empty text")
        if body.get("file"):
            path = str(Path(body["file"]).resolve())
            kind = "comment" if (body.get("selection") or body.get("lines")) else "chat"
            args = {k: body[k] for k in ("selection", "lines") if body.get(k)}
            header = (
                "From the user, through av: treat it as typed here and answer "
                "in the terminal, not with SendMessage.\n\n"
            )
            return deliver.submit_request(path, kind, header + text, args)
        block, agent = body.get("block"), body.get("agent")
        if not block:
            raise ValueError("send: --file or a Rex block is required")
        sid, _ = deliver.pane_session(block, agent)
        row = registry.session(sid) if sid else None
        # A pull harness reads requests from a file's thread; a bare message has none to wait in.
        if not sid or not row or row["harness"] in harness.PULL or not harness.reachable(sid, row):
            return {"agentConnected": False}
        header = "From the user, through av: treat it as typed here.\n\n"
        harness.post(sid, row, header + text)
        return {"agentConnected": True}


def _board_project(row: str) -> Path | None:
    """The project whose board page a page's row names, when it names one: the file `av board` writes
    there. The server tells it by the page's subject, never by anything the page says."""
    subject = subjects.read(row)
    return board.project_of(Path(subject.path)) if isinstance(subject, subjects.File) else None


def _is_board(row: str) -> bool:
    return _board_project(row) is not None


def _step(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act run the step a board's shell posted, in that board's project, and answer what came of it:
    a task's action or a fix. Raises ValueError when the page is no board, and when act refuses the verb,
    the bead or the task's state. The verb, the bead, for a Start the harness and the folder shown, and for
    an Allow or a Deny the request the card showed, are read: nothing else a post holds reaches act. A
    Cancel is posted by the panel's Confirm alone."""
    project = _board_project(row)
    if project is None:
        raise ValueError("only a board page runs a step")
    answer = act.step(project, body.get("verb"), body.get("bead"), body.get("harness"), body.get("folder"), board_changed,
                      body.get("request"))
    return {"done": answer.done, "said": answer.said}


def _plan(row: str, body: dict[str, Any], read: Callable[[Path, Any], dict]) -> dict[str, Any]:
    """What a board's panel shows before a Start or a Cancel, read by act for the posted bead: nothing runs.
    Raises ValueError when the page is no board, and when act refuses the bead or the task's state."""
    project = _board_project(row)
    if project is None:
        raise ValueError("only a board page starts or cancels a task")
    return read(project, body.get("bead"))


def _merging(row: str) -> Path:
    """The project of the board whose shell asks about a merge. Raises ValueError for any other page."""
    project = _board_project(row)
    if project is None:
        raise ValueError("only a board page merges a pull request")
    return project


def _pull(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """What a board's panel shows before a merge: the pull request the posted bead tracks, as gh shows
    it now, and the passkey step of its Confirm. Only the bead is read from the post. Raises ValueError
    when the page is no board, and when act refuses the bead or gh cannot read the pull. Each value is
    text for the panel, never markup. `passkey` holds why Merge cannot run here ("" when it can), whether
    a passkey is registered, the challenge a Confirm's window answers, bound to the pull's repo, number
    and head, and while none is registered the challenge of the window that registers one."""
    pull = act.pull_of(_merging(row), body.get("bead"))
    shown = {name: pull[name] for name in ("repo", "base", "number", "title", "state")}
    held = passkey.registered()
    step = {
        "ready": passkey.available(),
        "registered": held,
        "ticket": passkey.challenge("merge", (pull["repo"], pull["number"], pull["head"]))["challenge"],
        "register": "" if held else passkey.challenge("register")["publicKey"]["challenge"],
    }
    return shown | {"passkey": step}


def _merge(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act merge the pull request a board's panel showed, for its Confirm, and answer what came of
    it. Only the bead, the number and the passkey challenge are read from the post; act reads everything
    else again, and waits for the passkey window's answer. Raises ValueError when the page is no board,
    and when act refuses the bead or the number."""
    answer = act.merge(_merging(row), body.get("bead"), body.get("number"), body.get("ticket"))
    return {"done": answer.done, "said": answer.said}


def _register(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Wait for the passkey window's answer to the posted registration challenge, and have passkey add
    the passkey it made: what a board panel's Register a passkey waits on. Raises ValueError when the
    page is no board."""
    _merging(row)
    answer = passkey.awaited(body.get("ticket"))
    if answer is None:
        return {"done": False, "said": f"No passkey was registered: the window did not answer within {passkey.TTL:g} seconds."}
    if isinstance(cannot := answer.get("error"), str):
        return {"done": False, "said": f"No passkey was registered: this browser cannot use a passkey here ({cannot[:act.SAID_CAP]})."}
    refused = passkey.register(answer.get("credential"), passkey.origin(), answer.get("assertion"))
    return {"done": not refused, "said": f"No passkey was registered: {refused}." if refused else "Passkey registered."}


def _reply(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act file the text of a board panel's Reply section on the posted bead's task, for its agent: the one
    post that carries page text to an agent besides a request. Only the bead and the text are read; act checks
    the bead and the task's state, and the kinds registry the text. Raises ValueError when the page is no board,
    and when act refuses."""
    project = _board_project(row)
    if project is None:
        raise ValueError("only a board page replies to a task's agent")
    return act.reply(project, body.get("bead"), body.get("text"), board_changed)


def _changes(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act write the posted bead's changes as a diff page bound to its agent, and answer its address.
    Raises ValueError when the page is no board, and when act refuses the bead or the task's state."""
    project = _board_project(row)
    if project is None:
        raise ValueError("only a board page shows a task's changes")
    return act.view_changes(project, body.get("bead"))


def _creating(row: str) -> Path:
    """The project of the board whose shell creates a task. Raises ValueError for any other page."""
    project = _board_project(row)
    if project is None:
        raise ValueError("only a board page creates a task")
    return project


def _create(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act create a task from what a board panel's New task section posted: the one post besides a Reply that
    carries page text to a call. Only the title, the details and the harness are read; act checks each against
    its rules and hands them to bd as option values. Raises ValueError when the page is no board, and when act
    refuses."""
    return act.create(_creating(row), body.get("title"), body.get("details"), body.get("harness"))


def _create_plan(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """What a board's panel shows before a New task: the harnesses and the caps, read by act. Nothing runs."""
    _creating(row)
    return act.create_plan()


# What a page's shell posts besides a request, by route: each reads the page's row and the post's body.
_POSTS: dict[str, Callable[[str, dict[str, Any]], dict[str, Any]]] = {
    "/act": _step,
    "/cancel-plan": lambda row, body: _plan(row, body, act.cancel_plan),
    "/create": _create,
    "/create-plan": _create_plan,
    "/diff": _changes,
    "/merge": _merge,
    "/pull": _pull,
    "/register": _register,
    "/reply": _reply,
    "/start-plan": lambda row, body: _plan(row, body, act.start_plan),
    "/theme": lambda row, body: _choose(body),
}


class Page(_Handler):
    def _passkey(self) -> None:
        """The passkey window, under `localhost` on the shell port and no other host: GET /passkey/<challenge>
        is its page, while the challenge is good and unanswered, and its POST is the browser's answer, kept
        for the panel's post that waits on it (passkey.deliver). The page's own script alone may post it,
        as a shell's alone posts to its page (_from_its_shell). Nothing else answers under this host."""
        path = self.path.split("?")[0]
        ticket = path.removeprefix("/passkey/") if path.startswith("/passkey/") else ""
        if not ticket or "/" in ticket:
            return self._reject(404, "not found")
        if self.command == "GET":
            options, issued = passkey.options_of(ticket), passkey.bound(ticket)
            if options is None or issued is None:
                return self._reject(404, "no such passkey request: it was answered, or it expired; start again from the board")
            return self._html(pages.passkey_page(issued[0], issued[1], options))
        if not _from_its_shell(self):
            return self._reject(403, "only the passkey window answers its challenge")
        try:
            refused = passkey.deliver(ticket, _body(self))
        except ValueError as e:
            return self._reject(400, str(e))
        if refused:
            return self._reject(400, refused)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"done": True}).encode())

    def _subject(self) -> tuple[str, str] | None:
        """(signed, subject) if the URL carries a valid capability and the request came under its page's
        own host: the page's hostname for an HTML page, 127.0.0.1 for a doc and for a URL that names no page."""
        # A route starts /p/<signed id>. A request target need not start with a slash, and one that does not
        # names no route: the redirect below is built from the target, and must lead to no other host.
        routed = self.path.startswith("/p/")
        signed = self.path.split("/")[2].split("?")[0] if routed else ""
        page_id = core.verify(signed)
        subject = registry.load_pages().get(page_id) if page_id else None
        loopback = f"{core.HOST}:{core.page_port()}"
        own = content.shell_host(page_id, subject) if page_id and subject else loopback
        host = self.headers.get("Host", "")
        if host != own:
            # A tab opened before HTML pages had hostnames is at 127.0.0.1: its page is sent on to the
            # hostname. No other route of the page answers there, and nothing answers under any other host.
            if host == loopback and self.command == "GET" and self._rest(signed) in ("", "/"):
                self.send_response(302)
                self.send_header("Location", f"http://{own}{self.path}")
                self.end_headers()
            else:
                self._reject(403, "bad host")
            return None
        if not routed:
            self._reject(404, "not found")
            return None
        if not page_id:
            self._reject(403, "bad page id")
            return None
        if not subject:
            self._reject(404, "no such page")
            return None
        return signed, subject

    def _rest(self, signed: str) -> str:
        """What follows /p/<signed> in the URL's path: the route within the page."""
        return self.path.split(f"/p/{signed}", 1)[1].split("?")[0]

    def _html(self, html: str) -> None:
        """Answer with a shell page. No page may put a shell in a frame, where it could lay its own
        content over the panel and have the user's clicks land on Send. Its address holds the signed id,
        so no other site is told it: a link or an image in a doc carries no referrer. `same-origin`, not
        `no-referrer`, under which the shell's own POSTs would say `Origin: null` and be refused."""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        self.wfile.write(html.encode())

    def do_GET(self) -> None:
        if self.headers.get("Host", "") == f"{passkey.RP_ID}:{core.page_port()}":
            return self._passkey()
        resolved = self._subject()
        if not resolved:
            return
        signed, row = resolved
        subject = subjects.read(row)
        rest = self._rest(signed)

        if rest == "/events":
            return self._sse(signed, deliver.thread_key(row))
        # The files beside a file. An app has none: what its page loads, its frame host serves.
        if rest.startswith("/asset/") and isinstance(subject, subjects.File):
            return self._asset(Path(subject.path).parent, rest[len("/asset/") :])
        if rest.startswith("/client/"):
            return self._asset(CLIENT, rest[len("/client/") :])
        if rest in ("", "/"):
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            chat = query.get("chat", ["on"])[0] != "off"
            if isinstance(subject, subjects.App):
                # Anyone can write the shell's URL. Only a route that starts with a slash is taken: what
                # came before the first slash of the frame's address would be read as part of its host.
                route = query.get("route", ["/"])[0]
                at = route if route.startswith("/") else "/"
                # The page is told it shows an app: it opens in normal use, and its comments keep their route.
                address = _frame_address(signed, at)
                return self._html(pages.framed_page(subjects.shown(subject), address, signed, chat, app=True, theme=theme()))
            path = Path(subject.path)
            try:
                if render.kind_of(path) == "doc":
                    return self._html(pages.doc_page(path.name, render.render_markdown(path), signed, chat, theme()))
                address = _frame_address(signed, f"/{urllib.parse.quote(path.name)}")
                steps = act.CLIENT if _is_board(row) else None
                return self._html(pages.framed_page(path.name, address, signed, chat, steps=steps, theme=theme()))
            except (OSError, RuntimeError, ValueError) as e:
                return self._reject(500, str(e))
        return self._reject(404, "not found")

    def _asset(self, root: Path, rel: str) -> None:
        target = _file_in(root, rel)
        if target is None:
            return self._reject(404, "not found")
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(target.suffix.lower(), "application/octet-stream"))
        # SVG can carry script; serve every asset as an unattached resource.
        self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        self.wfile.write(target.read_bytes())

    def do_POST(self) -> None:
        if self.headers.get("Host", "") == f"{passkey.RP_ID}:{core.page_port()}":
            return self._passkey()
        resolved = self._subject()
        if not resolved:
            return
        signed, row = resolved
        rest = self._rest(signed)
        if rest != "/request" and rest not in _POSTS:
            return self._reject(404, "not found")
        # Before anything is read or run. A merge is not undone, and this is all that tells the Confirm
        # button of the shell's panel from a script of the framed page: see _from_its_shell.
        if not _from_its_shell(self):
            return self._reject(403, "only the page's own shell files a request, runs a step, merges or sets the theme")
        subject = deliver.thread_key(row)
        try:
            body = _body(self)
            if rest in _POSTS:
                result = _POSTS[rest](row, body)
            elif "requests" in body:
                result = deliver.submit_requests(subject, body["requests"])
            else:
                result = deliver.submit_request(subject, body["kind"], body["text"], body.get("args"), body.get("replyTo"))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())
        except (KeyError, ValueError) as e:
            return self._reject(400, str(e))

    def _sse(self, signed: str, subject: str) -> None:
        self._uncount()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q = deliver.subscribe(signed)
        snap = deliver.thread_snapshot(subject)
        snap["replay"] = True
        q.put(("thread", snap))
        try:
            while q in deliver.SUBSCRIBERS.get(signed, []):
                try:
                    event, data = q.get(timeout=25)
                    self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            deliver.unsubscribe(signed, q)


class Content(_Handler):
    """The content port: a framed page's content, under that page's own hostname and no other, for a
    frame to load. An HTML file's directory is served by GET only, the file at /<its file name> like
    any file beside it. An app page takes every method: each request goes on to the app. Under either
    kind of page the reserved prefix is av's client files, by GET only."""

    def _page(self) -> tuple[str, str] | None:
        """(page id, stored subject) of the page the Host header names, when it names one."""
        known = registry.load_pages()
        page_id = content.named_page(self.headers.get("Host", ""), known, core.content_port())
        return (page_id, known[page_id]) if page_id else None

    def _forward(self, page_id: str, spelling: str, app: subjects.App) -> None:
        self._uncount()
        frame_host = f"{content.hostname(page_id)}:{core.content_port()}"
        transport.serve(self, frame_host, f"http://{content.shell_host(page_id, spelling)}", app.origin, core.ports())

    def do_GET(self) -> None:
        page = self._page()
        if page is None:
            return self._reject(403, "bad host")
        page_id, spelling = page
        subject = subjects.read(spelling)
        path = self.path.split("?")[0]
        # The reserved prefix is the client's, whatever the page's directory holds under that name,
        # and whatever its app answers there: the app is not asked.
        if path.startswith(content.PREFIX):
            target = _file_in(CLIENT, path[len(content.PREFIX) :])
        elif isinstance(subject, subjects.App):
            return self._forward(page_id, spelling, subject)
        else:
            target = _file_in(Path(subject.path).parent, path[1:])
        if target is None:
            return self._reject(404, "not found")
        body = target.read_bytes()
        self.send_response(200)
        if content.is_html(target):
            body = content.add_bridge(body)
            # No charset: the document says which it is in.
            self.send_header("Content-Type", "text/html")
            # Only the page's own shell may put it in a frame.
            shell = content.shell_host(page_id, spelling)
            self.send_header("Content-Security-Policy", f"frame-ancestors http://{shell}")
        else:
            self.send_header("Content-Type", MIME.get(target.suffix.lower(), "application/octet-stream"))
        self.end_headers()
        self.wfile.write(body)

    def __getattr__(self, name: str) -> Any:
        # The base class asks for do_<METHOD> and answers 501 when there is none. This class has
        # do_GET alone, and one answer to the lookup of any other.
        if name.startswith("do_"):
            return self._not_get
        raise AttributeError(name)

    def _not_get(self) -> None:
        """Any method but GET: an app page takes it, and nothing else does, as before there were apps.
        The reserved prefix is no part of an app: there it is refused as a file page refuses it."""
        page = self._page()
        subject = subjects.read(page[1]) if page else None
        if page and isinstance(subject, subjects.App) and not self.path.startswith(content.PREFIX):
            return self._forward(page[0], page[1], subject)
        self.send_error(501, f"Unsupported method ({self.command!r})")


def listen(inherited: Sequence[int] = ()) -> list[ThreadingHTTPServer]:
    """The three listeners, not yet serving: bound here, or on the listening sockets a server that hands
    over left open for this process, named by their file descriptors in the order of the ports. A port
    that is taken, or a descriptor that is no listener on its port, stops the server before it answers
    anything: what was opened is closed again, and the error names the port."""
    bound: list[ThreadingHTTPServer] = []
    if inherited and len(inherited) != len(core.ports()):
        raise RuntimeError(f"cannot listen on {core.HOST}:{core.api_port()}: {len(inherited)} sockets handed over")
    for i, (port, handler) in enumerate(zip(core.ports(), (Api, Page, Content), strict=True)):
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


def serve(inherited: Sequence[int] = (), serving: Callable[[], None] = lambda: None) -> None:
    """Serve until stopped, or until a restart handed over. `serving` is called once the listeners answer.
    Leaving ends every agent this process holds; a handover leaves them to the next process (`leave`)."""
    acp.host()
    for s in listen(inherited):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    serving()
    # Taken over from a process that is still leaving: its record of the agents comes within its patience.
    threading.Thread(target=reattach_agents, args=(restart.PATIENCE if inherited else 0.0,), daemon=True).start()
    threading.Thread(target=watch_loop, daemon=True).start()
    threading.Thread(target=board_loop, daemon=True).start()
    sweep_interrupted()
    reaped = sweep_stale(time.time())
    if any(reaped.values()):
        print(f"av: swept {reaped['sessions']} sessions, {reaped['pages']} pages, {reaped['journals']} journals")
    try:
        _RETIRED.wait()
    except KeyboardInterrupt:
        pass
    finally:
        leave()
