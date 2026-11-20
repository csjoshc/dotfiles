"""The fixtures every board browser test asks for by name: `web_dist`, one built client for the test
session; `seeded`, the seeded board of board_seed.py served by the test's listeners; and `board_at`,
which opens the board page in the test's agent-browser and answers the page command and the seed.
This file has this one writer; a test that needs another seed passes its arguments to `board_at`."""

import os
import pwd
import subprocess
import sys
from pathlib import Path

import pytest
from avlib import acp, board
from avlib.routes import board_events, board_repos

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests/av, for the shared helpers

import board_seed  # noqa: E402
from opened import open_page  # noqa: E402
from server_support import own_host  # noqa: E402


@pytest.fixture(scope="session")
def web_dist(tmp_path_factory):
    """The directory of the built client the tests' servers serve: `AV_WEB_DIST` when the caller set
    it — the gate hands one build to every run — else one `runtime.py --build-web` into a temporary
    directory, on the HOME the runtime installed into (a test's HOME is a fresh directory)."""
    given = os.environ.get("AV_WEB_DIST")
    if given:
        return Path(given)
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    if not (home / ".local/share/av/web/node_modules/vite").is_dir():
        pytest.skip("missing: the board client's packages (dt up av-runtime)")
    dist = tmp_path_factory.mktemp("web") / "dist"
    runtime = Path(__file__).resolve().parents[3] / "av" / "runtime.py"
    build = subprocess.run(
        [sys.executable, "-B", str(runtime), "--build-web", str(dist)],
        env={**os.environ, "HOME": str(home)},
        capture_output=True,
        text=True,
        timeout=150,
    )
    assert build.returncode == 0, build.stderr
    return dist


@pytest.fixture(autouse=True)
def _end_agents():
    """The seeded board's agents run on threads the test's fakes leave behind when it returns."""
    yield
    acp.end_all(0.5)


def _drop_kept_boards() -> None:
    """What the server keeps of a board lives as long as its process does: the views last published
    for each repo key and the moves recorded while no page listened (board_events), and a collect
    per repo (board_repos). These tests run in one process and every seed reuses the same repo keys,
    so without this a test's event stream would open with the board of the test before it."""
    with board_events._LOCK:
        board_events._LAST.clear()
        board_events._STALE.clear()
    board_repos._KEPT.clear()


@pytest.fixture()
def seeded(listeners, web_dist, tmp_path, monkeypatch):
    """The seeded board served for this test, built once — with the arguments the first ask gives it
    — by `board_seed.build`, on the held ports and the temporary AV_STATE, the three listeners
    answering in this process and `web_dist` served at the board's /web/ route. Its attributes are
    the Seed's (`seeded.task("ready")`); called, it builds with those arguments (`seeded(tasks=1000)`)
    and answers the Seed, to the test and to `board_at` alike. What the server kept of a board is
    dropped before this test's board is seeded and again after the test, so a test's stream opens
    with its own board alone."""
    monkeypatch.setenv("AV_WEB_DIST", str(web_dist))
    _drop_kept_boards()
    start, _ = listeners
    built: list = []

    class Seeded:
        def __call__(self, **kwargs):
            if not built:
                start()
                built.append(board_seed.build(tmp_path, monkeypatch, **kwargs))
            return built[0]

        def __getattr__(self, name):
            return getattr(self(), name)

    yield Seeded()
    _drop_kept_boards()


@pytest.fixture()
def board_at(page, seeded):
    """`board_at(fragment="", first_visit=False, **seed)` opens the board page in this test's browser
    at that address fragment, with `test` added so the frame's test hook is there, and answers the
    page command and the seed. The other arguments go to `board_seed.build` (`tasks=1000`).

    A fragment that names no grouping gets `group=none`, so a test sees the plain columns its rows
    were written for, whatever a first visit shows. `first_visit=True` adds no grouping and empties
    the board origin's localStorage before the page's scripts run: it is the plain address in a
    browser that keeps nothing of the board."""
    shown: list = []

    def signed() -> str:
        if not shown:
            hub = board.hub_path()
            hub.parent.mkdir(parents=True, exist_ok=True)
            hub.write_text("<html><body><p>The one board.</p></body></html>")
            shown.append(open_page(hub))
        return shown[0]

    def at(fragment: str = "", first_visit: bool = False, **seed):
        built = seeded(**seed)
        signed_id = signed()
        host = own_host(signed_id)
        params = [part for part in fragment.split("&") if part]
        if not first_visit and all(part.split("=", 1)[0] != "group" for part in params):
            params.insert(0, "group=none")
        params.append("test=1")
        if first_visit:
            # A route of the board's origin that loads no script of the page: the clearing runs
            # there, before the board's own address and its scripts.
            page("open", f"http://{host}/p/{signed_id}/web/none")
            page("eval", "localStorage.clear()")
        page("open", f"http://{host}/p/{signed_id}/#{'&'.join(params)}")
        return page, built

    return at
