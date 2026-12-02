"""An app page over HTTP: a fixture app on a loopback port is registered as a page and asked for through
the content port, under the page's hostname. The app, the three listeners and the client are real
loopback sockets, in this process; nothing between them is mocked."""

import base64
import http.client
import secrets
import socket

import fixture_upstream
import pytest
from avlib import core, proxy, registry, subjects
from fixture_upstream import Answer
from opened import frame_host, open_page

pytestmark = pytest.mark.pure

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


@pytest.fixture()
def upstream():
    with fixture_upstream.Upstream() as app:
        yield app


def open_app(origin, project="/code/shop") -> str:
    """Register an app as a page, which only a test does until a command opens one: its page id."""
    page_id = secrets.token_hex(12)
    registry.save_page(page_id, subjects.spell(subjects.App(project, origin)))
    return page_id


def send(port, host, method, path, headers=(), body=None) -> http.client.HTTPResponse:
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


def ask(page_id, path="/", method="GET", headers=(), body=None):
    """(status, headers, body) of one request to the content port under a page's hostname."""
    answer = send(core.content_port(), frame_host(page_id), method, path, headers, body)
    return answer.status, answer.headers, answer.read()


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
        "the shell, a thread's events": (200, (shell, f"{file_page}.localhost:{shell}", "GET", f"/p/{signed}/events", ())),
        "the shell, the old address": (302, (shell, f"127.0.0.1:{shell}", "GET", f"/p/{signed}/", ())),
        "the shell, another host": (403, (shell, f"example.com:{shell}", "GET", f"/p/{signed}/", ())),
        "the content port, a file page": (200, (frames, frame_host(file_page), "GET", "/report.html", ())),
        "the content port, a file it has not": (404, (frames, frame_host(file_page), "GET", "/missing.html", ())),
        "the content port, a method a file page has not": (501, (frames, frame_host(file_page), "POST", "/report.html", ())),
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


# def test_an_app_page_gets_the_bridge_tag_and_is_otherwise_the_upstreams(servers, upstream):
#     sent_whole = Answer(headers=[HTML], body=PAGE)
#     # The same page with no length declared, sent in two chunks one behind the other.
#     released = threading.Event()
#     released.set()
#     sent_in_chunks = Answer(headers=[HTML], body=PAGE[:40], rest=PAGE[40:], release=released)
#     app = open_app(upstream.origin)
#     for path, answer in (("/", sent_whole), ("/settings", sent_in_chunks)):
#         upstream.answers[path] = answer
#         status, headers, body = ask(app, path, headers=AS_A_FRAME)
#         assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), path
#         assert body.count(content.BRIDGE_TAG) == 1, path
#         assert body.index(content.BRIDGE_TAG) < body.index(b'<script src="/app.js">'), path
#         assert body.replace(content.BRIDGE_TAG, b"") == PAGE, path
#         # The length is of the body that was sent, the tag in it, and nothing says it comes in chunks.
#         assert headers.get_all("Content-Length") == [str(len(body))], path
#         assert headers.get_all("Transfer-Encoding") is None, path
#     # A document is asked for unencoded, so the tag can go into it.
#     assert [request.values("Accept-Encoding") for request in upstream.requests] == [["identity"], ["identity"]]


# def test_an_app_that_closes_its_connection_after_the_answer_is_still_proxied(servers, upstream):
#     # Python's http.server and other HTTP/1.0 servers say Connection: close; http.client then hands the
#     # socket to the answer and drops its own reference to it.
#     upstream.answers["/"] = Answer(headers=[HTML, ("Connection", "close")], body=PAGE)
#     status, headers, body = ask(open_app(upstream.origin), "/", headers=AS_A_FRAME)
#     assert status == 200
#     assert body.replace(content.BRIDGE_TAG, b"") == PAGE


# def test_a_client_file_under_the_reserved_prefix_is_avs_on_an_app_page(servers, upstream):
#     app = open_app(upstream.origin)
#     files = {f"{content.PREFIX}{file.name}": file.read_bytes() for file in common.CLIENT.glob("*.js")}
#     # The script the bridge tag names is one of them.
#     assert any(f'src="{path}"'.encode() in content.BRIDGE_TAG for path in files)
#     for path, own in files.items():
#         # The app answers at the same path, as a dev server that answers every path does.
#         upstream.answers[path] = THEIRS
#         status, headers, body = ask(app, f"{path}?v=1", headers=AS_A_SCRIPT)
#         assert (status, headers.get_content_type()) == (200, "text/javascript"), path
#         assert body == own, path
#     assert upstream.accepted() == 0
#     # Only the prefix is reserved: the same file name anywhere else is the app's.
#     upstream.answers["/scripts/bridge.js"] = THEIRS
#     assert ask(app, "/scripts/bridge.js?v=1", headers=AS_A_SCRIPT)[2] == THEIRS.body
#     assert upstream.accepted() == 1


# def test_a_path_under_the_reserved_prefix_is_never_asked_of_the_app(servers, upstream):
#     app = open_app(upstream.origin)
#     # No client file: a missing one, the directory itself, and paths that leave it for a file of av's.
#     for rest in ("missing.js", "", ".", "../avlib/server.py", "%2e%2e/av.py"):
#         path = f"{content.PREFIX}{rest}"
#         # The app would answer at the path, were it asked.
#         upstream.answers[path] = THEIRS
#         status, _, body = ask(app, path, headers=AS_A_SCRIPT)
#         assert (status, THEIRS.body in body) == (404, False), path
#     assert upstream.accepted() == 0
#     # The prefix ends with its slash: the same name with nothing behind it is the app's path.
#     outside = content.PREFIX.rstrip("/")
#     upstream.answers[outside] = THEIRS
#     assert ask(app, outside, headers=AS_A_SCRIPT)[::2] == (200, THEIRS.body)
#     assert upstream.accepted() == 1


# def test_any_other_method_on_the_reserved_prefix_is_refused_on_an_app_page(servers, upstream, tmp_path):
#     (tmp_path / "report.html").write_text("<p>quarterly figures</p>")
#     file_page = open_page(tmp_path / "report.html").partition(".")[0]
#     app = open_app(upstream.origin)
#     methods = ("POST", "PUT", "DELETE", "HEAD", "OPTIONS")
#     # A client file, and a path that names none. The app would answer at both.
#     for path in (f"{content.PREFIX}bridge.js", f"{content.PREFIX}missing.js"):
#         upstream.answers[path] = THEIRS
#         for method in methods:
#             status, _, body = ask(app, path, method)
#             # The status a file page gives the same request.
#             assert status == ask(file_page, path, method)[0] == 501, (method, path)
#             assert THEIRS.body not in body, (method, path)
#     assert upstream.accepted() == 0
#     # Outside the prefix an app page takes each of them.
#     upstream.answers["/scripts/bridge.js"] = THEIRS
#     for method in methods:
#         assert ask(app, "/scripts/bridge.js", method)[0] == 200, method
#     assert upstream.accepted() == len(methods)


# def test_an_app_page_may_be_framed_only_by_its_own_shell(servers, upstream):
#     its_own = [
#         ("X-Frame-Options", "DENY"),
#         ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"),
#         ("Content-Security-Policy-Report-Only", "script-src 'self'; report-uri /csp"),
#     ]
#     upstream.answers["/"] = Answer(headers=[HTML, *its_own], body=PAGE)
#     # Two pages of one app: each answer names its own page's shell, and so not the other's.
#     for app in (open_app(upstream.origin), open_app(upstream.origin, "/code/blog")):
#         status, headers, _ = ask(app)
#         assert status == 200
#         assert headers.get_all("Content-Security-Policy") == [f"frame-ancestors http://{app}.localhost:{core.page_port()}"]
#         assert headers.get_all("X-Frame-Options") is None
#         assert headers.get_all("Content-Security-Policy-Report-Only") is None


# def test_a_request_reaches_the_upstream_with_its_method_body_and_content_type(servers, upstream):
#     upstream.answers["/api/items"] = Answer(201, [("Content-Type", "application/json")], b'{"saved": true}')
#     app = open_app(upstream.origin)
#     # Every byte value, and more than is moved at one time: nothing is decoded or cut on the way.
#     body = bytes(range(256)) * 300
#     for method in ("POST", "PUT", "PATCH", "DELETE"):
#         target = f"/api/items?kind={method.lower()}&next=%2Fhome"
#         status, _, answer = ask(app, target, method, [("Content-Type", "application/octet-stream; x=1")], body)
#         assert (status, answer) == (201, b'{"saved": true}'), method
#         request = upstream.requests[-1]
#         assert (request.method, request.target, request.body) == (method, target, body), method
#         assert request.values("Content-Type") == ["application/octet-stream; x=1"], method
#     # Whatever its method: one with no body, and one no handler was written for.
#     for method in ("OPTIONS", "PURGE"):
#         assert ask(app, "/api/items", method)[0] == 201, method
#         request = upstream.requests[-1]
#         assert (request.method, request.target, request.body) == (method, "/api/items", b""), method
#     assert len(upstream.requests) == 6


# def test_the_upstream_sees_its_own_host_and_origin(servers, upstream):
#     app = open_app(upstream.origin)
#     own = f"http://{frame_host(app)}"
#     sent = [
#         ("Origin", own),
#         ("Referer", f"{own}/settings?tab=2"),
#         ("Connection", "keep-alive, X-Per-Hop"),
#         ("Keep-Alive", "timeout=5"),
#         ("X-Per-Hop", "1"),
#         ("TE", "trailers"),
#         ("Proxy-Authorization", "Basic abc"),
#         ("Upgrade", "h2c"),
#         ("X-Kept", "a"),
#         ("X-Kept", "b"),
#     ]
#     ask(app, "/api/items", "POST", sent, b"{}")
#     [request] = upstream.requests
#     assert request.values("Host") == [f"127.0.0.1:{upstream.port}"]
#     assert request.values("Origin") == [upstream.origin]
#     assert request.values("Referer") == [f"{upstream.origin}/settings?tab=2"]
#     for name in ("Connection", "Keep-Alive", "X-Per-Hop", "TE", "Proxy-Authorization", "Upgrade"):
#         assert request.values(name) == [], name
#     # Any other header arrives as it was sent, a repeated one twice.
#     assert request.values("X-Kept") == ["a", "b"]
#     assert request.body == b"{}"


# def test_cookies_pass_both_ways_as_they_were_sent(servers, upstream):
#     # The third names a domain: no cookie is rewritten, so it comes back as the app set it.
#     set_by_the_app = [
#         "sid=abc123; Path=/; HttpOnly; SameSite=Lax",
#         "theme=dark; Path=/; Max-Age=3600",
#         "scope=wide; Domain=localhost; Path=/",
#     ]
#     headers = [("Content-Type", "text/plain"), *(("Set-Cookie", cookie) for cookie in set_by_the_app)]
#     upstream.answers["/login"] = Answer(headers=headers, body=b"signed in")
#     status, headers, _ = ask(open_app(upstream.origin), "/login", headers=[("Cookie", "sid=old; theme=light")])
#     assert status == 200
#     assert upstream.requests[-1].values("Cookie") == ["sid=old; theme=light"]
#     # Each is a header of its own, in the order set: a browser reads one cookie from each.
#     assert headers.get_all("Set-Cookie") == set_by_the_app


def foreign_origins(app, upstream) -> dict[str, str]:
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

    def __init__(self, page_id, path, headers=()):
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


# def test_a_request_with_a_foreign_origin_never_reaches_the_upstream(servers, upstream):
#     upstream.answers["/api/items"] = Answer(201, [("Content-Type", "application/json")], b'{"saved": true}')
#     app = open_app(upstream.origin)
#     for what, origin in foreign_origins(app, upstream).items():
#         sent = [("Origin", origin), ("Content-Type", "application/json")]
#         status, _, body = ask(app, "/api/items", "POST", sent, b'{"name": "x"}')
#         assert status == 403, what
#         assert b"saved" not in body, what
#     # Every refusal has arrived by now, and the app heard of none of them.
#     assert upstream.accepted() == 0
#     assert upstream.requests == []
#     # A frame host that forwarded nothing would pass the above: the page's own post goes through.
#     status, _, body = ask(app, "/api/items", "POST", [("Origin", f"http://{frame_host(app)}")], b"{}")
#     assert (status, body) == (201, b'{"saved": true}')
#     assert upstream.accepted() == 1


# def test_a_form_post_of_a_page_that_sends_no_referrer_reaches_the_upstream(servers, upstream):
#     # Under Referrer-Policy: no-referrer a browser posts a page's own form with `Origin: null`, and says in
#     # Sec-Fetch-Site that the page asks its own origin.
#     upstream.answers["/login"] = Answer(200, [("Content-Type", "text/plain")], b"signed in")
#     app = open_app(upstream.origin)
#     form = ("Content-Type", "application/x-www-form-urlencoded")
#     own = [("Origin", "null"), ("Sec-Fetch-Site", "same-origin"), form]
#     assert ask(app, "/login", "POST", own, b"user=ada")[::2] == (200, b"signed in")
#     [request] = upstream.requests
#     assert (request.values("Origin"), request.body) == (["null"], b"user=ada")
#     # The same Origin from anywhere else stays refused, and the app hears of none of it.
#     for site in ("cross-site", "same-site", "none"):
#         status, _, body = ask(app, "/login", "POST", [("Origin", "null"), ("Sec-Fetch-Site", site), form], b"user=x")
#         assert (status, b"signed in" in body) == (403, False), site
#     assert upstream.accepted() == 1


# def test_a_websocket_upgrade_with_a_foreign_origin_never_reaches_the_upstream(servers, upstream):
#     app = open_app(upstream.origin)
#     for what, origin in foreign_origins(app, upstream).items():
#         with Opened(app, "/hmr", [("Origin", origin)]) as opened:
#             assert opened.status_line.split()[1] == "403", what
#             assert opened.headers.get_all("Sec-WebSocket-Accept") is None, what
#             assert opened.headers.get_all("Upgrade") is None, what
#     assert upstream.accepted() == 0
#     assert upstream.requests == []
#     # The page's own upgrade is the one that opens.
#     with Opened(app, "/hmr", [("Origin", f"http://{frame_host(app)}")]) as opened:
#         assert opened.status_line.split()[1] == "101"
#     assert upstream.accepted() == 1


# def test_an_answer_that_is_not_html_is_streamed_as_the_upstream_sends_it(servers, upstream):
#     release = threading.Event()
#     first, rest = b"event: update\ndata: one\n\n", b"event: update\ndata: two\n\n" * 3
#     stream = [("Content-Type", "text/event-stream"), ("Cache-Control", "no-cache")]
#     upstream.answers["/events"] = Answer(headers=stream, body=first, rest=rest, release=release)
#     try:
#         # The read gives up after the client's timeout: a frame host that held the answer back until it
#         # was whole would fail here, not hang.
#         answer = send(core.content_port(), frame_host(open_app(upstream.origin)), "GET", "/events")
#         assert answer.read(len(first)) == first
#         assert not release.is_set()
#     finally:
#         release.set()
#     assert answer.read() == rest
#     assert (answer.status, answer.headers.get_all("Content-Type")) == (200, ["text/event-stream"])
#     assert answer.headers.get_all("Cache-Control") == ["no-cache"]
#     # The app sent chunks; the client gets the bytes in them, and is not told of chunks it does not get.
#     assert answer.headers.get_all("Transfer-Encoding") is None


# def test_html_sent_encoded_anyway_passes_through_without_the_tag(servers, upstream):
#     encoded = gzip.compress(PAGE)
#     upstream.answers["/"] = Answer(headers=[HTML, ("Content-Encoding", "gzip"), ("Vary", "Accept-Encoding")], body=encoded)
#     status, headers, body = ask(open_app(upstream.origin), headers=AS_A_FRAME)
#     assert upstream.requests[-1].values("Accept-Encoding") == ["identity"]
#     assert (status, headers.get_all("Content-Encoding")) == (200, ["gzip"])
#     assert body == encoded
#     assert headers.get_all("Content-Length") == [str(len(encoded))]


# def test_html_over_the_cap_passes_through_without_the_tag(servers, upstream, monkeypatch):
#     cap = 4096
#     monkeypatch.setattr(kinds, "HTML_CAP", cap)
#     at_once = threading.Event()
#     at_once.set()
#     one_over, far_over = (PAGE * 100)[: cap + 1], PAGE * 3000
#     over = {
#         "one byte over, its length declared": Answer(headers=[HTML], body=one_over),
#         "far over, its length declared": Answer(headers=[HTML], body=far_over),
#         "one byte over, no length declared": Answer(headers=[HTML], body=one_over[:100], rest=one_over[100:], release=at_once),
#         "far over, no length declared": Answer(headers=[HTML], body=far_over[:cap], rest=far_over[cap:], release=at_once),
#     }
#     app = open_app(upstream.origin)
#     for what, answer in over.items():
#         upstream.answers["/"] = answer
#         status, headers, body = ask(app, headers=AS_A_FRAME)
#         assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), what
#         assert body == answer.body + answer.rest, what
#         assert headers.get_all("Content-Length") == (None if answer.release else [str(len(body))]), what
#     # The cap is the last length that gets the tag.
#     upstream.answers["/"] = Answer(headers=[HTML], body=(PAGE * 100)[:cap])
#     assert ask(app, headers=AS_A_FRAME)[2].count(content.BRIDGE_TAG) == 1


# def test_html_a_script_fetched_passes_without_the_bridge_tag(servers, upstream):
#     # A piece of HTML a script puts into the page, and a whole page a router fetches ahead of a visit.
#     piece = b"<li>caf\xe9</li>"
#     upstream.answers["/items"] = Answer(headers=[HTML], body=piece)
#     upstream.answers["/settings"] = Answer(headers=[HTML], body=PAGE)
#     app = open_app(upstream.origin)
#     # What a browser sends for a fetch that takes HTML.
#     as_a_fetch = [("Sec-Fetch-Dest", "empty"), ("Accept", "text/html, */*;q=0.1")]
#     for path, sent in (("/items", piece), ("/settings", PAGE)):
#         status, headers, body = ask(app, path, headers=as_a_fetch)
#         assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), path
#         assert body == sent, path
#         assert headers.get_all("Content-Length") == [str(len(sent))], path
#         # The same path as the document of a frame gets the tag.
#         document = ask(app, path, headers=AS_A_FRAME)[2]
#         assert document.count(content.BRIDGE_TAG) == 1, path
#         assert document.replace(content.BRIDGE_TAG, b"") == sent, path


# def test_a_part_of_an_html_document_passes_without_the_bridge_tag(servers, upstream):
#     # The first bytes of the page, its head tag among them: where the tag would go in the whole of it.
#     part, its_range = PAGE[:60], f"bytes 0-59/{len(PAGE)}"
#     assert b"<head>" in part
#     upstream.answers["/"] = Answer(206, [HTML, ("Content-Range", its_range)], part)
#     status, headers, body = ask(open_app(upstream.origin), headers=[*AS_A_FRAME, ("Range", "bytes=0-59")])
#     assert upstream.requests[-1].values("Range") == ["bytes=0-59"]
#     assert (status, body) == (206, part)
#     assert headers.get_all("Content-Range") == [its_range]
#     assert headers.get_all("Content-Length") == [str(len(part))]


# def test_an_html_answer_of_no_bytes_stays_empty(servers, upstream):
#     at_once = threading.Event()
#     at_once.set()
#     empty = {
#         "a length of 0 declared": Answer(headers=[HTML]),
#         "no length declared": Answer(headers=[HTML], release=at_once),
#     }
#     app = open_app(upstream.origin)
#     for what, answer in empty.items():
#         upstream.answers["/"] = answer
#         status, headers, body = ask(app, headers=AS_A_FRAME)
#         assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), what
#         assert body == b"", what
#         # A length, where the answer names one, is of the body that was sent.
#         assert headers.get_all("Content-Length") in (None, ["0"]), what


# def test_a_redirect_to_the_apps_own_origin_stays_on_the_frame_host(servers, upstream):
#     app = open_app(upstream.origin)
#     # The app's own origin under each spelling of its loopback host, by each status that redirects.
#     spelled = {301: "127.0.0.1", 302: "localhost", 303: "[::1]", 307: "LOCALHOST", 308: "127.0.0.1"}
#     for status, host in spelled.items():
#         location = f"http://{host}:{upstream.port}/login?next=%2Fsettings&x=1"
#         upstream.answers["/old"] = Answer(status, [("Location", location)])
#         answered, headers, _ = ask(app, "/old")
#         assert answered == status
#         assert headers.get_all("Location") == [f"http://{frame_host(app)}/login?next=%2Fsettings&x=1"], host


# def test_a_redirect_to_another_service_is_passed_on_unchanged(servers, upstream):
#     app = open_app(upstream.origin)
#     with fixture_upstream.Upstream() as other:
#         elsewhere = {
#             "another loopback service": f"{other.origin}/callback?code=1",
#             "another loopback service, by name": f"http://localhost:{other.port}/callback?code=1",
#             "another site": "https://example.com/login",
#             "a path, which stays on the frame host as it is": "/login?next=%2Fsettings",
#         }
#         for what, location in elsewhere.items():
#             upstream.answers["/old"] = Answer(302, [("Location", location)])
#             status, headers, _ = ask(app, "/old")
#             assert (status, headers.get_all("Location")) == (302, [location]), what
#         assert other.accepted() == 0


# def test_an_upstream_that_stopped_gets_the_not_answering_page_and_the_listener_stays_up(servers, upstream, tmp_path):
#     (tmp_path / "report.html").write_text("<p>quarterly figures</p>")
#     file_page = open_page(tmp_path / "report.html").partition(".")[0]
#     upstream.answers["/"] = Answer(headers=[HTML], body=PAGE)
#     app = open_app(upstream.origin)
#     assert ask(app, headers=AS_A_FRAME)[0] == 200
#     upstream.stop()
#     status, headers, body = ask(app, headers=AS_A_FRAME)
#     assert (status, headers.get_content_type()) == (502, "text/html")
#     page = body.decode(headers.get_content_charset())
#     assert "not answering" in page and upstream.origin in page
#     # The page is the frame host's own, for the frame to show: its shell may frame it, and it has no
#     # bridge, so the shell says comments are unavailable.
#     assert headers.get_all("Content-Security-Policy") == [f"frame-ancestors http://{app}.localhost:{core.page_port()}"]
#     assert headers.get_all("X-Frame-Options") is None
#     assert content.BRIDGE_TAG not in body
#     # Anything but a document gets one plain line: a script the page loads, a post with a body.
#     for method, sent, posted in (
#         ("GET", [("Sec-Fetch-Dest", "script"), ("Accept", "*/*")], None),
#         ("POST", [("Content-Type", "application/json")], b'{"name": "x"}'),
#     ):
#         status, headers, body = ask(app, "/api/items", method, sent, posted)
#         assert (status, headers.get_content_type()) == (502, "text/plain"), method
#         assert b"not answering" in body and b"<" not in body, method
#     # The listener is still up: a file page is served right after.
#     status, _, body = ask(file_page, "/report.html")
#     assert status == 200 and b"quarterly figures" in body


# def test_an_app_that_hangs_up_before_it_answers_is_not_answering(servers):
#     listening = socket.create_server((core.HOST, 0))
#
#     def hang_up():
#         accepted, _ = listening.accept()
#         accepted.recv(65536)
#         accepted.close()
#
#     threading.Thread(target=hang_up, daemon=True).start()
#     app = open_app(f"http://127.0.0.1:{listening.getsockname()[1]}")
#     status, headers, body = ask(app, headers=AS_A_FRAME)
#     listening.close()
#     assert (status, headers.get_content_type()) == (502, "text/html")
#     assert b"not answering" in body


# def test_an_app_that_takes_the_request_and_says_nothing_is_not_answering(servers, monkeypatch):
#     monkeypatch.setattr(transport, "ANSWER_TIMEOUT", 0.3)
#     listening = socket.create_server((core.HOST, 0))
#     held = []
#     threading.Thread(target=lambda: held.append(listening.accept()[0]), daemon=True).start()
#     app = open_app(f"http://127.0.0.1:{listening.getsockname()[1]}")
#     status, _, body = ask(app, headers=AS_A_FRAME)
#     listening.close()
#     assert status == 502 and b"not answering" in body


# def test_an_upstream_that_answers_with_avs_marker_is_not_proxied(servers, upstream):
#     held = b"<p>what a listener of av holds</p>"
#     upstream.answers["/"] = Answer(headers=[HTML, (proxy.MARKER, "1")], body=held)
#     upstream.answers["/api"] = Answer(headers=[("Content-Type", "application/json"), (proxy.MARKER.lower(), "")], body=held)
#     app = open_app(upstream.origin)
#     for path in ("/", "/api"):
#         status, headers, body = ask(app, path, headers=AS_A_FRAME)
#         assert (status, headers.get_content_type()) == (502, "text/plain"), path
#         assert held not in body, path
#     # The listeners of this very server, as a page would have them after av moved to other ports. The
#     # API would answer this request: it has the token and the API's own host.
#     token = [("Authorization", f"Bearer {core.token()}")]
#     for port in (core.api_port(), core.page_port(), core.content_port()):
#         status, headers, body = ask(open_app(f"http://127.0.0.1:{port}"), "/health", headers=token)
#         assert (status, headers.get_content_type()) == (502, "text/plain"), port
#         assert b'"ok"' not in body, port


# def test_a_stored_page_that_names_avs_own_port_is_refused_before_anything_is_sent(servers, upstream, tmp_path):
#     # Rows a server once run on other ports would have left: each app's address is a listener of this one now.
#     api = core.api_port()
#     token = [("Authorization", f"Bearer {core.token()}")]
#     for port in (api, core.page_port(), core.content_port()):
#         for host in ("127.0.0.1", "localhost", "[::1]"):
#             status, headers, _ = ask(open_app(f"http://{host}:{port}"), "/health", headers=token)
#             assert (status, headers.get_content_type()) == (502, "text/plain"), (host, port)
#     # The API would act on this request before it answered. It carries the API's token, and a frame host
#     # sends a request on under the host of the page's app, which here is the API's own.
#     notes = tmp_path / "notes.md"
#     notes.write_text("x")
#     filing = json.dumps({"path": str(notes), "kind": "chat", "text": "sent to a frame host"}).encode()
#     as_json = [*token, ("Content-Type", "application/json")]
#     status, headers, _ = ask(open_app(f"http://127.0.0.1:{api}"), "/api/request", "POST", as_json, filing)
#     assert (status, headers.get_content_type()) == (502, "text/plain")
#     assert threads.Thread(deliver.canonical(str(notes))).requests == {}
#     # A server that filed nothing whoever asked would pass the line above: asked itself, the API files it.
#     assert send(api, f"127.0.0.1:{api}", "POST", "/api/request", as_json, filing).status == 200
#     assert [filed.text for filed in threads.Thread(deliver.canonical(str(notes))).requests.values()] == [
#         "sent to a frame host"
#     ]
#     # A page whose app is no listener of av is served as before.
#     upstream.answers["/"] = Answer(headers=[HTML], body=PAGE)
#     assert ask(open_app(upstream.origin), headers=AS_A_FRAME)[0] == 200


# def test_a_websocket_through_the_frame_host_echoes_with_its_subprotocol(servers, upstream):
#     app = open_app(upstream.origin)
#     asked = [
#         ("Origin", f"http://{frame_host(app)}"),
#         ("Sec-WebSocket-Protocol", "vite-hmr, other"),
#         ("Sec-WebSocket-Extensions", "permessage-deflate; client_max_window_bits"),
#     ]
#     with Opened(app, "/hmr?token=abc", asked) as opened:
#         # The app's answer to the handshake, as it came: a browser takes HTTP/1.1 101 and no other, and
#         # the two headers an upgrade is made of are not removed as they are from any other answer.
#         assert opened.status_line == "HTTP/1.1 101 Switching Protocols"
#         assert opened.headers.get_all("Upgrade") == ["websocket"]
#         assert opened.headers.get_all("Connection") == ["Upgrade"]
#         assert opened.headers.get_all("Sec-WebSocket-Accept") == [fixture_upstream.accept_for(opened.key)]
#         assert opened.headers.get_all("Sec-WebSocket-Protocol") == ["vite-hmr"]
#         # It is an answer of a listener of av like any other, and says so.
#         assert len(opened.headers.get_all(proxy.MARKER) or []) == 1
#         # A short message, and one longer than is moved at one time.
#         for message in (b"hello", bytes(range(256)) * 300):
#             opened.sock.sendall(fixture_upstream.frame(message, mask=secrets.token_bytes(4)))
#             assert fixture_upstream.read_frame(opened.stream) == (fixture_upstream.TEXT, message)
#         [request] = upstream.requests
#         assert (request.method, request.target) == ("GET", "/hmr?token=abc")
#         assert request.values("Sec-WebSocket-Protocol") == ["vite-hmr, other"]
#         assert request.values("Sec-WebSocket-Extensions") == ["permessage-deflate; client_max_window_bits"]
#         assert request.values("Sec-WebSocket-Key") == [opened.key]
#         assert (request.values("Host"), request.values("Origin")) == ([f"127.0.0.1:{upstream.port}"], [upstream.origin])
#         # The app closes its end after a close frame, and that ends the client's connection too.
#         opened.sock.sendall(fixture_upstream.frame(b"", fixture_upstream.CLOSE, mask=secrets.token_bytes(4)))
#         assert fixture_upstream.read_frame(opened.stream) == (fixture_upstream.CLOSE, b"")
#         assert opened.stream.read(1) == b""
#     # And the other way: a client that goes away ends the app's connection.
#     with Opened(app, "/hmr", asked) as opened:
#         opened.sock.sendall(fixture_upstream.frame(b"still here", mask=secrets.token_bytes(4)))
#         assert fixture_upstream.read_frame(opened.stream) == (fixture_upstream.TEXT, b"still here")
#         assert not upstream.hung_up.is_set()
#     assert upstream.hung_up.wait(5)


# def test_an_accepted_handshake_that_arrives_in_parts_still_opens(servers):
#     listening = socket.create_server((core.HOST, 0))
#     accepting = b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n"
#
#     def answer_in_parts():
#         accepted, _ = listening.accept()
#         accepted.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
#         accepted.recv(65536)
#         # The status line in three writes: its first bytes alone do not say whether it is a 101.
#         for part in (accepting[:5], accepting[5:10], accepting[10:]):
#             accepted.sendall(part)
#             time.sleep(0.05)
#         accepted.sendall(fixture_upstream.frame(b"open"))
#         accepted.recv(65536)  # nothing, once the client has gone
#         accepted.close()
#
#     threading.Thread(target=answer_in_parts, daemon=True).start()
#     with Opened(open_app(f"http://127.0.0.1:{listening.getsockname()[1]}"), "/hmr") as opened:
#         assert opened.status_line == "HTTP/1.1 101 Switching Protocols"
#         assert opened.headers.get_all("Upgrade") == ["websocket"]
#         assert fixture_upstream.read_frame(opened.stream) == (fixture_upstream.TEXT, b"open")
#     listening.close()


def whole(page_id, request: bytes) -> tuple[bytes, bytes]:
    """(head, body) of the answer to a request written by hand, read until the frame host closes the
    connection: what http.client would not send, or would not show."""
    with socket.create_connection((core.HOST, core.content_port()), timeout=5) as sock:
        sock.sendall(request.replace(b"HOST", frame_host(page_id).encode()))
        with sock.makefile("rb") as stream:
            head, _, body = stream.read().partition(b"\r\n\r\n")
    return head, body


# def test_a_handshake_the_app_does_not_accept_gets_an_ordinary_answer(servers, upstream):
#     app = open_app(upstream.origin)
#     own = f"http://{frame_host(app)}"
#     # What the app says of its connection to the frame host, which is for no client.
#     per_hop = [("Connection", "keep-alive, X-Per-Hop"), ("Keep-Alive", "timeout=5"), ("X-Per-Hop", "1")]
#     its_policy = ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
#     upstream.answers["/hmr"] = Answer(404, [("Content-Type", "text/plain"), *per_hop], b"no socket at this path")
#     upstream.answers["/"] = Answer(headers=[HTML, its_policy, *per_hop], body=PAGE)
#     upstream.answers["/old"] = Answer(302, [("Location", f"{upstream.origin}/login?next=%2Fhmr"), *per_hop], b"moved")
#     # For each path: the app's status and body, then the policy and the Location the client gets.
#     shell_only = [f"frame-ancestors http://{app}.localhost:{core.page_port()}"]
#     answered = {
#         "/hmr": ("404", b"no socket at this path", None, None),
#         "/": ("200", PAGE, shell_only, None),
#         "/old": ("302", b"moved", None, [f"{own}/login?next=%2Fhmr"]),
#     }
#     for path, (status, body, policy, location) in answered.items():
#         with Opened(app, path, [("Origin", own)]) as opened:
#             assert opened.status_line.split()[1] == status, path
#             for name in ("Connection", "Keep-Alive", "X-Per-Hop"):
#                 assert opened.headers.get_all(name) is None, (path, name)
#             assert opened.headers.get_all("Content-Security-Policy") == policy, path
#             assert opened.headers.get_all("Location") == location, path
#             assert len(opened.headers.get_all(proxy.MARKER) or []) == 1, path
#             # The body is the app's, a page with no bridge tag: a handshake asks for no document.
#             assert opened.headers.get_all("Content-Length") == [str(len(body))], path
#             assert opened.stream.read() == body, path
#     # Each was a handshake when the app got it: the app is the one that did not accept.
#     assert [request.values("Upgrade") for request in upstream.requests] == [["websocket"]] * 3


# def test_a_refused_handshake_leaves_no_pipe_to_the_app(servers, upstream):
#     upstream.answers["/hmr"] = Answer(404, [("Content-Type", "text/plain")], b"no socket at this path")
#     upstream.answers["/api/items"] = Answer(201, [("Content-Type", "application/json")], b'{"saved": true}')
#     app = open_app(upstream.origin)
#     # A key of sixteen fixed bytes: a random one could spell the HOST that `whole` fills in.
#     key = base64.b64encode(bytes(range(16)))
#     handshake = (
#         b"GET /hmr HTTP/1.1\r\nHost: HOST\r\nConnection: Upgrade\r\nUpgrade: websocket\r\n"
#         b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + key + b"\r\n\r\n"
#     )
#     # A second request behind the handshake, in the same write. A pipe would carry it to the app as it
#     # is: under another site's Origin, which the frame host refuses on a request of its own.
#     second = (
#         b"POST /api/items HTTP/1.1\r\nHost: HOST\r\nOrigin: https://example.com\r\n"
#         b"Connection: close\r\nContent-Length: 2\r\n\r\n{}"
#     )
#     head, body = whole(app, handshake + second)
#     assert head.split()[1] == b"404"
#     # One answer, and the connection ended behind it.
#     assert body == b"no socket at this path"
#     assert [(request.method, request.target) for request in upstream.requests] == [("GET", "/hmr")]
#     assert upstream.accepted() == 1


# def test_a_handshake_answered_with_avs_marker_is_refused(servers, upstream):
#     held = b"<p>what a listener of av holds</p>"
#     upstream.answers["/hmr"] = Answer(headers=[HTML, (proxy.MARKER, "1")], body=held)
#     upstream.answers["/gone"] = Answer(404, [("Content-Type", "text/plain"), (proxy.MARKER.lower(), "")], held)
#     app = open_app(upstream.origin)
#     for path in ("/hmr", "/gone"):
#         with Opened(app, path) as opened:
#             assert opened.status_line.split()[1] == "502", path
#             assert opened.headers.get_content_type() == "text/plain", path
#             assert held not in opened.stream.read(), path


# def test_an_answer_with_no_body_is_passed_on_with_its_headers(servers, upstream):
#     upstream.answers["/"] = Answer(headers=[HTML, ("ETag", '"v1"')], body=PAGE)
#     upstream.answers["/gone"] = Answer(204, [("X-Deleted", "1")])
#     upstream.answers["/cached"] = Answer(304, [("ETag", '"v1"'), ("Cache-Control", "max-age=60")])
#     app = open_app(upstream.origin)
#     # A HEAD: the length is of the body a GET would get from the app, and no byte of a body follows.
#     head, body = whole(app, b"HEAD / HTTP/1.1\r\nHost: HOST\r\nAccept: text/html\r\n\r\n")
#     assert head.startswith(b"HTTP/1.0 200 ") and body == b""
#     assert f"Content-Length: {len(PAGE)}\r\n".encode() in head and b'ETag: "v1"' in head
#     status, headers, body = ask(app, "/gone", "DELETE")
#     assert (status, body, headers.get_all("X-Deleted")) == (204, b"", ["1"])
#     assert headers.get_all("Content-Length") is None
#     status, headers, body = ask(app, "/cached", headers=[("If-None-Match", '"v1"')])
#     assert (status, body, headers.get_all("ETag")) == (304, b"", ['"v1"'])
#     assert headers.get_all("Content-Length") is None
#     assert upstream.requests[-1].values("If-None-Match") == ['"v1"']
#     # The frame host's own answer to a HEAD has no body either.
#     upstream.stop()
#     head, body = whole(app, b"HEAD / HTTP/1.1\r\nHost: HOST\r\nAccept: text/html\r\n\r\n")
#     assert head.startswith(b"HTTP/1.0 502 ") and body == b""


# def test_a_body_sent_in_chunks_reaches_the_upstream_whole(servers, upstream):
#     upstream.answers["/upload"] = Answer(201, [("Content-Type", "text/plain")], b"stored")
#     app = open_app(upstream.origin)
#     parts = [b"first, ", bytes(range(256)) * 300, b"last"]
#     c = http.client.HTTPConnection(core.HOST, core.content_port(), timeout=5)
#     c.putrequest("POST", "/upload", skip_host=True, skip_accept_encoding=True)
#     for name, value in (("Host", frame_host(app)), ("Transfer-Encoding", "chunked"), ("Content-Type", "text/csv")):
#         c.putheader(name, value)
#     c.endheaders(iter(parts), encode_chunked=True)
#     answer = c.getresponse()
#     assert (answer.status, answer.read()) == (201, b"stored")
#     # A chunk with an extension, and a trailer after the last: neither is part of the body.
#     by_hand = b"POST /upload HTTP/1.1\r\nHost: HOST\r\nTransfer-Encoding: chunked\r\n\r\n"
#     by_hand += b"5;note=1\r\nhello\r\n1\r\n!\r\n0\r\nX-Checked: yes\r\n\r\n"
#     assert whole(app, by_hand)[1] == b"stored"
#     in_chunks, with_a_trailer = upstream.requests
#     assert (in_chunks.body, in_chunks.values("Content-Type")) == (b"".join(parts), ["text/csv"])
#     assert with_a_trailer.body == b"hello!"
#     # The app is told once how each body ends: here in chunks again, and by no length.
#     for request in upstream.requests:
#         assert (request.values("Transfer-Encoding"), request.values("Content-Length")) == (["chunked"], [])
#     # A length said twice is said to the app once.
#     twice = b"POST /upload HTTP/1.1\r\nHost: HOST\r\nContent-Length: 5\r\nContent-Length: 5\r\n\r\nhello"
#     assert whole(app, twice)[1] == b"stored"
#     assert (upstream.requests[-1].body, upstream.requests[-1].values("Content-Length")) == (b"hello", ["5"])


# def test_a_request_that_says_two_things_about_its_length_never_reaches_the_upstream(servers, upstream):
#     upstream.answers["/upload"] = Answer(201, [("Content-Type", "text/plain")], b"stored")
#     app = open_app(upstream.origin)
#     unclear = {
#         "two lengths that differ": b"Content-Length: 5\r\nContent-Length: 11\r\n\r\nhello world",
#         "a length and chunks": b"Content-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n",
#         "a length that is no number": b"Content-Length: five\r\n\r\nhello",
#         "a length below zero": b"Content-Length: -5\r\n\r\nhello",
#         "an encoding that is not chunks": b"Transfer-Encoding: gzip\r\n\r\nhello",
#         "chunks under another encoding": b"Transfer-Encoding: gzip, chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n",
#     }
#     for what, rest in unclear.items():
#         head, body = whole(app, b"POST /upload HTTP/1.1\r\nHost: HOST\r\n" + rest)
#         assert head.startswith(b"HTTP/1.0 400 "), what
#         assert b"stored" not in body, what
#     assert upstream.accepted() == 0
#     # A chunk whose size is no number is refused too, once it is read.
#     bad_chunk = b"POST /upload HTTP/1.1\r\nHost: HOST\r\nTransfer-Encoding: chunked\r\n\r\nfive\r\nhello\r\n0\r\n\r\n"
#     assert whole(app, bad_chunk)[0].startswith(b"HTTP/1.0 400 ")
#     assert upstream.requests == []


# def test_a_request_target_reaches_the_app_to_the_letter_and_no_other_host(servers, upstream):
#     app = open_app(upstream.origin)
#     with fixture_upstream.Upstream() as other:
#         # Read as a URL, each of these names the other service. The frame host reads no host out of a
#         # target: it goes to the page's app as it came.
#         for target in (f"//127.0.0.1:{other.port}/x?y=1", f"http://127.0.0.1:{other.port}/x?y=1", "//example.com/x"):
#             ask(app, target)
#             assert upstream.requests[-1].target == target
#             assert upstream.requests[-1].values("Host") == [f"127.0.0.1:{upstream.port}"]
#         assert other.accepted() == 0


# def test_an_app_named_localhost_is_reached_on_either_loopback_address(servers, upstream):
#     text = [("Content-Type", "text/plain")]
#     upstream.answers["/"] = Answer(headers=text, body=b"on 127.0.0.1")
#     assert ask(open_app(f"http://localhost:{upstream.port}"))[::2] == (200, b"on 127.0.0.1")
#     assert upstream.requests[-1].values("Host") == [f"localhost:{upstream.port}"]
#     try:
#         other = fixture_upstream.Upstream("::1")
#     except OSError:
#         pytest.skip("missing: an IPv6 loopback address")
#     # A dev server often listens on ::1 alone.
#     with other:
#         other.answers["/"] = Answer(headers=text, body=b"on ::1")
#         for origin in (f"http://localhost:{other.port}", other.origin):
#             assert ask(open_app(origin))[::2] == (200, b"on ::1"), origin
#         assert [request.values("Host") for request in other.requests] == [[f"localhost:{other.port}"], [f"[::1]:{other.port}"]]
