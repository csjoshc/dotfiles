"""What moves the bytes of an app page: a request that came to the page's frame host goes on to the app,
and the app's answer comes back. Every rule is a decision of proxy.py, called here in a fixed order.
For a request: the admission rule, the Origin rule, then the headers the app gets, and only then the
app. For an answer:
av's marker, then the headers (hop-by-hop, redirect, framing policy), then the body. Past the marker,
the one answer that goes on as it came is the 101 that accepts a WebSocket handshake, and behind it
the connection is a pipe. A handshake the app answers any other way gets an answer like every other.

One request to a connection, as on every listener of av, so a body of no declared length ends where
the connection closes. Where a body ends is said again on each side: a client or the app may send
chunks, and a document with the bridge tag in it is longer than the app's.

No registry read here: routes/frame.py finds the page a Host header names, and hands in its frame host, the
origin of its shell, the address of its app and av's own ports.

`probe` asks an app once before `av page` opens it with comments. It is here because it reaches the app
as a request does: at the addresses proxy.py gives, under the app's own Host, with no name looked up."""

from __future__ import annotations

import contextlib
import http.client
import io
import itertools
import selectors
import socket
import time
import urllib.parse
from collections.abc import Collection, Iterator
from html import escape
from http.server import BaseHTTPRequestHandler

from avlib import content, kinds, proxy

BLOCK = 64 * 1024  # bytes moved at one time, and the most one line of a head or a chunk may hold
CONNECT_TIMEOUT = 3.0  # seconds an app has to take a connection before it counts as not answering
# Seconds an app has to start its answer once it has the request. An app that took the connection and then
# says nothing held its thread here for good, and one more with each reload of the frame.
ANSWER_TIMEOUT = 30.0
LINGER = 2.0  # seconds a client has to go quiet or close, after an answer of the frame host's own
PROBE = 2.0  # seconds an app has to answer the probe of `av page`, its redirects included
HOPS = 5  # redirects a probe follows before it gives up
SWITCHING = b"HTTP/1.1 101"  # how the one answer that accepts a WebSocket handshake begins
FROM_AV = "the app's address is a listener of av itself, and av does not forward to av"
NOT_ADMITTED = "the app's address is not one av forwards to: a loopback one, and no listener of av itself"

# What a frame shows when its app is not answering. No colour of its own: the browser's, light or dark.
NOT_ANSWERING = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="color-scheme" content="light dark">
<title>Not answering</title>
</head>
<body>
<p>The app at {origin} is not answering: {cause}.</p>
<p>Reload this page once it runs again.</p>
<script>parent.postMessage({{avDown: true}}, "*")</script>
</body>
</html>
"""


class _Refusal(Exception):
    """A request the frame host answers itself, with a status and one plain line, in place of the app."""

    def __init__(self, status: int, line: str) -> None:
        super().__init__(line)
        self.status = status


class _Down(Exception):
    """The app took no connection, or broke off before it answered, and why not, in safe words."""

    def __init__(self, cause: str = "it hung up before answering") -> None:
        super().__init__(cause)
        self.cause = cause


def _cause(error: BaseException, broke_off: bool = False) -> str:
    """Why an app did not answer, for the page a frame shows instead. Never the exception's own
    text, which says only how this machine's sockets failed. `broke_off` says its headers had
    already come, so it broke off while answering rather than before it."""
    if isinstance(error, TimeoutError):
        return f"it took the connection but sent no answer within {ANSWER_TIMEOUT:g} seconds"
    return "it broke off while answering" if broke_off else "it hung up before answering"


def serve(
    handler: BaseHTTPRequestHandler, frame_host: str, shell: str, address: str, av_ports: Collection[int]
) -> None:
    """Answer one request that came to an app page's frame host. `shell` is the origin of the page's
    shell, `address` the origin the page's row holds for its app, `av_ports` the ports av listens on."""
    asked: proxy.Headers = handler.headers.items()
    # Past the first byte of an answer nothing more can be said: a client or an app that breaks off
    # there ends the connection, and that is all.
    with contextlib.suppress(OSError, http.client.HTTPException):
        # A row outlives the ports it was admitted against: an av started on other ports since may
        # listen at its address, and would act on a request before its marker stopped the answer.
        upstream = proxy.upstream_origin(address, av_ports)
        if upstream is None:
            return _say(handler, 502, "text/plain", NOT_ADMITTED)
        try:
            if not proxy.origin_ok(asked, frame_host):
                raise _Refusal(403, "only the app's own page may ask for it")
            framing, body = _sent_body(handler, asked)
            headers = [*_with_length(proxy.request_headers(asked, frame_host, upstream), None), *framing]
            with contextlib.closing(_connect(upstream)) as app:
                _ask(handler, app, headers, body)
                # Only a 101 turns the connection into a pipe. Any other answer to a handshake is an
                # answer like every other, and the connection ends behind it.
                if proxy.is_upgrade(asked) and _accepted(app.sock):
                    _open(handler, app.sock)
                else:
                    _pass_on(handler, app, frame_host, shell, upstream)
        except _Refusal as refusal:
            _say(handler, refusal.status, "text/plain", str(refusal))
        except _Down as down:
            # A frame gets a page to show, which its shell alone may frame; a script or a fetch, a line.
            if proxy.is_document(asked):
                page = NOT_ANSWERING.format(origin=escape(upstream), cause=escape(down.cause))
                _say(handler, 502, "text/html; charset=utf-8", page, f"frame-ancestors {shell}")
            else:
                _say(handler, 502, "text/plain", f"the app at {upstream} is not answering: {down.cause}")


def _sent_body(handler: BaseHTTPRequestHandler, asked: proxy.Headers) -> tuple[proxy.Headers, Iterator[bytes]]:
    """Where the client's body ends, said again for the app: the one header that says it, and the
    body as it goes on the wire."""
    try:
        length, chunked = proxy.request_body(asked)
    except ValueError as e:
        raise _Refusal(400, str(e)) from e
    if chunked:
        return [("Transfer-Encoding", "chunked")], _chunks(handler.rfile)
    return _with_length([], length), _counted(handler.rfile, length or 0)


def _counted(stream: io.BufferedIOBase, length: int) -> Iterator[bytes]:
    """`length` bytes of the client's stream, a block at a time as they come in."""
    while length:
        block = stream.read(min(length, BLOCK))
        if not block:
            raise ConnectionError("the client hung up inside its body")
        length -= len(block)
        yield block


def _chunks(stream: io.BufferedIOBase) -> Iterator[bytes]:
    """A body the client sends in chunks, in chunks again for the app. A chunk's extension and the
    trailers after the last chunk are not passed on."""
    while True:
        try:
            size = int(stream.readline(BLOCK).split(b";")[0], 16)
        except ValueError:
            size = -1
        if size < 0:
            raise _Refusal(400, "a chunk of the body has no size")
        if size == 0:
            break
        yield b"%x\r\n" % size
        yield from _counted(stream, size)
        yield b"\r\n"
        stream.readline(BLOCK)  # the line break that ends a chunk
    while stream.readline(BLOCK) not in (b"\r\n", b"\n", b""):
        pass
    yield b"0\r\n\r\n"


def _left(deadline: float) -> float:
    """The seconds left until a deadline, for a socket to wait. TimeoutError once it has passed: a
    socket told to wait no time does not wait, it fails another way."""
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError
    return left


def _connect(upstream: str, deadline: float | None = None) -> http.client.HTTPConnection:
    """A connection to the app, at the first of its addresses that takes one, each tried until
    `deadline` when there is one. When none takes one, the _Down says why, by what each attempt did."""
    tried = timed_out = unreachable = False
    for host, port in proxy.addresses(upstream):
        tried = True
        try:
            timeout = CONNECT_TIMEOUT if deadline is None else _left(deadline)
            app = http.client.HTTPConnection(host, port, timeout=timeout)
            app.connect()
            # The limit was for connecting. An answer can be a stream that stays open, or a socket.
            app.sock.settimeout(None)
            return app
        except ConnectionRefusedError:
            pass
        except TimeoutError:
            timed_out = True
        except OSError:
            unreachable = True
    if timed_out:
        cause = "it did not take the connection in time"
    elif tried and not unreachable:
        cause = "nothing is listening there yet"
    else:
        cause = "it could not be reached"
    raise _Down(cause)


def _ask(
    handler: BaseHTTPRequestHandler, app: http.client.HTTPConnection, headers: proxy.Headers, body: Iterator[bytes]
) -> None:
    """Send the client's request on to the app: its method and target as they came, the headers the
    app gets, then its body as it comes in."""
    # Not `handler.path`: http.server folds a leading `//` of that into one slash. No host is read
    # out of the target here, so it goes to the app to the letter.
    target = handler.requestline.split()[1]
    try:
        app.putrequest(handler.command, target, skip_host=True, skip_accept_encoding=True)
        for name, value in headers:
            app.putheader(name, value)
    except (ValueError, http.client.InvalidURL) as e:
        # http.client sends no control character, and no byte outside ASCII in a target.
        raise _Refusal(400, "the request holds a character that cannot be sent on") from e
    try:
        app.endheaders(body)
    except OSError as e:
        raise _Down(_cause(e)) from e


def _pass_on(
    handler: BaseHTTPRequestHandler, app: http.client.HTTPConnection, frame_host: str, shell: str, upstream: str
) -> None:
    """Pass the app's answer on to the client: the marker first, then the headers, then the body."""
    # Held here: an answer that ends with Connection: close takes the socket, and app.sock is None.
    sock = app.sock
    try:
        sock.settimeout(ANSWER_TIMEOUT)
        answer = app.getresponse()
        sock.settimeout(None)  # the limit was for the head: a body can be a stream that stays open
    except (OSError, http.client.HTTPException) as e:
        raise _Down(_cause(e)) from e
    sent: proxy.Headers = answer.getheaders()
    if proxy.from_av(sent):
        raise _Refusal(502, FROM_AV)
    headers = [
        (name, proxy.redirect(value, upstream, frame_host) if name.lower() == "location" else value)
        for name, value in proxy.response_headers(sent, shell)
    ]
    if handler.command == "HEAD" or answer.status < 200 or answer.status in (204, 304):
        # No body follows, whatever the headers say of one: they go on as the app sent them.
        return _begin(handler, answer, headers)
    length = answer.length  # None when the app sends chunks, or closes where the body ends
    blocks: Iterator[bytes]
    if proxy.injects(handler.headers.items(), answer.status, sent, length):
        # The feeder re-frames the length itself: declared plus the tag, or the bytes actually held
        # when the app closed early. With none declared, no length is said from here.
        held, _injected, length = _bridge_prefix(answer, length, sock)
        blocks = itertools.chain([held], _blocks(answer))
    else:
        blocks = _blocks(answer)
    _begin(handler, answer, _with_length(headers, length))
    for block in blocks:
        handler.wfile.write(block)


def _bridge_prefix(
    answer: http.client.HTTPResponse, declared: int | None, sock: socket.socket | None
) -> tuple[bytes, bool, int | None]:
    """The start of an answer's body, read until the bridge tag's place is decided or the head bound
    is passed, with the tag in it when one goes in, and whether it did. Reads stop one byte past the
    bound, so deciding that takes no more than that. At the bound, a closed doctype or html tag is
    still a safe place; with none, the bytes go out as they came, with no tag before an unseen doctype.
    `declared` is the length the app said, re-framed to the bytes actually held when the app closes
    its body early under it. The socket keeps the answer timeout while the prefix is read, so an app
    that stalls before deciding gets the not-answering page instead of a frame that never loads."""
    held = b""
    safe = 0
    # The timeout is best-effort on both ends: a Connection: close answer hands http.client's socket
    # to the response and closes it once read, so setting (or clearing) one time can find it gone.
    if sock is not None:
        with contextlib.suppress(OSError):
            sock.settimeout(ANSWER_TIMEOUT)
    try:
        while True:
            try:
                piece = answer.read1(min(BLOCK, kinds.HEAD_CAP + 1 - len(held)))
            except (OSError, http.client.HTTPException) as e:
                raise _Down(_cause(e, broke_off=True)) from e
            if not piece:
                if not held:
                    return held, False, declared
                # The app closed its body here: frame what was actually held, not what it declared.
                actual = len(held) if declared is None or declared > len(held) else declared
                at, _ = content.scan_head(held, True)
                assert at is not None  # a final scan always decides
                return held[:at] + content.BRIDGE_TAG + held[at:], True, actual + len(content.BRIDGE_TAG)
            held += piece
            at, safe = content.scan_head(held, False)
            if at is not None and (declared is None or declared > kinds.HEAD_CAP):
                # Streaming on from here: a declared length grows by the tag, and an app that
                # closes early under it truncates like any pass-through. Within the bound the
                # feeder instead reads to the end below, so its framing counts what actually came.
                tagged = held[:at] + content.BRIDGE_TAG + held[at:]
                grown = declared + len(content.BRIDGE_TAG) if declared is not None else None
                return tagged, True, grown
            if len(held) > kinds.HEAD_CAP:
                if safe > 0:
                    tagged = held[:safe] + content.BRIDGE_TAG + held[safe:]
                    grown = declared + len(content.BRIDGE_TAG) if declared is not None else None
                    return tagged, True, grown
                return held, False, declared
    finally:
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.settimeout(None)


def _begin(handler: BaseHTTPRequestHandler, answer: http.client.HTTPResponse, headers: proxy.Headers) -> None:
    """The status line and headers of an answer of the app, on their way to the client."""
    handler.send_response_only(answer.status, answer.reason)
    for name, value in headers:
        handler.send_header(name, value)
    handler.end_headers()


def _blocks(answer: http.client.HTTPResponse) -> Iterator[bytes]:
    """What is left of an answer's body, each block as soon as the app has sent it."""
    while block := answer.read1(BLOCK):
        yield block


def _with_length(headers: proxy.Headers, length: int | None) -> proxy.Headers:
    """The headers with the length of the body as it goes on from here: one Content-Length, or none
    for a body that ends another way. What the sender said of its own length is not passed on."""
    kept = [(name, value) for name, value in headers if name.lower() != "content-length"]
    return kept if length is None else [*kept, ("Content-Length", str(length))]


def _accepted(app: socket.socket) -> bool:
    """Whether the app accepts a handshake: its answer begins with `SWITCHING`. Those bytes are looked
    at and left in the socket, since the two kinds of answer are read two ways: a 101 raw, for the
    pipe, and any other as every answer is."""
    try:
        return app.recv(len(SWITCHING), socket.MSG_PEEK | socket.MSG_WAITALL) == SWITCHING
    except OSError as e:
        raise _Down(_cause(e)) from e


def _open(handler: BaseHTTPRequestHandler, app: socket.socket) -> None:
    """A WebSocket the app accepted: pass its answer to the handshake on, then copy bytes both ways
    until either side closes. The answer goes on as it came, status line included: a browser takes
    `HTTP/1.1 101` and no other, and the headers an upgrade is made of are the ones any other answer
    loses."""
    try:
        head, behind = _head(app)
    except OSError as e:
        raise _Down(_cause(e)) from e
    if proxy.from_av(http.client.parse_headers(io.BytesIO(head.partition(b"\r\n")[2] + b"\r\n")).items()):
        raise _Refusal(502, FROM_AV)
    handler.wfile.write(head)
    handler.end_headers()  # av's marker, and the blank line that ends the head
    client = handler.connection
    # The client's stream may hold what it sent behind its handshake: that is taken once, without
    # waiting, and from here on the socket is read.
    client.setblocking(False)
    early = handler.rfile.read1(BLOCK)
    client.setblocking(True)
    client.sendall(behind)
    app.sendall(early)
    with selectors.DefaultSelector() as readable:
        readable.register(client, selectors.EVENT_READ, (client, app))
        readable.register(app, selectors.EVENT_READ, (app, client))
        while True:
            for key, _ in readable.select():
                source, other = key.data
                block = source.recv(BLOCK)
                if not block:
                    return
                other.sendall(block)


def _head(app: socket.socket, deadline: float | None = None) -> tuple[bytes, bytes]:
    """The status line and headers of an answer, as the app sent them, and what it sent behind them.
    With a `deadline`, the whole of the head is waited for until then and no longer."""
    got = b""
    while b"\r\n\r\n" not in got:
        if deadline is not None:
            app.settimeout(_left(deadline))
        more = app.recv(BLOCK)
        if not more or len(got) > BLOCK:  # the app hung up, or sends a head that never ends
            raise _Down("it hung up before answering")
        got += more
    head, _, behind = got.partition(b"\r\n\r\n")
    return head + b"\r\n", behind


def _say(handler: BaseHTTPRequestHandler, status: int, content_type: str, text: str, policy: str = "") -> None:
    """An answer of the frame host's own, in place of the app's. The client may still be sending a
    body nobody read. Closing on that resets the connection, and a reset can reach the client ahead
    of the answer, so only the sending side is closed here, and what the client still sends is read
    and dropped until it closes or goes quiet."""
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    if policy:
        handler.send_header("Content-Security-Policy", policy)
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(text.encode())
    client = handler.connection
    client.shutdown(socket.SHUT_WR)
    client.settimeout(LINGER)
    while client.recv(BLOCK):
        pass


def probe(url: str, upstream: str) -> str | None:
    """Why `av page` does not show the app at `url` with comments, or None when it does: the app is
    asked for the page once, a redirect is followed while it stays with the app, and where that ends
    is judged by proxy.probe_refusal. `upstream` is the app's origin, as the admission rule gave it.
    All of it has `PROBE` seconds, and no body is read."""
    deadline = time.monotonic() + PROBE
    try:
        for _ in range(HOPS + 1):
            status, headers = _asked(url, upstream, deadline)
            location = next((value for name, value in headers if name.lower() == "location"), None)
            if status in (301, 302, 303, 307, 308) and location is not None:
                url = urllib.parse.urljoin(url, location)
                if proxy.same_app(url, upstream):
                    continue
            return proxy.probe_refusal(upstream, url, headers)
        return f"it redirects more than {HOPS} times"
    except TimeoutError:
        return f"it did not answer within {PROBE:g} seconds"
    except (_Down, OSError, http.client.HTTPException, ValueError, IndexError):
        # No connection, one that broke off, or an answer or a URL that is not HTTP's.
        return "it is not answering"


def _asked(url: str, upstream: str, deadline: float) -> tuple[int, proxy.Headers]:
    """The status and headers of the app's answer to one GET for the document at `url`."""
    parts = urllib.parse.urlsplit(url)
    target = f"{parts.path or '/'}?{parts.query}" if parts.query else parts.path or "/"
    with contextlib.closing(_connect(upstream, deadline)) as app:
        app.putrequest("GET", target, skip_host=True, skip_accept_encoding=True)
        # What a frame host sends for a document: the app's own Host, since a dev server checks it.
        for name, value in proxy.request_headers([("Accept", "text/html")], "", upstream):
            app.putheader(name, value)
        app.endheaders()
        head, _ = _head(app.sock, deadline)
    status, _, rest = head.partition(b"\r\n")
    return int(status.split()[1]), http.client.parse_headers(io.BytesIO(rest + b"\r\n")).items()
