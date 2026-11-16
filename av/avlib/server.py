"""The three loopback listeners and the delivery loop.

API (7530): bearer token on every request — the fix for ah's open control plane.
Shell (7531): signed page ids are capabilities for their own thread only. A markdown doc is on
127.0.0.1; an HTML page or an app is on its own hostname, `<page id>.localhost`, and answers under
no other.
Content (7532): what a frame loads, under that same hostname: an HTML page's directory (content.py),
or a running app, each request sent on to it (transport.py).
Client→server is POST; server→client is SSE (thread updates, doc re-renders, reloads).
State is swept at start and hourly (sweep_stale): dead sessions, pages of removed files
and quiet threads are reaped, and journals no page or binding names are deleted.
"""

from __future__ import annotations

import json
import os
import queue
import secrets
import threading
import time
import urllib.parse
import urllib.request
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from avlib import content, core, harness, kinds, pages, proxy, registry, render, subjects, threads, transport

# The page client: plain files, served as they are under /p/<signed>/client/ on the shell port and
# under content.PREFIX on the content port.
CLIENT = Path(__file__).resolve().parents[1] / "client"

SUBSCRIBERS: dict[str, list[queue.Queue]] = {}
LOCK = threading.Lock()
FLUSH = threading.Lock()


# Events one open page may have waiting. A page whose connection takes nothing (a laptop asleep) would
# otherwise gather every event, each `doc` one a whole rendered document, for as long as the server runs.
BACKLOG = 64


def publish(signed: str, event: str, data: dict[str, Any]) -> None:
    with LOCK:
        subs = list(SUBSCRIBERS.get(signed, []))
    for q in subs:
        try:
            q.put_nowait((event, data))
        except queue.Full:
            # Dropped: its stream ends at its next write, and the page connects again to a whole snapshot.
            _unsubscribe(signed, q)


def _unsubscribe(signed: str, q: queue.Queue) -> None:
    with LOCK:
        if q in SUBSCRIBERS.get(signed, []):
            SUBSCRIBERS[signed].remove(q)


def thread_key(row: str) -> str:
    """The key a page's thread and its binding are kept under, given the page's row. A file's is the
    row itself. An app's row holds its address as it was opened, and the key holds the one spelling
    of it (subjects.one), so every spelling of an app reaches one thread."""
    return subjects.spell(subjects.one(subjects.read(row)))


def publish_thread(subject: str) -> None:
    """Push the thread snapshot to every open page of this thread."""
    for pid, row in registry.load_pages().items():
        if thread_key(row) == subject:
            publish(core.sign(pid), "thread", thread_snapshot(subject))


def reach(subject: str) -> tuple[str, dict[str, Any]] | None:
    """The session a file is bound to and its registry row, if a request can get to it."""
    sid = registry.bound(subject)
    row = registry.session(sid) if sid else None
    return (sid, row) if sid and row and harness.reachable(sid, row) else None


def thread_snapshot(subject: str) -> dict[str, Any]:
    target = reach(subject)
    snap = threads.Thread(subject).snapshot(bool(target))
    snap["agentPulls"] = bool(target and target[1]["harness"] in harness.PULL)
    return snap


def _label(subject: str) -> str:
    """Which of the two frozen headers a thread's message starts with: `doc` for a markdown file,
    `page` for an HTML file or an app."""
    read = subjects.read(subject)
    return "page" if isinstance(read, subjects.App) else render.kind_of(Path(read.path))


def try_flush(subject: str) -> bool:
    """Deliver every held request to the bound session. Returns whether the session can be
    reached; a pull harness's requests stay held until its next hook takes them."""
    target = reach(subject)
    # One flush at a time: a second one that read the journal between this one's post and its
    # `delivered` line would post the same requests again.
    with FLUSH:
        th = threads.Thread(subject)
        held = th.held()
        if not target or not held or target[1]["harness"] in harness.PULL:
            return bool(target)
        try:
            harness.post(*target, threads.outgoing(th, _label(subject)))
        except OSError:
            return False
        th.mark_delivered([r.id for r in held])
    publish_thread(subject)
    return True


def canonical(subject: str) -> str:
    """One thread per file means one spelling: /tmp is /private/tmp on macOS."""
    return os.path.realpath(subject)


def _row(named: Mapping[str, Any]) -> str:
    """The row of a page for what a call to the API names: a file by `path`, or an app by `url` and
    the `project` directory it is opened from. An app is admitted here, before any row is written or
    looked for: its address is the origin proxy.upstream_origin built from what it checked, never
    the URL as it was typed. ValueError for an app av may not forward to, or one with no project."""
    if "url" not in named:
        return canonical(named["path"])
    url, project = named["url"], named.get("project")
    origin = proxy.upstream_origin(url, core.ports()) if isinstance(url, str) else None
    if origin is None:
        raise ValueError(
            f"{url} is not an app av can show: one is http:// on localhost, 127.x.x.x or [::1], and no port of av's own"
        )
    if not isinstance(project, str) or not os.path.isabs(project):
        raise ValueError("an app is opened from a project: `project` must be the whole path of its directory")
    return subjects.spell(subjects.App(canonical(project), origin))


def _route(url: str) -> str:
    """Where in an app a URL points: its path, query and fragment. They are no part of the subject;
    the page's frame opens at them."""
    parts = urllib.parse.urlsplit(url)
    query = f"?{parts.query}" if parts.query else ""
    fragment = f"#{parts.fragment}" if parts.fragment else ""
    return f"{parts.path or '/'}{query}{fragment}"


def _thread_of(named: Mapping[str, Any]) -> str:
    """The key of the thread a call to the API names. A file's thread is there for the asking. An
    app's is there once a page was opened for it from that project: any other is refused with the
    projects that have a thread for the app's origin, and none of those is tried in its place."""
    key = thread_key(_row(named))
    app = subjects.read(key)
    if not isinstance(app, subjects.App):
        return key
    opened = {thread_key(row) for row in registry.load_pages().values()}
    if key in opened:
        return key
    url = subjects.shown(app)
    others = (subjects.read(other) for other in opened)
    projects = sorted(other.project for other in others if isinstance(other, subjects.App) and other.origin == url)
    if not projects:
        raise ValueError(f"no thread for {url} in any project: av page {url} opens one")
    lines = [f"no thread for {url} in {app.project}. Run this from a project that has one:", *projects]
    raise ValueError("\n  ".join(lines))


def submit_requests(subject: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """File several requests and deliver them as one message, so comments drafted together
    reach the agent in one turn. Every item is checked before any is written: by the kinds registry,
    and its replyTo against the thread, which the registry does not read."""
    kinds.check(items)
    th = threads.Thread(subject)
    for item in items:
        reply_to = item.get("replyTo")
        # Ids are given as a batch is written, so an item cannot answer an earlier item of its own batch.
        if reply_to is not None and (not isinstance(reply_to, str) or reply_to not in th.requests):
            raise ValueError("replyTo must name a request of this thread")
    filed = [th.add_request(i["kind"], i["text"], i.get("args"), i.get("replyTo")) for i in items]
    connected = try_flush(subject)
    publish_thread(subject)
    requests = [{"id": r.id, "kind": r.kind, "status": r.status} for r in filed]
    return {"requests": requests, "agentConnected": connected}


def submit_request(
    subject: str, kind: str, text: str, args: dict[str, Any] | None = None, reply_to: str | None = None
) -> dict[str, Any]:
    result = submit_requests(subject, [{"kind": kind, "text": text, "args": args, "replyTo": reply_to}])
    return {"request": result["requests"][0], "agentConnected": result["agentConnected"]}


def respond(subject: str, phase: str, ids: list[str], text: str | None) -> None:
    th = threads.Thread(subject)
    unknown = [i for i in ids if i not in th.requests]
    if unknown:
        raise ValueError(f"unknown request ids: {', '.join(unknown)}")
    th.phase(ids, phase, text)
    publish_thread(subject)


def pending(subject: str) -> list[dict[str, Any]]:
    """Each unfinished request, with `args`: what a comment points at, which its `text` does not say.
    An agent that asks after a restart has no delivered message to read that in."""
    th = threads.Thread(subject)
    return [{"id": r.id, "kind": r.kind, "status": r.status, "text": r.text, "args": r.args} for r in th.unfinished()]


def thread_rows() -> list[dict[str, Any]]:
    """Every thread, for `av threads`: its subject as shown, the session it's bound to,
    request counts by status and when it last spoke."""
    data = registry.load()
    page_count: dict[str, int] = {}
    for row in registry.load_pages().values():
        key = thread_key(row)
        page_count[key] = page_count.get(key, 0) + 1
    rows = []
    for subject in sorted(set(page_count) | set(data["files"])):
        th = threads.Thread(subject)
        counts: dict[str, int] = {}
        last: str | None = None
        for r in th.requests.values():
            counts[r.status] = counts.get(r.status, 0) + 1
            last = max(last, r.at) if last else r.at
        sid = data["files"].get(subject)
        sess = data["sessions"].get(sid) if sid else None
        reachable = False
        if sid and sess:
            try:
                reachable = harness.reachable(sid, sess)
            except (KeyError, OSError):
                pass  # a row missing what reach() reads is as good as dead
        rows.append(
            {
                "subject": subjects.names(subject)[0],
                "key": subject,
                "agent": sess.get("harness") if sess else None,
                "reachable": reachable,
                "pane": sess.get("rex_block") if sess else None,
                "pages": page_count.get(subject, 0),
                "requests": counts,
                "last": last,
            }
        )
    return rows


def handle_hook(
    event: str,
    name: str,
    session_id: str,
    rex_block: str | None,
    cwd: str | None,
    pid: int | None,
    sock: str | None,
    config_dir: str | None,
) -> list[str]:
    """Note the session, then hand it the held requests of its files. Returns what the hook
    puts in the agent's context: a line per flushed file, or for a pull harness the
    requests themselves, which count as delivered once returned."""
    if event == "SessionEnd":
        registry.drop_session(session_id)
        return []
    registry.note_session(session_id, name, rex_block, cwd, pid, sock, config_dir)
    pull = name in harness.PULL
    if event not in ("SessionStart", "UserPromptSubmit") and not (pull and event == "Stop"):
        return []
    notices = []
    for subject in registry.held_files_for(session_id, rex_block):
        th = threads.Thread(subject)
        held = th.held()
        if not held:
            continue
        owner = reach(subject)
        if owner and owner[0] != session_id:
            continue  # a reachable session owns this file; don't steal it
        registry.bind(subject, session_id)
        if pull:
            notices.append(threads.outgoing(th, _label(subject)))
            th.mark_delivered([r.id for r in held])
            publish_thread(subject)
        elif try_flush(subject):
            publish_thread(subject)
            notices.append(f"av: delivered {len(held)} held request(s) for {subjects.names(subject)[0]}")
    return notices


def pane_session(rex_block: str, agent: str | None) -> tuple[str | None, list[str]]:
    """registry.resolve_pane, except a pane with one reachable session needs no --agent:
    a session that died without its SessionEnd leaves its row behind."""
    if agent is None:
        live = [sid for sid in registry.sessions_in(rex_block) if harness.reachable(sid, registry.session(sid) or {})]
        if len(live) == 1:
            agent = live[0]
    return registry.resolve_pane(rex_block, agent)


def show(
    row: str,
    name: str | None,
    session_id: str | None,
    rex_block: str | None,
    pid: int | None,
    agent: str | None,
    config_dir: str | None = None,
    route: str = "/",
) -> dict[str, Any]:
    """Register a page, bind its thread to a session, return the signed URL. `row` is what the page
    shows, as it is stored: a file's path, or an app with its address as it was opened. `route` is
    where in an app the page's frame opens."""
    subject = thread_key(row)
    sid: str | None = None
    if session_id:
        registry.note_session(session_id, harness.check(name), rex_block, None, pid, config_dir=config_dir)
        sid = session_id
    elif name and pid and not agent:
        # Devin and omp: the spawn names its harness process, which the hook reported.
        sid = registry.session_of(harness.check(name), pid)
    if sid is None and rex_block:
        sid, candidates = pane_session(rex_block, agent)
        if sid is None and agent is None and len(candidates) > 1:
            return {"error": "ambiguous", "candidates": candidates}
    if sid:
        registry.bind(subject, sid)
    page_id = secrets.token_hex(12)
    registry.save_page(page_id, row)
    journal = threads.journal_path(subject)
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.touch(exist_ok=True)
    signed = core.sign(page_id)
    url = f"http://{_shell_host(page_id, row)}/p/{signed}/"
    if route != "/":
        # The shell's own URL says where its frame opens: a page's row holds its subject and no more.
        url += f"?route={urllib.parse.quote(route, safe='')}"
    # A new binding may unhold requests this thread already had.
    if sid:
        try_flush(subject)
    return {"url": url, "id": signed, "agent": sid}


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
    while True:
        time.sleep(1.0)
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
                        publish(core.sign(page_id), "doc", {"html": render.render_markdown(path)})
                else:
                    mtime = _dir_mtime(path.parent)
                    if _WATCHED.get(page_id) is None:
                        _WATCHED[page_id] = mtime
                    elif _WATCHED[page_id] != mtime:
                        _WATCHED[page_id] = mtime
                        publish(core.sign(page_id), "reload", {})
            except OSError:
                continue


def sweep_interrupted() -> int:
    """Mark requests left `working` by a crashed server as interrupted. Journal files
    are keyed by a hash of the subject, so this covers registered pages."""
    keys = {thread_key(row) for row in registry.load_pages().values()}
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
        return True  # a pid-less row reach() would read a pid out of


def sweep_stale(now: float) -> dict[str, int]:
    """Reap state nothing live uses: sessions gone past STALE_SECONDS, pages whose file
    is gone or whose thread went quiet past it, and journals no page or binding names that
    went quiet past it too.
    show() touches the journal when a page opens, so its mtime is the thread's last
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
            journal = threads.journal_path(thread_key(row))
            if not journal.exists() or journal.stat().st_mtime >= stale:
                continue  # the file lives and the thread spoke lately or never
        pages_dead.add(page_id)
        subjects_dead.add(thread_key(row))
    registry.reap(dead, subjects_dead, pages_dead)
    for page_id in pages_dead:
        _WATCHED.pop(page_id, None)
    live = {thread_key(row) for row in registry.load_pages().values()} | set(registry.load()["files"])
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


def _shell_host(page_id: str, subject: str) -> str:
    """host:port of a page's shell, the one address its routes on the shell port answer under: the
    page's own hostname for an HTML page or an app, 127.0.0.1 for a markdown doc."""
    host = content.hostname(page_id) if content.framed(subjects.read(subject)) else core.HOST
    return f"{host}:{core.page_port()}"


def _frame_address(signed: str, at: str) -> str:
    """Where the shell of a framed page loads its frame from: the path `at` on the content port, under
    the page's own hostname. For an HTML page that is its file, for an app the route it was opened at.
    The same hostname keeps the page's cookies with it; the other port puts the frame on another
    origin than its shell, so it cannot script the shell or post as it."""
    page_id = signed.rpartition(".")[0]
    return f"http://{content.hostname(page_id)}:{core.content_port()}{at}"


def _from_its_shell(handler: BaseHTTPRequestHandler) -> bool:
    """Whether a POST to a page's filing endpoint is one the page's own shell made. Page.do_POST asks
    after the Host header was found to be the shell's own, so the shell's origin is http://<that host>.
    A browser sets Origin and Sec-Fetch-Site itself, and no script can change them: a page in a frame,
    on the shell's hostname but another port, sends another Origin and `same-site`. A form or a beacon
    can post to another origin unasked, but never as JSON. A missing header is a refusal, not a pass."""
    headers = handler.headers
    return (
        headers.get_content_type() == "application/json"
        and headers.get("Origin") == f"http://{headers.get('Host')}"
        and headers.get("Sec-Fetch-Site") == "same-origin"
    )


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


class _Handler(BaseHTTPRequestHandler):
    """What the three listeners share: no request log, av's marker on every answer, and a refusal in
    plain text."""

    def log_message(self, *args: Any) -> None:
        pass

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
                return self._ok({"ok": True})
            if parsed.path == "/api/pending":
                return self._ok({"requests": pending(_thread_of({name: values[0] for name, values in qs.items()}))})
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
                return self._ok({"threads": thread_rows()})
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
                    show(
                        _row(body),
                        body.get("harness"),
                        body.get("session_id"),
                        body.get("rex_block"),
                        body.get("pid"),
                        body.get("agent"),
                        body.get("config_dir"),
                        _route(body["url"]) if "url" in body else "/",
                    )
                )
            if parsed.path == "/api/request":
                return self._ok(
                    submit_request(_thread_of(body), body["kind"], body["text"], body.get("args"), body.get("replyTo"))
                )
            if parsed.path == "/api/respond":
                respond(_thread_of(body), body["phase"], body.get("ids") or [], body.get("text"))
                return self._ok({})
            if parsed.path == "/api/hook":
                notices = handle_hook(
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
            return submit_request(path, kind, header + text, args)
        block, agent = body.get("block"), body.get("agent")
        if not block:
            raise ValueError("send: --file or a Rex block is required")
        sid, _ = pane_session(block, agent)
        row = registry.session(sid) if sid else None
        # A pull harness reads requests from a file's thread; a bare message has none to wait in.
        if not sid or not row or row["harness"] in harness.PULL or not harness.reachable(sid, row):
            return {"agentConnected": False}
        header = "From the user, through av: treat it as typed here.\n\n"
        harness.post(sid, row, header + text)
        return {"agentConnected": True}


class Page(_Handler):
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
        own = _shell_host(page_id, subject) if page_id and subject else loopback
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
        resolved = self._subject()
        if not resolved:
            return
        signed, row = resolved
        subject = subjects.read(row)
        rest = self._rest(signed)

        if rest == "/events":
            return self._sse(signed, thread_key(row))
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
                shell = pages.framed_page(subjects.shown(subject), _frame_address(signed, at), signed, chat, app=True)
                return self._html(shell)
            path = Path(subject.path)
            try:
                if render.kind_of(path) == "doc":
                    return self._html(pages.doc_page(path.name, render.render_markdown(path), signed, chat))
                at = f"/{urllib.parse.quote(path.name)}"
                return self._html(pages.framed_page(path.name, _frame_address(signed, at), signed, chat))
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
        resolved = self._subject()
        if not resolved:
            return
        signed, row = resolved
        if self._rest(signed) != "/request":
            return self._reject(404, "not found")
        if not _from_its_shell(self):
            return self._reject(403, "only the page's own shell files a request")
        subject = thread_key(row)
        try:
            body = _body(self)
            if "requests" in body:
                result = submit_requests(subject, body["requests"])
            else:
                result = submit_request(subject, body["kind"], body["text"], body.get("args"), body.get("replyTo"))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(result).encode())
        except (KeyError, ValueError) as e:
            return self._reject(400, str(e))

    def _sse(self, signed: str, subject: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q: queue.Queue = queue.Queue(BACKLOG)
        with LOCK:
            SUBSCRIBERS.setdefault(signed, []).append(q)
        snap = thread_snapshot(subject)
        snap["replay"] = True
        q.put(("thread", snap))
        try:
            while q in SUBSCRIBERS.get(signed, []):
                try:
                    event, data = q.get(timeout=25)
                    self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            _unsubscribe(signed, q)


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
        frame_host = f"{content.hostname(page_id)}:{core.content_port()}"
        transport.serve(self, frame_host, f"http://{_shell_host(page_id, spelling)}", app.origin, core.ports())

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
            shell = _shell_host(page_id, spelling)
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


def listen() -> list[ThreadingHTTPServer]:
    """The three listeners, bound and not yet serving. A port that is taken stops the server before
    it answers anything: what was bound is closed again, and the error names the port."""
    bound: list[ThreadingHTTPServer] = []
    for port, handler in zip(core.ports(), (Api, Page, Content), strict=True):
        try:
            httpd = ThreadingHTTPServer((core.HOST, port), handler)
        except OSError as e:
            for earlier in bound:
                earlier.server_close()
            raise RuntimeError(f"cannot listen on {core.HOST}:{port}: {e.strerror or e}") from e
        httpd.daemon_threads = True
        bound.append(httpd)
    return bound


def serve() -> None:
    for s in listen():
        threading.Thread(target=s.serve_forever, daemon=True).start()
    threading.Thread(target=watch_loop, daemon=True).start()
    sweep_interrupted()
    reaped = sweep_stale(time.time())
    if any(reaped.values()):
        print(f"av: swept {reaped['sessions']} sessions, {reaped['pages']} pages, {reaped['journals']} journals")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass
