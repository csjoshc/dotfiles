import json
import os
import queue
import secrets
import socket
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "av"))

# A fixture imports the av module it uses; nothing is imported up here. Every test file in this directory
# loads this one, so an import here is a read by all of them (conftest_test.py).


@pytest.fixture(autouse=True)
def av_state(tmp_path, monkeypatch):
    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))


def neighbours() -> list[socket.socket]:
    """Sockets bound to three free loopback ports in a row, in port order. The ports are below the ones
    the system gives to outgoing connections (49152 and up on macOS, 32768 and up on Linux). macOS gives
    those out in rising order, so a port it picked has neighbours that are next in line: released for a
    listener to bind, one goes to whichever process connects first, and the listener finds it taken."""
    from avlib import core

    while True:
        first = 20000 + secrets.randbelow(12000)
        held: list[socket.socket] = []
        try:
            for port in (first, first + 1, first + 2):
                held.append(socket.socket())
                held[-1].bind((core.HOST, port))
            return held
        except OSError:  # one of the three is taken
            for taken in held:
                taken.close()


@pytest.fixture(scope="session")
def web_dist(tmp_path_factory):
    """The directory of the built board client the tests' servers serve: `AV_WEB_DIST` when the caller
    set it — the gate hands one build to every run — else one `runtime.py --build-web` into a temporary
    directory, on the HOME the runtime installed into (a test's HOME is a fresh directory)."""
    import pwd
    import subprocess

    given = os.environ.get("AV_WEB_DIST")
    if given:
        return Path(given)
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if not (home / ".local/share/av/web/node_modules/vite").is_dir():
        pytest.skip("missing: the board client's packages (dt up av-runtime)")
    dist = tmp_path_factory.mktemp("web") / "dist"
    runtime = Path(__file__).resolve().parents[2] / "av" / "runtime.py"
    build = subprocess.run(
        [sys.executable, "-B", str(runtime), "--build-web", str(dist)],
        env={**os.environ, "HOME": str(home)},
        capture_output=True,
        text=True,
        timeout=150,
    )
    assert build.returncode == 0, build.stderr
    return dist


@contextmanager
def _hold_ports(monkeypatch):
    """The API, shell and content ports of a server the test starts: the three sockets that hold them, in that
    order, with AV_PORT naming the first. A held port cannot go to another process; close its socket when the
    listener is about to bind there."""
    held = neighbours()
    monkeypatch.setenv("AV_PORT", str(held[0].getsockname()[1]))
    yield held
    for kept in held:
        kept.close()


@pytest.fixture()
def held_ports(monkeypatch):
    with _hold_ports(monkeypatch) as kept:
        yield kept

# A connection a listener took, with the thread answering it. The handler threads are daemons that
# server_close() does not join: one left reading after its test raised when its client went, and the
# traceback landed in the capture of a later test on the worker (conftest_test.py).
Answering = list[tuple[socket.socket, threading.Thread]]
# The page and queue of each event stream a handler of the listeners subscribed.
Streams = list[tuple[str, queue.Queue]]


def _kept(httpd, answering: Answering):
    """httpd, keeping each connection it takes and its thread in `answering`."""

    def process_request(request, address):  # ThreadingMixIn.process_request, keeping the pair
        thread = threading.Thread(target=httpd.process_request_thread, args=(request, address), daemon=True)
        answering.append((request, thread))
        thread.start()

    httpd.process_request = process_request
    return httpd


def _streams(monkeypatch, answering: Answering) -> Streams:
    """The event streams the listeners' handlers open from now on. A test's own subscriber, or one of
    the streams a test has already cut and dropped from deliver.SUBSCRIBERS, is told from them by thread."""
    from avlib import deliver

    opened: Streams = []
    real = deliver.subscribe

    def subscribe(signed: str):
        stream = real(signed)
        if any(thread is threading.current_thread() for _, thread in answering):
            opened.append((signed, stream))
        return stream

    monkeypatch.setattr(deliver, "subscribe", subscribe)
    return opened


def _ended(answering: Answering, streams: Streams) -> None:
    """Ends what the stopped listeners still answer, as a server that leaves ends it, and joins it here, so
    what a handler prints on its way out lands in this test: a connection reads as the client gone, and an
    event stream is dropped and woken, as publish() drops one whose queue is full. A route still waiting on
    something else (a passkey's long poll) is not woken, and is left after a second."""
    from avlib import deliver

    for request, _ in answering:
        try:
            request.shutdown(socket.SHUT_RDWR)
        except OSError:  # closed by its handler, or by the client
            pass
    for signed, stream in streams:
        deliver.unsubscribe(signed, stream)
        try:
            stream.put_nowait(("ping", {}))
        except queue.Full:  # it has something to wake on already
            pass
    streams.clear()
    until = time.monotonic() + 1
    for _, thread in answering:
        thread.join(timeout=max(0.0, until - time.monotonic()))
    answering.clear()


@contextmanager
def _listen(held_ports, monkeypatch):
    """(start, stop) for the server's three listeners in this process, on the held ports. Stopping and
    starting them again is a restart: the state directory stays."""
    from avlib import server

    running: list = []
    answering: Answering = []
    streams = _streams(monkeypatch, answering)

    def start():
        for held in held_ports:
            held.close()
        running.extend(_kept(httpd, answering) for httpd in server.listen())
        # shutdown() waits for the loop's next poll, and stop() shuts the three down one after another.
        for httpd in running:
            threading.Thread(target=httpd.serve_forever, args=(0.002,), daemon=True).start()

    def stop():
        for httpd in running:
            httpd.shutdown()
        _ended(answering, streams)
        for httpd in running:
            # What a handler that outlived its listeners raises (the write of a long poll's answer to a
            # closed connection) has no test left to fail: it would land in a later one's.
            httpd.handle_error = lambda request, address: None
            httpd.server_close()
        running.clear()

    try:
        yield start, stop
    finally:
        stop()


@pytest.fixture()
def listeners(held_ports, monkeypatch):
    with _listen(held_ports, monkeypatch) as pair:
        yield pair


@pytest.fixture(scope="module")
def module_listeners():
    with pytest.MonkeyPatch.context() as patch, _hold_ports(patch) as kept, _listen(kept, patch) as pair:
        yield pair


@pytest.fixture()
def servers(listeners):
    """The three listeners, answering: the API port."""
    from avlib import core

    start, _ = listeners
    start()
    return core.api_port()


@pytest.fixture()
def short_dir():
    """A unix socket path caps at 104 bytes on macOS; pytest's tmp_path and its HOME are longer."""
    with tempfile.TemporaryDirectory(prefix="av-", dir="/tmp") as path:
        yield Path(path)


@pytest.fixture()
def inbox(tmp_path, short_dir):
    """A Claude session whose inbox socket the test listens on: (the session as /api/show takes it,
    the messages received so far)."""
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(short_dir / "inbox.sock"))
    listener.listen()
    listener.setblocking(False)
    config = tmp_path / "claude"
    (config / "sessions").mkdir(parents=True)
    (config / "sessions" / f"{os.getpid()}.json").write_text(
        json.dumps({"sessionId": "inbox-1", "messagingSocketPath": str(short_dir / "inbox.sock")})
    )

    def received():
        # A post is connect, one line, close, all done before the server answers the page: whatever
        # was posted is already queued here.
        texts: list[str] = []
        while True:
            try:
                conn, _ = listener.accept()
            except BlockingIOError:
                return texts
            conn.settimeout(5)  # an accepted socket inherits the listener's non-blocking mode on macOS
            with conn, conn.makefile() as lines:
                texts += [json.loads(line)["message"]["content"] for line in lines]

    yield {"harness": "claude", "session_id": "inbox-1", "config_dir": str(config)}, received
    listener.close()


AV = Path(__file__).resolve().parents[2] / "av/av.py"


@pytest.fixture()
def av_server(tmp_path, held_ports):
    """An av server started for this test on its own ports and state directory: restart() stops it and
    starts it again on the same state and ports, and stop() and start() do each half alone."""
    import subprocess
    import sys
    from types import SimpleNamespace

    from avlib import core
    from browser_support import wait_for

    import av

    core.token()  # written before the server starts, so both read the same one
    output = tmp_path / "server.log"
    running = []

    def start():
        for held in held_ports:
            held.close()  # the server's three ports, kept from other processes until it is about to bind them
        with output.open("a") as log:
            proc = subprocess.Popen(
                [sys.executable, str(AV), "server", "run"], stdin=subprocess.DEVNULL, stdout=log, stderr=log
            )
        running.append(proc)

        def answering():
            assert proc.poll() is None, f"the av server stopped: {output.read_text()}"
            return av.healthy()

        wait_for(answering, "the av server to answer")

    def stop():
        for proc in running:
            proc.terminate()
            proc.wait(timeout=10)
        running.clear()

    def restart():
        stop()
        start()

    try:
        start()
        yield SimpleNamespace(restart=restart, stop=stop, start=start)
    finally:
        stop()


@pytest.fixture()
def show(av_server):
    """Binds a file on the server started for this test and returns its page URL."""
    from browser_support import api_show

    return lambda path, **session: api_show(path=str(path), **session)


@pytest.fixture()
def page(short_dir):
    """Runs one agent-browser command in this test's own session and returns its data."""
    import json
    import os
    import subprocess
    import uuid

    from browser_support import AGENT_BROWSER, chrome

    assert AGENT_BROWSER
    session = f"av-{uuid.uuid4().hex[:12]}"
    # No AGENT_BROWSER_* setting of the caller (a profile, a browser to attach to) reaches the test.
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_BROWSER_")}
    env["AGENT_BROWSER_SOCKET_DIR"] = str(short_dir)
    if found := chrome():
        env["AGENT_BROWSER_EXECUTABLE_PATH"] = str(found)

    def run(*args):
        return subprocess.run(
            [AGENT_BROWSER, "--session", session, "--json", *args], capture_output=True, text=True, env=env, timeout=90
        )

    def command(*args):
        done = run(*args)
        assert done.returncode == 0, f"agent-browser {' '.join(args)}: {done.stdout}{done.stderr}"
        return json.loads(done.stdout)["data"]

    launched = run("open", "about:blank")
    try:
        if "Auto-launch failed" in launched.stdout:
            pytest.skip(f"missing: a Chrome agent-browser can drive ({json.loads(launched.stdout)['error']})")
        assert launched.returncode == 0, f"agent-browser open: {launched.stdout}{launched.stderr}"
        yield command
    finally:
        closed = run("close")
        assert closed.returncode == 0, f"agent-browser close: {closed.stdout}{closed.stderr}"


@pytest.fixture()
def opened(show, page, tmp_path):
    """opened(*blocks) writes an HTML page of those blocks as site/report.html, opens it, turns comment mode
    on, and returns the file."""
    from browser_support import comment_mode, html_page

    def write_and_open(*blocks):
        site = tmp_path / "site"
        site.mkdir()
        (site / "report.html").write_text(html_page(*blocks))
        page("open", show(site / "report.html"))
        comment_mode(page)
        return site / "report.html"

    return write_and_open


@pytest.fixture()
def bd(tmp_path, monkeypatch):
    """A stub `bd` first on PATH; ask for it before the fixture that starts the server. Its `calls()` are the
    writes that reached it, as (directory, arguments), and `refuse(words)` has it refuse from then on."""
    from types import SimpleNamespace

    from browser_support import BD

    bin = tmp_path / "bin"
    bin.mkdir()
    (bin / "bd").write_text(BD)
    (bin / "bd").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin}{os.pathsep}{os.environ['PATH']}")

    def calls() -> list[tuple[str, str]]:
        log = bin / "calls"
        return [tuple(line.split("|", 1)) for line in log.read_text().splitlines()] if log.exists() else []

    return SimpleNamespace(calls=calls, refuse=(bin / "refuses").write_text)


@pytest.fixture()
def gh(bd, tmp_path):
    """Stubs of `gh` and `git` first on PATH, beside the stub `bd`; ask for it before the fixture that starts
    the server. `calls()` is every call that reached the stub gh, as (directory, arguments); `merges()` the
    merge calls among them, `git()` the calls of the stub git, and `draft()` makes every pull a draft.
    `owner()` registers the owner's passkey, the fixtures' test key, in the server's state directory: until
    then none is registered."""
    import shutil
    from types import SimpleNamespace

    from avlib import passkey
    from browser_support import GH, GIT, make_fixtures

    bin = tmp_path / "bin"
    real_git = shutil.which("git")
    assert real_git
    stubs = {"gh": GH, "git": GIT % real_git}
    for name, script in stubs.items():
        (bin / name).write_text(script)
        (bin / name).chmod(0o755)
    # The server finds these two and no other: a test that would reach the real gh fails here.
    assert [shutil.which(name) for name in stubs] == [str(bin / name) for name in stubs]

    def calls(log="gh-calls") -> list[tuple[str, str]]:
        return [tuple(line.split("|", 1)) for line in (bin / log).read_text().splitlines()] if (bin / log).exists() else []

    def owner() -> None:
        ticket = passkey.challenge("register")["publicKey"]["challenge"]
        assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""

    return SimpleNamespace(
        calls=calls,
        merges=lambda: [(where, args) for where, args in calls() if not args.startswith("pr view ")],
        git=lambda: calls("git-calls"),
        draft=(bin / "draft").touch,
        owner=owner,
    )


@pytest.fixture()
def surfaces(monkeypatch, tmp_path):
    """Run `av doc` / `av page` beside plan.md and report.html, with every outside effect recorded: (run, record)."""
    from typing import Any

    from cli_support import PAGE_URL, record_browser

    import av

    record: dict[str, Any] = {"started": [], "bound": [], "browser": []}
    monkeypatch.setattr(av, "ensure", lambda: record["started"].append("server"))
    # An exec would replace the test process, and the pure guard in conftest.py does not see one.
    monkeypatch.setattr(av.os, "execvp", lambda program, argv: pytest.fail(f"exec of {program}"))

    def show(path, agent):
        record["bound"].append(str(path))
        return {"url": PAGE_URL, "id": "abc.def", "agent": None}

    monkeypatch.setattr(av, "show", show)
    record_browser(monkeypatch, record["browser"])
    (tmp_path / "plan.md").write_text("# plan\n")
    (tmp_path / "report.html").write_text("<h1>report</h1>")
    monkeypatch.chdir(tmp_path)

    def cli(*argv):
        monkeypatch.setattr("sys.argv", ["av", *argv])
        av.main()

    return cli, record, tmp_path
