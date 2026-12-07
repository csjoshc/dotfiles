"""One av server shared by a folder's browser tests, and the home it serves from.

The riddle and doc-edit folders each carried this mechanism: a state directory with three held
ports in a row, one long-lived server on them, and the environment restored around its waits.
Starting one is about 1.7s, and each test paid it. What differs between the folders is only the
`AV_WEB_DIST` policy, passed in as a callable answered on every start: a test that points
`AV_WEB_DIST` at another build and restarts must be served it.
"""

import os
import secrets
import socket
import subprocess
import sys
from collections.abc import Callable
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

AV = Path(__file__).resolve().parents[2] / "av" / "av.py"


@contextmanager
def env(**named):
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


def make_home(tmp_path_factory, label: str):
    """The state directory and the three ports in a row of the one server a folder's tests share."""
    from avlib import core

    state = tmp_path_factory.mktemp(label)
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


class SessionServer:
    """The one long-lived server on a home's ports: start/stop/restart, and `ensure` for a
    caller that must bring back a server an earlier test stopped. Each test binds its own
    doc/note and page, but the state directory is the folder's, so a test must not assume
    it starts empty; `restart()` keeps that state, as the per-test fixture's restart does."""

    def __init__(self, home, web_dist: Callable[[], str]) -> None:
        self.home = home
        self.web_dist = web_dist
        self.running: list = []

    def _answering(self) -> bool:
        import av

        assert self.running and self.running[-1].poll() is None, f"the av server stopped: {self.home.log.read_text()}"
        return av.healthy()

    def start(self) -> None:
        from browser_support import wait_for

        env = {
            **os.environ,
            "AV_STATE": str(self.home.state),
            "AV_PORT": str(self.home.port),
            "AV_WEB_DIST": self.web_dist(),
        }
        for held in self.home.held:
            held.close()  # the server's three ports, kept from other processes until it is about to bind them
        self.home.held.clear()
        with self.home.log.open("a") as log:
            self.running.append(
                subprocess.Popen(
                    [sys.executable, str(AV), "server", "run"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env
                )
            )
        with self._env():
            wait_for(self._answering, "the av server to answer")

    def stop(self) -> None:
        for proc in self.running:
            proc.terminate()
            proc.wait(timeout=10)
        self.running.clear()

    def restart(self) -> None:
        self.stop()
        self.start()

    def ensure(self) -> None:
        """The server answering, started again if it is not: a mid-test stop must not poison later tests."""
        from browser_support import wait_for

        import av

        with self._env():
            up = (
                bool(self.running)
                and self.running[-1].poll() is None
                and wait_for(av.healthy, "the av server to answer", seconds=3, fail=False)
            )
        if not up:
            self.stop()
            self.start()

    def _env(self):
        return env(AV_STATE=self.home.state, AV_PORT=self.home.port)

    def start_serving(self) -> None:
        """Write the token both sides read, then start: the one start a folder's tests share."""
        from avlib import core

        with self._env():
            core.token()  # written before the server starts, so both read the same one
        self.start()
