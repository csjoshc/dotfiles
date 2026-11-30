import json
import os
import secrets
import socket
import sys
import tempfile
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "av"))

# A fixture imports the av module it uses; nothing is imported up here. Every test file in this directory
# loads this one, so an import here is a read by all of them (conftest_test.py).


@pytest.fixture(autouse=True)
def av_state(tmp_path, monkeypatch):
    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))


def neighbours() -> list[socket.socket]:
    """Sockets bound to three free loopback ports in a row, in port order. The ports are below the ones
    the system gives to outgoing connections (49152 and up on macOS, 32768 and up on Linux). macOS gives
    those out in rising order, so a port it picked has neighbours that are next in line: released for a
    listener to bind, one goes to whichever process connects first, and the listener finds it taken."""
    from avlib import core

    while True:
        first = 20000 + secrets.randbelow(12000)
        held: list[socket.socket] = []
        try:
            for port in (first, first + 1, first + 2):
                held.append(socket.socket())
                held[-1].bind((core.HOST, port))
            return held
        except OSError:  # one of the three is taken
            for taken in held:
                taken.close()


@pytest.fixture()
def held_ports(monkeypatch):
    """The API, shell and content ports of a server the test starts: the three sockets that hold them, in that
    order, with AV_PORT naming the first. A held port cannot go to another process; close its socket when the
    listener is about to bind there."""
    held = neighbours()
    monkeypatch.setenv("AV_PORT", str(held[0].getsockname()[1]))
    yield held
    for kept in held:
        kept.close()


@pytest.fixture()
def listeners(held_ports):
    """(start, stop) for the server's three listeners in this process, on the held ports. Stopping and
    starting them again is a restart: the state directory stays."""
    from avlib import server

    running = []

    def start():
        for held in held_ports:
            held.close()
        running.extend(server.listen())
        # shutdown() waits for the loop's next poll, and stop() shuts the three down one after another.
        for httpd in running:
            threading.Thread(target=httpd.serve_forever, args=(0.002,), daemon=True).start()

    def stop():
        for httpd in running:
            httpd.shutdown()
            httpd.server_close()
        running.clear()

    yield start, stop
    stop()


@pytest.fixture()
def servers(listeners):
    """The three listeners, answering: the API port."""
    from avlib import core

    start, _ = listeners
    start()
    return core.api_port()


@pytest.fixture()
def short_dir():
    """A unix socket path caps at 104 bytes on macOS; pytest's tmp_path and its HOME are longer."""
    with tempfile.TemporaryDirectory(prefix="av-", dir="/tmp") as path:
        yield Path(path)


@pytest.fixture()
def inbox(tmp_path, short_dir):
    """A Claude session whose inbox socket the test listens on: (the session as /api/show takes it,
    the messages received so far)."""
    listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    listener.bind(str(short_dir / "inbox.sock"))
    listener.listen()
    listener.setblocking(False)
    config = tmp_path / "claude"
    (config / "sessions").mkdir(parents=True)
    (config / "sessions" / f"{os.getpid()}.json").write_text(
        json.dumps({"sessionId": "inbox-1", "messagingSocketPath": str(short_dir / "inbox.sock")})
    )

    def received():
        # A post is connect, one line, close, all done before the server answers the page: whatever
        # was posted is already queued here.
        texts: list[str] = []
        while True:
            try:
                conn, _ = listener.accept()
            except BlockingIOError:
                return texts
            conn.settimeout(5)  # an accepted socket inherits the listener's non-blocking mode on macOS
            with conn, conn.makefile() as lines:
                texts += [json.loads(line)["message"]["content"] for line in lines]

    yield {"harness": "claude", "session_id": "inbox-1", "config_dir": str(config)}, received
    listener.close()
