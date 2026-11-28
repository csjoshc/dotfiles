"""What the riddle page's browser tests share: the client built once a session from this checkout, a
server that serves that build, and a riddle note opened in a real Chrome with ways to give it thoughts.

A test file takes the fixtures by naming this module: `pytest_plugins = ("riddle_browser_support",)`.
The page is driven by agent-browser, the driver these tests are written for: `browser_test.py` drives
Playwright with a `page` of its own, so only its server fixtures and plain helpers are taken from it.
"""

import json
import os
import pwd
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from browser_test import api_post, api_show, av_server, show, wait_for

AGENT_BROWSER = shutil.which("agent-browser")

__all__ = [
    "AGENT_BROWSER", "NOTE", "DRAWING", "api_post", "api_show", "av_server", "built", "drag", "page", "riddle", "show",
    "wait_for", "web_dist",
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


@pytest.fixture()
def page(short_dir):
    """Runs one agent-browser command in this test's own session and returns its data."""
    assert AGENT_BROWSER
    session = f"av-{uuid.uuid4().hex[:12]}"
    # No AGENT_BROWSER_* setting of the caller (a profile, a browser to attach to) reaches the test.
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_BROWSER_")}
    env["AGENT_BROWSER_SOCKET_DIR"] = str(short_dir)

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


def drag(page, start, end):
    """Press the mouse at one (x, y) of the viewport and release it at another."""
    page("mouse", "move", *map(str, start))
    page("mouse", "down")
    page("mouse", "move", *map(str, end))
    page("mouse", "up")


@pytest.fixture(scope="session")
def web_dist(tmp_path_factory):
    """The client built once from this checkout. A test's HOME is a fresh folder, so the build runs with
    the HOME the client's packages were installed into; never the user-wide install's own dist."""
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if not (home / ".local/share/av/web/node_modules/vite").is_dir():
        pytest.skip("missing: the client's packages (dt up av-runtime)")
    dist = tmp_path_factory.mktemp("web") / "dist"
    runtime = Path(__file__).resolve().parents[3] / "av" / "runtime.py"
    build = subprocess.run(
        [sys.executable, "-B", str(runtime), "--build-web", str(dist)],
        env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, timeout=150,
    )
    assert build.returncode == 0, build.stdout + build.stderr
    return dist


@pytest.fixture()
def built(web_dist, monkeypatch):
    """The server a test starts after this serves the session's build."""
    monkeypatch.setenv("AV_WEB_DIST", str(web_dist))
    return web_dist


@pytest.fixture()
def riddle(built, av_server, show, page, tmp_path):
    """A riddle note on a server of this checkout, and the test's browser. `open(width, height)` loads its
    page and waits for the layout; `js(expression)` answers what the page evaluates; `say`, `reply`, `none`
    and `resolve` are the agent's acts through the API; `stored()` is the thoughts file's data."""
    note = tmp_path / "search.md"
    note.write_text(NOTE)
    kept = note.with_name("search.md.riddle.json")
    made = SimpleNamespace(note=note, kept=kept, page=page, server=av_server, url="")

    def act(name, **named):
        return api_post("/api/thought", path=str(note), act=name, **named)

    def js(expression):
        return page("eval", expression)["result"]

    def open_(width=1280, height=900):
        made.url = show(note)
        page("set", "viewport", str(width), str(height))
        page("open", made.url)
        wait_for(lambda: js('!!document.querySelector("#rd-root")'), "the riddle layout to start")
        return made.url

    made.act, made.js, made.open = act, js, open_
    made.say = lambda answer, request="": act("say", answer=answer, **({"request": request} if request else {}))
    made.reply = lambda thought, answer, request="": act("reply", thought=thought, answer=answer, **({"request": request} if request else {}))
    made.resolve = lambda thought: act("resolve", thought=thought)
    made.stored = lambda: json.loads(kept.read_text()) if kept.exists() else {"thoughts": []}
    made.wait = lambda expression, what: wait_for(lambda: js(expression), what)
    return made
