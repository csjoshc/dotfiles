"""opencode delivery against a stand-in for its background service. In-process, pure."""

import base64
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest
from avlib import core, deliver, opencode, registry, threads

pytestmark = pytest.mark.pure


@pytest.fixture()
def service(tmp_path, monkeypatch):
    """A running opencode service: records each prompt it admits, answers `status`."""
    seen: dict[str, Any] = {"prompts": [], "status": 200}

    class Service(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen["prompts"].append((self.path, self.headers.get("Authorization"), body))
            self.send_response(seen["status"])
            self.end_headers()

    httpd = ThreadingHTTPServer((core.HOST, 0), Service)
    threading.Thread(target=httpd.serve_forever, args=(0.002,), daemon=True).start()
    state = tmp_path / "xdg-state"
    (state / "opencode").mkdir(parents=True)
    (state / "opencode/service.json").write_text(
        json.dumps({"url": f"http://{core.HOST}:{httpd.server_port}", "pid": os.getpid(), "password": "s3cret"})
    )
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    yield seen
    httpd.shutdown()


def file_request(subject, text):
    """File a request on a page an opencode session opened; (agent connected, request status)."""
    subject.write_text("x")
    deliver.show(str(subject), registry.SessionIdentity("ses_1", "opencode"))
    result = deliver.submit_request(str(subject), "chat", text)
    return result["agentConnected"], threads.Thread(str(subject)).requests[result["request"]["id"]].status


def test_request_reaches_the_session_through_the_service(service, tmp_path):
    assert file_request(tmp_path / "doc.md", "shorten this") == (True, "waiting")
    [(path, auth, body)] = service["prompts"]
    assert path == "/api/session/ses_1/prompt"
    assert auth == "Basic " + base64.b64encode(b"opencode:s3cret").decode()
    assert "shorten this" in body["text"] and set(body) == {"text"}


def test_request_the_service_refuses_stays_held(service, tmp_path):
    service["status"] = 404  # the session is gone
    assert file_request(tmp_path / "doc.md", "shorten this") == (False, "held")



def test_no_service_means_no_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "empty"))
    assert opencode.service() is None
    assert file_request(tmp_path / "doc.md", "shorten this") == (False, "held")
    assert registry.bound(str(tmp_path / "doc.md")) == "ses_1"

