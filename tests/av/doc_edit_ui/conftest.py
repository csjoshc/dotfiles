"""The fixtures every browser test of a doc's editing shares.

The `show` fixture and the agent-browser page driver (`page`) are the ones of
`tests/av/conftest.py`, and the plain helpers come from `tests/av/browser_support.py`:
`tests/av/browser/` drives Playwright with fixtures of its own. The server is this folder's own:
`av_server` here shadows the per-test one of `tests/av/conftest.py` with the one server every test
of the folder shares (`doc_edit_server` below, on the shared `tests/av/session_server.py` mechanism).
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
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from browser_support import until
from session_server import SessionServer, make_home

# The text of the doc on disk: the file of the comments-on-a-doc tests, so a test points at a
# block on lines 6 and 7 or one on line 9 without writing a file of its own.
TEXT = (
    "---\ntitle: plan\n---\n# Plan\n\nShip the `alpha` step first,\nthen the rest.\n\nThen review the **beta** step.\n"
)


def _rev(path: Path) -> str:
    """The revision of the bytes `path` holds now."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="session")
def doc_edit_home(tmp_path_factory):
    """The state directory and the three ports in a row of the one server this folder's browser tests share."""
    return make_home(tmp_path_factory, "doc-edit-server")


@pytest.fixture(scope="session")
def doc_edit_server(doc_edit_home):
    """One av server for every browser test of this folder (session_server.SessionServer).
    `ensure()` brings the server back when an earlier test left it stopped
    (`ui_restart_test.py` stops it mid-test)."""
    import runtime

    # Env built per start: a test that points AV_WEB_DIST at another build and restarts must be served
    # it. No `web_dist` fixture is depended on: a doc page asks for nothing under /web/ (the header of
    # ui_keyboard_test.py), so no build is bought for these tests; `runtime.web_dist()` still answers
    # the caller's AV_WEB_DIST when the gate hands one build to the run.
    server = SessionServer(doc_edit_home, lambda: os.environ.get("AV_WEB_DIST") or str(runtime.web_dist()))
    server.start_serving()
    try:
        yield SimpleNamespace(restart=server.restart, stop=server.stop, start=server.start, ensure=server.ensure)
    finally:
        server.stop()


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
