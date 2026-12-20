"""The shell listener (7531): a page's shell, its event stream, and what the shell posts.

A URL under /p/<signed id> is a capability for that page's thread alone, and answers under the page's
own host only (`Page._subject`): 127.0.0.1 for a markdown doc, the page's hostname for an HTML page or
an app. A doc's URL also grants access to read and edit the file through doc_edit.py.
The page GETs serve the shell, client assets, source, events and riddle data. POSTs are accepted
from the page's own shell only and cover requests, board actions, edits, riddle and theme.
The board API is limited to its own page.
"""

from __future__ import annotations

import json
import queue
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import content, core, deliver, pages, passkey, registry, render, subjects
from avlib.routes import (
    board_api,
    board_posts,
    board_repos,
    board_stream,
    board_web,
    common,
    doc_edit,
    riddle,
    riddle_read,
    riddle_sent,
    riddle_web,
)
from avlib.routes.common import (
    MIME,
    Handler,
    choose_theme,
    file_in,
    frame_address,
    from_its_shell,
    read_body,
    theme,
)


# What a page's shell posts besides a request, by route: each reads the page's row and the post's body.
# The theme is one choice for every page: the route that takes it tells the open pages, which adopt
# it without a reload.
def theme_chosen(body: dict[str, Any]) -> dict[str, Any]:
    chosen = choose_theme(body)
    deliver.publish_all("theme", {"theme": chosen["theme"]})
    return chosen


_POSTS: dict[str, Callable[[str, dict[str, Any]], dict[str, Any]]] = {
    **board_posts.POSTS,
    "/save": doc_edit.save,
    "/setup": doc_edit.setup,
    "/theme": lambda row, body: theme_chosen(body),
    "/thought": riddle.press,
    "/turn": riddle.turn,
    "/start-fresh": riddle.start_fresh,
}

# The one board's GETs, by the route's first part: the route is asked of the entry only when the
# page's row is the one board's (board_repos.is_board). Each takes the handler, the signed id, the
# row and the rest of the route.
_BOARD_GETS: dict[str, Callable[[Page, str, str, str], None]] = {
    "board.json": board_api.board_json,
    "task.json": board_api.task_json,
    "web": board_web.asset,
}


def _refuse_stale(subject: str, requests: list[Any]) -> None:
    """Refuse a turn holding a comment made on an older generation of the diff page at `subject`: the
    page was generated again since, and the lines the comment names may have moved. A request with no
    generation, or a subject that is no diff page, is let through."""
    now = render.diff_generation(Path(subject))
    made = sorted({
        request["args"]["generation"] for request in requests
        if isinstance(request, dict) and isinstance(request.get("args"), dict)
        and isinstance(request["args"].get("generation"), str) and request["args"]["generation"] != now
    }) if now else []
    if made:
        raise core.Refused(
            f"the diff page was generated again since this comment: it was made on {', '.join(made)}, "
            f"and the page is now {now}. Refresh the page and comment again"
        )


def _filed(subject: str, body: dict[str, Any]) -> dict[str, Any]:
    """The thread after what a page's shell posts to /request is filed: one request, or a list under
    `requests`. A riddle call is not filed here: a note's turn alone files one (riddle.no_call)."""
    requests = body["requests"] if isinstance(body.get("requests"), list) else [body]
    riddle.no_call(requests)
    # A comment made on a diff page before it was generated again names lines that may have moved.
    _refuse_stale(subject, requests)
    if "requests" in body:
        return deliver.submit_requests(subject, body["requests"])
    # Read with get: the kinds registry refuses a missing kind or text in words, before anything is filed.
    return deliver.submit_request(subject, body.get("kind", ""), body.get("text", ""), body.get("args"), body.get("replyTo"))


# The files a page loads its clients from, by the first part of their route: the plain client's are served
# as the repo has them, the built client's from the dist of its build. Each answers the file a path names
# there, or None for one no listener serves.
_CLIENTS: dict[str, Callable[[str], Path | None]] = {
    "client": lambda rel: file_in(common.CLIENT, rel),
    "web": riddle_web.file,
}


def _doc(path: Path, signed: str, chat: bool) -> str:
    """A doc's page. A riddle note's has the layout's frame and the tags of the built client, when one is
    built; any other doc's is the page a doc always had. The file is read here for its layout and again by
    the render. A change between the two is, like any change after a page was made, the watch's to tell the
    page of: its `doc` event brings the text and the layout as they are, and the client loads a page of the
    other layout again.

    The build's manifest is a file anyone can edit. One the page's tags cannot be made of is no entry
    (riddle_web.entry), so it never ends the note's page: the page is made with no client, as with no
    build. Any other error of page making is av's own and leaves as itself: a page that said "not built"
    would hide it."""
    noted = riddle_sent.layout(path.read_bytes()) == "riddle"
    client = riddle_web.entry() if noted else None
    # The note's identity, and every note av keeps: the drafts are keyed by the first, and the keys
    # of notes not among the second are orphans. A subject that is not a path (an app) is no note.
    note = deliver.canonical(str(path)) if noted else ""
    kept = {deliver.canonical(one) for one in deliver.kept_subjects() if one.startswith("/")} if noted else set()
    notes = tuple(sorted(kept | {note})) if noted else ()
    return pages.doc_page(
        path.name, render.render_markdown(path), signed,
        pages.ShellOpts(chat=chat, theme=theme(), riddle_note=noted, client=client, note=note, notes=notes),
    )


class Page(Handler):
    def _passkey(self) -> None:
        """The passkey window, under `localhost` on the shell port and no other host: GET /passkey/<challenge>
        is its page, while the challenge is good and unanswered, and its POST is the browser's answer, kept
        for the board's post that waits on it (passkey.deliver). The page's own script alone may post it,
        as a shell's alone posts to its page (from_its_shell). Nothing else answers under this host."""
        path = self.path.split("?")[0]
        ticket = path.removeprefix("/passkey/") if path.startswith("/passkey/") else ""
        if not ticket or "/" in ticket:
            return self._reject(404, "not found")
        if self.command == "GET":
            options, issued = passkey.options_of(ticket), passkey.bound(ticket)
            if options is None or issued is None:
                return self._reject(404, "no such passkey request: it was answered, or it expired; start again from the board")
            return self._html(pages.passkey_page(issued[0], issued[1], options))
        if not from_its_shell(self):
            return self._reject(403, "only the passkey window answers its challenge")
        try:
            refused = passkey.deliver(ticket, read_body(self))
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
        content over the panel and have the user's clicks land on Send. No form of it posts anywhere: the
        panel's one form is sent by script, and a form a doc's own HTML brings would post what the user
        typed to an address of the doc's choosing. Its address holds the signed id,
        so no other site is told it: a link or an image in a doc carries no referrer. `same-origin`, not
        `no-referrer`, under which the shell's own POSTs would say `Origin: null` and be refused."""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Security-Policy", "frame-ancestors 'none'; form-action 'none'")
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
            return self._sse(signed, deliver.thread_key(row), row)
        # The files beside a file. An app has none: what its page loads, its frame host serves.
        if rest.startswith("/asset/") and isinstance(subject, subjects.File):
            return self._asset(file_in(Path(subject.path).parent, rest[len("/asset/") :]))
        # A file of one of the page's clients, named by the first part of the route.
        kind, _, rel = rest[1:].partition("/")
        entry = _BOARD_GETS.get(rest[1:].split("/", 1)[0])
        if entry is not None and board_repos.is_board(row):
            return entry(self, signed, row, rest)
        if kind in _CLIENTS:
            return self._asset(_CLIENTS[kind](rel))
        if rest == "/source":
            return self._source(row)
        if rest in ("", "/"):
            # The board's page answers for itself before any shell is drawn; on every other page, and
            # on its own until it does, the shell below is drawn as it is today.
            if board_web.shell(self, signed, row):
                return
            return self._draw(signed, row, subject, rest)
        return self._riddle(row, rest)

    def _draw(self, signed: str, row: str, subject: subjects.Subject, rest: str) -> None:
        """The shell of a page's root route: the frame of an app or an HTML page, the rendered doc."""
        query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        chat = query.get("chat", ["on"])[0] != "off"
        if isinstance(subject, subjects.App):
            # Anyone can write the shell's URL. Only a route that starts with a slash is taken: what
            # came before the first slash of the frame's address would be read as part of its host.
            route = query.get("route", ["/"])[0]
            at = route if route.startswith("/") else "/"
            # The page is told it shows an app: it opens in normal use, and its comments keep their route.
            address = frame_address(signed, at)
            return self._html(
                pages.framed_page(
                    subjects.shown(subject), address, signed,
                    pages.ShellOpts(chat=chat, theme=theme(), app=True),
                )
            )
        path = Path(subject.path)
        # A file that cannot be read or rendered is av's failure: the shared handler logs it and answers 500.
        if render.kind_of(path) == "doc":
            return self._doc(path, signed, chat, rest)
        address = frame_address(signed, f"/{urllib.parse.quote(path.name)}")
        return self._html(
            pages.framed_page(path.name, address, signed, pages.ShellOpts(chat=chat, theme=theme()))
        )

    def _source(self, row: str) -> None:
        """GET /source: a markdown doc's text and revision, for its page's own shell alone. A GET to its own
        origin carries no Origin and no JSON body for from_its_shell to read, so what the browser says of
        the request is the check: a page of another origin cannot ask as this one. No header of the answer
        lets one read it."""
        if self.headers.get("Sec-Fetch-Site") != "same-origin":
            return self._reject(403, "only the page's own shell reads its source")
        answer = doc_edit.source(row)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(answer).encode())

    def _doc(self, path: Path, signed: str, chat: bool, rest: str) -> None:
        """Serve the note at a directory URL so its relative drawing addresses work."""
        if riddle_sent.layout(path.read_bytes()) != "riddle":
            shown, rev = doc_edit.drawn(path)
            return self._html(
                pages.doc_page(
                    path.name, shown["html"], signed,
                    pages.ShellOpts(chat=chat, theme=theme(), rev=rev),
                )
            )
        if not rest:
            _, separator, query = self.path.partition("?")
            self.send_response(302)
            self.send_header("Location", f"/p/{signed}/{separator}{query}")
            self.end_headers()
            return
        self._html(_doc(path, signed, chat))

    def _riddle(self, row: str, rest: str) -> None:
        """The last of a page's GETs: what a note's page reads of its note (riddle.py), answered with the
        status, the headers and the body that module says. A page that is no note's has no such route, and
        any other path is not found."""
        answer = riddle_read.get(row, rest, urllib.parse.urlparse(self.path).query)
        if answer is None:
            return self._reject(404, "not found")
        status, headers, body = answer
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _asset(self, target: Path | None) -> None:
        """Answer with a file a route named, as its lookup found it; None is one no listener serves."""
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
        handler = board_api.POSTS.get(rest) or _POSTS.get(rest)
        if rest != "/request" and handler is None:
            return self._reject(404, "not found")
        # Before anything is read or run. A merge is not undone, and this is all that tells the board's
        # own Confirm from a script of a framed page: see from_its_shell.
        if not from_its_shell(self):
            return self._reject(403, "only the page's own shell files a request, runs a step, merges or sets the theme")
        subject = deliver.thread_key(row)
        body = read_body(self)
        result = handler(row, body) if handler is not None else _filed(subject, body)
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())


    def _sse(self, signed: str, subject: str, row: str = "") -> None:
        self._uncount()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        q: queue.Queue | None = None
        page_id = signed.rpartition(".")[0]
        try:
            if board_repos.is_board(subject):
                # The board's stream opens with the whole board: every event after it is a diff on top.
                q = board_stream.subscribe(signed)
                board_stream.open_stream(q)
            else:
                q = deliver.subscribe(signed)
            snap = deliver.thread_snapshot(subject)
            snap["replay"] = True
            q.put_nowait(("thread", snap))
            # A note's thoughts and its current doc too, so a page that reconnected resyncs in place:
            # its client keeps the stream open and never loads the page again for a drop, and a note
            # edited or flipped while it was down is drawn as it is now. The board opens its own.
            if row and not board_repos.is_board(row):
                riddle.replay(row, q)
                doc_edit.replay(page_id, row)
            # A revoke closes a stream opened before it: checked per event and per ping.
            while q in deliver.SUBSCRIBERS.get(signed, []) and not core.revoked(page_id):
                try:
                    event, data = q.get(timeout=25)
                    self.wfile.write(f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError, queue.Full):
            pass
        finally:
            if q is not None:
                deliver.unsubscribe(signed, q)
