"""What the riddle page's browser tests share: a riddle note opened in a real Chrome with ways to give
it thoughts. The server, built client (`web_dist`), and agent-browser `page` fixtures come from
`tests/av/conftest.py`, and the plain helpers from `tests/av/browser_support.py`.

A test file takes the fixtures by naming this module: `pytest_plugins = ("riddle_browser_support",)`.
"""

import json
import os
from types import SimpleNamespace

import pytest
from browser_support import AGENT_BROWSER, api_post, api_show, drag, until, wait_for
from session_server import SessionServer, make_home

__all__ = [
    "AGENT_BROWSER", "NOTE", "DRAWING", "api_post", "api_show", "built", "drag", "riddle", "wait_for",
]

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


@pytest.fixture(scope="session")
def riddle_home(tmp_path_factory):
    """The state directory and the three ports in a row of the one server the folder's browser tests share."""
    return make_home(tmp_path_factory, "riddle-server")


@pytest.fixture(scope="session")
def riddle_server(riddle_home, web_dist):
    """One av server for every browser test of the folder (session_server.SessionServer)."""
    # Built per start: a test that points AV_WEB_DIST at another build and restarts must be served it.
    server = SessionServer(riddle_home, lambda: os.environ.get("AV_WEB_DIST", str(web_dist)))
    server.start_serving()
    try:
        yield SimpleNamespace(restart=server.restart, stop=server.stop, start=server.start)
    finally:
        server.stop()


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
