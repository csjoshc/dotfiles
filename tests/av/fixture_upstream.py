"""A web app for tests: a server on a loopback port, in a thread, that answers what a test gives it for
a path, records every connection it accepted and every request it received, and echoes WebSocket text
frames. Standard library only. It is the app; the frames a test's own client sends are built here too,
so both ends speak the same few."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import io
import socket
import struct
import threading
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

# The path of the request `accepted` makes for itself. It is answered and not recorded.
_OWN = "/__counted"
TEXT, CLOSE = 1, 8  # WebSocket opcodes


def accept_for(key: str) -> str:
    """The Sec-WebSocket-Accept a server owes a handshake that sent this Sec-WebSocket-Key (RFC 6455)."""
    return base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()


def frame(payload: bytes, opcode: int = TEXT, mask: bytes = b"") -> bytes:
    """One whole WebSocket frame. A client masks what it sends: give it four mask bytes."""
    masked = 0x80 if mask else 0
    size = len(payload)
    if size < 126:
        head = bytes([0x80 | opcode, masked | size])
    elif size < 1 << 16:
        head = bytes([0x80 | opcode, masked | 126]) + struct.pack("!H", size)
    else:
        head = bytes([0x80 | opcode, masked | 127]) + struct.pack("!Q", size)
    if mask:
        payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
    return head + mask + payload


def read_frame(stream: io.BufferedIOBase) -> tuple[int, bytes] | None:
    """(opcode, payload) of the next frame on a stream, unmasked. None when the stream ended."""
    head = stream.read(2)
    if len(head) < 2:
        return None
    size = head[1] & 0x7F
    if size == 126:
        size = struct.unpack("!H", stream.read(2))[0]
    elif size == 127:
        size = struct.unpack("!Q", stream.read(8))[0]
    mask = stream.read(4) if head[1] & 0x80 else b""
    payload = stream.read(size)
    if mask:
        payload = bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
    return head[0] & 0x0F, payload


@dataclass
class Answer:
    """What the app answers at a path. Headers go out as given, in order, and a name may repeat. The app
    adds a Content-Length unless the test gave one. With `release`, the body is in two parts and sent in
    chunks: `body` at once, `rest` when the test sets `release`."""

    status: int = 200
    headers: list[tuple[str, str]] = field(default_factory=list)
    body: bytes = b""
    rest: bytes = b""
    release: threading.Event | None = None


@dataclass
class Request:
    """A request as the app received it."""

    method: str
    target: str  # the path and query, to the letter
    headers: list[tuple[str, str]]
    body: bytes

    def values(self, name: str) -> list[str]:
        """Each value of a header, by its name in any letter case, in the order received."""
        return [value for sent, value in self.headers if sent.lower() == name.lower()]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    app: Upstream

    def log_message(self, *args: Any) -> None:
        pass

    def handle(self) -> None:
        # A client that drops an answer unread resets the connection. That ends it, and is no error
        # of the app's for the server to print.
        with contextlib.suppress(ConnectionError):
            super().handle()

    def __getattr__(self, name: str) -> Any:
        # http.server asks for do_<METHOD>: the app answers every method the same way.
        if name.startswith("do_"):
            return self._answer
        raise AttributeError(name)

    def _body(self) -> bytes:
        if "chunked" not in (self.headers.get("Transfer-Encoding") or "").lower():
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = b""
        while size := int(self.rfile.readline().split(b";")[0], 16):
            body += self.rfile.read(size)
            self.rfile.readline()
        self.rfile.readline()
        return body

    def _send(self, status: int, headers: list[tuple[str, str]]) -> None:
        lines = [f"HTTP/1.1 {status} {HTTPStatus(status).phrase}", *(f"{name}: {value}" for name, value in headers)]
        self.wfile.write(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))

    def _chunk(self, part: bytes) -> None:
        if part:  # a chunk of no bytes is the one that ends a body
            self.wfile.write(f"{len(part):x}\r\n".encode() + part + b"\r\n")

    def _answer(self) -> None:
        # The target as it came: http.server folds a leading `//` of `self.path` into one slash.
        target = self.requestline.split()[1]
        try:
            body = self._body()
        except ValueError:  # the connection ended inside a body in chunks: no request to record or answer
            self.close_connection = True
            return
        if target == _OWN:
            return self._send(204, [])
        request = Request(self.command, target, self.headers.items(), body)
        self.app.requests.append(request)
        answer = self.app.answers.get(target.partition("?")[0])
        # A handshake at a path no test gave an answer for opens the echo.
        if answer is None and "websocket" in " ".join(request.values("Upgrade")).lower():
            return self._echo(request)
        if answer is None:
            answer = Answer(404, [("Content-Type", "text/plain")], b"the app has nothing at this path")
        headers = list(answer.headers)
        bodiless = answer.status in (204, 304)
        if answer.release is not None:
            headers.append(("Transfer-Encoding", "chunked"))
        elif not bodiless and not any(name.lower() == "content-length" for name, _ in headers):
            headers.append(("Content-Length", str(len(answer.body))))
        self._send(answer.status, headers)
        if bodiless or self.command == "HEAD":
            return
        if answer.release is None:
            self.wfile.write(answer.body)
            return
        self._chunk(answer.body)
        # The test lets the rest go. The limit only ends this thread when a test failed before it did.
        answer.release.wait(10)
        self._chunk(answer.rest)
        self.wfile.write(b"0\r\n\r\n")

    def _echo(self, request: Request) -> None:
        """Answer a WebSocket handshake, with the first subprotocol asked for, then send each text frame back."""
        asked = [name.strip() for value in request.values("Sec-WebSocket-Protocol") for name in value.split(",")]
        headers = [
            ("Upgrade", "websocket"),
            ("Connection", "Upgrade"),
            ("Sec-WebSocket-Accept", accept_for(request.values("Sec-WebSocket-Key")[0])),
            *([("Sec-WebSocket-Protocol", asked[0])] if asked else []),
        ]
        self._send(101, headers)
        self.close_connection = True
        while (got := read_frame(self.rfile)) is not None:
            opcode, payload = got
            if opcode == CLOSE:
                self.wfile.write(frame(payload, CLOSE))
                return
            if opcode == TEXT:
                self.wfile.write(frame(payload))
        self.app.hung_up.set()


class Upstream:
    """The app, serving from the moment it is made until `stop`, or the end of its `with` block.
    `answers` maps a path, without its query, to what the app answers there, to a WebSocket handshake
    too; any other path is a 404, or the echo for a handshake."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        self.answers: dict[str, Answer] = {}
        self.requests: list[Request] = []
        # Set when a WebSocket ended with no close frame: the other end went away.
        self.hung_up = threading.Event()
        self._connections = 0
        self._own = 0
        app = self

        class Server(ThreadingHTTPServer):
            address_family = socket.AF_INET6 if ":" in host else socket.AF_INET
            daemon_threads = True

            def get_request(self) -> tuple[Any, Any]:
                accepted = super().get_request()
                app._connections += 1
                return accepted

        self._server = Server((host, port), type("Handler", (_Handler,), {"app": self}))
        self.host = host
        self.port: int = self._server.server_address[1]
        self.origin = f"http://[{host}]:{self.port}" if ":" in host else f"http://{host}:{self.port}"
        threading.Thread(target=self._server.serve_forever, args=(0.002,), daemon=True).start()

    def accepted(self) -> int:
        """How many connections the app accepted from anyone but this method. It makes one of its own to
        be sure: connections are accepted in the order they were made, so when its own has been answered,
        every one made before it has been counted."""
        own = http.client.HTTPConnection(self.host, self.port, timeout=5)
        own.request("GET", _OWN)
        own.getresponse().read()
        own.close()
        self._own += 1
        return self._connections - self._own

    def stop(self) -> None:
        """Stop answering: from here on a connection to the app's port is refused."""
        self._server.shutdown()
        self._server.server_close()

    def __enter__(self) -> Upstream:
        return self

    def __exit__(self, *exc: object) -> None:
        self.stop()
