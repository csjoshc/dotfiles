"""Both origins over http.client: auth, host checks, the request/respond flow, page
capability isolation, and an SSE snapshot. In-process servers — no subprocess."""

import http.client
import json
import os
import socket
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest
from avlib import claude, core, registry, server

pytestmark = pytest.mark.pure

CLIENT = Path(__file__).resolve().parents[2] / "av/client"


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


def call(port, path, body):
    c = http.client.HTTPConnection(core.HOST, port)
    c.request(
        "POST", path, json.dumps(body), {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"}
    )
    r = c.getresponse()
    return r.status, r.read()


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
        {"path": str(subject), "harness": "claude", "session_id": "sess-1", "rex_block": "b1", "pid": 1},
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
    api(servers, "POST", "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"}, token=core.token())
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
        json.dumps({"path": str(a), "harness": "claude", "session_id": "s1"}),
        {"Authorization": f"Bearer {core.token()}"},
    )
    c.getresponse().read()
    c.request(
        "POST",
        "/api/show",
        json.dumps({"path": str(b), "harness": "claude", "session_id": "s1"}),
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
        json.dumps({"path": str(subject), "harness": "claude", "session_id": "s1"}),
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
    # a held request on a file bound to a dead session
    registry.note_session("dead", "claude", rex_block="b1")
    registry.bind(str(subject), "dead")
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/s.sock" if sid == "live" else None)
    api(servers, "POST", "/api/request", {"path": str(subject), "kind": "chat", "text": "held?"}, token=core.token())
    # the new session in the same pane picks it up on its next prompt
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/hook",
        json.dumps(
            {
                "event": "UserPromptSubmit",
                "harness": "claude",
                "session_id": "live",
                "rex_block": "b1",
                "cwd": str(tmp_path),
            }
        ),
        {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"},
    )
    r = json.loads(c.getresponse().read())
    assert r["notices"] and sent
    assert "held request" in r["notices"][0]


def test_pull_harness_takes_held_requests_from_its_hook_once(servers, tmp_path):
    """Devin has no inbox: a request stays held until one of its hooks fetches it."""
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    hook = {"harness": "devin", "session_id": "dv", "rex_block": "b1", "pid": os.getpid()}
    call(servers, "/api/hook", {"event": "SessionStart", **hook})
    # Devin exports no session id to its tool spawns, so its `av doc` binds through the pane.
    _, shown = call(servers, "/api/show", {"path": str(subject), "rex_block": "b1"})
    assert json.loads(shown)["agent"] == "dv"
    _, filed = call(servers, "/api/request", {"path": str(subject), "kind": "chat", "text": "tighten the intro"})
    filed = json.loads(filed)
    assert filed["agentConnected"] is True
    assert filed["request"]["status"] == "held"
    _, first = call(servers, "/api/hook", {"event": "Stop", **hook})
    notices = json.loads(first)["notices"]
    assert len(notices) == 1
    assert "tighten the intro" in notices[0] and "av message respond" in notices[0]
    from avlib import threads

    assert threads.Thread(str(subject)).requests[filed["request"]["id"]].status == "waiting"
    _, second = call(servers, "/api/hook", {"event": "Stop", **hook})
    assert json.loads(second)["notices"] == []


def test_session_of_an_unknown_harness_is_refused(servers, tmp_path):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    status, _ = call(servers, "/api/hook", {"event": "SessionStart", "harness": "nope", "session_id": "s"})
    assert status == 400
    status, _ = call(servers, "/api/show", {"path": str(subject), "session_id": "s", "harness": "nope"})
    assert status == 400


def test_pane_with_one_reachable_session_needs_no_agent(servers, tmp_path):
    """A session that died without SessionEnd leaves its row; it must not make the pane ambiguous."""
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    registry.note_session("gone", "devin", rex_block="b1", pid=4194303)
    registry.note_session("here", "devin", rex_block="b1", pid=os.getpid())
    _, shown = call(servers, "/api/show", {"path": str(subject), "rex_block": "b1"})
    assert json.loads(shown)["agent"] == "here"


def test_spawn_binds_to_the_session_of_its_harness_process(servers, tmp_path):
    """Devin and omp export no session id; the process above the spawn is the one its hook reported."""
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    registry.note_session("other", "devin", rex_block="b1", pid=os.getppid())
    registry.note_session("mine", "devin", rex_block="b1", pid=os.getpid())
    body = {"path": str(subject), "harness": "devin", "pid": os.getpid(), "rex_block": "b1"}
    _, shown = call(servers, "/api/show", body)
    assert json.loads(shown)["agent"] == "mine"


def test_drafted_comments_reach_the_agent_as_one_message(servers, tmp_path, monkeypatch):
    """Several comments sent together are one delivery, so the agent handles them in one turn."""
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    sent = []
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/fake.sock")
    monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
    _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
    signed = json.loads(shown)["id"]
    drafts = [
        {"kind": "comment", "text": "tighten this", "args": {"selection": "the intro"}},
        {"kind": "comment", "text": "cut this", "args": {"selection": "the aside"}},
        {"kind": "chat", "text": "and check the title"},
    ]
    c = http.client.HTTPConnection(core.HOST, core.page_port())
    c.request("POST", f"/p/{signed}/request", json.dumps({"requests": drafts}), {"Content-Type": "application/json"})
    r = c.getresponse()
    body = json.loads(r.read())
    assert r.status == 200
    assert len(body["requests"]) == 3 and body["agentConnected"] is True
    assert len(sent) == 1
    for text in ("tighten this", "cut this", "and check the title"):
        assert text in sent[0]
    assert sent[0].count("Request ") == 3
    from avlib import threads

    assert [r.status for r in threads.Thread(str(subject)).requests.values()] == ["waiting"] * 3


def post_batch(signed, requests) -> int:
    c = http.client.HTTPConnection(core.HOST, core.page_port())
    c.request("POST", f"/p/{signed}/request", json.dumps({"requests": requests}), {"Content-Type": "application/json"})
    r = c.getresponse()
    r.read()
    return r.status


def test_a_batch_with_a_bad_request_files_none_of_it(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
    signed = json.loads(shown)["id"]
    # a server that refused every batch would pass the rest of this test, so take one first
    assert post_batch(signed, [{"kind": "comment", "text": "kept"}]) == 200
    assert post_batch(signed, [{"kind": "comment", "text": "fine"}, {"kind": "nonsense", "text": "bad kind"}]) == 400
    from avlib import threads

    assert [r.text for r in threads.Thread(str(subject)).requests.values()] == ["kept"]


@pytest.mark.parametrize("requests", [5, "abc", {"kind": "chat", "text": "x"}, [], None])
def test_a_batch_that_is_not_a_list_of_requests_is_refused(servers, tmp_path, monkeypatch, requests):
    """Any page script can post here, so a malformed batch gets a 400, not a crashed handler."""
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
    signed = json.loads(shown)["id"]
    assert post_batch(signed, [{"kind": "chat", "text": "a well-formed batch is taken"}]) == 200
    assert post_batch(signed, requests) == 400


def test_request_reaches_a_claude_session_in_its_own_config_dir(servers, tmp_path, monkeypatch):
    """A gateway launcher sets CLAUDE_CONFIG_DIR for its session only; the server, started
    from another shell, learns the dir from `av doc` and from each hook."""
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    profile = tmp_path / "profile"
    (profile / "sessions").mkdir(parents=True)
    (profile / "sessions" / f"{os.getpid()}.json").write_text(
        json.dumps({"sessionId": "s1", "messagingSocketPath": "/tmp/s1.sock"})
    )
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    sent = []
    monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(sock))
    session = {"harness": "claude", "session_id": "s1", "config_dir": str(profile)}
    call(servers, "/api/show", {"path": str(subject), **session})
    # every hook rewrites the session's row, so it has to name the dir too
    call(servers, "/api/hook", {"event": "Stop", **session})
    _, body = call(servers, "/api/request", {"path": str(subject), "kind": "chat", "text": "hi"})
    assert json.loads(body)["agentConnected"] is True
    assert sent == ["/tmp/s1.sock"]


def test_a_config_dir_that_is_not_a_path_is_refused(servers, tmp_path):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    session = {"harness": "claude", "session_id": "s1", "config_dir": 5}
    status, _ = call(servers, "/api/show", {"path": str(subject), **session})
    assert status == 400
    assert registry.session("s1") is None


def bind(port, subject) -> str:
    """The signed id of a page opened for `subject`."""
    _, shown = call(port, "/api/show", {"path": str(subject)})
    return json.loads(shown)["id"]


def page(method, path, body=None):
    """(status, content type, body) of one request to the pages origin."""
    data = b"" if body is None else json.dumps(body).encode()
    head = (
        f"{method} {path} HTTP/1.1\r\nHost: {core.HOST}:{core.page_port()}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(data)}\r\n\r\n"
    )
    with socket.create_connection((core.HOST, core.page_port()), timeout=5) as conn, conn.makefile("rb") as answer:
        # One write, where http.client makes two: a refused POST is answered with its body unread, and
        # a body that arrives after the server's one read resets the connection under the answer.
        conn.sendall(head.encode() + data)
        status = int(answer.readline().split()[1])
        content_type = http.client.parse_headers(answer)["Content-Type"]
        # The event stream never ends; its status and headers are the answer.
        return status, content_type, b"" if path.endswith("/events") else answer.read()


def test_a_client_file_is_served_as_a_script(servers, tmp_path):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    status, content_type, body = page("GET", f"/p/{bind(servers, subject)}/client/shell.js")
    assert (status, content_type) == (200, "text/javascript")
    assert body == (CLIENT / "shell.js").read_bytes()


def test_a_path_outside_the_client_directory_is_refused(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    client = tmp_path / "av" / "client"
    client.mkdir(parents=True)
    for name in ("client/shell.js", "client/.hidden.js", "client/.git/config.js", "private.js"):
        (client.parent / name).parent.mkdir(exist_ok=True)
        (client.parent / name).write_text("// served only from inside the client directory")
    monkeypatch.setattr(server, "CLIENT", client)
    signed = bind(servers, subject)
    # a server that refused every client path would pass the rest of this test, so take one first
    assert page("GET", f"/p/{signed}/client/shell.js")[0] == 200
    for path in (
        "../private.js",
        "%2e%2e/private.js",
        "..%2fprivate.js",
        "%2e%2e%2fprivate.js",
        "x/../../private.js",
        ".hidden.js",
        ".git/config.js",
        "%2ehidden.js",
        "",
        ".",
        "missing.js",
    ):
        assert page("GET", f"/p/{signed}/client/{path}")[0] == 404, path
    assert page("GET", f"/p/{signed}/client")[0] == 404


def test_no_page_route_answers_a_badly_signed_id(servers, tmp_path):
    from avlib import threads

    subject = tmp_path / "doc.html"
    subject.write_text("<p>x</p>")
    (tmp_path / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    signed = bind(servers, subject)
    routes = [
        ("GET", "/p/{}/", None),
        ("GET", "/p/{}/events", None),
        ("GET", "/p/{}/asset/pic.svg", None),
        ("GET", "/p/{}/client/shell.js", None),
        ("POST", "/p/{}/request", {"kind": "chat", "text": "filed under the real id"}),
    ]
    # a server that refused every request would pass the rest of this test, so each route answers first
    assert [page(method, path.format(signed), body)[0] for method, path, body in routes] == [200] * 5
    page_id, _, signature = signed.rpartition(".")
    forged = [
        page_id,
        f"{page_id}.",
        f"{page_id}.{'0' * len(signature)}",
        f"{page_id}.{signature[:-1]}",
        f"{page_id}x.{signature}",
        f"{'0' * len(page_id)}.{signature}",
    ]
    for bad in forged:
        answers = [page(method, path.format(bad), {"kind": "chat", "text": "forged"} if body else None)[0]
                   for method, path, body in routes]
        assert answers == [403] * 5, bad
    assert [r.text for r in threads.Thread(str(subject)).requests.values()] == ["filed under the real id"]
