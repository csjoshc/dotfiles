"""`av page <url>` and `av message respond|pending <url>`: the real command, run in this process against
the three listeners and a fixture app, all of them loopback sockets. Only the browser and the process
table are replaced. Not pure: the command asks git for the project."""

import http.client
import json
import os
import socket
import subprocess
import threading
import time
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

import fixture_upstream
import pytest
from avlib import core, proxy, registry, subjects, threads, transport
from fixture_upstream import Answer

import av

HTML = ("Content-Type", "text/html; charset=utf-8")
PAGE = b"<!doctype html>\n<html><head><title>shop</title></head><body><h1>Shop</h1></body></html>\n"


@pytest.fixture()
def upstream():
    """A running app whose first page is HTML."""
    with fixture_upstream.Upstream() as app:
        app.answers["/"] = Answer(headers=[HTML], body=PAGE)
        yield app


class Cli:
    """`av`, run from a directory as a user at a shell runs it. `opened` is each URL it handed the browser."""

    def __init__(self, home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
        self.home, self.monkeypatch, self.capsys = home, monkeypatch, capsys
        self.opened: list[str] = []
        monkeypatch.setattr(av, "open_url", self.open_url)  # the real one runs macOS `open`
        monkeypatch.setattr(av.core, "remote_host", lambda: None)  # local machine, whatever host runs the suite
        monkeypatch.setattr(av, "harness_process", lambda: None)  # the real one runs ps
        # git looks no higher than the test's own directory, wherever the runner put it: a ceiling is
        # a directory git does not go up into.
        monkeypatch.setenv("GIT_CEILING_DIRECTORIES", os.path.realpath(home.parent))

    def open_url(self, url: str) -> bool:
        self.opened.append(url)
        return True

    def __call__(self, *argv: str, cwd: Path | None = None) -> tuple[int | str | None, str, str]:
        """Run `av <argv>` in `cwd`: (exit status, stdout, stderr)."""
        self.monkeypatch.chdir(cwd or self.home)
        self.monkeypatch.setattr("sys.argv", ["av", *argv])
        status: int | str | None = 0
        try:
            av.main()
        except SystemExit as stopped:
            status = stopped.code
        shown = self.capsys.readouterr()
        return status, shown.out, shown.err

    def page(self, url: str, cwd: Path | None = None) -> str:
        """`av page <url>` for an app it opens with comments: the shell's URL, which is all it prints."""
        status, out, err = self("page", url, cwd=cwd)
        assert (status, err) == (0, ""), err
        [printed] = out.splitlines()
        assert self.opened[-1] == printed
        return printed


@pytest.fixture()
def cli(servers, monkeypatch, capsys, tmp_path):
    return Cli(tmp_path, monkeypatch, capsys)


def apps() -> list[subjects.App]:
    """The app of each app page the registry holds, in the order the pages were opened."""
    return [app for app in map(subjects.read, registry.load_pages().values()) if isinstance(app, subjects.App)]


def thread_of(project: Path, port: int) -> str:
    """What the thread a project has for the app on a port is kept under: the project's directory and
    the app's one spelling, whichever spelling opened it."""
    return subjects.spell(subjects.App(os.path.realpath(project), f"http://localhost:{port}"))


def journal_of(project: Path, port: int) -> Path:
    return threads.journal_path(thread_of(project, port))


def shell_get(shell_url: str) -> tuple[int, str]:
    """(status, body) of a browser's GET for a shell URL: sent to 127.0.0.1 under the URL's own host."""
    url = urllib.parse.urlsplit(shell_url)
    c = http.client.HTTPConnection(core.HOST, url.port, timeout=5)
    c.request("GET", f"{url.path}?{url.query}", headers={"Host": url.netloc})
    answer = c.getresponse()
    return answer.status, answer.read().decode()


def file_in(shell_url: str, text: str) -> str:
    """File one chat request as the shell at a URL `av page` printed does: the request's id."""
    url = urllib.parse.urlsplit(shell_url)
    headers = {
        "Host": url.netloc,
        "Content-Type": "application/json",
        "Origin": f"http://{url.netloc}",
        "Sec-Fetch-Site": "same-origin",
    }
    c = http.client.HTTPConnection(core.HOST, url.port, timeout=5)
    c.request("POST", f"{url.path}request", json.dumps({"kind": "chat", "text": text}), headers)
    answer = c.getresponse()
    body = answer.read()
    assert answer.status == 200, body
    return json.loads(body)["request"]["id"]


def frame_address(html: str) -> str:
    """Where a shell page loads its one frame from."""
    found: list[str] = []

    class Frames(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag == "iframe":
                found.append(dict(attrs)["data-src"])

    Frames().feed(html)
    [address] = found
    return address


def without_comments(cli: Cli, url: str, why: str) -> None:
    """`av page <url>` for a URL it opens as it did before there were app pages, saying why in one line."""
    before = len(cli.opened)
    status, out, err = cli("page", url)
    assert (status, out) == (0, f"{url}\n"), url
    assert cli.opened[before:] == [url]
    [line] = err.splitlines()
    said = f"av: {url} opens without comments: "
    assert line.startswith(said) and why in line.removeprefix(said), line


def test_av_page_opens_a_loopback_app_and_binds_it_to_the_project(cli, upstream, tmp_path):
    upstream.answers["/settings"] = Answer(headers=[HTML], body=PAGE)
    printed = urllib.parse.urlsplit(cli.page(f"{upstream.origin}/settings?tab=2"))
    [(page_id, row)] = registry.load_pages().items()
    signed = printed.path.removeprefix("/p/").removesuffix("/")
    assert printed.path == f"/p/{signed}/" and core.verify(signed) == page_id
    assert (printed.scheme, printed.netloc) == ("http", f"{page_id}.localhost:{core.page_port()}")
    assert subjects.read(row) == subjects.App(os.path.realpath(tmp_path), upstream.origin)
    # The app was asked once, for the page that was named.
    assert [(asked.method, asked.target) for asked in upstream.requests] == [("GET", "/settings?tab=2")]
    # At the printed URL is the app's shell, and its frame is the app where it was opened.
    status, shell = shell_get(printed.geturl())
    frame = urllib.parse.urlsplit(frame_address(shell))
    assert (status, frame.netloc) == (200, f"{page_id}.localhost:{core.content_port()}")
    assert (frame.path, frame.query) == ("/settings", "tab=2")
    in_frame = http.client.HTTPConnection(core.HOST, core.content_port(), timeout=5)
    in_frame.request("GET", "/settings?tab=2", headers={"Host": frame.netloc})
    answer = in_frame.getresponse()
    assert answer.status == 200 and b"<h1>Shop</h1>" in answer.read()


def test_no_chat_hides_the_panel_and_keeps_where_the_frame_opens(cli, upstream):
    upstream.answers["/settings"] = Answer(headers=[HTML], body=PAGE)
    shells = []
    for flags in ((), ("--no-chat",)):
        status, out, _ = cli("page", f"{upstream.origin}/settings?tab=2#billing", *flags)
        answered, shell = shell_get(out.strip())
        assert (status, answered) == (0, 200), flags
        frame = urllib.parse.urlsplit(frame_address(shell))
        assert (frame.path, frame.query, frame.fragment) == ("/settings", "tab=2", "billing"), flags
        shells.append(shell)
    assert ['<aside id="av-panel" class="av-hidden">' in shell for shell in shells] == [False, True]



def test_a_url_that_is_not_an_allowed_upstream_opens_without_comments(cli, upstream):
    # A command that opened no app at all would pass the rest of this test, so it opens one first.
    cli.page(upstream.origin)
    registered, asked = registry.load_pages(), upstream.accepted()
    assert len(registered) == 1
    not_allowed = {
        "https": f"https://127.0.0.1:{upstream.port}/",
        "a public host": "http://example.com/",
        "a name that only looks loopback": f"http://127.0.0.1.example.com:{upstream.port}/",
        "av's own shell port": f"http://127.0.0.1:{core.page_port()}/",
        "av's own API port, by another name": f"http://localhost:{core.api_port()}/health",
    }
    for url in not_allowed.values():
        without_comments(cli, url, "localhost, 127.x.x.x or [::1]")
    assert registry.load_pages() == registered
    # The rule reads the URL and contacts nothing: not the app whose port two of these name.
    assert upstream.accepted() == asked



def test_a_loopback_url_that_does_not_answer_with_html_opens_without_comments(cli, upstream):
    upstream.answers["/api/items"] = Answer(headers=[("Content-Type", "application/json")], body=b"[]")
    upstream.answers["/logo.svg"] = Answer(headers=[("Content-Type", "image/svg+xml")], body=b"<svg/>")
    upstream.answers["/marked"] = Answer(headers=[HTML, (proxy.MARKER, "1")], body=PAGE)
    for path, why in (("/api/items", "not HTML"), ("/logo.svg", "not HTML"), ("/marked", "av itself")):
        without_comments(cli, f"{upstream.origin}{path}", why)
    assert [asked.target for asked in upstream.requests] == ["/api/items", "/logo.svg", "/marked"]
    assert registry.load_pages() == {}
    # The same app's HTML page opens with comments: it was the answers that were refused.
    cli.page(upstream.origin)
    assert len(registry.load_pages()) == 1



def test_a_loopback_url_that_redirects_to_another_origin_opens_without_comments(cli, upstream):
    with fixture_upstream.Upstream() as other:
        other.answers["/"] = Answer(headers=[HTML], body=PAGE)
        upstream.answers["/out"] = Answer(302, [("Location", f"{other.origin}/")])
        upstream.answers["/login"] = Answer(307, [("Location", "/sso")])
        upstream.answers["/sso"] = Answer(303, [("Location", "https://example.com/authorize")])
        for path in ("/out", "/login"):
            without_comments(cli, f"{upstream.origin}{path}", "redirects to another origin")
        # A redirect that leaves the app is not followed: the other service was never asked.
        assert other.accepted() == 0
    assert [asked.target for asked in upstream.requests] == ["/out", "/login", "/sso"]
    assert registry.load_pages() == {}



@pytest.mark.slow  # the silent app is waited on for the shortened probe
def test_a_loopback_url_that_does_not_answer_in_time_opens_without_comments(cli, monkeypatch):
    monkeypatch.setattr(transport, "PROBE", 0.2)
    unused = socket.socket()
    unused.bind((core.HOST, 0))
    nothing_listens = unused.getsockname()[1]
    unused.close()
    silent = socket.create_server((core.HOST, 0))
    over = threading.Event()

    def accept_and_say_nothing():
        try:
            accepted, _ = silent.accept()
        except OSError:  # the test ended before anything connected
            return
        over.wait(30)  # set at the end of the test; the limit only ends this thread when the test failed first
        accepted.close()

    threading.Thread(target=accept_and_say_nothing, daemon=True).start()
    try:
        not_answering = ((nothing_listens, "not answering"), (silent.getsockname()[1], f"within {transport.PROBE:g} seconds"))
        for port, why in not_answering:
            began = time.monotonic()
            without_comments(cli, f"http://127.0.0.1:{port}/", why)
            assert time.monotonic() - began < 5, why
    finally:
        over.set()
        silent.close()
    assert registry.load_pages() == {}



def test_a_redirect_within_the_origin_is_followed_to_its_html_page(cli, upstream, tmp_path):
    upstream.answers["/"] = Answer(302, [("Location", "/login?next=%2F")])
    # The app names itself by another spelling of its host, as a dev server does.
    upstream.answers["/login"] = Answer(303, [("Location", f"http://localhost:{upstream.port}/welcome")])
    upstream.answers["/welcome"] = Answer(headers=[HTML], body=PAGE)
    printed = urllib.parse.urlsplit(cli.page(upstream.origin))
    assert [asked.target for asked in upstream.requests] == ["/", "/login?next=%2F", "/welcome"]
    assert apps() == [subjects.App(os.path.realpath(tmp_path), upstream.origin)]
    [page_id] = registry.load_pages()
    assert printed.netloc == f"{page_id}.localhost:{core.page_port()}"



def test_the_project_is_the_git_top_level_or_else_the_directory(cli, upstream, tmp_path):
    checkout, plain = tmp_path / "checkout", tmp_path / "plain"
    below = checkout / "web" / "src"
    for directory in (below, plain):
        directory.mkdir(parents=True)
    # boundary reason: a real git repository is the test's subject
    made = subprocess.run(["git", "init", "-q", str(checkout)], capture_output=True, text=True, timeout=30)
    assert made.returncode == 0, made.stderr
    at_the_top, _, outside = (cli.page(upstream.origin, cwd=cwd) for cwd in (checkout, below, plain))
    assert [app.project for app in apps()] == [os.path.realpath(d) for d in (checkout, checkout, plain)]
    # One thread from the top level and from below it: what is filed on the first page, the command lists
    # from the directory below. The directory outside has a thread of its own.
    filed = file_in(at_the_top, "seen from the top level")
    status, out, _ = cli("message", "pending", upstream.origin, cwd=below)
    assert status == 0 and [json.loads(line)["id"] for line in out.splitlines()] == [filed]
    assert cli("message", "pending", upstream.origin, cwd=plain) == (0, "", "")
    file_in(outside, "seen from outside")
    _, out, _ = cli("message", "pending", upstream.origin, cwd=below)
    assert [json.loads(line)["id"] for line in out.splitlines()] == [filed]



def test_respond_by_url_records_the_phase_on_the_projects_app_thread(cli, upstream, tmp_path):
    filed = file_in(cli.page(upstream.origin), "the button is cut off")
    said = ("--text", "fixed in the stylesheet")
    assert cli("message", "respond", upstream.origin, "done", filed, *said) == (0, "", "")
    [request] = threads.Thread(thread_of(tmp_path, upstream.port)).requests.values()
    assert (request.id, request.status) == (filed, "done")
    assert [(phase["phase"], phase["text"]) for phase in request.phases] == [("done", "fixed in the stylesheet")]



def test_pending_by_url_lists_the_unfinished_requests_of_the_projects_app_thread(cli, upstream):
    shell = cli.page(upstream.origin)
    finished, unfinished = file_in(shell, "done already"), file_in(shell, "still to do")
    assert cli("message", "respond", upstream.origin, "done", finished) == (0, "", "")
    status, out, err = cli("message", "pending", upstream.origin)
    assert (status, err) == (0, "")
    [line] = out.splitlines()
    assert json.loads(line) == {"id": unfinished, "kind": "chat", "status": "held", "text": "still to do", "args": {}}



def test_a_url_with_no_thread_in_this_project_fails_and_lists_the_threads_of_its_origin(cli, upstream, tmp_path):
    shop, blog, neither = (tmp_path / name for name in ("shop", "my blog", "neither"))
    for directory in (shop, blog, neither):
        directory.mkdir()
    filed = [file_in(cli.page(upstream.origin, cwd=project), f"about {project.name}") for project in (shop, blog)]
    journals = [journal_of(project, upstream.port) for project in (shop, blog)]
    written = [journal.read_bytes() for journal in journals]
    assert all(written), "each project's request is in its own journal"
    for argv in (("respond", upstream.origin, "done", *filed), ("pending", upstream.origin)):
        status, out, err = cli("message", *argv, cwd=neither)
        assert status not in (0, None) and out == "", argv
        assert err.startswith("av: no thread for "), err
        assert [line.strip() for line in err.splitlines()[1:]] == sorted(os.path.realpath(p) for p in (shop, blog))
    assert [journal.read_bytes() for journal in journals] == written
    assert sorted(journals[0].parent.iterdir()) == sorted(journals), "no thread was made for the directory either"
    # An origin no project has opened: nothing listens there, and nothing is asked of it.
    for argv in (("respond", "http://localhost:5173", "done", filed[0]), ("pending", "http://localhost:5173")):
        status, out, err = cli("message", *argv, cwd=shop)
        assert status not in (0, None) and out == "", argv
        [line] = err.splitlines()
        assert line.startswith("av: no thread for http://localhost:5173 in any project"), line
    assert [journal.read_bytes() for journal in journals] == written



def test_the_loopback_spellings_of_one_origin_name_one_thread(cli, upstream, tmp_path):
    port = upstream.port
    as_an_address, by_name = cli.page(f"http://127.0.0.1:{port}"), cli.page(f"http://localhost:{port}/")
    # Two pages, each with the address it was opened under, where its frame host connects.
    assert [app.origin for app in apps()] == [f"http://127.0.0.1:{port}", f"http://localhost:{port}"]
    filed = [file_in(as_an_address, "filed under 127.0.0.1"), file_in(by_name, "filed under localhost")]
    # Nothing listens on [::1]: naming a thread asks nothing of its app.
    status, out, err = cli("message", "pending", f"http://[::1]:{port}")
    assert (status, err) == (0, "")
    assert [json.loads(line)["id"] for line in out.splitlines()] == filed
    assert sorted(journal_of(tmp_path, port).parent.iterdir()) == [journal_of(tmp_path, port)]

