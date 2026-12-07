"""Live end to end of the board's actions against a real Codex agent. Run only by `tests/live.sh tests/av/live`,
which skips it when the harness named in HARNESS below is not on PATH: it needs that agent's own login and the
network, and costs a few turns.

Everything is under one temporary directory, never this checkout: a scratch git repository with one commit on
main and a bare origin made from it with `git clone --bare` (nothing is pushed), its own beads tracker, and a
copy of av/ that runs as the server on free ports with a state directory of its own, so editing a file of the
copy hands the server over to new code for real. The board's routes are posted exactly as its panel posts them
(JSON, the shell's Origin, `Sec-Fetch-Site: same-origin`), and what came of each is read from the one
board's board.json (the board page's chip while the shell does not serve it), the tracker, git and the
process table. Every wait is bounded and fails with the last state and the server log's tail; the server,
its agents and the directory are cleaned up whatever happens.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "av"))

from avlib import acp, core  # noqa: E402

# In single quotes on purpose: tests/live.sh gates this module on each tool a module names that way.
HARNESS = 'codex'
TURN = 300.0  # seconds a turn is given, an agent's start included
SOON = 60.0  # seconds anything else is given: a press's effect, a handover
LOOK = 0.2  # seconds between two looks at the board
# What every task is told, so its agent does nothing the test did not ask for.
DETAILS = ("This task is a test of the board. Do only what each message asks. Run no tool unless a message asks "
           "you to write a file. Never commit, push or open a pull request.")
# The board page writes each task's state on its chip (board.parts._chip).
CHIP = re.compile(r'class="orch-mark orch-badge" data-state="([^"]+)"')
# The board script writes the repo's page file, the one board's file and the token in the copy's own state
# directory; no server is asked.
PAGE = """import json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from avlib import board, core
page = board.refresh(Path(sys.argv[2]))
print(json.dumps({"page": str(page), "hub": str(board.write_hub()), "token": core.token()}))
"""


def free_ports() -> int:
    """A port whose next two are free as well: av's API, shell and content ports."""
    for _ in range(100):
        with socket.socket() as first:
            first.bind((core.HOST, 0))
            port = first.getsockname()[1]
            held = []
            try:
                for nxt in (port + 1, port + 2):
                    s = socket.socket()
                    held.append(s)
                    s.bind((core.HOST, nxt))
            except OSError:
                continue
            finally:
                for s in held:
                    s.close()
            return port
    raise RuntimeError("no three free ports in a row")


def fingerprint(path: Path) -> str | None:
    return hashlib.sha1(path.read_bytes()).hexdigest() if path.exists() else None


class Board:
    """The scratch project, its origin and tracker, and the av server run from a copy of av/."""

    def __init__(self, top: Path) -> None:
        self.top, self.project, self.origin = top, top / "project", top / "origin.git"
        self.av, self.state_dir, self.log = top / "av", top / "state", top / "server.log"
        self.port = free_ports()
        self.env = {**core.scrub_session_env(dict(os.environ)), "AV_STATE": str(self.state_dir), "AV_PORT": str(self.port),
                    "PYTHONDONTWRITEBYTECODE": "1", "GIT_AUTHOR_NAME": "av", "GIT_AUTHOR_EMAIL": "av@example.com",
                    "GIT_COMMITTER_NAME": "av", "GIT_COMMITTER_EMAIL": "av@example.com"}
        self.server: subprocess.Popen | None = None
        self.agents_seen: set[int] = set()
        self.repo = self.token = self.hub_signed = self.hub_host = ""

    # setup and teardown

    def setup(self) -> None:
        self.project.mkdir()
        (self.project / "README.md").write_text("A scratch project for the board's live test.\n")
        self.run(self.project, "git", "init", "-q", "-b", "main")
        self.run(self.project, "git", "add", "README.md")
        self.run(self.project, "git", "commit", "-q", "-m", "start")
        self.run(self.top, "git", "clone", "-q", "--bare", str(self.project), str(self.origin))
        self.run(self.project, "git", "remote", "add", "origin", str(self.origin))
        self.run(self.project, "git", "fetch", "-q", "origin")
        self.run(self.project, "bd", "init", "--skip-agents", "--skip-hooks", "--setup-exclude", "-q", "--prefix", "e2e")
        shutil.copytree(REPO / "av", self.av, ignore=shutil.ignore_patterns("__pycache__"))
        # board/plans.py imports the shared close reasons from lib/ beside av/ (its parents[3]).
        shutil.copytree(REPO / "lib", self.top / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        (self.top / "theme").mkdir()
        shutil.copy(REPO / "theme" / "palette.json", self.top / "theme")
        made = json.loads(self.run(self.av, sys.executable, "-c", PAGE, str(self.av), str(self.project)))
        self.page, self.hub, self.token = Path(made["page"]), Path(made["hub"]), made["token"]
        with self.log.open("a") as log:
            self.server = subprocess.Popen([sys.executable, str(self.av / "av.py"), "server", "run"], stdout=log, stderr=log,
                                           stdin=subprocess.DEVNULL, start_new_session=True, env=self.env)
        self.until("the server answers", lambda: self.api("GET", "/health") is not None, SOON)
        shown = self.api("POST", "/api/show", {"path": str(self.page)})
        assert shown and shown.get("id"), shown
        self.repo = shown["id"].partition(".")[0]
        # The one board's page, whose board.json the client reads each task's view from.
        hub = self.api("POST", "/api/show", {"path": str(self.hub)})
        assert hub and hub.get("id"), hub
        self.hub_signed = hub["id"]
        self.hub_host = f"{self.hub_signed.partition('.')[0]}.localhost:{self.port + 1}"

    def cleanup(self) -> None:
        """Stop the server as Ctrl-C does, so it ends its agents; then end whatever of the test is left."""
        pid = self.server_pid()
        for running in {pid, self.server.pid if self.server else None} - {None}:
            assert running is not None
            try:
                os.kill(running, signal.SIGINT)
            except ProcessLookupError:
                pass
        end = time.monotonic() + 10
        while time.monotonic() < end and (self.alive(pid) or self.agents()):
            time.sleep(0.2)
        for leftover in [*self.agents_seen, *self.started_from_copy()]:
            try:
                os.killpg(leftover, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        if self.server and self.server.poll() is None:
            self.server.kill()
        if self.server:
            self.server.wait(5)

    # what is asked

    def run(self, where: Path, *argv: str) -> str:
        done = subprocess.run(argv, cwd=where, env=self.env, capture_output=True, text=True, timeout=60)
        if done.returncode:
            raise AssertionError(f"{' '.join(argv[:3])} failed: {done.stderr or done.stdout}")
        return done.stdout

    def api(self, method: str, path: str, body: dict | None = None) -> dict | None:
        """What the API answers, or None when nothing answers."""
        try:
            c = http.client.HTTPConnection(core.HOST, self.port, timeout=10)
            c.request(method, path, json.dumps(body) if body is not None else None,
                      {"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
            return json.loads(c.getresponse().read())
        except (OSError, ValueError):
            return None

    def post(self, route: str, body: dict[str, Any]) -> dict[str, Any]:
        """Post to a route of the board's shell as its panel does, and answer what it said."""
        c = http.client.HTTPConnection(core.HOST, self.port + 1, timeout=TURN)
        c.request("POST", f"/p/{self.hub_signed}/{route}", json.dumps({"repo": self.repo, **body}), {
            "Host": self.hub_host, "Origin": f"http://{self.hub_host}",
            "Sec-Fetch-Site": "same-origin", "Content-Type": "application/json"})
        answer = c.getresponse()
        said = answer.read().decode(errors="replace")
        if answer.status != 200:
            raise AssertionError(f"/{route} answered {answer.status}: {said[:500]}")
        return json.loads(said)

    def state(self, bead: str) -> str:
        """The task's state as the board's client gets it now: its view (views.task_view) in board.json.
        While the shell answers board.json 404 the board page's chip is read instead."""
        try:
            c = http.client.HTTPConnection(core.HOST, self.port + 1, timeout=SOON)
            c.request("GET", f"/p/{self.hub_signed}/board.json", headers={
                "Host": self.hub_host, "Origin": f"http://{self.hub_host}", "Sec-Fetch-Site": "same-origin"})
            answer = c.getresponse()
            said = answer.read()
            if answer.status == 404:
                return self.chip(bead)
            tasks = json.loads(said)["tasks"] if answer.status == 200 else []
        except (OSError, ValueError, KeyError):
            return "?"
        return next((t["state"] for t in tasks if t["id"] == bead), "?")

    def chip(self, bead: str) -> str:
        """The task's state as the board page's chip shows it (board.parts._chip). The shell serves the one
        board's board.json only from #717 on (routes/board_api.py, wired in routes/shell.py); drop this
        and the 404 above once that is merged."""
        html = self.page.read_text() if self.page.exists() else ""
        at = html.find(f'id="b-{bead}"')
        found = CHIP.search(html, at) if at >= 0 else None
        return found[1] if found else "?"

    def bead(self, bead: str) -> dict[str, Any]:
        shown = json.loads(self.run(self.project, "bd", "show", bead, "--json"))
        return shown[0] if isinstance(shown, list) else shown

    def run_record(self, bead: str) -> dict[str, str]:
        return {k: v for k, v in (self.bead(bead).get("metadata") or {}).items() if k.startswith("av_")}

    def server_pid(self) -> int | None:
        try:
            return int((self.state_dir / "server.pid").read_text())
        except (OSError, ValueError):
            return None

    @staticmethod
    def alive(pid: int | None) -> bool:
        if not pid:
            return False
        seen = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        return bool(seen) and not seen.startswith("Z")

    def agents(self) -> list[int]:
        """The agent processes the serving server started: its children running the harness's ACP adapter."""
        server = self.server_pid()
        table = subprocess.run(["ps", "-A", "-o", "pid=,ppid=,command="], capture_output=True, text=True).stdout
        found = []
        for line in table.splitlines():
            fields = line.split(None, 2)
            if len(fields) == 3 and int(fields[1]) == server and f"{HARNESS}-acp" in fields[2]:
                found.append(int(fields[0]))
        self.agents_seen.update(found)
        return found

    def started_from_copy(self) -> list[int]:
        found = subprocess.run(["pgrep", "-f", str(self.av)], capture_output=True, text=True).stdout.split()
        return [int(pid) for pid in found]

    # waits

    def tail(self) -> str:
        lines = self.log.read_text(errors="replace").splitlines() if self.log.exists() else []
        return "\n".join(lines[-40:])

    def until(self, what: str, held: Callable[[], bool], within: float, bead: str = "") -> None:
        end = time.monotonic() + within
        while time.monotonic() < end:
            if held():
                return
            time.sleep(LOOK)
        last = f"; the task shows {self.state(bead)}" if bead else ""
        raise AssertionError(f"not within {within:g} s: {what}{last}\nserver log:\n{self.tail()}")

    def agent_status(self, bead: str) -> str:
        """The status of the task's agent as the server holds it, what the board renders from: a short turn can
        start and end between two refreshes of the page."""
        held = self.api("GET", f"/api/tasks?{urllib.parse.urlencode({'project': str(self.project)})}") or {}
        return str((held.get(bead) or {}).get("status") or "none")

    def turn(self, bead: str) -> None:
        """Wait for the task's turn to run (Working on the board, or working at the server) and then end, the
        board showing Needs you."""
        seen: list[str] = []

        def ended() -> bool:
            now = self.state(bead)
            for said in (now, f"agent {self.agent_status(bead)}"):
                if said not in seen:
                    seen.append(said)
            return bool({"working", "agent working"} & set(seen)) and now == "needs_you"

        try:
            self.until(f"the turn of {bead} ends", ended, TURN, bead)
        except AssertionError as e:
            raise AssertionError(f"{e}\nseen: {seen}") from None

    def settles(self, bead: str, state: str) -> None:
        self.until(f"{bead} shows {state}", lambda: self.state(bead) == state, SOON, bead)

    # git

    def branch_here(self, branch: str) -> bool:
        return subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=self.project,
                              capture_output=True).returncode == 0

    def branch_on_origin(self, branch: str) -> bool:
        return bool(self.run(self.origin, "git", "for-each-ref", f"refs/heads/{branch}").strip())

    # presses

    def create(self, title: str) -> str:
        made = self.post("create", {"title": title, "details": DETAILS, "harness": HARNESS})
        assert made["done"], made
        return made["bead"]

    def trust_and_start(self, bead: str) -> dict[str, Any]:
        plan = self.post("start-plan", {"bead": bead})
        folder = plan["trust"].get(HARNESS)
        press = {"verb": "trust_start" if folder else "start", "bead": bead, "harness": HARNESS, "folder": folder}
        started = self.post("act", press)
        assert started["done"], started
        return started

    def act(self, verb: str, bead: str) -> dict[str, Any]:
        done = self.post("act", {"verb": verb, "bead": bead})
        assert done["done"], done
        return done

    def reply(self, bead: str, text: str) -> None:
        sent = self.post("reply", {"bead": bead, "text": text})
        assert sent["done"], sent
        self.turn(bead)


class BoardEndToEnd(unittest.TestCase):
    def setUp(self) -> None:
        for tool in (HARNESS, "bd", "git"):
            if shutil.which(tool) is None:
                self.skipTest(f"missing: {tool}")
        missing = acp.HARNESSES[HARNESS].missing()
        if missing:
            self.skipTest(missing)
        self.config = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "config.toml"
        self.before = fingerprint(self.config)
        self.top = Path(tempfile.mkdtemp(prefix="av-board-e2e-")).resolve()  # the server names paths resolved
        self.board = Board(self.top)
        self.addCleanup(shutil.rmtree, self.top, True)
        self.addCleanup(self.board.cleanup)
        self.board.setup()

    def test_the_boards_actions_drive_a_real_agent(self) -> None:
        b = self.board
        word = f"HERON-{secrets.randbelow(9000) + 1000}"

        # 1. Trust and start: the worktree, the branch, the run record, one agent, and its turn.
        first = b.create("Remember a code word")
        b.trust_and_start(first)
        worktree, branch = b.project / ".worktrees" / first, f"task/{first}"
        self.assertTrue(worktree.is_dir() and b.branch_here(branch))
        record = b.run_record(first)
        self.assertEqual({k: record.get(k) for k in ("av_worktree", "av_branch", "av_base", "av_harness")},
                         {"av_worktree": str(worktree), "av_branch": branch, "av_base": "main", "av_harness": HARNESS})
        session = record.get("av_session", "")
        if not session:  # a start answers once its session is open, or after its wait while it still opens
            b.until("the run records a session", lambda: bool(b.run_record(first).get("av_session")), TURN, first)
            session = b.run_record(first)["av_session"]
        b.turn(first)
        [agent] = b.agents()

        # 2. Reply: a turn on the code word.
        b.reply(first, f"Remember this code word for later: {word}. Answer with the one word OK. Run no tool.")
        self.assertEqual(b.agents(), [agent])

        # 3. Stop: no agent, the worktree and the run kept.
        b.act("stop", first)
        b.settles(first, "stopped")
        self.assertEqual(b.agents(), [])
        self.assertTrue(worktree.is_dir())
        self.assertEqual(b.run_record(first).get("av_session"), session)

        # 4. Resume: a new agent on the same session, which still knows the code word.
        b.act("resume", first)
        b.turn(first)
        [resumed] = b.agents()
        self.assertNotEqual(resumed, agent)
        self.assertEqual(b.run_record(first).get("av_session"), session)
        b.reply(first, "Write the code word I gave you earlier, and nothing else, into the file CODEWORD.txt in "
                       "your working directory. Do not commit.")
        self.assertEqual((worktree / "CODEWORD.txt").read_text().strip(), word)

        # 5. Handover onto new code: a new server pid, the agent back on its session, idle, with no new prompt.
        before = b.server_pid()
        with (b.av / "avlib" / "restart.py").open("a") as f:
            f.write(f"# the live test's handover, {word}\n")
        b.until("the server hands over", lambda: b.server_pid() not in (None, before), SOON)
        seen: list[str] = []

        def back() -> bool:
            now = b.state(first)
            seen.extend((now, f"agent {b.agent_status(first)}"))
            return len(b.agents()) == 1 and now == "needs_you" and seen[-1] == "agent idle"

        b.until("the agent is back on the new server", back, TURN, first)
        self.assertFalse({"working", "agent working"} & set(seen), f"the reattached agent was prompted: {seen}")
        self.assertNotIn(resumed, b.agents())
        self.assertEqual(b.run_record(first).get("av_session"), session)
        b.reply(first, "Write the same code word, and nothing else, into the file CODEWORD2.txt in your working "
                       "directory. Do not commit.")
        self.assertEqual((worktree / "CODEWORD2.txt").read_text().strip(), word)

        # 6. Cancel with those files not committed: the worktree and the branch kept, the files named.
        said = b.act("cancel", first)["said"]
        b.settles(first, "cancelled")
        self.assertEqual(b.agents(), [])
        self.assertTrue(worktree.is_dir() and b.branch_here(branch))
        self.assertIn("CODEWORD.txt", said)
        self.assertIn("CODEWORD2.txt", said)
        self.assertEqual("stays there too" in said, b.branch_on_origin(branch), said)

        # 7. A second task, cancelled clean: its worktree removed, its branch kept.
        second = b.create("Say ready")
        b.trust_and_start(second)
        b.turn(second)
        said = b.act("cancel", second)["said"]
        b.settles(second, "cancelled")
        self.assertEqual(b.agents(), [])
        self.assertFalse((b.project / ".worktrees" / second).exists(), said)
        self.assertTrue(b.branch_here(f"task/{second}"), said)
        self.assertEqual("stays there too" in said, b.branch_on_origin(f"task/{second}"), said)

        # 8. Codex's config is as it was: the board's trust is the session's, never written there.
        self.assertEqual(fingerprint(self.config), self.before)


if __name__ == "__main__":
    unittest.main()
