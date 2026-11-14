"""Both origins over http.client: auth, host checks, the request/respond flow, page
capability isolation, and an SSE snapshot. In-process servers — no subprocess."""

import http.client
import json
import socket
import threading
from http.server import ThreadingHTTPServer

import pytest
from avlib import claude, core, registry, server

pytestmark = pytest.mark.pure


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture()
def servers(monkeypatch):
    api_port = free_port()
    while (page_port := free_port()) != api_port + 1:
        api_port = page_port
    monkeypatch.setenv("AV_PORT", str(api_port))
    api = ThreadingHTTPServer((core.HOST, api_port), server.Api)
    page = ThreadingHTTPServer((core.HOST, core.page_port()), server.Page)
    api.daemon_threads = page.daemon_threads = True
    for s in (api, page):
        threading.Thread(target=s.serve_forever, args=(0.02,), daemon=True).start()
    yield api_port
    api.shutdown()
    page.shutdown()


def api(port, method, path, body=None, token=None, host=None):
    c = http.client.HTTPConnection(core.HOST, port)
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if host is not None:
        headers["Host"] = host
    c.request(method, path, json.dumps(body) if body is not None else None, headers)
    r = c.getresponse()
    r.read()
    return r.status


def test_health_requires_bearer(servers):
    assert api(servers, "GET", "/health") == 401
    assert api(servers, "GET", "/health", token="wrong") == 401
    assert api(servers, "GET", "/health", token=core.token()) == 200


def test_host_header_guard(servers):
    status = api(servers, "GET", "/health", token=core.token(), host="evil.example")
    assert status == 403


def test_show_binds_agent_env_session(servers, tmp_path):
    subject = tmp_path / "doc.md"
    subject.write_text("# hi\n")
    status = api(
        servers,
        "POST",
        "/api/show",
        {"path": str(subject), "session_id": "sess-1", "rex_block": "b1", "pid": 1},
        token=core.token(),
    )
    # 200 whether or not claude has the session; the URL comes back signed
    assert status == 200
    assert registry.bound(str(subject)) == "sess-1"


def test_request_held_without_agent(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/request",
        json.dumps({"path": str(subject), "kind": "chat", "text": "hi"}),
        {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"},
    )
    r = json.loads(c.getresponse().read())
    assert r["agentConnected"] is False
    assert r["request"]["status"] == "held"


def test_request_delivered_to_bound_session(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    sent = []
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/fake.sock" if sid == "s1" else None)
    monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
    api(servers, "POST", "/api/show", {"path": str(subject), "session_id": "s1"}, token=core.token())
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/request",
        json.dumps({"path": str(subject), "kind": "comment", "text": "fix", "args": {"selection": "x"}}),
        {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"},
    )
    r = json.loads(c.getresponse().read())
    assert r["agentConnected"] is True
    assert len(sent) == 1
    assert str(subject) in sent[0] and "a comment on the passage" in sent[0]


def test_page_capability_isolation(servers, tmp_path, monkeypatch):
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text("a")
    b.write_text("b")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/show",
        json.dumps({"path": str(a), "session_id": "s1"}),
        {"Authorization": f"Bearer {core.token()}"},
    )
    c.getresponse().read()
    c.request(
        "POST",
        "/api/show",
        json.dumps({"path": str(b), "session_id": "s1"}),
        {"Authorization": f"Bearer {core.token()}"},
    )
    id_b = json.loads(c.getresponse().read())["id"]
    # page B's signed id can't post into A's thread
    c2 = http.client.HTTPConnection(core.HOST, core.page_port())
    c2.request(
        "POST", f"/p/{id_b}/request", json.dumps({"kind": "chat", "text": "hi"}), {"Content-Type": "application/json"}
    )
    assert c2.getresponse().status == 200
    from avlib import threads

    assert [r.kind for r in threads.Thread(str(a)).requests.values()] == []
    assert len(threads.Thread(str(b)).requests) == 1


def test_page_requires_valid_signature(servers):
    c = http.client.HTTPConnection(core.HOST, core.page_port())
    c.request("GET", "/p/forged.id/")
    assert c.getresponse().status == 403


def test_sse_snapshot(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/show",
        json.dumps({"path": str(subject), "session_id": "s1"}),
        {"Authorization": f"Bearer {core.token()}"},
    )
    signed = json.loads(c.getresponse().read())["id"]
    sse = http.client.HTTPConnection(core.HOST, core.page_port())
    sse.request("GET", f"/p/{signed}/events")
    r = sse.getresponse()
    assert r.status == 200
    line1 = r.fp.readline().decode()
    line2 = r.fp.readline().decode()
    assert line1.startswith("event: thread")
    snap = json.loads(line2.removeprefix("data: "))
    assert snap["replay"] is True
    assert snap["agentConnected"] is False
    sse.close()


def test_respond_records_phase(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/request",
        json.dumps({"path": str(subject), "kind": "chat", "text": "q"}),
        {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"},
    )
    rid = json.loads(c.getresponse().read())["request"]["id"]
    status = api(
        servers,
        "POST",
        "/api/respond",
        {"path": str(subject), "phase": "done", "ids": [rid], "text": "ok"},
        token=core.token(),
    )
    assert status == 200
    from avlib import threads

    assert threads.Thread(str(subject)).requests[rid].status == "done"


def test_hook_registers_and_flushes(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    sent = []
    monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
    monkeypatch.setattr(claude, "alive", lambda sid: False)
    # a held request on a file bound to a dead session
    registry.note_session("dead", rex_block="b1")
    registry.bind(str(subject), "dead")
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/s.sock" if sid == "live" else None)
    api(servers, "POST", "/api/request", {"path": str(subject), "kind": "chat", "text": "held?"}, token=core.token())
    # the new session in the same pane picks it up on its next prompt
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/hook",
        json.dumps({"event": "UserPromptSubmit", "session_id": "live", "rex_block": "b1", "cwd": str(tmp_path)}),
        {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"},
    )
    r = json.loads(c.getresponse().read())
    assert r["notices"] and sent
    assert "held request" in r["notices"][0]
