"""The server restarting itself onto changed code, as processes: each test copies av/ under its own
directory, starts `av.py server run` from the copy on its own ports and state directory, and edits the
copy. No file of the checkout is edited, and no server but the test's own is asked anything."""

import contextlib
import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from avlib import core, restart
from avlib.acp import client, supervisor

# Every test but the first three starts servers and waits on them.
pytestmark = pytest.mark.slow

REPO = Path(__file__).resolve().parents[2]
# Longer than a restart takes: the watch looks once a second, and the old process leaves within two more.
SOON = 10.0


def until(what, held, within=SOON):
    """Wait for `held()` to be true, and fail saying `what` did not happen."""
    end = time.monotonic() + within
    while time.monotonic() < end:
        if held():
            return
        time.sleep(0.05)
    raise AssertionError(f"not within {within:g} s: {what}")


def alive(pid: int) -> bool:
    """Whether a process runs. One that exited and was not waited for by the test's own Popen counts as gone."""
    seen = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(seen) and not seen.startswith("Z")


class Copy:
    """A copy of the server's code, and the server started from it."""

    def __init__(self, root: Path, held: list[socket.socket]) -> None:
        self.av = root / "av"
        shutil.copytree(REPO / "av", self.av, ignore=shutil.ignore_patterns("__pycache__"))
        # landing.py imports the shared managed merge from skills/ beside av/ (its parents[3]).
        # board/plans.py imports the shared close reasons from lib/ beside av/ the same way.
        shutil.copytree(REPO / "skills" / "shared" / "scripts", root / "skills" / "shared" / "scripts",
                        ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "lib", root / "lib", ignore=shutil.ignore_patterns("__pycache__"))
        (root / "theme").mkdir()
        shutil.copy(REPO / "theme" / "palette.json", root / "theme")
        self.held = held
        self.state = Path(os.environ["AV_STATE"])
        self.log = root / "server.log"
        self.first: subprocess.Popen | None = None

    def edit(self, text: str, name: str = "kinds.py") -> str:
        """Add `text` to a file the server loads, and answer the version the code then has."""
        with (self.av / "avlib" / name).open("a") as f:
            f.write(text)
        return restart.version(self.av)

    def start(self) -> int:
        """Start the server from the copy, wait until it answers, and answer its pid."""
        if self.held:
            for kept in self.held:
                kept.listen()
            fds = [kept.fileno() for kept in self.held]
        else:  # a restart: bind the same ports as before
            fds = []
        listening = ["--listening", *map(str, fds)] if fds else []
        with self.log.open("a") as log:
            self.first = subprocess.Popen(
                [sys.executable, str(self.av / "av.py"), "server", "run", *listening],
                stdout=log,
                stderr=log,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                pass_fds=fds,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
        for kept in self.held:
            kept.close()
        self.held.clear()
        until("the server answers", lambda: self.version() is not None)
        assert self.pid() == self.first.pid
        return self.first.pid

    def version(self) -> str | None:
        """The version /health answers, or None when nothing answers."""
        try:
            c = http.client.HTTPConnection(core.HOST, core.api_port(), timeout=5)
            c.request("GET", "/health", headers={"Authorization": f"Bearer {core.token()}"})
            return json.loads(c.getresponse().read())["version"]
        except OSError:
            return None

    def pid(self) -> int:
        return int((self.state / "server.pid").read_text())

    def processes(self) -> list[int]:
        """Every process whose command line names the copy: the servers started from it."""
        found = subprocess.run(["pgrep", "-f", str(self.av)], capture_output=True, text=True).stdout.split()
        return [pid for pid in map(int, found) if alive(pid)]

    def failures(self) -> list[str]:
        return [line for line in self.log.read_text().splitlines() if line.startswith("av: restart onto")]

    def restarted(self, version: str) -> int:
        """Wait for the restart onto `version` to be over: the first process gone, another serving that
        version and named by server.pid. Answers the pid of the one that serves."""
        assert self.first is not None
        self.first.wait(SOON)
        assert self.version() == version
        serving = self.pid()
        assert serving != self.first.pid and self.processes() == [serving]
        return serving

    def serves_alone(self, version: str) -> None:
        """Wait until one process is left, serving `version` and named by server.pid."""
        until(f"one process serves {version}", lambda: self.version() == version and self.processes() == [self.pid()])

    def stop(self) -> None:
        if self.first is not None and self.first.poll() is None:
            self.first.kill()
            self.first.wait(5)
        for pid in self.processes():
            os.kill(pid, signal.SIGKILL)
        until("the servers of the test are gone", lambda: not self.processes())


@pytest.fixture()
def copy(tmp_path, held_ports):
    made = Copy(tmp_path / "repo", held_ports)
    yield made
    made.stop()


def test_a_running_turn_holds_a_restart_back(tmp_path, monkeypatch):
    # In this process: the code on disk is said to have changed, and the next process's start is recorded.
    from avlib import server
    from fake_acp import FakeAgent

    fake = FakeAgent()
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    monkeypatch.setattr(restart, "_REFUSED", None)
    monkeypatch.setattr(server, "_SUPERVISED", False)
    monkeypatch.setattr(server.restart, "on_disk", lambda: "changed")
    started: list[int] = []
    def start(listening):
        started.append(1)
        return "not started by the test"

    monkeypatch.setattr(server.restart, "start", start)
    try:
        supervisor.start(client.AgentSpec(tmp_path, "p-1", tmp_path, "opencode"), "WAIT on the tests")
        until("the turn runs", lambda: supervisor.in_flight() == 1)
        server.restart_when_idle(0.1)
        assert started == []

        fake.release()
        until("the turn ends", lambda: supervisor.in_flight() == 0)
        server.restart_when_idle(0.1)
        assert started == [1]
    finally:
        supervisor.end_all(0.5)


def test_restart_pending_notice_during_turn(tmp_path, monkeypatch):
    # In this process: a turn is in flight, the code on disk changed, and nothing is started.
    from avlib import server
    from fake_acp import FakeAgent

    fake = FakeAgent()
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    monkeypatch.setattr(restart, "_REFUSED", None)
    monkeypatch.setattr(server, "_SUPERVISED", False)
    monkeypatch.setattr(server.restart, "on_disk", lambda: "changed")
    started: list[int] = []
    monkeypatch.setattr(server.restart, "start", lambda listening: started.append(1))
    restart.settled()
    try:
        supervisor.start(client.AgentSpec(tmp_path, "p-1", tmp_path, "opencode"), "WAIT on the tests")
        until("the turn runs", lambda: supervisor.in_flight() == 1)
        server.restart_when_idle(0.1)
        assert started == []
        assert restart.notice() == {"state": "pending", "version": "changed", "reason": ""}
    finally:
        supervisor.end_all(0.5)
        restart.settled()


def test_refused_version_retries_after_cooldown(monkeypatch):
    # In this process: every start fails, and the same version is tried again once the cooldown passes.
    from avlib import server

    monkeypatch.setattr(restart, "_REFUSED", None)
    monkeypatch.setattr(server, "_LISTENING", [])
    monkeypatch.setattr(server, "in_flight", lambda: 0)
    monkeypatch.setattr(server.restart, "on_disk", lambda: "changed")
    tries: list[int] = []

    def start(listening):
        tries.append(1)
        return "the next process said nothing"

    monkeypatch.setattr(server.restart, "start", start)
    restart.settled()
    server.restart_when_idle()
    assert tries == [1]
    assert restart.notice() == {"state": "failed", "version": "changed", "reason": "the next process said nothing"}
    server.restart_when_idle()  # within the cooldown it is left alone
    assert tries == [1]
    monkeypatch.setattr(restart, "_REFUSED", ("changed", 0.0))  # the cooldown has passed
    server.restart_when_idle()
    assert tries == [1, 1]
    restart.settled()


def test_the_code_version_follows_the_content_of_the_servers_code(tmp_path):
    av = tmp_path / "av"
    shutil.copytree(REPO / "av", av, ignore=shutil.ignore_patterns("__pycache__"))
    # Beside the copy, as in the checkout: the digest covers lib/plan_reasons.py too.
    (tmp_path / "lib").mkdir()
    shutil.copy(REPO / "lib" / "plan_reasons.py", tmp_path / "lib" / "plan_reasons.py")
    before = restart.version(av)
    assert before == restart.version(REPO / "av") and len(before) >= 12
    for name in ("av.py", "avlib/core.py"):
        os.utime(av / name, (1, 1))
        (av / name).with_suffix(".txt").write_text("not code")
    assert restart.version(av) == before
    seen = {before}
    for name in ("av.py", "avlib/core.py"):
        with (av / name).open("a") as f:
            f.write("# a change\n")
        seen.add(restart.version(av))
    assert len(seen) == 3
    # Two files that swap their content are other code than before.
    one, two = av / "avlib" / "core.py", av / "avlib" / "kinds.py"
    held = one.read_bytes()
    one.write_bytes(two.read_bytes())
    two.write_bytes(held)
    assert restart.version(av) not in seen


@pytest.mark.pure
def test_a_change_in_lib_plan_reasons_beside_av_is_a_new_version(tmp_path):
    av = tmp_path / "av"
    (av / "avlib").mkdir(parents=True)
    (av / "av.py").write_text("")
    (av / "avlib" / "server.py").write_text("HELD = 1\n")
    without_lib = restart.version(av)
    (tmp_path / "lib").mkdir()
    reasons = tmp_path / "lib" / "plan_reasons.py"
    reasons.write_text("CLOSE = ('done',)\n")
    with_lib = restart.version(av)
    assert with_lib != without_lib
    assert restart.version(av) == with_lib
    reasons.write_text("CLOSE = ('gone',)\n")
    assert restart.version(av) != with_lib


@pytest.mark.pure
def test_a_change_in_a_package_of_avlib_is_a_new_version(tmp_path):
    av = tmp_path / "av"
    shutil.copytree(REPO / "av", av, ignore=shutil.ignore_patterns("__pycache__"))
    mod = av / "avlib" / "pkg" / "mod.py"
    mod.parent.mkdir()
    (mod.parent / "__init__.py").write_text("")
    mod.write_text("HELD = 1\n")
    before = restart.version(av)
    mod.write_text("HELD = 2\n")
    assert restart.version(av) != before


def test_a_code_change_brings_up_a_new_process_on_the_same_ports(copy):
    old = copy.start()
    ran = restart.version(copy.av)
    assert copy.version() == ran
    changed = copy.edit("# a change\n")
    assert changed != ran
    until("the new version answers", lambda: copy.version() == changed)
    assert copy.restarted(changed) != old
    assert copy.failures() == []


@contextlib.contextmanager
def default_port_taken():
    """The API's default port held as another server holds it: a per-run server must not need it."""
    held = socket.socket()
    closed = False
    try:
        held.bind((core.HOST, core.DEFAULT_PORT))
        held.listen()
    except OSError:  # a real server is on it already: the same condition, and not ours to close
        held.close()
        closed = True
    try:
        yield
    finally:
        if not closed:
            held.close()


def test_a_restart_does_not_need_the_default_port(copy):
    """Another server on 7530 (the port users bookmark) does not hold this one's restart back."""
    with default_port_taken():
        old = copy.start()
        changed = copy.edit("# a change\n")
        until("the new version answers", lambda: copy.version() == changed)
        assert copy.restarted(changed) != old
        assert copy.failures() == []


def get(port: int, path: str, host: str, token: str = "") -> int:
    """The status of one request on a connection of its own. A refused connection, one reset, and one closed
    with no answer all raise."""
    with socket.create_connection((core.HOST, port), timeout=10) as conn, conn.makefile("rb") as answer:
        conn.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\nAuthorization: Bearer {token}\r\n\r\n".encode())
        status = int(answer.readline().split()[1])
        answer.read()
        return status


def html_page(copy, tmp_path) -> tuple[str, str]:
    """An HTML page opened on the test's server: (its signed id, its page id)."""
    subject = tmp_path / "report.html"
    subject.write_text("<html><body><p>Sales rose.</p></body></html>")
    c = http.client.HTTPConnection(core.HOST, core.api_port(), timeout=5)
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"}
    c.request("POST", "/api/show", json.dumps({"path": str(subject)}), headers)
    signed = json.loads(c.getresponse().read())["id"]
    return signed, signed.partition(".")[0]


def test_no_request_is_refused_while_the_server_hands_over(copy, tmp_path):
    copy.start()
    signed, page_id = html_page(copy, tmp_path)
    api, shell, content = core.ports()
    asked = [
        (api, "/health", f"{core.HOST}:{api}"),
        (shell, f"/p/{signed}/", f"{page_id}.localhost:{shell}"),
        (content, "/report.html", f"{page_id}.localhost:{content}"),
    ]
    over = threading.Event()
    answered = [0, 0, 0]
    wrong: list[str] = []

    def ask(i: int) -> None:
        port, path, host = asked[i]
        while not over.is_set() and not wrong:
            try:
                status = get(port, path, host, core.token())
            except (OSError, IndexError) as e:
                wrong.append(f"port {i}: {e!r}")
                return
            if status != 200:
                wrong.append(f"port {i}: {status}")
            answered[i] += 1

    def answer_again() -> None:
        """Wait until each port has answered once more than it had: the asking spans what came before."""
        since = list(answered)
        until("every port answers again", lambda: wrong or all(now > then for now, then in zip(answered, since, strict=True)))

    asking = [threading.Thread(target=ask, args=(i,)) for i in range(3)]
    for thread in asking:
        thread.start()
    try:
        # Two restarts, one after the other: the second is handed over by a process that was itself handed the ports.
        # Each port is asked without pause from before a handover until after it, however slow the machine:
        # a count of answers in a fixed time measured the machine, not the handover.
        answer_again()
        for text in ("# one change\n", "# another\n"):
            before = copy.pid()
            changed = copy.edit(text)
            copy.serves_alone(changed)
            assert copy.pid() != before
            answer_again()
    finally:
        over.set()
        for thread in asking:
            thread.join(15)
    assert wrong == []


def test_new_code_that_cannot_start_leaves_the_old_process_serving(copy):
    old = copy.start()
    ran = copy.version()
    copy.edit("def (:\n")
    until("the failed start is in the log", copy.failures)
    assert f"still serving {ran}" in copy.failures()[0]
    # It is not tried again: three more looks of the watch add nothing.
    time.sleep(3)
    assert len(copy.failures()) == 1
    assert copy.version() == ran and copy.pid() == old and copy.processes() == [old]


def test_a_next_process_that_cannot_listen_says_so_and_the_old_one_serves(copy):
    old = copy.start()
    ran = copy.version()
    taken = f"cannot listen on {core.HOST}:{core.page_port()}: taken by a test"
    copy.edit(f"\n\ndef listen(inherited=()):\n    raise RuntimeError({taken!r})\n", "server.py")
    until("the failed start is in the log", copy.failures)
    assert taken in copy.failures()[0] and len(copy.failures()) == 1
    until("the next process is gone", lambda: copy.processes() == [old])
    assert copy.version() == ran and copy.pid() == old


def test_a_next_process_that_never_reports_is_stopped_and_the_old_one_serves(copy):
    patience = copy.av / "avlib" / "restart.py"
    quick = patience.read_text().replace("PATIENCE = 10.0", "PATIENCE = 2.0")
    assert quick != patience.read_text()
    patience.write_text(quick)
    old = copy.start()
    ran = copy.version()
    copy.edit("\nimport time\n\ntime.sleep(600)\n")
    # The failure is the proof the next process ran: polling for it alive raced its 2 s of patience under load.
    until("the failed start is in the log", copy.failures)
    assert "said nothing" in copy.failures()[0]
    assert copy.processes() == [old]
    assert copy.version() == ran and copy.pid() == old


def test_a_fixed_code_change_after_a_failed_start_restarts(copy):
    old = copy.start()
    kinds = copy.av / "avlib" / "kinds.py"
    good = kinds.read_text()
    copy.edit("def (:\n")
    until("the failed start is in the log", copy.failures)
    time.sleep(2.5)
    assert len(copy.failures()) == 1 and copy.pid() == old
    kinds.write_text(good + "# fixed\n")
    fixed = restart.version(copy.av)
    until("the fixed version answers", lambda: copy.version() == fixed)
    assert copy.restarted(fixed) != old
    assert len(copy.failures()) == 1


def test_a_page_open_across_a_restart_connects_again_under_the_same_address(copy, tmp_path):
    copy.start()
    signed, page_id = html_page(copy, tmp_path)
    host = f"{page_id}.localhost:{core.page_port()}"

    def stream() -> http.client.HTTPResponse:
        sse = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=SOON)
        sse.request("GET", f"/p/{signed}/events", headers={"Host": host})
        return sse.getresponse()

    def thread_of(opened: http.client.HTTPResponse) -> dict:
        assert opened.status == 200 and opened.fp.readline() == b"event: thread\n"
        return json.loads(opened.fp.readline().removeprefix(b"data: "))

    opened = stream()
    first = thread_of(opened)
    changed = copy.edit("# a change\n")
    # The stream ends with the process that held it: a read that times out instead fails the test.
    while opened.fp.readline():
        pass
    serving = copy.restarted(changed)
    again = stream()
    assert thread_of(again)["subject"] == first["subject"] and first["subject"].endswith("/report.html")
    assert copy.pid() == serving
    again.close()


def test_stop_after_a_restart_stops_the_process_that_serves(copy):
    copy.start()
    changed = copy.edit("# a change\n")
    until("the new version answers", lambda: copy.version() == changed)
    serving = copy.restarted(changed)
    av = [sys.executable, str(copy.av / "av.py"), "server"]
    # boundary reason: the av CLI itself is invoked as a user runs it
    assert subprocess.run([*av, "status"], capture_output=True, text=True).stdout == "running\n"
    # boundary reason: the av CLI itself is invoked as a user runs it
    stopped = subprocess.run([*av, "stop"], capture_output=True, text=True)
    assert (stopped.returncode, stopped.stdout) == (0, "stopped\n")
    until("the process that served is gone", lambda: not alive(serving))
    assert copy.version() is None and copy.processes() == []
    # boundary reason: the av CLI itself is invoked as a user runs it
    assert subprocess.run([*av, "status"], capture_output=True, text=True).stdout == "stopped\n"


# --- the agents a handover leaves to the next process, in this process ---------------------------------

IDLE = {"status": "idle"}


class Tasks:
    """Tasks of one project, each with a fake agent of its own (fake_acp.py), found by the worktree it is
    started in. This process is the av server, on both sides of a handover."""

    def __init__(self, project: Path, monkeypatch) -> None:

        self.project = project
        self.fakes: dict = {}
        self.worktrees: dict[str, Path] = {}
        self._by_cwd: dict = {}
        monkeypatch.setattr(supervisor, "_spawn", lambda row, cwd: self._by_cwd[str(cwd)].spawn(row, cwd))

    def start(self, bead: str, fake) -> None:
        """Start the task's agent on a brief, and wait until it is idle: between turns, as at a handover."""

        worktree = self.project / ".worktrees" / bead
        worktree.mkdir(parents=True)
        self.fakes[bead], self.worktrees[bead], self._by_cwd[str(worktree)] = fake, worktree, fake
        supervisor.start(client.AgentSpec(self.project, bead, worktree, "opencode"), f"brief {bead}")
        until(f"{bead} is idle", lambda: self.statuses().get(bead) == IDLE)

    def statuses(self) -> dict:

        return supervisor.statuses(self.project)


@pytest.fixture()
def tasks(tmp_path, monkeypatch):
    from avlib import server
    from avlib.act import refresher

    monkeypatch.setattr(supervisor, "_HOST", True)
    monkeypatch.setattr(server, "_RETIRED", threading.Event())
    monkeypatch.setattr(refresher, "changed", lambda project: None)
    yield Tasks(tmp_path / "repo", monkeypatch)
    supervisor.end_all(0.5)


def record() -> Path:
    from avlib import server

    return core.state_dir() / server.RECORD


def test_a_restart_reattaches_live_agents(tasks):
    from avlib import server
    from fake_acp import FakeAgent

    for n in (1, 2):
        tasks.start(f"p-{n}", FakeAgent(session=f"sess-{n}"))
    # The next process serves before the old one has left, and waits for what that one held.
    waiting = threading.Thread(target=server.reattach_agents, args=(SOON,))
    waiting.start()
    time.sleep(0.2)
    assert [len(fake.spawned) for fake in tasks.fakes.values()] == [1, 1]

    server._RETIRED.set()  # the restart handed over
    server.leave()
    waiting.join(SOON)

    assert not waiting.is_alive() and not record().exists()
    assert tasks.statuses() == {"p-1": IDLE, "p-2": IDLE}
    for n, fake in enumerate(tasks.fakes.values(), 1):
        assert fake.spawned[0][0].ended.is_set() and fake.spawned[1][0].poll() is None
        assert fake.methods()[-2:] == ["initialize", "session/resume"]
        assert dict(fake.seen)["session/resume"]["sessionId"] == f"sess-{n}"
        assert fake.prompts() == [f"brief p-{n}"]


def test_a_session_that_cannot_reattach_shows_stopped_with_the_reason(tasks, capsys):
    from avlib import server
    from fake_acp import FakeAgent

    tasks.start("p-1", FakeAgent(session="sess-1"))
    tasks.start("p-2", FakeAgent(session="sess-2", resume=False, load=False))
    tasks.start("p-3", FakeAgent(session="sess-3"))
    server._RETIRED.set()
    server.leave()
    shutil.rmtree(tasks.worktrees["p-3"])  # removed between the two processes

    server.reattach_agents(0)

    assert tasks.statuses() == {"p-1": IDLE}
    assert len(tasks.fakes["p-3"].spawned) == 1 and tasks.fakes["p-2"].prompts() == ["brief p-2"]
    said = {bead: line for line in capsys.readouterr().out.splitlines() for bead in ("p-1", "p-2", "p-3") if bead in line}
    assert set(said) == {"p-2", "p-3"}
    assert "cannot continue a conversation" in said["p-2"] and "Stopped" in said["p-2"]
    assert f"its worktree {tasks.worktrees['p-3']} is gone" in said["p-3"] and "Stopped" in said["p-3"]


def test_starting_timeout_force_kill(tasks, monkeypatch):
    from avlib.board import state
    from fake_acp import FakeAgent

    # A start that stays Starting past its timeout is force-killed, not left for ever. The
    # session/new wait is longer, so it is the start's own timeout that acts.
    monkeypatch.setattr(supervisor, "STARTING_WAIT", 0.2)
    monkeypatch.setattr(supervisor, "SETUP_WAIT", 30.0)
    held = threading.Event()
    fake = FakeAgent(session="sess-1", hold_new=held)
    worktree = tasks.project / ".worktrees" / "p-1"
    worktree.mkdir(parents=True)
    tasks._by_cwd[str(worktree)] = fake
    started = threading.Thread(target=supervisor.start, args=(client.AgentSpec(tasks.project, "p-1", worktree, "opencode"), "brief p-1"))
    started.start()
    try:
        until("the agent is spawned", lambda: fake.spawned)
        until("the starting agent is force-killed", lambda: "KILL" in fake.process.signals)
        started.join(5)
        assert not started.is_alive()
        status = tasks.statuses().get("p-1") or {}
        assert status.get("status") == "failed" and "did not start within" in status.get("cause", "")
    finally:
        held.set()
        started.join(5)

    # The drawer names the remedy for a task held under a lease, and says nothing when there is none.
    held_run = {"id": "p-1", "status": "in_progress", "lease_expires_at": "2026-12-07T12:00:00Z"}
    assert state.release_refusal(held_run) == "It is claimed with a lease: bd reclaim --id p-1 takes it once the lease is dead"
    assert state.release_refusal({"id": "p-1", "status": "in_progress"}) == ""



@pytest.mark.parametrize("written", ["old", "unparsed", "misshapen"])
def test_an_old_or_broken_record_starts_no_agent(tasks, written):
    from avlib import server
    from fake_acp import FakeAgent

    tasks.start("p-1", FakeAgent(session="sess-1"))
    [held] = supervisor.live()
    supervisor.end_all(0.5)
    record().write_text({
        "old": json.dumps({"at": time.time() - restart.PATIENCE - 1, "agents": [held]}),
        "unparsed": '{"at": ',
        "misshapen": json.dumps({"at": time.time(), "agents": [{**held, "session": 7}]}),
    }[written])

    server.reattach_agents(0)

    assert not record().exists() and tasks.statuses() == {} and len(tasks.fakes["p-1"].spawned) == 1


def test_leaving_without_a_handover_records_nothing(tasks):
    from avlib import server
    from fake_acp import FakeAgent

    tasks.start("p-1", FakeAgent(session="sess-1"))

    server.leave()

    assert not record().exists() and tasks.statuses() == {}
    assert tasks.fakes["p-1"].process.ended.is_set()


def test_a_new_server_process_reattaches_what_the_record_names_once_it_serves(copy, tmp_path):
    # Across processes, with no agent started: a harness av does not know is refused before any process starts.
    worktree = tmp_path / "repo" / ".worktrees" / "p-9"
    worktree.mkdir(parents=True)
    held = {"project": str(tmp_path / "repo"), "bead": "p-9", "harness": "no-such-harness", "session": "sess-9",
            "worktree": str(worktree)}
    record().write_text(json.dumps({"at": time.time(), "agents": [held]}))

    copy.start()

    until("the record is read", lambda: not record().exists())
    until("the log names the task", lambda: "p-9 was not reattached" in copy.log.read_text())
    assert "'no-such-harness' is no harness av starts over ACP" in copy.log.read_text()

