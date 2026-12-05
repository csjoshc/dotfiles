"""What the riddle page's browser tests share: a riddle note opened in a real Chrome with ways to give
it thoughts. The server, built client (`web_dist`), and agent-browser `page` fixtures come from
`tests/av/conftest.py`, and the plain helpers from `tests/av/browser_support.py`.

A test file takes the fixtures by naming this module: `pytest_plugins = ("riddle_browser_support",)`.
"""

import json
import os
import secrets
import socket
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from browser_support import AGENT_BROWSER, api_post, api_show, drag, until, wait_for

__all__ = [
    "AGENT_BROWSER", "NOTE", "DRAWING", "api_post", "api_show", "built", "drag", "riddle", "wait_for",
]

AV = Path(__file__).resolve().parents[3] / "av" / "av.py"

NOTE = """---
riddle:
  goal: Decide by Friday whether to ship the new search
  persona: engineer
  eagerness: when it matters
---

# Search rewrite

The new search is faster because p50 latency dropped from 180 ms to 120 ms in the beta.

Binary search works on any list, sorted or not, so we can use it on the raw results.

I can't picture how the inverted index answers a two-word query.

We could cache results per query or per user; I haven't decided.
"""

DRAWING = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80">'
    '<rect data-step="1" data-caption="Each word has a list of notes." x="10" y="10" width="60" height="20" fill="var(--wash)" stroke="var(--ink)"/>'
    '<rect data-step="2" data-caption="Two lists are crossed for two words." x="110" y="10" width="60" height="20" fill="var(--wash)" stroke="var(--ink)"/>'
    "</svg>"
)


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
def riddle_home(tmp_path_factory):
    """The state directory and the three ports in a row of the one server the folder's browser tests share."""
    from avlib import core

    state = tmp_path_factory.mktemp("riddle-server")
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
def riddle_server(riddle_home, web_dist):
    """One av server for every browser test of the folder: starting one is about 1.7s, and each test paid it.
    Each test binds its own note and page, but the state directory is the folder's, so a test must not assume
    it starts empty. `restart()` keeps that state, as the per-test fixture's restart does."""
    import subprocess
    import sys

    from avlib import core
    from browser_support import wait_for

    import av

    running: list = []

    def answer() -> bool:
        assert running and running[-1].poll() is None, f"the av server stopped: {riddle_home.log.read_text()}"
        return av.healthy()

    def start():
        # Built per start: a test that points AV_WEB_DIST at another build and restarts must be served it.
        env = {
            **os.environ,
            "AV_STATE": str(riddle_home.state),
            "AV_PORT": str(riddle_home.port),
            "AV_WEB_DIST": os.environ.get("AV_WEB_DIST", str(web_dist)),
        }
        for held in riddle_home.held:
            held.close()  # the server's three ports, kept from other processes until it is about to bind them
        riddle_home.held.clear()
        with riddle_home.log.open("a") as log:
            running.append(
                subprocess.Popen(
                    [sys.executable, str(AV), "server", "run"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env
                )
            )
        with _env(AV_STATE=riddle_home.state, AV_PORT=riddle_home.port):
            wait_for(answer, "the av server to answer")

    def stop():
        for proc in running:
            proc.terminate()
            proc.wait(timeout=10)
        running.clear()

    def restart():
        stop()
        start()

    with _env(AV_STATE=riddle_home.state, AV_PORT=riddle_home.port):
        core.token()  # written before the server starts, so both read the same one
    start()
    try:
        yield SimpleNamespace(restart=restart, stop=stop, start=start)
    finally:
        stop()


@pytest.fixture()
def built(web_dist, monkeypatch):
    """The server a test starts after this serves the session's build."""
    monkeypatch.setenv("AV_WEB_DIST", str(web_dist))
    return web_dist


@pytest.fixture()
def riddle(built, riddle_home, riddle_server, page, tmp_path, monkeypatch):
    """A riddle note on a server of this checkout, and the test's browser. `open(width, height)` loads its
    page and waits for the layout; `js(expression)` answers what the page evaluates; `say`, `reply`, `none`
    and `resolve` are the agent's acts through the API; `stored()` is the thoughts file's data."""
    # The page the test binds and the note it reads are its own; the server and its token are the folder's.
    monkeypatch.setenv("AV_STATE", str(riddle_home.state))
    monkeypatch.setenv("AV_PORT", str(riddle_home.port))
    note = tmp_path / "search.md"
    note.write_text(NOTE)
    kept = note.with_name("search.md.riddle.json")
    made = SimpleNamespace(note=note, kept=kept, page=page, server=riddle_server, url="")

    def act(name, **named):
        return api_post("/api/thought", path=str(note), act=name, **named)

    def js(expression):
        return page("eval", expression)["result"]

    def open_(width=1280, height=900):
        made.url = api_show(path=str(note))
        page("set", "viewport", str(width), str(height))
        page("open", made.url)
        until(page, '!!document.querySelector("#rd-root")', "the riddle layout to start", seconds=30)
        # The shell's live stream opens with a snapshot, which it writes into this pill: until it has, an
        # act filed now is never heard, and the re-render it brings can take the words from a drag.
        until(
            page,
            'document.querySelector("#av-status").textContent !== "connecting…"',
            "the page's live stream to open",
            seconds=30,
        )
        return made.url

    made.act, made.js, made.open = act, js, open_
    made.say = lambda answer, request="": act("say", answer=answer, **({"request": request} if request else {}))
    made.reply = lambda thought, answer, request="": act("reply", thought=thought, answer=answer, **({"request": request} if request else {}))
    made.resolve = lambda thought: act("resolve", thought=thought)
    made.stored = lambda: json.loads(kept.read_text()) if kept.exists() else {"thoughts": []}
    made.wait = lambda expression, what: until(page, expression, what, seconds=30)
    return made
