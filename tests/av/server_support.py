"""What server_test.py and the routes_*_test.py files share that is not a fixture: requests sent to a listener
as the `av` command sends them (api, call, show, health, open_app), as a page's shell does (page, as_the_shell,
own_host) and as the passkey window does (window); the requests a page files (comment, element); what a served
page holds (tags, carried); and a board's page (board_page) with its tracker for a step (Bd) or the pull request
its task tracks (Gh).

The listeners that answer are the `servers` fixture's, in conftest.py.
"""

import http.client
import json
import socket
import sys
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest

# Only core at top level: this module is imported by most routes/board units, and an aggregate
# import here (act, board, pulls, passkey, runs) makes every such unit record the whole server
# stack as its input. The helpers that need those modules import them where they run, as
# conftest.py's fixtures do.
from avlib import core

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures
from fake_bd import answer_reads, answer_writes


def api(
    port: int, method: str, path: str, body: object = None, token: str | None = None, host: str | None = None
) -> int:
    c = http.client.HTTPConnection(core.HOST, port)
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if host is not None:
        headers["Host"] = host
    c.request(method, path, json.dumps(body) if body is not None else None, headers)
    r = c.getresponse()
    r.read()
    return r.status


def call(port: int, path: str, body: object) -> tuple[int, bytes]:
    c = http.client.HTTPConnection(core.HOST, port)
    c.request(
        "POST", path, json.dumps(body), {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"}
    )
    r = c.getresponse()
    return r.status, r.read()


def comment(text: str = "x", **args) -> dict:
    return {"kind": "comment", "text": text, "args": args}


def element(said: str = "x", /, **args) -> dict:
    """An element request. What the user said is positional only: `text` names an argument, the element's own."""
    return {"kind": "element", "text": said, "args": args}


def own_host(signed: str) -> str:
    """The Host header a browser sends for an HTML page's shell: the page id, which is the part of the signed
    id before the dot, as a hostname on the shell port."""
    return f"{signed.partition('.')[0]}.localhost:{core.page_port()}"


def as_the_shell(host: str | None = None) -> dict:
    """The headers a browser sends with a filing post a page's own shell makes: JSON, from the shell's own
    origin, which is the host the page is under: 127.0.0.1 unless the test names another."""
    origin = f"http://{host or f'{core.HOST}:{core.page_port()}'}"
    return {"Content-Type": "application/json", "Origin": origin, "Sec-Fetch-Site": "same-origin"}


def send(
    port: int, method: str, path: str, host: str, headers: dict, body: object = None
) -> tuple[int, str | None, bytes]:
    """(status, content type, body) of one request to a listener, sent under `host`. The connection goes to
    127.0.0.1 whatever the Host header names. A header whose value is None is left out."""
    data = b"" if body is None else json.dumps(body).encode()
    sent = {"Host": host, "Content-Length": len(data), **headers}
    head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in sent.items() if v is not None)
    with socket.create_connection((core.HOST, port), timeout=5) as conn, conn.makefile("rb") as answer:
        # One write, where http.client makes two: a refused POST is answered with its body unread, and
        # a body that arrives after the server's one read resets the connection under the answer.
        conn.sendall(head.encode() + b"\r\n" + data)
        status = int(answer.readline().split()[1])
        content_type = http.client.parse_headers(answer)["Content-Type"]
        # The event stream never ends; its status and headers are the answer.
        return status, content_type, b"" if path.endswith("/events") else answer.read()


def page(
    method: str, path: str, body: object = None, host: str | None = None, headers: dict | None = None
) -> tuple[int, str | None, bytes]:
    """(status, content type, body) of one request to the shell port, sent under `host`: 127.0.0.1, where a
    markdown doc is, unless the test names another. It is sent as the page's own shell sends it; `headers`
    replaces a header of those, and None as its value leaves that one out."""
    host = host or f"{core.HOST}:{core.page_port()}"
    return send(core.page_port(), method, path, host, {**as_the_shell(host), **(headers or {})}, body)


def refused(answer: tuple[int, str | None, bytes]) -> dict:
    """The body the one refusal shape answers: 400 JSON of `done` and `said`."""
    status, content_type, body = answer
    assert (status, content_type) == (400, "application/json"), answer
    got = json.loads(body)
    assert got["done"] is False, got
    return got


def tags(html: str, name: str) -> list[dict]:
    """The attributes of each `name` element of a document, in document order."""
    found: list[dict] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag == name:
                found.append(dict(attrs))

    Tags().feed(html)
    return found


def board_page(project: Path) -> Path:
    """The file a project's board is written to, holding a page: `av board` writes it there."""
    from avlib import board

    path = board.page_path(project)
    path.parent.mkdir(parents=True)
    path.write_text("<html><body><p>The board.</p></body></html>")
    return path


class Bd:
    """A project's tracker for a step: one bead, `p-1`, and every call the runner got."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[tuple[Path, list[str]]] = []
        self.answer = (0, "claimed p-1\n")
        # contract: av/avlib/tracker.py, read(project, *args) -> str | None: bd's output, here of `bd export`.
        # It answers nothing else, so the refresh a step makes finds no tracker and leaves the test's page.
        exported = json.dumps({"_type": "issue", "id": "p-1"}) + "\n"
        answer_reads(monkeypatch, lambda project, *args: exported if args == ("export",) else None)
        # contract: av/avlib/tracker.py, run(project, argv) -> (exit status, what bd printed).
        answer_writes(monkeypatch, self.run)

    def run(self, project: Path, argv: list[str]) -> tuple[int, str]:
        self.calls.append((project, argv))
        return self.answer


STEP = {"verb": "reclaim", "bead": "p-1"}


HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"


class Gh:
    """A project whose tracker holds `p-1`, tracking pull 7, with gh and git as act reaches them: `reads` is
    the numbers gh was asked to show, `calls` every call the runner got. Every check of a merge holds, and
    the project is no git checkout, so nothing is fast-forwarded after one (act_landing_test.py has the rest).
    Given a `run` (the bead's metadata), `p-1` was started from the board and has no ref: gh lists pull 7
    on its run's branch, and the git calls of its worktree's teardown reach the same runner."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, run: dict | None = None) -> None:
        from avlib import act, passkey, pulls, runs

        self.calls: list[tuple[Path, list[str]]] = []
        self.reads: list[int] = []
        self.pull = {
            "number": 7,
            "title": "Add <b>the</b> thing",
            "state": "OPEN",
            "isDraft": False,
            "mergeable": "MERGEABLE",
            "baseRefName": "main",
            "headRefOid": HEAD,
            "url": "https://github.com/o/r/pull/7",
        }
        bead = {"_type": "issue", "id": "p-1", **({"metadata": run} if run else {"external_ref": "gh-7"})}
        if run:
            listed = [{"number": 7, "state": "OPEN", "isDraft": False, "url": self.pull["url"], "title": "t", "headRefName": run["av_branch"]}]
            # contract: av/avlib/pulls.py, _gh(project) -> str | None: what `gh pr list` printed.
            monkeypatch.setattr(pulls, "_gh", lambda project: json.dumps(listed))
            # contract: av/avlib/runs.py, _run(cwd, argv, timeout) -> (exit status, what the call printed): its git calls.
            monkeypatch.setattr(runs, "_run", self.run)
            # The run record's bd calls.
            answer_writes(monkeypatch, lambda project, argv: self.run(project, argv, 0))
        # contract: av/avlib/tracker.py, read(project, *args) -> str | None: bd's output, here of `bd export`.
        # It answers nothing else, so the refresh a merge makes finds no tracker and asks gh for no list.
        answer_reads(monkeypatch, lambda project, *args: json.dumps(bead) + "\n" if args == ("export",) else None)
        # contract: av/avlib/pulls.py, _view(project, number) -> str | None: what `gh pr view` printed.
        monkeypatch.setattr(pulls, "_view", self.view)
        # contract: av/avlib/act/press.py, call(project, argv, timeout) -> (exit status, what the call printed).
        monkeypatch.setattr(act.press, "call", self.run)
        # contract: skills/shared/scripts/managed_merge.py, merge(project, pr, base, head, repo) -> Result:
        # the one gh merge call, answered by the same runner as act's own calls.
        monkeypatch.setattr(act.landing.managed_merge, "merge", self.managed_merge)
        # The owner's passkey is the fixtures' test key, registered for the passkey window's origin: what
        # each check of a passkey decides is passkey_test.py's and act_landing_test.py's.
        self.count = 0
        ticket = passkey.challenge("register")["publicKey"]["challenge"]
        assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""

    def managed_merge(self, project: Path, pr: str, base: str | None = None, head: str | None = None,
                      repo: str | None = None) -> SimpleNamespace:
        status, said = self.run(project, ["gh", "pr", "merge", pr, "--merge", "--match-head-commit", head or ""], 60)
        return SimpleNamespace(merged=status == 0, said=said.strip())

    def confirm(self, signed: str, answer: object = "owner", repo: str | None = None) -> dict:
        """What the panel's Confirm posts after its read of the pull, with `answer` handed to the passkey
        window's challenge first: the owner's assertion unless a test says otherwise (None hands nothing).
        `repo` is the key the one board names the project by, on the hub page's posts."""
        named = {"repo": repo} if repo else {}
        ticket = json.loads(page("POST", f"/p/{signed}/pull", {"bead": "p-1", **named}, own_host(signed))[2])["passkey"]["ticket"]
        if answer == "owner":
            from avlib import passkey

            self.count += 1
            answer = make_fixtures.assertion(ticket, origin=passkey.origin(), count=self.count)
        if answer is not None:
            assert window("POST", ticket, answer)[0] == 200
        return {**CONFIRM, "ticket": ticket, **named}

    def view(self, project: Path, number: int) -> str:
        self.reads.append(number)
        return json.dumps(self.pull)

    def run(self, project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        self.calls.append((project, argv))
        if argv[:3] == ["git", "worktree", "list"]:
            return 128, "fatal: not a git repository\n"
        return 0, "merged it\n" if argv[0] == "gh" else ""

    def merges(self) -> list[tuple[Path, list[str]]]:
        return [(project, argv) for project, argv in self.calls if argv[0] == "gh"]


CONFIRM = {"bead": "p-1", "number": 7}


def window(method: str, ticket: str, body: object = None, headers: dict | None = None) -> tuple[int, str | None, bytes]:
    """(status, content type, body) of a request the passkey window makes: under localhost on the shell
    port, from that origin, as a browser sends it; `headers` replaces one of those, None leaves it out."""
    host = f"localhost:{core.page_port()}"
    sent = {"Content-Type": "application/json", "Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin", **(headers or {})}
    return send(core.page_port(), method, f"/passkey/{ticket}", host, sent, body)


def carried(html: str) -> dict:
    """What a served page tells its client about requests, read where the client reads it: the
    data-av-kinds attribute of the tag that loads the client."""
    found: list[str] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            found.extend(value for name, value in attrs if tag == "script" and name == "data-av-kinds" and value)

    Tags().feed(html)
    [data] = found
    return json.loads(data)


# An app's address. Nothing listens there, and no test asks it anything: the API binds an app
# by the admission rule alone, and the probe is the command's.
APP = "http://127.0.0.1:5173"


def open_app(port: int, project: Path, url: str = APP, **session) -> dict:
    """An app page opened through the API for a project, as `av page <url>` opens one: what the API
    answers, the shell's URL and the signed id among it."""
    status, shown = call(port, "/api/show", {"url": url, "project": str(project), **session})
    assert status == 200, shown
    return json.loads(shown)


def show(servers: int, subject: Path, **session) -> dict:
    """What /api/show answers for the file `subject`: the page's signed id, its URL and the session bound."""
    status, shown = call(servers, "/api/show", {"path": str(subject), **session})
    assert status == 200
    return json.loads(shown)


def address(shown: dict) -> tuple[str, str]:
    return shown["id"], shown["url"]


def health() -> tuple[int, dict]:
    c = http.client.HTTPConnection(core.HOST, core.api_port(), timeout=5)
    c.request("GET", "/health", headers={"Authorization": f"Bearer {core.token()}"})
    r = c.getresponse()
    status, body = r.status, r.read()
    return status, json.loads(body)
