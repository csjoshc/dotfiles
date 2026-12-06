"""The fixtures every browser test of a doc's editing shares.

The `show` fixture and the agent-browser page driver (`page`) are the ones of
`tests/av/conftest.py`, and the plain helpers come from `tests/av/browser_support.py`:
`tests/av/browser/` drives Playwright with fixtures of its own. The server is this folder's own:
`av_server` here shadows the per-test one of `tests/av/conftest.py` with the one server every test
of the folder shares (`doc_edit_server` below, modelled on the riddle folder's `riddle_server`).
Four fixtures are added:

- `doc`: the path of `plan.md` under the test's `tmp_path`, its page open in the test's browser.
  Its text is front matter on lines 1 to 3, a heading on line 4, a paragraph on lines 6 and 7 and
  a paragraph on line 9. It answers once the server's watcher follows the file, so no write a test
  then makes is missed.
- `agent_writes(text)`: writes `text`, as UTF-8 bytes, to the doc's file from outside the page, as
  an agent writes it, and answers the revision of the bytes it wrote.
- `on_disk()`: answers the bytes the doc's file holds now.
- `wait_for_rev(rev=None)`: waits, through `wait_for`, until the doc's root carries `rev` in
  `data-rev`; with no `rev`, the revision of the bytes on disk. It answers that revision.

A revision is the SHA-256 of the file's bytes, in hex. A browser test waits for the page by the
revision the page shows, never on a sleep. A test that needs another text writes it with
`agent_writes` and waits with `wait_for_rev`, or writes a file of its own under `tmp_path` and
opens it with `show` and `page`.
"""

import hashlib
import json
import os
import secrets
import socket
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from browser_support import until

# The text of the doc on disk: the file of the comments-on-a-doc tests, so a test points at a
# block on lines 6 and 7 or one on line 9 without writing a file of its own.
TEXT = (
    "---\ntitle: plan\n---\n# Plan\n\nShip the `alpha` step first,\nthen the rest.\n\nThen review the **beta** step.\n"
)


def _rev(path: Path) -> str:
    """The revision of the bytes `path` holds now."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


AV = Path(__file__).resolve().parents[3] / "av" / "av.py"


@contextmanager
def _env(**named):
    """The test process's environment as it was, with `named` set for what runs inside."""
    saved = {key: os.environ.get(key) for key in named}
    os.environ.update({key: str(value) for key, value in named.items()})
    try:
        yield
    finally:
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


@pytest.fixture(scope="session")
def doc_edit_home(tmp_path_factory):
    """The state directory and the three ports in a row of the one server this folder's browser tests share."""
    from avlib import core

    state = tmp_path_factory.mktemp("doc-edit-server")
    while True:
        first = 20000 + secrets.randbelow(12000)
        held: list[socket.socket] = []
        try:
            for port in (first, first + 1, first + 2):
                held.append(socket.socket())
                held[-1].bind((core.HOST, port))
        except OSError:  # one of the three is taken
            for taken in held:
                taken.close()
            continue
        return SimpleNamespace(state=state, held=held, port=first, log=state / "server.log")


@pytest.fixture(scope="session")
def doc_edit_server(doc_edit_home):
    """One av server for every browser test of this folder: starting one is about 1.7s, and each test paid it.
    Each test binds its own doc and page, but the state directory is the folder's, so a test must not assume
    it starts empty. `restart()` keeps that state, as the per-test fixture's restart does, and `ensure()`
    brings the server back when an earlier test left it stopped (`ui_restart_test.py` stops it mid-test)."""
    import subprocess
    import sys

    import runtime
    from avlib import core
    from browser_support import wait_for

    import av

    running: list = []

    def answering():
        assert running and running[-1].poll() is None, f"the av server stopped: {doc_edit_home.log.read_text()}"
        return av.healthy()

    def start():
        # Env built per start: a test that points AV_WEB_DIST at another build and restarts must be served
        # it. No `web_dist` fixture is depended on: a doc page asks for nothing under /web/ (the header of
        # ui_keyboard_test.py), so no build is bought for these tests; `runtime.web_dist()` still answers
        # the caller's AV_WEB_DIST when the gate hands one build to the run.
        env = {
            **os.environ,
            "AV_STATE": str(doc_edit_home.state),
            "AV_PORT": str(doc_edit_home.port),
            "AV_WEB_DIST": os.environ.get("AV_WEB_DIST") or str(runtime.web_dist()),
        }
        for held in doc_edit_home.held:
            held.close()  # the server's three ports, kept from other processes until it is about to bind them
        doc_edit_home.held.clear()
        with doc_edit_home.log.open("a") as log:
            running.append(
                subprocess.Popen(
                    [sys.executable, str(AV), "server", "run"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env
                )
            )
        with _env(AV_STATE=doc_edit_home.state, AV_PORT=doc_edit_home.port):
            wait_for(answering, "the av server to answer")

    def stop():
        for proc in running:
            proc.terminate()
            proc.wait(timeout=10)
        running.clear()

    def restart():
        stop()
        start()

    def ensure():
        """The server answering, started again if it is not: a mid-test stop must not poison later tests."""
        with _env(AV_STATE=doc_edit_home.state, AV_PORT=doc_edit_home.port):
            up = (
                bool(running)
                and running[-1].poll() is None
                and wait_for(av.healthy, "the av server to answer", seconds=3, fail=False)
            )
        if not up:
            stop()
            start()

    with _env(AV_STATE=doc_edit_home.state, AV_PORT=doc_edit_home.port):
        core.token()  # written before the server starts, so both read the same one
    start()
    try:
        yield SimpleNamespace(restart=restart, stop=stop, start=start, ensure=ensure)
    finally:
        stop()


@pytest.fixture()
def av_server(doc_edit_server, doc_edit_home, monkeypatch):
    """The folder's one server, for this test: point this process at its state and ports (as the per-test
    fixture's `av_state` and `held_ports` did), and bring it back if an earlier test stopped it. The
    `show` fixture of `tests/av/conftest.py` asks for `av_server` by this name, so it (and `doc` below)
    needs no change to reach the shared server."""
    monkeypatch.setenv("AV_STATE", str(doc_edit_home.state))
    monkeypatch.setenv("AV_PORT", str(doc_edit_home.port))
    doc_edit_server.ensure()
    return doc_edit_server


@pytest.fixture()
def doc(show, page, tmp_path):
    """The doc's path, its page open in the browser. It answers once the watcher follows the file:
    the watcher takes the first modification time it sees as its start, up to a second after the
    page is registered, and a change of the file's time alone then sends one `doc` event, which
    the shell draws and tells of as `av:doc`. A write made after this fixture answers is never
    missed."""
    path = tmp_path / "plan.md"
    path.write_text(TEXT)
    page("open", show(path))
    # The page carries `data-rev` from its load, so only a draw tells that the watcher has started.
    page(
        "eval",
        """(() => {
      window.docFollowed = false
      document.addEventListener("av:doc", () => { window.docFollowed = true }, { once: true })
      return true
    })()""",
    )

    # One more mtime per look: no event is sent until the watcher's first pass has seen the file.
    stop = threading.Event()

    def touch():
        os.utime(path, None)
        while not stop.wait(0.2):
            os.utime(path, None)

    touching = threading.Thread(target=touch, daemon=True)
    touching.start()
    try:
        until(page, "window.docFollowed === true", "the shell to tell of its first draw of the doc", seconds=30)
    finally:
        stop.set()
        touching.join()
    return path


@pytest.fixture()
def agent_writes(doc):
    """`agent_writes(text)` writes `text`, as UTF-8 bytes, to the doc's file and answers the
    revision of the bytes it wrote."""

    def write(text):
        doc.write_bytes(text.encode())
        return _rev(doc)

    return write


@pytest.fixture()
def on_disk(doc):
    """`on_disk()` answers the bytes the doc's file holds now."""
    return doc.read_bytes


@pytest.fixture()
def wait_for_rev(doc, page):
    """`wait_for_rev(rev=None)` waits until the doc's root carries `rev` in `data-rev` — with no
    `rev`, the revision of the bytes on disk — and answers that revision."""

    def wait(rev=None):
        wanted = rev or _rev(doc)
        until(
            page,
            f"document.querySelector('.av-doc')?.getAttribute('data-rev') === {json.dumps(wanted)}",
            f"the doc's root to carry revision {wanted[:12]}",
            seconds=30,
        )
        return wanted

    return wait
