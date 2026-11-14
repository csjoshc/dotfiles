"""The two HTTP origins and the delivery loop.

API (7530): bearer token on every request — the fix for ah's open control plane.
Pages (7531): signed page ids are capabilities for their own thread only.
Client→server is POST; server→client is SSE (thread updates, doc re-renders, reloads).
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from avlib import core, harness, pages, registry, render, threads

# The page client: plain files, served as they are under /p/<signed>/client/.
CLIENT = Path(__file__).resolve().parents[1] / "client"

SUBSCRIBERS: dict[str, list[queue.Queue]] = {}
LOCK = threading.Lock()


def publish(signed: str, event: str, data: dict[str, Any]) -> None:
    with LOCK:
        subs = list(SUBSCRIBERS.get(signed, []))
    for q in subs:
        q.put((event, data))


def publish_thread(subject: str) -> None:
    """Push the thread snapshot to every open page for this file."""
    for pid, subj in registry.load_pages().items():
        if subj == subject:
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


def _quote(path: str) -> str:
    return (
        f'"{path}"' if not path.replace("/", "").replace("_", "").replace("-", "").replace(".", "").isalnum() else path
    )


def _format_request(req: threads.Request) -> str:
    head = f"Request {req.id}"
    if req.reply_to:
        head += f", answering {req.reply_to}"
    if req.kind == "comment":
        sel = req.args.get("selection", "")
        where = ""
        if req.args.get("prefix") or req.args.get("suffix"):
            where = f' (after "{req.args.get("prefix", "")}", before "{req.args.get("suffix", "")}")'
        elif req.args.get("lines"):
            where = f" on lines {req.args['lines']}"
        return f'{head}: a comment on the passage "{sel}"{where}:\n{req.text}'
    return f"{head}: {req.text}"


def outgoing(th: threads.Thread, label: str) -> str:
    """The message carrying every undelivered request, oldest first."""
    verb = "Doc" if label == "doc" else "Page"
    lines = [
        f"{verb} requests for {th.subject} (answer on the page with "
        f"av message respond {_quote(th.subject)} <phase> <request ids>):"
    ]
    lines += [_format_request(r) for r in th.held()]
    return "\n".join(lines)


def try_flush(subject: str) -> bool:
    """Deliver every held request to the bound session. Returns whether the session can be
    reached; a pull harness's requests stay held until its next hook takes them."""
    target = reach(subject)
    th = threads.Thread(subject)
    held = th.held()
    if not target or not held or target[1]["harness"] in harness.PULL:
        return bool(target)
    try:
        harness.post(*target, outgoing(th, render.kind_of(Path(subject))))
    except OSError:
        return False
    th.mark_delivered([r.id for r in held])
    publish_thread(subject)
    return True


def canonical(subject: str) -> str:
    """One thread per file means one spelling: /tmp is /private/tmp on macOS."""
    return os.path.realpath(subject)


def submit_requests(subject: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """File several requests and deliver them as one message, so comments drafted together
    reach the agent in one turn. Every item is checked before any is written."""
    if not isinstance(items, list) or not items:
        raise ValueError("requests must be a non-empty list")
    for item in items:
        if not isinstance(item, dict) or item.get("kind") not in threads.KINDS:
            raise ValueError(f"kind must be one of {threads.KINDS}")
        if not isinstance(item.get("text"), str) or not item["text"].strip():
            raise ValueError("a request needs text")
    th = threads.Thread(subject)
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
    th = threads.Thread(subject)
    return [{"id": r.id, "kind": r.kind, "status": r.status, "text": r.text} for r in th.unfinished()]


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
            notices.append(outgoing(th, render.kind_of(Path(subject))))
            th.mark_delivered([r.id for r in held])
            publish_thread(subject)
        elif try_flush(subject):
            publish_thread(subject)
            notices.append(f"av: delivered {len(held)} held request(s) for {subject}")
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
    subject: str,
    name: str | None,
    session_id: str | None,
    rex_block: str | None,
    pid: int | None,
    agent: str | None,
    config_dir: str | None = None,
) -> dict[str, Any]:
    """Register a file's page, bind it to a session, return the signed URL."""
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
    page_id = core.secrets.token_hex(12)
    registry.save_page(page_id, subject)
    signed = core.sign(page_id)
    url = f"http://{core.HOST}:{core.page_port()}/p/{signed}/"
    # A new binding may unhold requests this file already had.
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
        total += child.stat().st_mtime if child.is_file() else _dir_mtime(child)
    return total


def watch_loop() -> None:
    while True:
        time.sleep(1.0)
        for page_id, subject in registry.load_pages().items():
            path = Path(subject)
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
    return sum(threads.Thread(s).interrupt_working() for s in set(registry.load_pages().values()))


# --- HTTP handlers ---------------------------------------------------------------


def _host_ok(handler: BaseHTTPRequestHandler, port: int) -> bool:
    return handler.headers.get("Host", "") == f"{core.HOST}:{port}"


def _body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    length = int(handler.headers.get("Content-Length") or 0)
    if not length:
        return {}
    return json.loads(handler.rfile.read(length))


class Api(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass

    def _reject(self, code: int, msg: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(msg.encode())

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
                return self._ok({"requests": pending(canonical(qs["path"][0]))})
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
                        canonical(body["path"]),
                        body.get("harness"),
                        body.get("session_id"),
                        body.get("rex_block"),
                        body.get("pid"),
                        body.get("agent"),
                        body.get("config_dir"),
                    )
                )
            if parsed.path == "/api/request":
                return self._ok(
                    submit_request(
                        canonical(body["path"]), body["kind"], body["text"], body.get("args"), body.get("replyTo")
                    )
                )
            if parsed.path == "/api/respond":
                respond(canonical(body["path"]), body["phase"], body.get("ids") or [], body.get("text"))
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


class Page(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:
        pass

    def _reject(self, code: int, msg: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(msg.encode())

    def _subject(self) -> tuple[str, str] | None:
        """(signed, subject) if the URL carries a valid capability."""
        if not _host_ok(self, core.page_port()):
            self._reject(403, "bad host")
            return None
        parts = self.path.split("/")
        if len(parts) < 3 or parts[1] != "p":
            self._reject(404, "not found")
            return None
        signed = parts[2].split("?")[0]
        page_id = core.verify(signed)
        if not page_id:
            self._reject(403, "bad page id")
            return None
        subject = registry.load_pages().get(page_id)
        if not subject:
            self._reject(404, "no such page")
            return None
        return signed, subject

    def _html(self, html: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(html.encode())

    def do_GET(self) -> None:
        resolved = self._subject()
        if not resolved:
            return
        signed, subject = resolved
        path = Path(subject)
        rest = self.path.split(f"/p/{signed}", 1)[1].split("?")[0]

        if rest == "/events":
            return self._sse(signed, subject)
        if rest.startswith("/asset/"):
            return self._asset(path.parent, rest[len("/asset/") :])
        if rest.startswith("/client/"):
            return self._asset(CLIENT, rest[len("/client/") :])
        if rest in ("", "/"):
            try:
                if render.kind_of(path) == "doc":
                    chat = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("chat", ["on"])[0] != "off"
                    return self._html(pages.doc_page(path.name, render.render_markdown(path), signed, chat))
                chat = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).get("chat", ["on"])[0] != "off"
                return self._html(pages.wrap_user_page(path.read_text(), signed, chat))
            except (OSError, RuntimeError, ValueError) as e:
                return self._reject(500, str(e))
        return self._reject(404, "not found")

    def _asset(self, root: Path, rel: str) -> None:
        target = (root / urllib.parse.unquote(rel)).resolve()
        if not str(target).startswith(str(root.resolve()) + "/") or not target.is_file():
            return self._reject(404, "not found")
        if any(part.startswith(".") for part in target.relative_to(root.resolve()).parts):
            return self._reject(404, "not found")
        mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".svg": "image/svg+xml",
            ".css": "text/css",
            ".js": "text/javascript",
            ".json": "application/json",
            ".webp": "image/webp",
        }.get(target.suffix.lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", mime)
        # SVG can carry script; serve every asset as an unattached resource.
        self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        self.wfile.write(target.read_bytes())

    def do_POST(self) -> None:
        resolved = self._subject()
        if not resolved:
            return
        signed, subject = resolved
        rest = self.path.split(f"/p/{signed}", 1)[1].split("?")[0]
        if rest != "/request":
            return self._reject(404, "not found")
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
        q: queue.Queue = queue.Queue()
        with LOCK:
            SUBSCRIBERS.setdefault(signed, []).append(q)
        snap = thread_snapshot(subject)
        snap["replay"] = True
        q.put(("thread", snap))
        try:
            while True:
                try:
                    event, data = q.get(timeout=25)
                    self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with LOCK:
                if signed in SUBSCRIBERS and q in SUBSCRIBERS[signed]:
                    SUBSCRIBERS[signed].remove(q)


def serve() -> None:
    api = ThreadingHTTPServer((core.HOST, core.api_port()), Api)
    page = ThreadingHTTPServer((core.HOST, core.page_port()), Page)
    api.daemon_threads = page.daemon_threads = True
    for s in (api, page):
        threading.Thread(target=s.serve_forever, daemon=True).start()
    threading.Thread(target=watch_loop, daemon=True).start()
    sweep_interrupted()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        pass


def healthy() -> bool:
    req = urllib.request.Request(
        f"http://{core.HOST}:{core.api_port()}/health", headers={"Authorization": f"Bearer {core.token()}"}
    )
    try:
        with urllib.request.urlopen(req, timeout=1.5) as r:
            return r.status == 200
    except OSError:
        return False


def ensure() -> None:
    """Start the server detached when it isn't answering; hooks and CLI both call this."""
    if healthy():
        return
    log = (core.state_dir() / "server.log").open("a")
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve().parents[1] / "av.py"), "server", "run"],
        stdout=log,
        stderr=log,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
        env=core.scrub_session_env(dict(os.environ)),
    )
    for _ in range(30):
        if healthy():
            return
        time.sleep(0.1)
    raise RuntimeError("av server did not start; see ~/.local/state/av/server.log")
