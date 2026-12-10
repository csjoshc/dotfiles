"""Every answer of a listener says it is av's, and the frame host refuses what is not the page's own: an app
that is down, one that hangs up, one that answers with another listener's marker, and a stored page that
names a port of this server. The listeners are real loopback sockets, in this process."""

import json
import socket
import threading

import fixture_upstream
import pytest
from avlib import content, core, deliver, proxy, threads, transport
from fixture_upstream import Answer
from opened import frame_host, open_page
from transport_support import AS_A_FRAME, HTML, PAGE, ask, open_app, send, whole

pytestmark = pytest.mark.pure


def test_every_listener_answers_with_avs_marker_header(servers, upstream, tmp_path):
    (tmp_path / "report.html").write_text("<p>quarterly figures</p>")
    signed = open_page(tmp_path / "report.html")
    file_page = signed.partition(".")[0]
    app = open_app(upstream.origin)
    api, shell, frames = core.api_port(), core.page_port(), core.content_port()
    bearer = [("Authorization", f"Bearer {core.token()}")]
    elsewhere = [("Origin", "https://example.com")]
    # Each answer and the status that says it is the one meant: (port, Host, method, path, headers).
    asked = {
        "the API, an answer": (200, (api, f"127.0.0.1:{api}", "GET", "/health", bearer)),
        "the API, no token": (401, (api, f"127.0.0.1:{api}", "GET", "/health", ())),
        "the API, another host": (403, (api, "example.com", "GET", "/health", bearer)),
        "the API, a method it has not": (501, (api, f"127.0.0.1:{api}", "PUT", "/health", bearer)),
        "the shell, a page": (200, (shell, f"{file_page}.localhost:{shell}", "GET", f"/p/{signed}/", ())),
        "the shell, a thread's events": (
            200,
            (shell, f"{file_page}.localhost:{shell}", "GET", f"/p/{signed}/events", ()),
        ),
        "the shell, the old address": (302, (shell, f"127.0.0.1:{shell}", "GET", f"/p/{signed}/", ())),
        "the shell, another host": (403, (shell, f"example.com:{shell}", "GET", f"/p/{signed}/", ())),
        "the content port, a file page": (200, (frames, frame_host(file_page), "GET", "/report.html", ())),
        "the content port, a file it has not": (404, (frames, frame_host(file_page), "GET", "/missing.html", ())),
        "the content port, a method a file page has not": (
            501,
            (frames, frame_host(file_page), "POST", "/report.html", ()),
        ),
        "the content port, no page's host": (403, (frames, f"127.0.0.1:{frames}", "GET", "/report.html", ())),
        "the content port, an app page": (200, (frames, frame_host(app), "GET", "/", ())),
        "the content port, an app page asked from elsewhere": (403, (frames, frame_host(app), "POST", "/", elsewhere)),
    }
    upstream.answers["/"] = Answer(headers=[HTML], body=PAGE)
    for what, (status, request) in asked.items():
        answer = send(*request)
        answer.close()
        assert answer.status == status, what
        assert len(answer.headers.get_all(proxy.MARKER) or []) == 1, what
    # An app that is down, asked for a script and for a document.
    upstream.stop()
    for headers in ((), AS_A_FRAME):
        answer = send(frames, frame_host(app), "GET", "/", headers)
        answer.close()
        assert answer.status == 502, headers
        assert len(answer.headers.get_all(proxy.MARKER) or []) == 1, headers


def test_an_upstream_that_stopped_gets_the_not_answering_page_and_the_listener_stays_up(servers, upstream, tmp_path):
    (tmp_path / "report.html").write_text("<p>quarterly figures</p>")
    file_page = open_page(tmp_path / "report.html").partition(".")[0]
    upstream.answers["/"] = Answer(headers=[HTML], body=PAGE)
    app = open_app(upstream.origin)
    assert ask(app, headers=AS_A_FRAME)[0] == 200
    upstream.stop()
    status, headers, body = ask(app, headers=AS_A_FRAME)
    assert (status, headers.get_content_type()) == (502, "text/html")
    page = body.decode(headers.get_content_charset())
    assert "not answering" in page and upstream.origin in page
    assert "nothing is listening there yet" in page
    # The page is the frame host's own, for the frame to show: its shell may frame it, and it has no
    # bridge, so the shell says comments are unavailable.
    assert headers.get_all("Content-Security-Policy") == [f"frame-ancestors http://{app}.localhost:{core.page_port()}"]
    assert headers.get_all("X-Frame-Options") is None
    assert content.BRIDGE_TAG not in body
    # Anything but a document gets one plain line: a script the page loads, a post with a body.
    for method, sent, posted in (
        ("GET", [("Sec-Fetch-Dest", "script"), ("Accept", "*/*")], None),
        ("POST", [("Content-Type", "application/json")], b'{"name": "x"}'),
    ):
        status, headers, body = ask(app, "/api/items", method, sent, posted)
        assert (status, headers.get_content_type()) == (502, "text/plain"), method
        assert b"not answering" in body and b"<" not in body, method
        assert b"nothing is listening there yet" in body, method
    # The listener is still up: a file page is served right after.
    status, _, body = ask(file_page, "/report.html")
    assert status == 200 and b"quarterly figures" in body


def test_an_app_that_hangs_up_before_it_answers_is_not_answering(servers):
    listening = socket.create_server((core.HOST, 0))

    def hang_up():
        accepted, _ = listening.accept()
        accepted.recv(65536)
        accepted.close()

    threading.Thread(target=hang_up, daemon=True).start()
    app = open_app(f"http://127.0.0.1:{listening.getsockname()[1]}")
    status, headers, body = ask(app, headers=AS_A_FRAME)
    listening.close()
    assert (status, headers.get_content_type()) == (502, "text/html")
    assert b"not answering" in body
    assert b"it hung up before answering" in body


def test_an_app_that_takes_the_request_and_says_nothing_is_not_answering(servers, monkeypatch):
    monkeypatch.setattr(transport, "ANSWER_TIMEOUT", 0.3)
    listening = socket.create_server((core.HOST, 0))
    held = []
    threading.Thread(target=lambda: held.append(listening.accept()[0]), daemon=True).start()
    app = open_app(f"http://127.0.0.1:{listening.getsockname()[1]}")
    status, _, body = ask(app, headers=AS_A_FRAME)
    listening.close()
    assert status == 502 and b"not answering" in body
    assert b"it took the connection but sent no answer within 0.3 seconds" in body


def test_an_app_that_closes_early_under_its_declared_length_is_framed_by_what_came(servers):
    # It declares 9999 bytes, sends a head that decides the tag, then closes: the answer to the
    # client carries the bytes that came plus the tag, framed to that count, never the declaration.
    sent = b"<!doctype html><html><head><title>t</title>"
    listening = socket.create_server((core.HOST, 0))

    def answer_then_close():
        accepted, _ = listening.accept()
        accepted.recv(65536)
        accepted.sendall(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 9999\r\n\r\n" + sent
        )
        accepted.close()

    threading.Thread(target=answer_then_close, daemon=True).start()
    app = open_app(f"http://127.0.0.1:{listening.getsockname()[1]}")
    status, headers, body = ask(app, headers=AS_A_FRAME)
    listening.close()
    assert status == 200
    assert body.count(content.BRIDGE_TAG) == 1
    assert body.replace(content.BRIDGE_TAG, b"") == sent
    assert headers.get_all("Content-Length") == [str(len(body))]


def test_an_app_that_stalls_before_the_tag_is_decided_gets_the_not_answering_page(servers, monkeypatch):
    # Headers come, then nothing: the prefix wait keeps the answer timeout, so the frame gets the
    # not-answering page (naming the break-off) instead of a load that never arrives.
    monkeypatch.setattr(transport, "ANSWER_TIMEOUT", 0.3)
    listening = socket.create_server((core.HOST, 0))
    held = []

    def stall():
        accepted, _ = listening.accept()
        held.append(accepted)
        accepted.recv(65536)
        accepted.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nContent-Length: 5000\r\n\r\n")

    threading.Thread(target=stall, daemon=True).start()
    app = open_app(f"http://127.0.0.1:{listening.getsockname()[1]}")
    status, _, body = ask(app, headers=AS_A_FRAME)
    listening.close()
    assert status == 502 and b"not answering" in body
    assert b"it took the connection but sent no answer within 0.3 seconds" in body


def test_an_upstream_that_answers_with_avs_marker_is_not_proxied(servers, upstream):
    held = b"<p>what a listener of av holds</p>"
    upstream.answers["/"] = Answer(headers=[HTML, (proxy.MARKER, "1")], body=held)
    upstream.answers["/api"] = Answer(
        headers=[("Content-Type", "application/json"), (proxy.MARKER.lower(), "")], body=held
    )
    app = open_app(upstream.origin)
    for path in ("/", "/api"):
        status, headers, body = ask(app, path, headers=AS_A_FRAME)
        assert (status, headers.get_content_type()) == (502, "text/plain"), path
        assert held not in body, path
    # The listeners of this very server, as a page would have them after av moved to other ports. The
    # API would answer this request: it has the token and the API's own host.
    token = [("Authorization", f"Bearer {core.token()}")]
    for port in (core.api_port(), core.page_port(), core.content_port()):
        status, headers, body = ask(open_app(f"http://127.0.0.1:{port}"), "/health", headers=token)
        assert (status, headers.get_content_type()) == (502, "text/plain"), port
        assert b'"ok"' not in body, port


def test_a_stored_page_that_names_avs_own_port_is_refused_before_anything_is_sent(servers, upstream, tmp_path):
    # Rows a server once run on other ports would have left: each app's address is a listener of this one now.
    api = core.api_port()
    token = [("Authorization", f"Bearer {core.token()}")]
    for port in (api, core.page_port(), core.content_port()):
        for host in ("127.0.0.1", "localhost", "[::1]"):
            status, headers, _ = ask(open_app(f"http://{host}:{port}"), "/health", headers=token)
            assert (status, headers.get_content_type()) == (502, "text/plain"), (host, port)
    # The API would act on this request before it answered. It carries the API's token, and a frame host
    # sends a request on under the host of the page's app, which here is the API's own.
    notes = tmp_path / "notes.md"
    notes.write_text("x")
    filing = json.dumps({"path": str(notes), "kind": "chat", "text": "sent to a frame host"}).encode()
    as_json = [*token, ("Content-Type", "application/json")]
    status, headers, _ = ask(open_app(f"http://127.0.0.1:{api}"), "/api/request", "POST", as_json, filing)
    assert (status, headers.get_content_type()) == (502, "text/plain")
    assert threads.Thread(deliver.canonical(str(notes))).requests == {}
    # A server that filed nothing whoever asked would pass the line above: asked itself, the API files it.
    assert send(api, f"127.0.0.1:{api}", "POST", "/api/request", as_json, filing).status == 200
    assert [filed.text for filed in threads.Thread(deliver.canonical(str(notes))).requests.values()] == [
        "sent to a frame host"
    ]
    # A page whose app is no listener of av is served as before.
    upstream.answers["/"] = Answer(headers=[HTML], body=PAGE)
    assert ask(open_app(upstream.origin), headers=AS_A_FRAME)[0] == 200


def test_an_answer_with_no_body_is_passed_on_with_its_headers(servers, upstream):
    upstream.answers["/"] = Answer(headers=[HTML, ("ETag", '"v1"')], body=PAGE)
    upstream.answers["/gone"] = Answer(204, [("X-Deleted", "1")])
    upstream.answers["/cached"] = Answer(304, [("ETag", '"v1"'), ("Cache-Control", "max-age=60")])
    app = open_app(upstream.origin)
    # A HEAD: the length is of the body a GET would get from the app, and no byte of a body follows.
    head, body = whole(app, b"HEAD / HTTP/1.1\r\nHost: HOST\r\nAccept: text/html\r\n\r\n")
    assert head.startswith(b"HTTP/1.0 200 ") and body == b""
    assert f"Content-Length: {len(PAGE)}\r\n".encode() in head and b'ETag: "v1"' in head
    status, headers, body = ask(app, "/gone", "DELETE")
    assert (status, body, headers.get_all("X-Deleted")) == (204, b"", ["1"])
    assert headers.get_all("Content-Length") is None
    status, headers, body = ask(app, "/cached", headers=[("If-None-Match", '"v1"')])
    assert (status, body, headers.get_all("ETag")) == (304, b"", ['"v1"'])
    assert headers.get_all("Content-Length") is None
    assert upstream.requests[-1].values("If-None-Match") == ['"v1"']
    # The frame host's own answer to a HEAD has no body either.
    upstream.stop()
    head, body = whole(app, b"HEAD / HTTP/1.1\r\nHost: HOST\r\nAccept: text/html\r\n\r\n")
    assert head.startswith(b"HTTP/1.0 502 ") and body == b""


def test_an_app_named_localhost_is_reached_on_either_loopback_address(servers, upstream):
    text = [("Content-Type", "text/plain")]
    upstream.answers["/"] = Answer(headers=text, body=b"on 127.0.0.1")
    assert ask(open_app(f"http://localhost:{upstream.port}"))[::2] == (200, b"on 127.0.0.1")
    assert upstream.requests[-1].values("Host") == [f"localhost:{upstream.port}"]
    try:
        other = fixture_upstream.Upstream("::1")
    except OSError:
        pytest.skip("missing: an IPv6 loopback address")
    # A dev server often listens on ::1 alone.
    with other:
        other.answers["/"] = Answer(headers=text, body=b"on ::1")
        for origin in (f"http://localhost:{other.port}", other.origin):
            assert ask(open_app(origin))[::2] == (200, b"on ::1"), origin
        assert [request.values("Host") for request in other.requests] == [
            [f"localhost:{other.port}"],
            [f"[::1]:{other.port}"],
        ]
