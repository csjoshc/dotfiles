"""The shell listener (7531): a page's shell, its event stream, and what the shell posts.

A URL under /p/<signed id> is a capability for that page's thread alone, and answers under the page's
own host only (`Page._subject`): 127.0.0.1 for a markdown doc, the page's hostname for an HTML page or
an app. Under `localhost` the listener answers the passkey window's two routes and nothing else
(`Page._passkey`, passkey.py). A GET is the shell page, a file beside the page's file, a client file
or the event stream. A POST is taken from the page's own shell alone (`_from_its_shell`): a request for
the thread, or a route of `_POSTS`, which are a board's POSTs (board_posts.py) and the choice of theme
(common.py).
"""

from __future__ import annotations

import json
import queue
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

import runtime

from avlib import act, content, core, deliver, pages, passkey, registry, render, subjects
from avlib.routes import board_repos, common, doc_edit, joined
from avlib.routes.board_posts import (
    _changes,
    _create,
    _create_plan,
    _is_board,
    _merge,
    _plan,
    _pull,
    _register,
    _reply,
    _step,
)
from avlib.routes.common import (
    MIME,
    _body,
    _choose,
    _file_in,
    _frame_address,
    _from_its_shell,
    _Handler,
    theme,
)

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
    "/save": doc_edit.save,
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
        rest = self._rest(signed)
        if rest.startswith("/joined/"):
            return self._joined(signed, row, rest)
        return self._page(signed, row, rest)

    def _joined(self, signed: str, row: str, rest: str) -> None:
        if board_repos.is_board(row):
            if rest == "/joined/":
                return joined.shell(self)
            if rest == "/joined/events":
                return self._sse(signed + "/joined", deliver.thread_key(row))
            if rest == "/joined/task.json":
                return joined.detail(self)
            if rest == "/joined/board.json":
                return joined.reply(self, joined.snapshot())
            if rest.startswith("/joined/web/"):
                return self._asset(runtime.web_dist(), rest.removeprefix("/joined/web/"))
        return self._reject(404, "not found")

    def _page(self, signed: str, row: str, rest: str) -> None:
        subject = subjects.read(row)
        if rest == "/events":
            return self._sse(signed, deliver.thread_key(row))
        if rest == "/source":
            try:
                return joined.reply(self, doc_edit.source(row))
            except (ValueError, OSError, RuntimeError) as error:
                return self._reject(400, str(error))
        # The files beside a file. An app has none: what its page loads, its frame host serves.
        if rest.startswith("/asset/") and isinstance(subject, subjects.File):
            return self._asset(Path(subject.path).parent, rest[len("/asset/") :])
        if rest.startswith("/client/"):
            return self._asset(common.CLIENT, rest[len("/client/") :])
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
                return self._html(pages.framed_page(path.name, address, signed, chat, steps=steps, theme=theme(),
                                                    joined=board_repos.is_board(row)))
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
        if rest not in ("/request", "/joined/reply", "/joined/create", "/joined/permission", "/joined/changes", "/joined/stop", "/joined/start-plan", "/joined/start", "/joined/continue", "/joined/terminal", "/joined/create-plan", "/joined/cancel-plan", "/joined/cancel", "/joined/review", "/joined/pull", "/joined/merge", "/joined/register") and rest not in _POSTS:
            return self._reject(404, "not found")
        # Before anything is read or run. A merge is not undone, and this is all that tells the Confirm
        # button of the shell's panel from a script of the framed page: see _from_its_shell.
        if not _from_its_shell(self):
            return self._reject(403, "only the page's own shell files a request, runs a step, merges or sets the theme")
        subject = deliver.thread_key(row)
        try:
            body = _body(self)
            if rest in ("/joined/reply", "/joined/create", "/joined/permission", "/joined/changes", "/joined/stop", "/joined/start-plan", "/joined/start", "/joined/continue", "/joined/terminal", "/joined/create-plan", "/joined/cancel-plan", "/joined/cancel", "/joined/review", "/joined/pull", "/joined/merge", "/joined/register"):
                result = self._joined_post(row, rest, body)
            elif rest in _POSTS:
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

    def _joined_post(self, row: str, rest: str, body: dict) -> dict:
        if not board_repos.is_board(row):
            raise ValueError("only the joined board performs this action")
        actions = {"/joined/create": joined.create, "/joined/reply": joined.post_reply,
                   "/joined/permission": joined.permission, "/joined/changes": joined.changes, "/joined/stop": joined.stop, "/joined/start-plan": joined.start_plan,
                   "/joined/start": joined.start, "/joined/continue": joined.continue_task, "/joined/terminal": joined.terminal, "/joined/create-plan": joined.create_plan, "/joined/cancel-plan": joined.cancel_plan,
                   "/joined/cancel": joined.cancel, "/joined/review": joined.request_review, "/joined/pull": joined.pull,
                   "/joined/merge": joined.merge, "/joined/register": joined.register_passkey}
        return actions[rest](body)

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
            self.close_connection = True
            deliver.unsubscribe(signed, q)
