"""What routes_matrix_test.py and routes_middleware_test.py run on: one request on a connection of its own
and the answer, or the lack of one (`ask`, `exchange`, `Got`, `wrong`), and a server with a page of every
kind open, where every outside effect of a route is a fake that records (`World`). The routes and how each
is asked are in routes_matrix_specs.py.

The listeners are the `servers` fixture's (conftest.py); the tracker, the agents, git and gh are act_support's
(Tracker, Host); the app is fixture_upstream's. Nothing here reaches a real agent, repository or server.
"""

from __future__ import annotations

import dataclasses
import email.message
import http.client
import io
import json
import socket
import sys
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from act_support import HEAD, NOW, Host, Tracker, opened, owners_passkey
from avlib import core, deliver, edit, passkey, proxy, pulls, render
from avlib.board import inputs, paths
from avlib.riddle import acts, setup
from avlib.routes import board_web, common, riddle_web
from fake_bd import FakeBd, answer_reads, answer_writes
from fixture_upstream import Answer, Upstream
from opened import open_page
from routes_matrix_specs import Route, spec_of
from server_doubles_support import board_page
from server_support import as_the_shell, open_app

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures
from avlib.act import press
from avlib.act.landing import prepare_handoff, step

AV = Path(__file__).resolve().parents[2] / "av"
WAIT = 3.0  # seconds an answer is given: every route of the matrix answers in milliseconds

# --- one request, and what came back -------------------------------------------------------------------


@dataclass
class Got:
    """An answer, or the lack of one: `status` is 0 when none came, and `why` says what went wrong on the
    wire: the connection was dropped, or nothing came in time."""

    status: int = 0
    headers: email.message.Message = field(default_factory=email.message.Message)
    body: bytes = b""
    why: str = ""

    def json(self) -> Any:
        return json.loads(self.body)


@dataclass(frozen=True)
class Request:
    """A request as the matrix sends it. `body` is bytes as they go on the wire, or what is sent as JSON; a
    header whose value is None is left out. `cut` closes the sending half behind the body, so a body shorter
    than its Content-Length ends where the connection does."""

    port: int
    method: str
    path: str
    headers: dict[str, object]
    body: object = b""
    cut: bool = False

    def but(self, headers: dict[str, object] | None = None, **changes: Any) -> Request:
        return dataclasses.replace(self, headers={**self.headers, **(headers or {})}, **changes)


def wire(request: Request) -> bytes:
    """A request as its bytes: a Content-Length of the body's own unless a header gives another."""
    body = request.body if isinstance(request.body, bytes) else json.dumps(request.body).encode()
    sent = {"Content-Length": len(body), **request.headers}
    head = f"{request.method} {request.path} HTTP/1.1\r\n" + "".join(
        f"{name}: {value}\r\n" for name, value in sent.items() if value is not None
    )
    return head.encode() + b"\r\n" + body


def ask(request: Request, wait: float = WAIT) -> Got:
    """Send one request on a connection of its own and read the answer to its end."""
    return exchange(request.port, wire(request), request.cut, wait)


def exchange(port: int, sent: bytes, cut: bool = False, wait: float = WAIT) -> Got:
    """Write `sent` to a listener on a connection of its own and read what comes back, to the end of the
    answer. An event stream never ends: its head is the answer."""
    raw, why = b"", ""
    with socket.create_connection((core.HOST, port), timeout=wait) as conn:
        try:
            # One write: a refused POST is answered with its body unread, and a second write would be reset.
            conn.sendall(sent)
            if cut:
                conn.shutdown(socket.SHUT_WR)
        except OSError:
            pass  # answered and closed before the whole body went out: the answer is still there to read
        try:
            while not _whole(raw) and (part := conn.recv(65536)):
                raw += part
        except TimeoutError:
            why = f"nothing more came within {wait:g} s"
        except ConnectionError:
            pass  # the reset behind an answer whose request body the server left unread
    return read(raw, why)


def read(raw: bytes, why: str = "") -> Got:
    """The answer in the bytes a listener sent, or the lack of one."""
    top, _, rest = raw.partition(b"\r\n\r\n")
    if not top.startswith(b"HTTP/"):
        return Got(why=why or "the connection was dropped with no answer")
    line, _, lines = top.partition(b"\r\n")
    return Got(int(line.split()[1]), http.client.parse_headers(io.BytesIO(lines + b"\r\n\r\n")), rest, why)


def _whole(raw: bytes) -> bool:
    """Whether what came so far is a whole answer already: the head of an event stream, or a body of the
    length its head declared. Any other answer ends where the server closes."""
    top, end, rest = raw.partition(b"\r\n\r\n")
    if not end:
        return False
    headers = http.client.parse_headers(io.BytesIO(top.partition(b"\r\n")[2] + b"\r\n\r\n"))
    if headers.get_content_type() == "text/event-stream":
        return True
    return headers["Content-Length"] is not None and len(rest) >= int(headers["Content-Length"])


def wrong(got: Got, *statuses: int, shows: tuple[str, ...] = ()) -> str:
    """What is wrong with an answer, or "" when it is one: it came whole, with one of `statuses`, av's
    marker once and the word that its type is not to be guessed, and its body is no traceback and holds
    none of `shows`."""
    if got.why or got.status not in statuses:
        return f"answered {got.status or 'nothing'}, not {' or '.join(map(str, statuses))}: {got.why or got.body[:200]!r}"
    if len(got.headers.get_all(proxy.MARKER) or []) != 1:
        return "the answer does not carry av's marker once"
    if got.headers.get_all("X-Content-Type-Options") != ["nosniff"]:
        return "the answer does not say nosniff once"
    text = got.body.decode(errors="replace")
    leaked = [word for word in ("Traceback (most recent call last)", 'File "', *shows) if word in text]
    return f"the body holds {leaked}: {text[:300]!r}" if leaked else ""


# --- the server, its pages, and the fakes that record --------------------------------------------------

DIFF = "diff --git a/parser.py b/parser.py\n--- a/parser.py\n+++ b/parser.py\n@@ -1 +1 @@\n-old\n+new\n"


class World:
    """The test's own server with a page of every kind open: a markdown doc (`doc`), a riddle note with one
    thought (`note`), an HTML page with a file beside it (`report`), an app (`app`), a repo's own board
    (`repo`) and the one board (`hub`), each the page's signed id. The repo's tracker is in memory with a task no one started (`ready`), one with a ticket
    file (`ticketed`) and one an agent runs (`running`); its agents, worktrees, git and gh are act_support's
    Host. `state` is everything a request could change, and `changed_since` what differs from an earlier one."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, app: Upstream) -> None:
        self.tmp, self.monkeypatch, self.upstream = tmp_path, monkeypatch, app
        self.api, self.shell, self.frames = core.ports()
        self.origin, self.shop, self.claude_dir = app.origin, tmp_path / "shop", tmp_path / "claude"
        # contract: av/avlib/render.py, _cmark(text: bytes) -> str: the body HTML cmark-gfm prints. It is a
        # process, which a pure test may not start, and no test here reads what a doc renders to.
        monkeypatch.setattr(render, "_cmark", lambda text: "<p>Rendered.</p>\n")
        self.events: list[tuple[str, str]] = []
        self._made: dict[str, Any] = {}
        publish = deliver.publish

        def published(signed: str, event: str, data: dict[str, Any]) -> None:
            self.events.append((signed, event))
            publish(signed, event, data)

        monkeypatch.setattr(deliver, "publish", published)
        self._tracker()
        self._pages()
        self.enrolled()

    def _tracker(self) -> None:
        self.project = self.tmp / "proj"
        self.project.mkdir()
        self.tracker = Tracker(self.project)
        self.tracker.bd = bd = FakeBd(NOW, root=self.project)
        self.host = Host(bd, self.project)
        self.host.install(self.monkeypatch)
        # Another project has a tracker that cannot be read, so a repo or a project a request names wrongly
        # is told from the right one.
        own = self.project.resolve()
        answer_reads(self.monkeypatch, lambda where, *args: self.tracker.read(where, *args) if Path(where).resolve() == own else None)
        answer_writes(self.monkeypatch, self.tracker.run)
        self.monkeypatch.setattr(inputs, "fix", lambda where, argv: False)
        # contract: av/avlib/core.py, run(argv, timeout, cwd) -> (exit status, printed): the one process
        # helper of `av tb`. Its bd call goes to the tracker; the process table is not read.
        self.monkeypatch.setattr(core, "run", lambda argv, timeout, cwd=None: self.tracker.run(cwd, argv) if argv[0] == "bd" else (1, ""))
        (self.project / "tickets").mkdir()
        (self.project / "tickets" / "one.md").write_text("The ticket of the task.\n")
        self.ready = bd.create("A task no one started")
        self.ticketed = bd.create("A task with a ticket", spec_id="tickets/one.md")
        self.running = bd.create("A task an agent runs")

    def _pages(self) -> None:
        self.plan = self.tmp / "docs" / "plan.md"
        site = self.tmp / "site"
        for folder in (self.plan.parent, site):
            folder.mkdir()
        self.plan.write_text("# Plan\n")
        (site / "report.html").write_text("<html><body><p>Sales rose.</p></body></html>")
        (site / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        # What no route may serve: a file beside each directory a route serves from.
        (self.tmp / "outside.txt").write_text("outside every page's directory")
        dist = self.tmp / "dist"
        (dist / ".vite").mkdir(parents=True)
        entry = {
            board_web.ENTRY: {"file": "assets/main.js", "css": [], "isEntry": True},
            riddle_web.ENTRY: {"file": "assets/riddle.js", "css": [], "isEntry": True},
        }
        (dist / ".vite" / "manifest.json").write_text(json.dumps(entry))
        (dist / "assets").mkdir()
        (dist / "assets" / "main.js").write_text('console.log("board")')
        (dist / "assets" / "riddle.js").write_text('console.log("riddle")')
        (dist / "stamp").write_text("the-builds-stamp\n")
        self.monkeypatch.setenv("AV_WEB_DIST", str(dist))
        self.upstream.answers["/"] = Answer(headers=[("Content-Type", "text/html")], body=b"<p>The app.</p>")
        # A riddle note with one thought on the whole note.
        self.noted = self.tmp / "notes" / "note.md"
        self.noted.parent.mkdir()
        self.noted.write_text("---\nriddle:\n---\n\n# Search\n\nThe new search is faster.\n")
        acts.say(self.noted, {"text": "Faster at the tail?"})
        self.doc, self.report, self.note = open_page(self.plan), open_page(site / "report.html"), open_page(self.noted)
        self.app = open_app(self.api, self.shop, self.origin)["id"]
        self.repo = open_page(board_page(self.project))
        self.key = self.repo.partition(".")[0]
        hub = paths.hub_path()
        hub.parent.mkdir(parents=True)
        hub.write_text("<html><body><p>The one board.</p></body></html>")
        self.hub = open_page(hub)
        assert step(self.project, "start", self.running).done
        self.filed = deliver.submit_request(deliver.canonical(str(self.plan)), "chat", "A request to answer.")["request"]["id"]

    # What a route's valid request needs first, made when it is asked for.

    def enrolled(self) -> None:
        """Register the owner's passkey, as a first board visit's window does: the board's Start needs one."""
        ticket = passkey.challenge("register")["publicKey"]["challenge"]
        assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""

    def stopped(self) -> str:
        """A task that was started and stopped: the state `av tb take` takes one in."""
        bead = self.tracker.bd.create("A task that was stopped")
        assert step(self.project, "start", bead).done and step(self.project, "stop", bead).done
        return bead

    def rev(self) -> str:
        """The revision of the doc's file, as its page drew it."""
        return edit.read(self.plan)["rev"]

    def copy(self) -> str:
        """A restore point of the doc, named as `restore` takes it: a save keeps its bytes, and a restore
        puts them back, so the doc, and the revision a page drew of it, are as they were."""
        before = self.rev()
        assert edit.put_block(self.plan, "1", "# Plan", "# The plan", before)["ok"]
        point = edit.history(self.plan)[0]["name"]
        assert edit.restore(self.plan, point, edit.read(self.plan)["rev"])["ok"]
        assert self.rev() == before
        return point

    def refused_note(self) -> None:
        """The note's thoughts file made one a page cannot read: a newer av wrote it."""
        file = self.noted.with_name(f"{self.noted.name}.riddle.json")
        file.write_text(json.dumps({"version": 2, "thoughts": []}))

    def riddled(self) -> str:
        """The doc's revision once it has a riddle block: the first save of /setup made, so a body
        that also sets a key is drawn at the revision the block left."""
        lines, was, text = setup.block(self.plan.read_text())
        return edit.put_block(self.plan, lines, was, text, self.rev())["rev"]

    def edited(self) -> str:
        """The running task, with git answering as for a worktree that holds one change."""

        def git(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
            self.host.ran.append(argv)
            return (0, "abc1234\n") if "merge-base" in argv else (0, DIFF)

        self.monkeypatch.setattr(press, "call", git)
        return self.running

    def pull(self) -> str:
        """A task whose agent opened pull request 7, with the owner's passkey registered."""
        return opened(self.tracker, self.host, self.monkeypatch)

    def registration(self) -> str:
        """A registration challenge the passkey window has answered with a new passkey: with the owner's
        assertion while one is registered, so the post stores it."""
        options = passkey.challenge("register")
        ticket = options["publicKey"]["challenge"]
        made = make_fixtures.registration(ticket, origin=passkey.origin(), signer=make_fixtures.key("another passkey"))
        answer: dict[str, object] = {"credential": made, "assertion": None}
        if options.get("enrol"):
            answer["assertion"] = make_fixtures.assertion(options["enrol"]["challenge"], origin=passkey.origin(), count=1)
        assert passkey.deliver(ticket, answer) == ""
        return ticket

    def confirmed(self) -> str:
        """The challenge of pull request 7's merge, answered by the owner's passkey."""
        return owners_passkey()

    def handoff_token(self) -> str:
        """The token a prepared Copy attach command for the running task gave, for its confirm."""
        prepared = prepare_handoff(self.project, self.running)
        assert prepared["done"], prepared
        return prepared["token"]

    def client(self) -> None:
        """Serve the client's files from a directory of the test's, beside the file no route may serve."""
        folder = self.tmp / "client"
        folder.mkdir()
        for name in ("shell.js", "bridge.js"):
            (folder / name).write_text("// a file of the client")
        self.monkeypatch.setattr(common, "CLIENT", folder)

    def challenge(self) -> str:
        """A merge's challenge its window has not answered yet."""
        return passkey.challenge("merge", ("o/r", 7, HEAD))["challenge"]

    # Requests.

    def host_of(self, page: str) -> str:
        """The Host a page's shell answers under: 127.0.0.1 for a markdown doc (the doc, the note), the page's own
        hostname for any other."""
        name = core.HOST if page in ("doc", "note") else f"{getattr(self, page).partition('.')[0]}.localhost"
        return f"{name}:{self.shell}"

    def frame_of(self, page: str) -> str:
        """The Host a page's content answers under."""
        return f"{getattr(self, page).partition('.')[0]}.localhost:{self.frames}"

    def named(self, value: Any) -> Any:
        """A Spec's value as a request carries it: the attribute a leading `@` names, called when it is a
        method and as text when it is a path; each item of a list the same way."""
        if isinstance(value, list):
            return [self.named(item) for item in value]
        if not isinstance(value, str) or not value.startswith("@"):
            return value
        found = getattr(self, value[1:])
        if callable(found):
            # Made once: the same request is then asked of other pages, mistyped, cut short.
            found = self._made[value] if value in self._made else self._made.setdefault(value, found())
        return str(found) if isinstance(found, Path) else found

    def body_of(self, fields: dict[str, Any]) -> dict[str, Any]:
        return {name: self.named(value) for name, value in fields.items()}

    def valid(self, route: Route, page: str = "") -> Request:
        """The valid request of a route, as its Spec says it; `page` asks it of another page than the Spec's."""
        spec = spec_of(route)
        if spec.before:
            getattr(self, spec.before)()
        page = page or spec.page
        query = urllib.parse.urlencode({name: self.named(value) for name, value in spec.query.items()})
        rest = self.named(spec.rest) + (f"?{query}" if query else "")
        body: object = self.body_of(spec.body or {}) if route.method == "POST" else b""
        if route.listener == "api":
            bearer = {"Host": f"{core.HOST}:{self.api}", "Authorization": f"Bearer {core.token()}"}
            return Request(self.api, route.method, route.path + rest, {**bearer, "Content-Type": "application/json"}, body)
        if route.listener == "window":
            host = f"{passkey.RP_ID}:{self.shell}"
            return Request(self.shell, route.method, route.path + rest, {"Host": host, **as_the_shell(host)}, body)
        if route.listener == "content":
            method, path = ("GET", rest) if route.method == "ANY" else (route.method, route.path + rest)
            return Request(self.frames, method, path, {"Host": self.frame_of(page)}, body)
        host = self.host_of(page)
        return Request(self.shell, route.method, f"/p/{getattr(self, page)}{route.path}{rest}", {"Host": host, **as_the_shell(host)}, body)

    # What a request could change.

    def state(self) -> dict[str, object]:
        """Everything a request could change, as it is now: each file under the test's directory, which holds
        av's state and the projects; the tracker's beads and the calls that write to it; each agent and what
        it was sent; the git and gh calls; the events published; and what the app was asked."""
        # All but what gh last listed, which a board keeps beside its page: any look at the board asks again.
        files = {
            str(path.relative_to(self.tmp)): (path.stat().st_mtime_ns, path.stat().st_size) if path.is_file() else None
            for path in sorted(self.tmp.rglob("*"))
            if path.name != pulls.CACHE
        }
        return {
            "the files": files,
            "the tracker": json.dumps(self.tracker.bd.beads, sort_keys=True),
            "the calls that write to the tracker": len(self.tracker.calls),
            "the agents": {session: (agent["bead"], tuple(agent["texts"])) for session, agent in self.host.agents.items()},
            "the git and gh calls": [" ".join(argv) for argv in self.host.ran],
            "the events published": list(self.events),
            "what the app was asked": [(asked.method, asked.target) for asked in self.upstream.requests],
        }

    def changed_since(self, before: dict[str, Any]) -> str:
        """What a request changed, in words, or "" when everything is as `before` had it."""
        now: dict[str, Any] = self.state()
        parts = [name for name in before if before[name] != now[name]]
        if "the files" in parts:
            names = sorted(set(before["the files"].items()) ^ set(now["the files"].items()))
            parts[parts.index("the files")] = f"the files {sorted({name for name, _ in names})}"
        return f"it changed {', '.join(parts)}" if parts else ""

    def refuses(self, request: Request, *statuses: int, before: dict[str, Any] | None = None) -> str:
        """Why `request` was not refused as it must be, or "": it is answered with one of `statuses`, by an
        answer that is one (`wrong`) and names no file of the machine, and nothing changed since `before`."""
        before = before or self.state()
        # Not av's code, not its state, not the test's directory.
        return wrong(ask(request), *statuses, shows=(str(AV), str(self.tmp))) or self.changed_since(before)

    def refuses_each(self, cases: list[tuple[str, Request, tuple[int, ...]]]) -> list[str]:
        """Each case that was not refused as it must be, with why: an empty list is a whole row of the matrix."""
        failures, before = [], self.state()
        for what, request, statuses in cases:
            if why := self.refuses(request, *statuses, before=before):
                failures.append(f"{what}: {why}")
                before = self.state()  # what it changed is not the next case's doing
        return failures
