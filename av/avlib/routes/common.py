"""What the three listeners share: the handler base and its count of requests in flight, the version
of the code this process runs, the page client's files, the reads and checks every listener makes of a
request (its body, its Host, whether a page's own shell posted it), the address a frame loads from, the
files a listener may serve, and the theme.

`flying()` reads the in-flight count under `_FLIGHT`. `CLIENT` is read as `common.CLIENT` too, since
a test replaces it here. It imports no other routes module.
"""

from __future__ import annotations

import errno
import io
import json
import secrets
import socket
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Any, cast

from avlib import atomic, content, core, kinds, proxy, restart

# The version of the code this process runs: read once, here, as the code is loaded.
VERSION = restart.version()


def record_serving() -> None:
    """Note that this process's VERSION serves, for the skew a handover's two versions make."""
    restart.record_served(core.state_dir(), VERSION)


def serving_versions() -> list[str]:
    """The versions that served recently: more than one is a page and its data from two versions."""
    return restart.served_versions(core.state_dir())


# The page client: plain files, served as they are under /p/<signed>/client/ on the shell port and
# under content.PREFIX on the content port.
CLIENT = Path(__file__).resolve().parents[2] / "client"

MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".css": "text/css",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".json": "application/json",
    ".webp": "image/webp",
}


def file_in(root: Path, rel: str) -> Path | None:
    """The file a URL path names under `root`, for every listener that serves files: it must resolve
    to inside the root, so a symlink that leaves it is refused, be a file, and have no dot-file in its path.
    A NUL byte names no file, and resolving a path that holds one raises."""
    name = urllib.parse.unquote(rel)
    if "\0" in name:
        return None
    try:
        target = (root / name).resolve()
        base = root.resolve()
        if not str(target).startswith(str(base) + "/") or not target.is_file():
            return None
    except OSError as error:
        # A path past the filesystem's limit names no file; every other failure keeps the 500 contract.
        if error.errno != errno.ENAMETOOLONG:
            raise
        return None
    if any(part.startswith(".") for part in target.relative_to(base).parts):
        return None
    return target


# Bytes of a POST body read into memory: a full turn of full-length requests in four-byte characters, and
# room for their arguments.
BODY_CAP = 4 * kinds.TURN_CAP * kinds.TEXT_CAP * 2
# Seconds the whole of a POST body is given to arrive, from when its head was read.
BODY_WAIT = 10.0
# Seconds each read of a request's head may wait, from its first byte: a client that stops halfway is
# no longer in flight after it, so a restart does not wait on it.
HEAD_WAIT = 10.0
_BLOCK = 1 << 16  # bytes of a body asked of the connection at a time
# Bytes of a body av refuses unread that are read anyway before the refusal goes out, so a client still
# writing it finishes and reads the answer instead of a reset. A larger body is refused unread.
_DRAIN_CAP = 16 << 20
# Seconds that drain may wait for the client to finish sending it.
_DRAIN_WAIT = 1.0


def _drain_body(handler: BaseHTTPRequestHandler, length: int) -> None:
    """Read up to `length` bytes of a body av will not keep: the client's write completes, so the close
    after the refusal does not reset it away. A client that stops sending is left to its own timeout."""
    conn, left = handler.connection, length
    waited = conn.gettimeout()
    try:
        conn.settimeout(_DRAIN_WAIT)
        while left > 0:
            got = cast(io.BufferedReader, handler.rfile).read(min(left, _BLOCK))
            if not got:
                return
            left -= len(got)
    except OSError:
        pass
    finally:
        conn.settimeout(waited)


def read_body(handler: BaseHTTPRequestHandler) -> dict[str, Any]:
    """The JSON object a POST carries; no body reads as an empty one. A list, a string or a number is
    refused here, where both origins read a body, so no handler indexes a value that is not an object.
    So is a body that ends before the length it declared: what came is a part, whatever it parses as.
    One that has not come whole within BODY_WAIT raises `_Late`, which the shared handler answers."""
    try:
        length = int(handler.headers.get("Content-Length") or 0)
    except ValueError:
        raise core.Refused("the Content-Length is not a number") from None
    if not length:
        return {}
    if not 0 < length <= BODY_CAP:
        # The client is still writing it: closing now resets the answer away. Read what it sent, bounded.
        _drain_body(handler, min(length, _DRAIN_CAP))
        raise core.Refused(f"a body holds at most {BODY_CAP} bytes")
    sent = _sent(handler, length)
    if len(sent) != length:
        raise core.Refused("the body ended before its Content-Length")
    try:
        body = json.loads(sent)
    except ValueError:
        raise core.Refused("the body is not JSON") from None
    if not isinstance(body, dict):
        raise core.Refused("the body must be a JSON object")
    return body


class _Late(Exception):
    """A body did not arrive within BODY_WAIT. No ValueError and no OSError: no route answers it as a body it
    refuses or a tool that failed, and the shared handler answers 408."""


def _sent(handler: BaseHTTPRequestHandler, length: int) -> bytes:
    """Up to `length` bytes of a request's body: fewer when the client closed first. BODY_WAIT is for the
    whole of it, so each read waits only for what is left: a client that sends a byte now and then gets
    no longer than one that sends nothing. Without it the handler, and the count of requests in flight a
    restart waits on, were held for as long as the client kept the connection."""
    conn, parts, missing = handler.connection, [], length
    waited, end = conn.gettimeout(), time.monotonic() + BODY_WAIT
    try:
        while missing:
            left = end - time.monotonic()
            if left <= 0:
                raise _Late
            conn.settimeout(left)
            try:
                part = cast(io.BufferedReader, handler.rfile).read1(min(missing, _BLOCK))
            except TimeoutError:
                raise _Late from None
            if not part:
                break
            parts.append(part)
            missing -= len(part)
    finally:
        conn.settimeout(waited)
    return b"".join(parts)


def host_ok(handler: BaseHTTPRequestHandler, port: int) -> bool:
    return handler.headers.get("Host", "") == f"{core.HOST}:{port}"


def frame_address(signed: str, at: str) -> str:
    """Where the shell of a framed page loads its frame from: the path `at` on the content port, under
    the page's own hostname. For an HTML page that is its file, for an app the route it was opened at.
    The same hostname keeps the page's cookies with it; the other port puts the frame on another
    origin than its shell, so it cannot script the shell or post as it."""
    page_id = signed.rpartition(".")[0]
    return f"http://{content.hostname(page_id)}:{core.content_port()}{at}"


def from_its_shell(handler: BaseHTTPRequestHandler) -> bool:
    """Whether a POST to a page's filing, step, merge or theme endpoint is one the page's own shell made.
    Page.do_POST asks after the Host header was found to be the shell's own, so the shell's origin is
    http://<that host>.
    A browser sets Origin and Sec-Fetch-Site itself, and no script can change them: a page in a frame,
    on the shell's hostname but another port, sends another Origin and `same-site`. A form or a beacon
    can post to another origin unasked, but never as JSON. A missing header is a refusal, not a pass."""
    headers = handler.headers
    return (
        headers.get_content_type() == "application/json"
        and headers.get("Origin") == f"http://{headers.get('Host')}"
        and headers.get("Sec-Fetch-Site") == "same-origin"
    )


# The theme the user chose with the panel's toggle, for every page: one word in a file of the state
# directory. A doc is on 127.0.0.1 and each HTML page or app on a hostname of its own, so no store of
# the browser is shared by all of them, and the server, which serves every shell, holds the choice.
THEMES = ("light", "dark")


def theme_path() -> Path:
    return core.state_dir() / "theme"


def theme() -> str:
    """The chosen theme, light or dark, or "" when none is: no file, or one that holds anything else."""
    try:
        held = theme_path().read_text().strip()
    except (OSError, ValueError):
        return ""
    return held if held in THEMES else ""


def choose_theme(body: dict[str, Any]) -> dict[str, Any]:
    """Keep the theme a shell posted, for every page served from now on; "" forgets the choice. Raises
    ValueError, having changed nothing, for anything else. The route tells the open pages."""
    chosen = body.get("theme")
    if chosen == "":
        theme_path().unlink(missing_ok=True)
    elif isinstance(chosen, str) and chosen in THEMES:
        atomic.write(theme_path(), chosen)
    else:
        raise core.Refused(f'a theme is one of: {", ".join(THEMES)}, or "" for none')
    return {"theme": chosen}


# Requests in flight: read from their first byte, and not yet answered in full. An event stream and a
# request forwarded to an app leave the count when they begin: they can last for hours.
_FLYING = 0
_FLIGHT = threading.Lock()


def flying() -> int:
    """Requests currently in flight across the three listeners."""
    with _FLIGHT:
        return _FLYING


def _flight(by: int) -> None:
    global _FLYING
    with _FLIGHT:
        _FLYING += by


# What is read of a request refused with a 414 before the connection closes anyway.
LONG_LINE_DRAIN = 1 << 22


def _drain_after_error(handler: BaseHTTPRequestHandler) -> None:
    """A request line past the parser's read leaves the client still writing when the 414 goes out:
    closing then resets the connection, the reset overtakes the answer, and the client reads nothing.
    Half-close and read what it sent until it closes its own side (a second, for one that does not)."""
    try:
        handler.wfile.flush()
        handler.connection.shutdown(socket.SHUT_WR)
        handler.connection.settimeout(1.0)
        seen = 0
        while seen < LONG_LINE_DRAIN:
            chunk = cast(io.BufferedReader, handler.rfile).read1(65536)
            if not chunk:
                return
            seen += len(chunk)
    except OSError:
        pass


class Handler(BaseHTTPRequestHandler):
    """What the three listeners share: no request log, av's marker on every answer, a refusal in
    plain text, the count of requests in flight, and the answer to a route that raised and to a body
    that did not come."""

    _counted = False
    _waited: float | None = None  # the connection's timeout outside the head's read
    _begun = False  # whether the head of an answer went out
    _request_ref: str | None = None  # the id of a request this handler failed, in its log and its 500

    def log_message(self, *args: Any) -> None:
        pass

    def handle_one_request(self) -> None:
        # In flight from the first byte, not from the connection: a browser opens connections it sends
        # nothing on. Until after the last write, not the handler's return: the threads are daemons, and
        # a process that left with one mid-answer would cut it.
        # peek, not a read of the socket: what a client sent ahead on a kept connection is in rfile already.
        cast(io.BufferedReader, self.rfile).peek(1)
        self._request_ref = None
        self._counted = True
        _flight(1)
        # The head is read under HEAD_WAIT: a read that times out ends the request in the base class,
        # which closes the connection. `parse_request` puts the connection's own timeout back.
        self._waited = self.connection.gettimeout()
        self.connection.settimeout(HEAD_WAIT)
        try:
            super().handle_one_request()
        except ConnectionError:
            raise  # the client hung up: no one is left to answer
        except _Late:
            # What comes later on this connection would be read as the next request: it is closed.
            self.close_connection = True
            self._reject(408, "the request's body did not arrive in time")
        except core.Refused as refused:
            self._refused(refused)
        except Exception:
            self._failed()
        finally:
            self.connection.settimeout(self._waited)
            self._uncount()

    def parse_request(self) -> bool:
        # It reads the head's header lines. Once they are read, the route reads its body and writes
        # its answer under the connection's own timeout, with BODY_WAIT for the body.
        parsed = super().parse_request()
        self.connection.settimeout(self._waited)
        return parsed

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        # A bad request line can leave the parser at HTTP/0.9, which suppresses status and headers.
        if self.request_version == "HTTP/0.9":
            self.request_version = "HTTP/1.0"
        super().send_error(code, message, explain)
        if code == 414:  # the parser's own status for a request line it stopped reading
            _drain_after_error(self)

    def _failed(self) -> None:
        """A route raised what it does not catch: it is said once in the log, with its trace, and answered
        500 in two words, none of them the cause's. Left to the base class the request got no answer at all.
        An answer whose head went out already ends where it stood."""
        # The id ties the answer to its one log line: a report of a 500 can name the trace to read.
        self._request_ref = secrets.token_hex(4)
        print(f"av: a {self.command} request failed [{self._request_ref}]\n{traceback.format_exc()}", end="", flush=True)
        if not self._begun:
            cast(Any, self)._headers_buffer = []  # the head the route had begun and did not send
            self._reject(500, "internal error")

    def _uncount(self) -> None:
        """Take this request out of the count: it is answered, or it is one a restart does not wait for."""
        if self._counted:
            self._counted = False
            _flight(-1)

    def end_headers(self) -> None:
        # Every answer passes here, a refusal of the base class included: an app page whose upstream
        # turns out to be a listener of av is told so by this header, and is not forwarded.
        self.send_header(proxy.MARKER, "1")
        # No answer is read as another type than it declares: a file a page may write is never run as a
        # script or a style for what its bytes look like. MIME has the type of each file a page loads.
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()
        self._begun = True

    def _refused(self, refused: core.Refused) -> None:
        """The one refusal, answered the same way on every listener: the status the refusal names — a
        4xx, 400 when it names none — and a JSON body of `done` and `said`, plus whatever the refusal
        carried extra. Before `except Exception` in `handle_one_request`, so a bug is never one."""
        self.send_response(refused.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"done": False, "said": str(refused), **refused.extra}).encode())

    def _reject(self, code: int, msg: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", "text/plain")
        if self._request_ref:
            self.send_header("X-AV-Request-Id", self._request_ref)
        self.end_headers()
        self.wfile.write(msg.encode())
