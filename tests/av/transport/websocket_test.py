"""A WebSocket through the frame host: an upgrade is passed on as it came, and its frames both ways; a
handshake from another origin, or one the app refuses, never leaves a pipe open to the app."""

import base64
import secrets
import socket
import threading
import time

import fixture_upstream
import pytest
from avlib import core, proxy
from fixture_upstream import Answer
from opened import frame_host
from transport_support import HTML, PAGE, Opened, foreign_origins, open_app, whole

pytestmark = pytest.mark.pure


def test_a_websocket_upgrade_with_a_foreign_origin_never_reaches_the_upstream(servers, upstream):
    app = open_app(upstream.origin)
    for what, origin in foreign_origins(app, upstream).items():
        with Opened(app, "/hmr", [("Origin", origin)]) as opened:
            assert opened.status_line.split()[1] == "403", what
            assert opened.headers.get_all("Sec-WebSocket-Accept") is None, what
            assert opened.headers.get_all("Upgrade") is None, what
    assert upstream.accepted() == 0
    assert upstream.requests == []
    # The page's own upgrade is the one that opens.
    with Opened(app, "/hmr", [("Origin", f"http://{frame_host(app)}")]) as opened:
        assert opened.status_line.split()[1] == "101"
    assert upstream.accepted() == 1


def test_a_websocket_through_the_frame_host_echoes_with_its_subprotocol(servers, upstream):
    app = open_app(upstream.origin)
    asked = [
        ("Origin", f"http://{frame_host(app)}"),
        ("Sec-WebSocket-Protocol", "vite-hmr, other"),
        ("Sec-WebSocket-Extensions", "permessage-deflate; client_max_window_bits"),
    ]
    with Opened(app, "/hmr?token=abc", asked) as opened:
        # The app's answer to the handshake, as it came: a browser takes HTTP/1.1 101 and no other, and
        # the two headers an upgrade is made of are not removed as they are from any other answer.
        assert opened.status_line == "HTTP/1.1 101 Switching Protocols"
        assert opened.headers.get_all("Upgrade") == ["websocket"]
        assert opened.headers.get_all("Connection") == ["Upgrade"]
        assert opened.headers.get_all("Sec-WebSocket-Accept") == [fixture_upstream.accept_for(opened.key)]
        assert opened.headers.get_all("Sec-WebSocket-Protocol") == ["vite-hmr"]
        # It is an answer of a listener of av like any other, and says so.
        assert len(opened.headers.get_all(proxy.MARKER) or []) == 1
        # A short message, and one longer than is moved at one time.
        for message in (b"hello", bytes(range(256)) * 300):
            opened.sock.sendall(fixture_upstream.frame(message, mask=secrets.token_bytes(4)))
            assert fixture_upstream.read_frame(opened.stream) == (fixture_upstream.TEXT, message)
        [request] = upstream.requests
        assert (request.method, request.target) == ("GET", "/hmr?token=abc")
        assert request.values("Sec-WebSocket-Protocol") == ["vite-hmr, other"]
        assert request.values("Sec-WebSocket-Extensions") == ["permessage-deflate; client_max_window_bits"]
        assert request.values("Sec-WebSocket-Key") == [opened.key]
        assert (request.values("Host"), request.values("Origin")) == ([f"127.0.0.1:{upstream.port}"], [upstream.origin])
        # The app closes its end after a close frame, and that ends the client's connection too.
        opened.sock.sendall(fixture_upstream.frame(b"", fixture_upstream.CLOSE, mask=secrets.token_bytes(4)))
        assert fixture_upstream.read_frame(opened.stream) == (fixture_upstream.CLOSE, b"")
        assert opened.stream.read(1) == b""
    # And the other way: a client that goes away ends the app's connection.
    with Opened(app, "/hmr", asked) as opened:
        opened.sock.sendall(fixture_upstream.frame(b"still here", mask=secrets.token_bytes(4)))
        assert fixture_upstream.read_frame(opened.stream) == (fixture_upstream.TEXT, b"still here")
        assert not upstream.hung_up.is_set()
    assert upstream.hung_up.wait(5)


def test_an_accepted_handshake_that_arrives_in_parts_still_opens(servers):
    listening = socket.create_server((core.HOST, 0))
    accepting = b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n"

    def answer_in_parts():
        accepted, _ = listening.accept()
        accepted.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        accepted.recv(65536)
        # The status line in three writes: its first bytes alone do not say whether it is a 101.
        for part in (accepting[:5], accepting[5:10], accepting[10:]):
            accepted.sendall(part)
            time.sleep(0.05)
        accepted.sendall(fixture_upstream.frame(b"open"))
        accepted.recv(65536)  # nothing, once the client has gone
        accepted.close()

    threading.Thread(target=answer_in_parts, daemon=True).start()
    with Opened(open_app(f"http://127.0.0.1:{listening.getsockname()[1]}"), "/hmr") as opened:
        assert opened.status_line == "HTTP/1.1 101 Switching Protocols"
        assert opened.headers.get_all("Upgrade") == ["websocket"]
        assert fixture_upstream.read_frame(opened.stream) == (fixture_upstream.TEXT, b"open")
    listening.close()


def test_a_handshake_the_app_does_not_accept_gets_an_ordinary_answer(servers, upstream):
    app = open_app(upstream.origin)
    own = f"http://{frame_host(app)}"
    # What the app says of its connection to the frame host, which is for no client.
    per_hop = [("Connection", "keep-alive, X-Per-Hop"), ("Keep-Alive", "timeout=5"), ("X-Per-Hop", "1")]
    its_policy = ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
    upstream.answers["/hmr"] = Answer(404, [("Content-Type", "text/plain"), *per_hop], b"no socket at this path")
    upstream.answers["/"] = Answer(headers=[HTML, its_policy, *per_hop], body=PAGE)
    upstream.answers["/old"] = Answer(302, [("Location", f"{upstream.origin}/login?next=%2Fhmr"), *per_hop], b"moved")
    # For each path: the app's status and body, then the policy and the Location the client gets.
    shell_only = [f"frame-ancestors http://{app}.localhost:{core.page_port()}"]
    answered = {
        "/hmr": ("404", b"no socket at this path", None, None),
        "/": ("200", PAGE, shell_only, None),
        "/old": ("302", b"moved", None, [f"{own}/login?next=%2Fhmr"]),
    }
    for path, (status, body, policy, location) in answered.items():
        with Opened(app, path, [("Origin", own)]) as opened:
            assert opened.status_line.split()[1] == status, path
            for name in ("Connection", "Keep-Alive", "X-Per-Hop"):
                assert opened.headers.get_all(name) is None, (path, name)
            assert opened.headers.get_all("Content-Security-Policy") == policy, path
            assert opened.headers.get_all("Location") == location, path
            assert len(opened.headers.get_all(proxy.MARKER) or []) == 1, path
            # The body is the app's, a page with no bridge tag: a handshake asks for no document.
            assert opened.headers.get_all("Content-Length") == [str(len(body))], path
            assert opened.stream.read() == body, path
    # Each was a handshake when the app got it: the app is the one that did not accept.
    assert [request.values("Upgrade") for request in upstream.requests] == [["websocket"]] * 3


def test_a_refused_handshake_leaves_no_pipe_to_the_app(servers, upstream):
    upstream.answers["/hmr"] = Answer(404, [("Content-Type", "text/plain")], b"no socket at this path")
    upstream.answers["/api/items"] = Answer(201, [("Content-Type", "application/json")], b'{"saved": true}')
    app = open_app(upstream.origin)
    # A key of sixteen fixed bytes: a random one could spell the HOST that `whole` fills in.
    key = base64.b64encode(bytes(range(16)))
    handshake = (
        b"GET /hmr HTTP/1.1\r\nHost: HOST\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
        b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + b"\r\n\r\n"
    )
    # A second request behind the handshake, in the same write. A pipe would carry it to the app as it
    # is: under another site's Origin, which the frame host refuses on a request of its own.
    second = (
        b"POST /api/items HTTP/1.1\r\nHost: HOST\r\nOrigin: https://example.com\r\n"
        b"Connection: close\r\nContent-Length: 2\r\n\r\n{}"
    )
    head, body = whole(app, handshake + second)
    assert head.split()[1] == b"404"
    # One answer, and the connection ended behind it.
    assert body == b"no socket at this path"
    assert [(request.method, request.target) for request in upstream.requests] == [("GET", "/hmr")]
    assert upstream.accepted() == 1


def test_a_handshake_answered_with_avs_marker_is_refused(servers, upstream):
    held = b"<p>what a listener of av holds</p>"
    upstream.answers["/hmr"] = Answer(headers=[HTML, (proxy.MARKER, "1")], body=held)
    upstream.answers["/gone"] = Answer(404, [("Content-Type", "text/plain"), (proxy.MARKER.lower(), "")], held)
    app = open_app(upstream.origin)
    for path in ("/hmr", "/gone"):
        with Opened(app, path) as opened:
            assert opened.status_line.split()[1] == "502", path
            assert opened.headers.get_content_type() == "text/plain", path
            assert held not in opened.stream.read(), path
