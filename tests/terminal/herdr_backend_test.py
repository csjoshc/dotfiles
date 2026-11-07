"""Herdr API errors carry their code, so callers branch on it instead of the message text."""
import importlib
import json
import socket
import tempfile
import threading
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure
ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(("error", "code"), [({"code": "pane_not_found"}, "pane_not_found"),
                                             ({}, "request_failed")])
def test_an_api_error_exposes_its_code_and_keeps_the_message(monkeypatch, error, code):
    monkeypatch.syspath_prepend(str(ROOT / "wsl"))
    backend = importlib.import_module("herdr_backend")
    # AF_UNIX paths are capped near 104 bytes; pytest's tmp_path on macOS can exceed that.
    with tempfile.TemporaryDirectory(dir="/tmp") as directory, socket.socket(socket.AF_UNIX) as server:
        path = Path(directory) / "herdr.sock"
        server.bind(str(path))
        path.chmod(0o600)
        server.listen(1)

        def answer():
            connection, _ = server.accept()
            with connection, connection.makefile("rwb") as stream:
                request = json.loads(stream.readline())
                stream.write(json.dumps({"id": request["id"], "error": error}).encode() + b"\n")
                stream.flush()

        thread = threading.Thread(target=answer)
        thread.start()
        with pytest.raises(backend.HerdrError) as caught:
            backend.Client({"HERDR_SOCKET_PATH": str(path)}).call("pane.get", pane_id="w1:p1")
        thread.join(5)
    assert caught.value.code == code
    assert str(caught.value) == f"Herdr pane.get: {code}"
    assert isinstance(caught.value, ValueError)
