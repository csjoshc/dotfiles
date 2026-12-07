"""The Herdr test helpers: a server socket, the backend client and the real client on a pty.

tests/terminal/herdr_test.py owns the fixtures and the cases; a helper that more than one of them
needs lives here so the test module stays inside the length ratchet.
"""

import fcntl
import importlib.util
import json
import os
import pty
import select
import shutil
import signal
import socket
import struct
import sys
import termios
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
BINARY = os.environ.get("HERDR_TEST_BIN") or shutil.which("herdr")


def api(path: Path, method: str, params: dict[str, Any] | None = None) -> Any:
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        client.connect(str(path))
        client.sendall(json.dumps({"id": "test", "method": method, "params": params or {}}).encode() + b"\n")
        with client.makefile("rb") as stream:
            response = json.loads(stream.readline())
        assert "result" in response, response
        return response["result"]


def wait_for(check: Callable[[], Any], timeout: float = 5) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(.05)
    pytest.fail("Herdr fixture condition timed out")


def load_backend() -> Any:
    sys.path.insert(0, str(ROOT / "herdr"))
    spec = importlib.util.spec_from_file_location("herdr_backend", ROOT / "herdr/herdr_backend.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resolve(backend: Any, terminal_id: str) -> dict[str, Any]:
    matches = [pane for pane in backend.call("pane.list")["panes"] if pane["terminal_id"] == terminal_id]
    assert len(matches) == 1, matches
    return matches[0]


@contextmanager
def sized_client(env: dict[str, str], width: int, height: int) -> Iterator[Callable[[], None]]:
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvpe(str(BINARY), [str(BINARY)], env)
        finally:
            os._exit(127)
    os.set_blocking(fd, False)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))

    def drain() -> None:
        while select.select([fd], [], [], 0)[0]:
            try:
                if not os.read(fd, 65536):
                    break
            except (OSError, BlockingIOError):
                break

    try:
        yield drain
    finally:
        os.close(fd)
        os.kill(pid, signal.SIGKILL)
        wait_for(lambda: os.waitpid(pid, os.WNOHANG)[0], timeout=5)


def render_bindings(home: Path) -> tuple[Path, str]:
    """Puts this repo's Herdr bindings over the fixture config and returns it with its original text."""
    config = home / ".config/herdr/config.toml"
    original = config.read_text()
    spec = importlib.util.spec_from_file_location("herdr_test_config", ROOT / "wezterm/herdr/config.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config.write_text(module.render(home=home) + original[original.index("[terminal]"):])
    return config, original


def workspace_panes(path: Path, workspace_id: str) -> list[dict[str, Any]]:
    return [pane for pane in api(path, "pane.list")["panes"] if pane["workspace_id"] == workspace_id]


def popup_is_open(path: Path) -> bool:
    with socket.socket(socket.AF_UNIX) as client:
        client.connect(str(path))
        client.sendall(b'{"id":"probe","method":"popup.close","params":{}}\n')
        with client.makefile("rb") as stream:
            return "error" not in json.loads(stream.readline())


def client_drain(fd: int, output: bytearray, seconds: float = 0.0) -> None:
    """Reads what the client wrote, polling for `seconds` first, and keeps the last screenful."""
    deadline = time.monotonic() + seconds
    while True:
        while select.select([fd], [], [], 0)[0]:
            try:
                chunk = os.read(fd, 65536)
            except (OSError, BlockingIOError):
                return
            if not chunk:
                return
            output.extend(chunk)
            del output[:-65536]
        if time.monotonic() >= deadline:
            return
        time.sleep(.05)


def client_wait(fd: int, output: bytearray, check: Callable[[], Any], seconds: float = 0.0) -> Any:
    """Waits for `check` after each read, since the client's answer follows what was just typed."""

    def ready() -> Any:
        client_drain(fd, output, seconds)
        return check()

    return wait_for(ready)


def client_exited(pid: int) -> bool:
    """True once the client exited cleanly; False while it is still running."""
    finished, status = os.waitpid(pid, os.WNOHANG)
    if not finished:
        return False
    assert os.waitstatus_to_exitcode(status) == 0
    return True


@contextmanager
def client_session(env: dict[str, str], request: pytest.FixtureRequest, config: Path, original: str,
                   path: Path, width: int, height: int) -> Iterator[tuple[int, int, bytearray]]:
    """The real Herdr client on a sized pty, restoring the fixture config when the test ends."""
    pid, fd = pty.fork()
    if pid == 0:
        try:
            os.execvpe(str(BINARY), [str(BINARY)], env)
        finally:
            os._exit(127)
    output = bytearray()
    os.set_blocking(fd, False)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", height, width, 0, 0))
    try:
        yield pid, fd, output
    finally:
        if sys.exc_info()[0]:
            request.node.add_report_section("call", "Herdr client", repr(output[-1200:]))
        os.close(fd)
        try:
            os.kill(pid, signal.SIGKILL)
            wait_for(lambda: os.waitpid(pid, os.WNOHANG)[0], timeout=5)
        except (ProcessLookupError, ChildProcessError):
            pass
        config.write_text(original)
        api(path, "server.reload_config")
