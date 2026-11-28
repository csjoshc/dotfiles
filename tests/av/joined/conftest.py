import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from avlib import board
from opened import open_page
from server_support import board_page, own_host


@pytest.fixture(scope="session")
def web_dist(tmp_path_factory):
    """The directory of the built board client the tests' servers serve: `AV_WEB_DIST` when the caller
    set it — the gate hands one build to every run — else one `runtime.py --build-web` into a temporary
    directory, on the HOME the runtime installed into (a test's HOME is a fresh directory)."""
    import pwd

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


@pytest.fixture()
def joined_page(servers, tmp_path, monkeypatch, short_dir, web_dist):
    monkeypatch.setenv("AV_WEB_DIST", str(web_dist))
    projects = [tmp_path / name for name in ("north", "south")]
    data = {}
    for project in projects:
        open_page(board_page(project))
        data[project] = {"issues": [{"id": "same", "title": project.name + " task"}]}
    monkeypatch.setattr(board, "collect", lambda project: ("seed", data[project]))
    monkeypatch.setattr(board, "actions", lambda issue, snapshot: ("start", "trust_start", "resume", "try_again", "reopen", "stop", "terminal", "cancel", "review", "merge", "diff", "reply", "allow", "deny"))
    hub = board.hub_path()
    hub.parent.mkdir(parents=True, exist_ok=True)
    hub.write_text("<html>Existing board hub</html>")
    signed = open_page(hub)
    url = f"http://{own_host(signed)}/p/{signed}"
    binary = shutil.which("agent-browser")
    if not binary:
        pytest.skip("missing: agent-browser")
    env = {**os.environ, "AGENT_BROWSER_SOCKET_DIR": str(short_dir)}
    if chrome := shutil.which("chromium"):
        env["AGENT_BROWSER_EXECUTABLE_PATH"] = chrome

    def page(*args):
        result = subprocess.run([binary or "agent-browser", "--json", *args], env=env, capture_output=True, text=True, timeout=45)
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(result.stdout)["data"]

    try:
        yield page, url, data
    finally:
        page("close")
