"""What the transport tests share: the page and app constants, requests sent to a listener by hand, and
the WebSocket handshake a page's own client makes. No test lives here."""

from __future__ import annotations

import base64
import http.client
import secrets
import socket
from collections.abc import Sequence

from avlib import core, registry, subjects
from fixture_upstream import Answer, Upstream
from opened import frame_host

# An HTML page with a script of its own, and a byte that is not UTF-8: a page may declare any encoding.
PAGE = (
    b"<!doctype html>\n<html><head><title>shop</title>"
    b'<script src="/app.js"></script></head><body><p>caf\xe9</p></body></html>\n'
)
HTML = ("Content-Type", "text/html; charset=latin-1")
# What a browser sends for the document of a frame.
AS_A_FRAME = [
    ("Sec-Fetch-Dest", "iframe"),
    ("Accept", "text/html,application/xhtml+xml,*/*;q=0.8"),
    ("Accept-Encoding", "gzip, deflate, br, zstd"),
]
# What a browser sends for a script a page loads.
AS_A_SCRIPT = [("Sec-Fetch-Dest", "script"), ("Accept", "*/*")]
# A file the app has itself, at whatever path a test puts it.
THEIRS = Answer(headers=[("Content-Type", "text/javascript")], body=b"// the app's own file at this path")


def open_app(origin: str, project: str = "/code/shop") -> str:
    """Register an app as a page, which only a test does until a command opens one: its page id."""
    page_id = secrets.token_hex(12)
    registry.save_page(page_id, subjects.spell(subjects.App(project, origin)))
    return page_id


def send(
    port: int, host: str, method: str, path: str, headers: Sequence[tuple[str, str]] = (), body: bytes | None = None
) -> http.client.HTTPResponse:
    """One request to a listener, sent under `host`: the answer, its body not yet read. The connection
    goes to 127.0.0.1 whatever the Host header names. Headers go out as given, in order, and no other
    is added but the length of a body."""
    c = http.client.HTTPConnection(core.HOST, port, timeout=5)
    c.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    for name, value in [("Host", host), *headers]:
        c.putheader(name, value)
    if body is not None:
        c.putheader("Content-Length", str(len(body)))
    c.endheaders(body)
    return c.getresponse()


def ask(
    page_id: str,
    path: str = "/",
    method: str = "GET",
    headers: Sequence[tuple[str, str]] = (),
    body: bytes | None = None,
) -> tuple[int, http.client.HTTPMessage, bytes]:
    """(status, headers, body) of one request to the content port under a page's hostname."""
    answer = send(core.content_port(), frame_host(page_id), method, path, headers, body)
    return answer.status, answer.headers, answer.read()


def foreign_origins(app: str, upstream: Upstream) -> dict[str, str]:
    """Origin headers that are not the frame host's own, for the app page `app`."""
    return {
        "another site": "https://example.com",
        "the app's own origin": upstream.origin,
        "the page's shell": f"http://{app}.localhost:{core.page_port()}",
        "another page's frame host": f"http://{open_app(upstream.origin, '/code/blog')}.localhost:{core.content_port()}",
        "the frame host's name with no port": f"http://{app}.localhost",
        "null": "null",
    }


class Opened:
    """A WebSocket handshake sent to the content port under a page's hostname, by hand: the status line
    and headers of the answer, and the stream for the frames behind them."""

    def __init__(self, page_id: str, path: str, headers: Sequence[tuple[str, str]] = ()) -> None:
        self.key = base64.b64encode(secrets.token_bytes(16)).decode()
        lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {frame_host(page_id)}",
            "Connection: Upgrade",
            "Upgrade: websocket",
            "Sec-WebSocket-Version: 13",
            f"Sec-WebSocket-Key: {self.key}",
            *(f"{name}: {value}" for name, value in headers),
        ]
        self.sock = socket.create_connection((core.HOST, core.content_port()), timeout=5)
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        self.stream = self.sock.makefile("rb")
        self.status_line = self.stream.readline().decode().rstrip("\r\n")
        self.headers = http.client.parse_headers(self.stream)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stream.close()
        self.sock.close()


def whole(page_id: str, request: bytes) -> tuple[bytes, bytes]:
    """(head, body) of the answer to a request written by hand, read until the frame host closes the
    connection: what http.client would not send, or would not show."""
    with socket.create_connection((core.HOST, core.content_port()), timeout=5) as sock:
        sock.sendall(request.replace(b"HOST", frame_host(page_id).encode()))
        with sock.makefile("rb") as stream:
            head, _, body = stream.read().partition(b"\r\n\r\n")
    return head, body
