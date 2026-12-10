"""What the frame host sends on to the app and brings back: the method, target and bytes of a request, the
headers the app is given and those no client sees, cookies, the origins a page's own post may carry, and the
answers that are streamed, chunked or ended by the app."""

import http.client
import threading

import fixture_upstream
import pytest
from avlib import content, core
from fixture_upstream import Answer
from opened import frame_host
from transport_support import AS_A_FRAME, HTML, PAGE, ask, foreign_origins, open_app, send, whole

pytestmark = pytest.mark.pure


def test_a_request_reaches_the_upstream_with_its_method_body_and_content_type(servers, upstream):
    upstream.answers["/api/items"] = Answer(201, [("Content-Type", "application/json")], b'{"saved": true}')
    app = open_app(upstream.origin)
    # Every byte value, and more than is moved at one time: nothing is decoded or cut on the way.
    body = bytes(range(256)) * 300
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        target = f"/api/items?kind={method.lower()}&next=%2Fhome"
        status, _, answer = ask(app, target, method, [("Content-Type", "application/octet-stream; x=1")], body)
        assert (status, answer) == (201, b'{"saved": true}'), method
        request = upstream.requests[-1]
        assert (request.method, request.target, request.body) == (method, target, body), method
        assert request.values("Content-Type") == ["application/octet-stream; x=1"], method
    # Whatever its method: one with no body, and one no handler was written for.
    for method in ("OPTIONS", "PURGE"):
        assert ask(app, "/api/items", method)[0] == 201, method
        request = upstream.requests[-1]
        assert (request.method, request.target, request.body) == (method, "/api/items", b""), method
    assert len(upstream.requests) == 6


def test_the_upstream_sees_its_own_host_and_origin(servers, upstream):
    app = open_app(upstream.origin)
    own = f"http://{frame_host(app)}"
    sent = [
        ("Origin", own),
        ("Referer", f"{own}/settings?tab=2"),
        ("Connection", "keep-alive, X-Per-Hop"),
        ("Keep-Alive", "timeout=5"),
        ("X-Per-Hop", "1"),
        ("TE", "trailers"),
        ("Proxy-Authorization", "Basic abc"),
        ("Upgrade", "h2c"),
        ("X-Kept", "a"),
        ("X-Kept", "b"),
    ]
    ask(app, "/api/items", "POST", sent, b"{}")
    [request] = upstream.requests
    assert request.values("Host") == [f"127.0.0.1:{upstream.port}"]
    assert request.values("Origin") == [upstream.origin]
    assert request.values("Referer") == [f"{upstream.origin}/settings?tab=2"]
    for name in ("Connection", "Keep-Alive", "X-Per-Hop", "TE", "Proxy-Authorization", "Upgrade"):
        assert request.values(name) == [], name
    # Any other header arrives as it was sent, a repeated one twice.
    assert request.values("X-Kept") == ["a", "b"]
    assert request.body == b"{}"


def test_cookies_pass_both_ways_as_they_were_sent(servers, upstream):
    # The third names a domain: no cookie is rewritten, so it comes back as the app set it.
    set_by_the_app = [
        "sid=abc123; Path=/; HttpOnly; SameSite=Lax",
        "theme=dark; Path=/; Max-Age=3600",
        "scope=wide; Domain=localhost; Path=/",
    ]
    headers = [("Content-Type", "text/plain"), *(("Set-Cookie", cookie) for cookie in set_by_the_app)]
    upstream.answers["/login"] = Answer(headers=headers, body=b"signed in")
    status, headers, _ = ask(open_app(upstream.origin), "/login", headers=[("Cookie", "sid=old; theme=light")])
    assert status == 200
    assert upstream.requests[-1].values("Cookie") == ["sid=old; theme=light"]
    # Each is a header of its own, in the order set: a browser reads one cookie from each.
    assert headers.get_all("Set-Cookie") == set_by_the_app


def test_a_request_with_a_foreign_origin_never_reaches_the_upstream(servers, upstream):
    upstream.answers["/api/items"] = Answer(201, [("Content-Type", "application/json")], b'{"saved": true}')
    app = open_app(upstream.origin)
    for what, origin in foreign_origins(app, upstream).items():
        sent = [("Origin", origin), ("Content-Type", "application/json")]
        status, _, body = ask(app, "/api/items", "POST", sent, b'{"name": "x"}')
        assert status == 403, what
        assert b"saved" not in body, what
    # Every refusal has arrived by now, and the app heard of none of them.
    assert upstream.accepted() == 0
    assert upstream.requests == []
    # A frame host that forwarded nothing would pass the above: the page's own post goes through.
    status, _, body = ask(app, "/api/items", "POST", [("Origin", f"http://{frame_host(app)}")], b"{}")
    assert (status, body) == (201, b'{"saved": true}')
    assert upstream.accepted() == 1


def test_a_form_post_of_a_page_that_sends_no_referrer_reaches_the_upstream(servers, upstream):
    # Under Referrer-Policy: no-referrer a browser posts a page's own form with `Origin: null`, and says in
    # Sec-Fetch-Site that the page asks its own origin.
    upstream.answers["/login"] = Answer(200, [("Content-Type", "text/plain")], b"signed in")
    app = open_app(upstream.origin)
    form = ("Content-Type", "application/x-www-form-urlencoded")
    own = [("Origin", "null"), ("Sec-Fetch-Site", "same-origin"), form]
    assert ask(app, "/login", "POST", own, b"user=ada")[::2] == (200, b"signed in")
    [request] = upstream.requests
    assert (request.values("Origin"), request.body) == (["null"], b"user=ada")
    # The same Origin from anywhere else stays refused, and the app hears of none of it.
    for site in ("cross-site", "same-site", "none"):
        status, _, body = ask(app, "/login", "POST", [("Origin", "null"), ("Sec-Fetch-Site", site), form], b"user=x")
        assert (status, b"signed in" in body) == (403, False), site
    assert upstream.accepted() == 1


def test_an_answer_that_is_not_html_is_streamed_as_the_upstream_sends_it(servers, upstream):
    release = threading.Event()
    first, rest = b"event: update\ndata: one\n\n", b"event: update\ndata: two\n\n" * 3
    stream = [("Content-Type", "text/event-stream"), ("Cache-Control", "no-cache")]
    upstream.answers["/events"] = Answer(headers=stream, body=first, rest=rest, release=release)
    try:
        # The read gives up after the client's timeout: a frame host that held the answer back until it
        # was whole would fail here, not hang.
        answer = send(core.content_port(), frame_host(open_app(upstream.origin)), "GET", "/events")
        assert answer.read(len(first)) == first
        assert not release.is_set()
    finally:
        release.set()
    assert answer.read() == rest
    assert (answer.status, answer.headers.get_all("Content-Type")) == (200, ["text/event-stream"])
    assert answer.headers.get_all("Cache-Control") == ["no-cache"]
    # The app sent chunks; the client gets the bytes in them, and is not told of chunks it does not get.
    assert answer.headers.get_all("Transfer-Encoding") is None


def test_a_body_sent_in_chunks_reaches_the_upstream_whole(servers, upstream):
    upstream.answers["/upload"] = Answer(201, [("Content-Type", "text/plain")], b"stored")
    app = open_app(upstream.origin)
    parts = [b"first, ", bytes(range(256)) * 300, b"last"]
    c = http.client.HTTPConnection(core.HOST, core.content_port(), timeout=5)
    c.putrequest("POST", "/upload", skip_host=True, skip_accept_encoding=True)
    for name, value in (("Host", frame_host(app)), ("Transfer-Encoding", "chunked"), ("Content-Type", "text/csv")):
        c.putheader(name, value)
    c.endheaders(iter(parts), encode_chunked=True)
    answer = c.getresponse()
    assert (answer.status, answer.read()) == (201, b"stored")
    # A chunk with an extension, and a trailer after the last: neither is part of the body.
    by_hand = b"POST /upload HTTP/1.1\r\nHost: HOST\r\nTransfer-Encoding: chunked\r\n\r\n"
    by_hand += b"5;note=1\r\nhello\r\n1\r\n!\r\n0\r\nX-Checked: yes\r\n\r\n"
    assert whole(app, by_hand)[1] == b"stored"
    in_chunks, with_a_trailer = upstream.requests
    assert (in_chunks.body, in_chunks.values("Content-Type")) == (b"".join(parts), ["text/csv"])
    assert with_a_trailer.body == b"hello!"
    # The app is told once how each body ends: here in chunks again, and by no length.
    for request in upstream.requests:
        assert (request.values("Transfer-Encoding"), request.values("Content-Length")) == (["chunked"], [])
    # A length said twice is said to the app once.
    twice = b"POST /upload HTTP/1.1\r\nHost: HOST\r\nContent-Length: 5\r\nContent-Length: 5\r\n\r\nhello"
    assert whole(app, twice)[1] == b"stored"
    assert (upstream.requests[-1].body, upstream.requests[-1].values("Content-Length")) == (b"hello", ["5"])


def test_a_request_that_says_two_things_about_its_length_never_reaches_the_upstream(servers, upstream):
    upstream.answers["/upload"] = Answer(201, [("Content-Type", "text/plain")], b"stored")
    app = open_app(upstream.origin)
    unclear = {
        "two lengths that differ": b"Content-Length: 5\r\nContent-Length: 11\r\n\r\nhello world",
        "a length and chunks": b"Content-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n",
        "a length that is no number": b"Content-Length: five\r\n\r\nhello",
        "a length below zero": b"Content-Length: -5\r\n\r\nhello",
        "an encoding that is not chunks": b"Transfer-Encoding: gzip\r\n\r\nhello",
        "chunks under another encoding": b"Transfer-Encoding: gzip, chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n",
    }
    for what, rest in unclear.items():
        head, body = whole(app, b"POST /upload HTTP/1.1\r\nHost: HOST\r\n" + rest)
        assert head.startswith(b"HTTP/1.0 400 "), what
        assert b"stored" not in body, what
    assert upstream.accepted() == 0
    # A chunk whose size is no number is refused too, once it is read.
    bad_chunk = b"POST /upload HTTP/1.1\r\nHost: HOST\r\nTransfer-Encoding: chunked\r\n\r\nfive\r\nhello\r\n0\r\n\r\n"
    assert whole(app, bad_chunk)[0].startswith(b"HTTP/1.0 400 ")
    assert upstream.requests == []


def test_a_request_target_reaches_the_app_to_the_letter_and_no_other_host(servers, upstream):
    app = open_app(upstream.origin)
    with fixture_upstream.Upstream() as other:
        # Read as a URL, each of these names the other service. The frame host reads no host out of a
        # target: it goes to the page's app as it came.
        for target in (f"//127.0.0.1:{other.port}/x?y=1", f"http://127.0.0.1:{other.port}/x?y=1", "//example.com/x"):
            ask(app, target)
            assert upstream.requests[-1].target == target
            assert upstream.requests[-1].values("Host") == [f"127.0.0.1:{upstream.port}"]
        assert other.accepted() == 0


def test_an_app_that_closes_its_connection_after_the_answer_is_still_proxied(servers, upstream):
    # Python's http.server and other HTTP/1.0 servers say Connection: close; http.client then hands the
    # socket to the answer and drops its own reference to it.
    upstream.answers["/"] = Answer(headers=[HTML, ("Connection", "close")], body=PAGE)
    status, headers, body = ask(open_app(upstream.origin), "/", headers=AS_A_FRAME)
    assert status == 200
    assert body.replace(content.BRIDGE_TAG, b"") == PAGE
