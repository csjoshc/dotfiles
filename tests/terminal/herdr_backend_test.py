"""Herdr API errors carry their code, so callers branch on it instead of the message text."""
import importlib
import json
import socket
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def fake_server(reply):
    """A private socket answering one request with reply(request); yields its path and the requests seen."""
    # AF_UNIX paths are capped near 104 bytes; pytest's tmp_path on macOS can exceed that.
    with tempfile.TemporaryDirectory(dir="/tmp") as directory, socket.socket(socket.AF_UNIX) as server:
        path = Path(directory) / "herdr.sock"
        server.bind(str(path))
        path.chmod(0o600)
        server.listen(1)
        requests: list[dict] = []

        def answer():
            connection, _ = server.accept()
            with connection, connection.makefile("rwb") as stream:
                request = json.loads(stream.readline())
                requests.append(request)
                stream.write(json.dumps({"id": request["id"], **reply(request)}).encode() + b"\n")
                stream.flush()

        thread = threading.Thread(target=answer)
        thread.start()
        try:
            yield path, requests
        finally:
            thread.join(5)


@pytest.mark.parametrize(("error", "code"), [({"code": "pane_not_found"}, "pane_not_found"),
                                             ({}, "request_failed")])
def test_an_api_error_exposes_its_code_and_keeps_the_message(monkeypatch, error, code):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    backend = importlib.import_module("herdr_backend")
    with fake_server(lambda request: {"error": error}) as (path, _requests), pytest.raises(backend.HerdrError) as caught:
        backend.Client({"HERDR_SOCKET_PATH": str(path)}).call("pane.get", pane_id="w1:p1")
    assert caught.value.code == code
    assert str(caught.value) == f"Herdr pane.get: {code}"
    assert isinstance(caught.value, ValueError)


def test_current_outside_any_pane_is_the_servers_focused_pane(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    backend = importlib.import_module("herdr_backend")
    focused = {"pane_id": "w1:p3", "terminal_id": "t3", "cwd": "/repo"}
    with fake_server(lambda request: {"result": {"pane": focused, "type": "pane_current"}}) as (path, requests):
        pane = backend.Client({"HERDR_SOCKET_PATH": str(path)}).current()
    assert pane == focused
    assert [(request["method"], request["params"]) for request in requests] == [("pane.current", {})]


def test_the_dotfiles_session_socket_follows_the_config_home(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "herdr"))
    backend = importlib.import_module("herdr_backend")
    assert backend.session_socket({"HOME": "/Users/me"}) == Path("/Users/me/.config/herdr/sessions/dotfiles/herdr.sock")
    assert backend.session_socket({"HOME": "/Users/me", "XDG_CONFIG_HOME": "/cfg"}) == Path("/cfg/herdr/sessions/dotfiles/herdr.sock")
