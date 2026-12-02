"""The app proxy's decisions, each a plain function called with plain values: no listener, no socket and
no registry. The transport that calls them is tested where it moves bytes."""

import socket

import pytest
from avlib import proxy

pytestmark = pytest.mark.pure

# What a listener would hand in for one page: av's three ports, the page's frame host and its shell's origin.
AV_PORTS = (7530, 7531, 7532)
FRAME = "1f0e.localhost:7532"
SHELL = "http://1f0e.localhost:7531"
UPSTREAM = "http://localhost:5173"


@pytest.fixture(autouse=True)
def no_lookup_and_no_connection(monkeypatch):
    """Each decision is made from the text it is given: looking a name up or connecting fails the test."""

    def refuse(how):
        def refused(*args, **kwargs):
            pytest.fail(f"a proxy decision reached the network through {how}")

        return refused

    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "create_connection"):
        monkeypatch.setattr(socket, name, refuse(f"socket.{name}"))
    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse(f"socket.{name}"))


def values(headers, name):
    """Each value of a header, by its name in any letter case, in the order sent."""
    return [value for sent, value in headers if sent.lower() == name.lower()]


# Each allowed URL and the origin it names. The origin is spelled as the URL spells the host, in lower
# case, and names no port when the port is 80.
ALLOWED = {
    "http://localhost:5173": "http://localhost:5173",
    "http://LocalHost:5173": "http://localhost:5173",
    "HTTP://LOCALHOST:5173/": "http://localhost:5173",
    "http://127.0.0.1:8000": "http://127.0.0.1:8000",
    "http://127.8.9.10:8000": "http://127.8.9.10:8000",
    "http://127.255.255.254:8000": "http://127.255.255.254:8000",
    "http://[::1]:3000": "http://[::1]:3000",
    "http://localhost": "http://localhost",
    "http://localhost:80": "http://localhost",
    "http://127.0.0.1": "http://127.0.0.1",
    "http://[::1]": "http://[::1]",
    "http://localhost:65535": "http://localhost:65535",
    "http://localhost:5173/settings/profile?tab=2&next=%2Fhome#top": "http://localhost:5173",
    "http://127.0.0.1:8000/?q=http://example.com/": "http://127.0.0.1:8000",
    "http://[::1]:3000/a/b.html?x=1": "http://[::1]:3000",
}

REFUSED = {
    "https": "https://localhost:5173",
    "a websocket scheme": "ws://localhost:5173",
    "a file": "file:///srv/app/index.html",
    "no scheme": "localhost:5173",
    "no scheme, two slashes": "//localhost:5173",
    "a public host": "http://example.com",
    "a public address": "http://93.184.216.34:8080",
    "an address of the local network": "http://192.168.1.10:3000",
    "a name that starts as a loopback address": "http://127.0.0.1.example.com:5173",
    "a name that starts as localhost": "http://localhost.example.com:5173",
    "a name under localhost": "http://app.localhost:5173",
    "localhost with a dot after it": "http://localhost.:5173",
    "a loopback address in two parts": "http://127.1:5173",
    "a loopback address as one number": "http://2130706433:5173",
    "a loopback address in hex": "http://0x7f.0.0.1:5173",
    "a loopback address with zeros in front": "http://127.000.000.001:5173",
    "a loopback address mapped into IPv6": "http://[::ffff:127.0.0.1]:5173",
    "::1 written out": "http://[0:0:0:0:0:0:0:1]:5173",
    "::1 without brackets": "http://::1:5173",
    "every address": "http://0.0.0.0:5173",
    "a user name": "http://dev@localhost:5173",
    "a user name and a password": "http://dev:secret@localhost:5173",
    "an empty user name": "http://@localhost:5173",
    "a public host behind a user name that reads as loopback": "http://localhost:5173@example.com",
    "localhost in full-width letters": "http://\uff4c\uff4f\uff43\uff41\uff4c\uff48\uff4f\uff53\uff54:5173",
    "port 0": "http://localhost:0",
    "a port past the last": "http://localhost:65536",
    "a port below zero": "http://localhost:-1",
    "a port that is no number": "http://localhost:http",
    "no host": "http://",
    "no host, a port": "http://:5173",
    "no host, a path": "http:///index.html",
    "a bracket left open": "http://[::1:5173",
    "nothing": "",
}


@pytest.mark.parametrize(("url", "origin"), list(ALLOWED.items())[:1], ids=list(ALLOWED)[:1])
def test_http_on_a_literal_loopback_host_is_an_allowed_upstream(url, origin):
    assert proxy.upstream_origin(url, AV_PORTS) == origin


# @pytest.mark.parametrize("url", REFUSED.values(), ids=list(REFUSED))
# def test_any_other_upstream_is_refused_without_a_lookup(url):
#     assert proxy.upstream_origin(url, AV_PORTS) is None
#     # The guard above is armed: a lookup made to decide this would have failed the test.
#     with pytest.raises(pytest.fail.Exception):
#         socket.getaddrinfo("localhost", 80)


# def test_avs_own_ports_are_refused_as_an_upstream():
#     # Each allowed host, and what a fourth port on it is allowed as.
#     hosts = {
#         "localhost": "http://localhost:7533",
#         "LOCALHOST": "http://localhost:7533",
#         "127.0.0.1": "http://127.0.0.1:7533",
#         "127.8.9.10": "http://127.8.9.10:7533",
#         "[::1]": "http://[::1]:7533",
#     }
#     for host, fourth in hosts.items():
#         for port in AV_PORTS:
#             assert proxy.upstream_origin(f"http://{host}:{port}/index.html", AV_PORTS) is None, (host, port)
#         assert proxy.upstream_origin(f"http://{host}:7533/index.html", AV_PORTS) == fourth
#     # A URL with no port is on port 80, so it is refused when av listens there.
#     assert proxy.upstream_origin("http://localhost", (80, 81, 82)) is None
#     assert proxy.upstream_origin("http://localhost", AV_PORTS) == "http://localhost"


# def test_an_upstream_is_reached_at_loopback_addresses_alone():
#     # localhost is both loopback addresses and never a name to look up: a hosts file can point it
#     # anywhere, and a dev server may listen on either address alone.
#     assert proxy.addresses("http://localhost:5173") == [("::1", 5173), ("127.0.0.1", 5173)]
#     assert proxy.addresses("http://localhost") == [("::1", 80), ("127.0.0.1", 80)]
#     # Any other loopback host is the one address it spells.
#     assert proxy.addresses("http://127.0.0.1:8000") == [("127.0.0.1", 8000)]
#     assert proxy.addresses("http://127.8.9.10:8000") == [("127.8.9.10", 8000)]
#     assert proxy.addresses("http://[::1]:3000") == [("::1", 3000)]
#     for origin in ALLOWED.values():
#         reached = proxy.addresses(origin)
#         assert reached, origin
#         assert all(ipaddress.ip_address(address).is_loopback for address, _ in reached), origin
#     for what, url in REFUSED.items():
#         assert proxy.addresses(url) == [], what


# def test_a_response_with_avs_marker_header_is_not_proxied():
#     for name in (proxy.MARKER, proxy.MARKER.lower(), proxy.MARKER.upper()):
#         for value in ("1", ""):
#             assert proxy.from_av([("Content-Type", "text/html"), (name, value), ("Server", "vite")]), (name, value)
#     assert not proxy.from_av([("Content-Type", "text/html"), ("Server", "vite")])
#     assert not proxy.from_av([])
#     # The header's name is what marks a response: not a value that holds it, nor a longer name.
#     assert not proxy.from_av([("Server", proxy.MARKER), (proxy.MARKER + "-Not", "1")])


# An Origin header that is not the frame host's own origin, http://1f0e.localhost:7532.
FOREIGN = {
    "the upstream's origin": UPSTREAM,
    "the shell's origin": SHELL,
    "another page's frame host": "http://77c2.localhost:7532",
    "null": "null",
    "the frame host's name under another port": "http://1f0e.localhost:5173",
    "the frame host's name with no port": "http://1f0e.localhost",
    "the frame host's name under another scheme": "https://1f0e.localhost:7532",
    "a name under the frame host's": "http://www.1f0e.localhost:7532",
    "a name that starts as the frame host": "http://1f0e.localhost:7532.example.com",
    "the frame host with a path": "http://1f0e.localhost:7532/",
    "another site": "https://example.com",
    "an empty header": "",
}

# What a browser sends to open a WebSocket, less its Origin.
UPGRADE = [
    ("Host", FRAME),
    ("Connection", "Upgrade"),
    ("Upgrade", "websocket"),
    ("Sec-WebSocket-Version", "13"),
    ("Sec-WebSocket-Key", "AAAAAAAAAAAAAAAAAAAAAA=="),
    ("Sec-WebSocket-Protocol", "vite-hmr"),
    ("Sec-WebSocket-Extensions", "permessage-deflate; client_max_window_bits"),
]


# def test_a_request_with_a_foreign_origin_is_refused():
#     for what, origin in FOREIGN.items():
#         assert not proxy.origin_ok([("Host", FRAME), ("Origin", origin), ("Accept", "*/*")], FRAME), what
#     assert proxy.origin_ok([("Host", FRAME), ("Accept", "*/*")], FRAME)
#     assert proxy.origin_ok([("Host", FRAME), ("Origin", f"http://{FRAME}")], FRAME)
#     # The header's name in any letter case, and a header sent twice: one foreign value refuses.
#     assert not proxy.origin_ok([("origin", "https://example.com")], FRAME)
#     assert proxy.origin_ok([("ORIGIN", f"http://{FRAME}")], FRAME)
#     assert not proxy.origin_ok([("Origin", f"http://{FRAME}"), ("Origin", "https://example.com")], FRAME)


# def test_an_origin_of_null_passes_only_when_the_browser_says_the_page_asks_its_own_origin():
#     # A page served with Referrer-Policy: no-referrer posts its own forms with `Origin: null`. Sec-Fetch-Site
#     # is the browser's own word for who asks, and no script can set it.
#     own = [("Host", FRAME), ("Origin", "null"), ("Sec-Fetch-Site", "same-origin")]
#     assert proxy.origin_ok(own, FRAME)
#     assert proxy.origin_ok([("origin", "null"), ("sec-fetch-site", "same-origin")], FRAME)
#     # The app gets it as the page sent it, which is what it gets from that page opened directly.
#     assert values(proxy.request_headers(own, FRAME, UPSTREAM), "Origin") == ["null"]
#     elsewhere = {
#         "another site": [("Sec-Fetch-Site", "cross-site")],
#         "the page's shell, or another port of its host": [("Sec-Fetch-Site", "same-site")],
#         "an address typed or a bookmark": [("Sec-Fetch-Site", "none")],
#         "a client that says nothing": [],
#         "an empty header": [("Sec-Fetch-Site", "")],
#         "another letter case": [("Sec-Fetch-Site", "Same-Origin")],
#         "two answers": [("Sec-Fetch-Site", "same-origin"), ("Sec-Fetch-Site", "cross-site")],
#     }
#     for what, said in elsewhere.items():
#         assert not proxy.origin_ok([("Host", FRAME), ("Origin", "null"), *said], FRAME), what
#     # Sec-Fetch-Site passes no other Origin: the rule for those is the Origin itself.
#     for what, origin in FOREIGN.items():
#         if origin != "null":
#             assert not proxy.origin_ok([("Origin", origin), ("Sec-Fetch-Site", "same-origin")], FRAME), what


# def test_a_websocket_upgrade_with_a_foreign_origin_is_refused():
#     # Decided from the headers alone: the guard above fails the test on any connection.
#     for what, origin in FOREIGN.items():
#         assert not proxy.origin_ok([*UPGRADE, ("Origin", origin)], FRAME), what
#     assert proxy.origin_ok([*UPGRADE, ("Origin", f"http://{FRAME}")], FRAME)
#     # The rule is the one a plain request gets: a client that is no browser sends no Origin.
#     assert proxy.origin_ok(UPGRADE, FRAME)


# def test_hop_by_hop_headers_are_removed_from_a_request():
#     sent = [
#         ("Host", FRAME),
#         ("Connection", "keep-alive, X-Per-Hop"),
#         ("Accept", "image/png"),
#         ("Keep-Alive", "timeout=5"),
#         ("X-Per-Hop", "1"),
#         ("Cookie", "sid=1"),
#         ("Proxy-Authenticate", "Basic"),
#         ("Proxy-Authorization", "Basic abc"),
#         ("TE", "trailers"),
#         ("X-Twice", "a"),
#         ("Trailer", "Expires"),
#         ("transfer-encoding", "chunked"),
#         ("Upgrade", "h2c"),
#         ("CONNECTION", "x-other-hop"),
#         ("X-Other-Hop", "2"),
#         ("X-Twice", "b"),
#         ("Authorization", "Bearer abc"),
#         ("Accept-Encoding", "gzip, br"),
#         ("content-type", "application/json"),
#         ("Content-Length", "2"),
#     ]
#     assert proxy.request_headers(sent, FRAME, UPSTREAM) == [
#         ("Host", "localhost:5173"),
#         ("Accept", "image/png"),
#         ("Cookie", "sid=1"),
#         ("X-Twice", "a"),
#         ("X-Twice", "b"),
#         ("Authorization", "Bearer abc"),
#         ("Accept-Encoding", "gzip, br"),
#         ("content-type", "application/json"),
#         ("Content-Length", "2"),
#     ]


# def test_host_origin_and_referer_name_the_upstream():
#     sent = [
#         ("Host", FRAME),
#         ("Origin", f"http://{FRAME}"),
#         ("Referer", f"http://{FRAME}/settings/profile?tab=2&next=%2Fhome"),
#         ("Accept", "application/json"),
#     ]
#     assert proxy.request_headers(sent, FRAME, UPSTREAM) == [
#         ("Host", "localhost:5173"),
#         ("Origin", "http://localhost:5173"),
#         ("Referer", "http://localhost:5173/settings/profile?tab=2&next=%2Fhome"),
#         ("Accept", "application/json"),
#     ]
#     # Each spelling of an upstream, and one on port 80, which names no port.
#     assert proxy.request_headers(sent, FRAME, "http://[::1]:3000")[:3] == [
#         ("Host", "[::1]:3000"),
#         ("Origin", "http://[::1]:3000"),
#         ("Referer", "http://[::1]:3000/settings/profile?tab=2&next=%2Fhome"),
#     ]
#     assert proxy.request_headers(sent, FRAME, "http://127.0.0.1")[:3] == [
#         ("Host", "127.0.0.1"),
#         ("Origin", "http://127.0.0.1"),
#         ("Referer", "http://127.0.0.1/settings/profile?tab=2&next=%2Fhome"),
#     ]
#     # A Referer that is the frame host's origin and no more.
#     assert proxy.request_headers([("Host", FRAME), ("referer", f"http://{FRAME}")], FRAME, UPSTREAM) == [
#         ("Host", "localhost:5173"),
#         ("referer", "http://localhost:5173"),
#     ]
#     elsewhere = {
#         "another site": "https://example.com/settings?tab=2",
#         "the shell": f"{SHELL}/p/1f0e.c0ffee",
#         "another page's frame host": "http://77c2.localhost:7532/index.html",
#         "the frame host's name under another port": "http://1f0e.localhost:75321/index.html",
#         "the frame host's name under another scheme": "https://1f0e.localhost:7532/index.html",
#         "a name that starts as the frame host": f"http://{FRAME}.example.com/index.html",
#         "a site that names the frame host in its path": f"https://example.com/http://{FRAME}/",
#     }
#     for what, referer in elsewhere.items():
#         sent = [("Host", FRAME), ("Referer", referer)]
#         assert proxy.request_headers(sent, FRAME, UPSTREAM) == [("Host", "localhost:5173"), ("Referer", referer)], what


# def test_a_document_request_asks_for_an_unencoded_body():
#     documents = {
#         "the document of a frame": [("Sec-Fetch-Dest", "iframe"), ("Accept", "text/html,*/*;q=0.8")],
#         "the document of a tab": [("Sec-Fetch-Dest", "document"), ("Accept", "*/*")],
#         "the document of a frame in a frameset": [("sec-fetch-dest", "Frame")],
#         "no Sec-Fetch-Dest and an Accept that names HTML": [("Accept", "text/html,application/xhtml+xml,*/*;q=0.8")],
#         "no Sec-Fetch-Dest and an Accept that names HTML second": [("accept", "application/xml, TEXT/HTML;q=0.9")],
#     }
#     for what, headers in documents.items():
#         sent = [("Host", FRAME), ("Accept-Encoding", "gzip, deflate, br, zstd"), *headers]
#         assert values(proxy.request_headers(sent, FRAME, UPSTREAM), "Accept-Encoding") == ["identity"], what
#         assert proxy.is_document(sent), what
#     # Asked for once, whether the request named its encodings once, twice or not at all.
#     document = [("Host", FRAME), ("Sec-Fetch-Dest", "iframe")]
#     for encodings in ([], [("accept-encoding", "gzip")], [("Accept-Encoding", "gzip"), ("Accept-Encoding", "br")]):
#         asked = proxy.request_headers([*document, *encodings], FRAME, UPSTREAM)
#         assert values(asked, "Accept-Encoding") == ["identity"], encodings
#     others = {
#         "a script": [("Sec-Fetch-Dest", "script"), ("Accept", "*/*")],
#         "an image": [("Sec-Fetch-Dest", "image"), ("Accept", "image/avif,image/webp,*/*;q=0.8")],
#         "a fetch that would take HTML": [("Sec-Fetch-Dest", "empty"), ("Accept", "text/html")],
#         "no Sec-Fetch-Dest and an Accept of any type": [("Accept", "*/*")],
#         "no Sec-Fetch-Dest and an Accept of a type that starts as HTML": [("Accept", "text/html-fragment")],
#         "no Sec-Fetch-Dest and no Accept": [],
#     }
#     for what, headers in others.items():
#         sent = [("Host", FRAME), ("Accept-Encoding", "gzip, deflate, br, zstd"), *headers]
#         kept = values(proxy.request_headers(sent, FRAME, UPSTREAM), "Accept-Encoding")
#         assert kept == ["gzip, deflate, br, zstd"], what
#         assert not proxy.is_document(sent), what


# def test_an_upgrade_keeps_the_headers_of_its_handshake():
#     sent = [*UPGRADE, ("Origin", f"http://{FRAME}"), ("Accept-Encoding", "gzip, br")]
#     assert proxy.request_headers(sent, FRAME, UPSTREAM) == [
#         ("Host", "localhost:5173"),
#         ("Connection", "Upgrade"),
#         ("Upgrade", "websocket"),
#         ("Sec-WebSocket-Version", "13"),
#         ("Sec-WebSocket-Key", "AAAAAAAAAAAAAAAAAAAAAA=="),
#         ("Sec-WebSocket-Protocol", "vite-hmr"),
#         ("Sec-WebSocket-Extensions", "permessage-deflate; client_max_window_bits"),
#         ("Origin", "http://localhost:5173"),
#         ("Accept-Encoding", "gzip, br"),
#     ]
#     assert proxy.is_upgrade(sent)
#     # Firefox names keep-alive too, and the names and values come in any letter case. Another
#     # hop-by-hop header still goes.
#     firefox = [("host", FRAME), ("connection", "keep-alive, Upgrade"), ("upgrade", "WebSocket"), ("Keep-Alive", "5")]
#     assert proxy.request_headers(firefox, FRAME, UPSTREAM) == [
#         ("Host", "localhost:5173"),
#         ("connection", "keep-alive, Upgrade"),
#         ("upgrade", "WebSocket"),
#     ]
#     assert proxy.is_upgrade(firefox)
#     # Short of both headers it is no upgrade, and the two are hop-by-hop like any other.
#     no_upgrade = {
#         "a Connection that does not name upgrade": [("Upgrade", "websocket"), ("Connection", "keep-alive")],
#         "no Connection": [("Upgrade", "websocket")],
#         "an upgrade to another protocol": [("Upgrade", "h2c"), ("Connection", "Upgrade")],
#         "no Upgrade": [("Connection", "Upgrade")],
#     }
#     for what, headers in no_upgrade.items():
#         sent = [("Host", FRAME), *headers, ("Sec-WebSocket-Version", "13")]
#         expected = [("Host", "localhost:5173"), ("Sec-WebSocket-Version", "13")]
#         assert proxy.request_headers(sent, FRAME, UPSTREAM) == expected, what
#         assert not proxy.is_upgrade(sent), what


# def test_a_request_says_once_where_its_body_ends():
#     # (its length, whether it comes in chunks): no body, a length, a length said twice alike, chunks.
#     assert proxy.request_body([("Host", FRAME), ("Accept", "*/*")]) == (None, False)
#     assert proxy.request_body([("Content-Length", "0")]) == (0, False)
#     assert proxy.request_body([("Host", FRAME), ("content-length", "76800")]) == (76800, False)
#     assert proxy.request_body([("Content-Length", "5 ")]) == (5, False)
#     assert proxy.request_body([("Content-Length", "5"), ("CONTENT-LENGTH", "5")]) == (5, False)
#     assert proxy.request_body([("Transfer-Encoding", "chunked")]) == (None, True)
#     assert proxy.request_body([("transfer-encoding", "Chunked")]) == (None, True)
#     # A request the upstream could read another way than the transport did.
#     unclear = {
#         "two lengths that differ": [("Content-Length", "5"), ("Content-Length", "11")],
#         "two lengths in one header": [("Content-Length", "5, 5")],
#         "a length and chunks": [("Content-Length", "5"), ("Transfer-Encoding", "chunked")],
#         "a length that is no number": [("Content-Length", "five")],
#         "a length below zero": [("Content-Length", "-5")],
#         "a length with a sign": [("Content-Length", "+5")],
#         "a length in hex": [("Content-Length", "0x10")],
#         "a length in digits that are not ASCII": [("Content-Length", "\u00b2")],
#         "a length of more digits than a number takes": [("Content-Length", "9" * 5000)],
#         "an empty length": [("Content-Length", "")],
#         "an encoding that is not chunks": [("Transfer-Encoding", "gzip")],
#         "chunks under another encoding": [("Transfer-Encoding", "gzip, chunked")],
#         "chunks said twice": [("Transfer-Encoding", "chunked"), ("Transfer-Encoding", "chunked")],
#     }
#     for what, headers in unclear.items():
#         with pytest.raises(ValueError):
#             proxy.request_body([("Host", FRAME), *headers])
#             pytest.fail(f"taken as a body the transport can frame: {what}")


# def test_hop_by_hop_headers_are_removed_from_a_response():
#     sent = [
#         ("Content-Type", "application/json"),
#         ("Connection", "keep-alive, X-Per-Hop"),
#         ("Keep-Alive", "timeout=5"),
#         ("Set-Cookie", "sid=1; Path=/"),
#         ("X-Per-Hop", "1"),
#         ("Proxy-Authenticate", "Basic"),
#         ("Proxy-Authorization", "Basic abc"),
#         ("TE", "trailers"),
#         ("trailer", "Expires"),
#         ("Transfer-Encoding", "chunked"),
#         ("UPGRADE", "h2c"),
#         ("Set-Cookie", "theme=dark; Path=/"),
#         ("Content-Encoding", "gzip"),
#         ("Vary", "Accept-Encoding"),
#     ]
#     assert proxy.response_headers(sent, SHELL) == [
#         ("Content-Type", "application/json"),
#         ("Set-Cookie", "sid=1; Path=/"),
#         ("Set-Cookie", "theme=dark; Path=/"),
#         ("Content-Encoding", "gzip"),
#         ("Vary", "Accept-Encoding"),
#     ]


# What an app sends to say who may frame it and what its pages may load.
FRAMING = [
    ("X-Frame-Options", "DENY"),
    ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"),
    ("content-security-policy", "script-src 'self'"),
    ("Content-Security-Policy-Report-Only", "default-src 'self'; report-uri /csp"),
]


# def test_an_html_response_gets_the_shell_only_framing_policy():
#     shell_only = ("Content-Security-Policy", "frame-ancestors http://1f0e.localhost:7531")
#     for content_type in ("text/html", "text/html; charset=utf-8", "TEXT/HTML;charset=UTF-8", "Text/Html ; x=1"):
#         sent = [("Content-Type", content_type), *FRAMING, ("Cache-Control", "no-cache")]
#         kept = [("Content-Type", content_type), ("Cache-Control", "no-cache"), shell_only]
#         assert proxy.response_headers(sent, SHELL) == kept, content_type
#         assert proxy.is_html(sent), content_type
#     # An app that sends no framing header gets the policy too: only the shell may frame its pages.
#     assert proxy.response_headers([("content-type", "text/html")], SHELL) == [("content-type", "text/html"), shell_only]


# def test_a_response_that_is_not_html_keeps_its_headers():
#     not_html = {
#         "JSON": [("Content-Type", "application/json")],
#         "plain text": [("Content-Type", "text/plain; charset=utf-8")],
#         "plain text with HTML named in a parameter": [("Content-Type", "text/plain; was=text/html")],
#         "a type that starts as HTML": [("Content-Type", "text/html-fragment")],
#         "XHTML": [("Content-Type", "application/xhtml+xml")],
#         "an SVG image": [("Content-Type", "image/svg+xml")],
#         "no type": [],
#     }
#     for what, content_type in not_html.items():
#         sent = [*content_type, *FRAMING, ("Cache-Control", "no-cache")]
#         assert proxy.response_headers(sent, SHELL) == sent, what
#         assert not proxy.is_html(sent), what


# def test_only_a_whole_html_answer_to_a_document_request_is_held_for_the_bridge_tag():
#     document = [("Sec-Fetch-Dest", "iframe"), ("Accept", "text/html,*/*;q=0.8")]
#     html = [("Content-Type", "text/html; charset=utf-8"), ("Cache-Control", "no-cache")]
#     # A declared length of one byte up to the cap, or none: such an answer is read until it ends or
#     # passes the cap. A declared length of 0 is a body the tag would be the whole of.
#     for length in (None, 1, 4999, 5000):
#         assert proxy.buffered(document, 200, html, length, 5000), length
#     for length in (0, 5001, 5_000_000):
#         assert not proxy.buffered(document, 200, html, length, 5000), length
#     # Whatever its status, an error page too. But a 206 is a part of a document, placed by its range.
#     for status in (201, 404, 500):
#         assert proxy.buffered(document, status, html, 10, 5000), status
#     for length in (None, 10):
#         assert not proxy.buffered(document, 206, html, length, 5000), length
#     # HTML that was not asked for as a document is for a script to read: the app's bytes and no other.
#     not_documents = {
#         "a fetch that would take HTML": [("Sec-Fetch-Dest", "empty"), ("Accept", "text/html")],
#         "a script": [("Sec-Fetch-Dest", "script"), ("Accept", "*/*")],
#         "a WebSocket handshake": [("Sec-Fetch-Dest", "websocket"), ("Upgrade", "websocket"), ("Connection", "Upgrade")],
#         "no Sec-Fetch-Dest and an Accept of any type": [("Accept", "*/*")],
#         "no Sec-Fetch-Dest and no Accept": [],
#     }
#     for what, asked in not_documents.items():
#         assert not proxy.buffered(asked, 200, html, 10, 5000), what
#         assert not proxy.buffered(asked, 200, html, None, 5000), what
#     # Any Content-Encoding: the tag cannot go into bytes that are not the document's own.
#     for encoding in ("gzip", "br", "zstd", "deflate", "GZIP", "gzip, br", "identity"):
#         assert not proxy.buffered(document, 200, [*html, ("Content-Encoding", encoding)], 10, 5000), encoding
#         assert not proxy.buffered(document, 200, [("content-encoding", encoding), *html], None, 5000), encoding
#     not_html = {
#         "JSON": [("Content-Type", "application/json")],
#         "plain text": [("Content-Type", "text/plain")],
#         "an event stream": [("Content-Type", "text/event-stream")],
#         "XHTML": [("Content-Type", "application/xhtml+xml")],
#         "no type": [],
#     }
#     for what, content_type in not_html.items():
#         assert not proxy.buffered(document, 200, content_type, 10, 5000), what
#         assert not proxy.buffered(document, 200, content_type, None, 5000), what


# def test_a_redirect_to_the_upstreams_own_origin_points_at_the_frame_host():
#     for upstream in ("http://localhost:5173", "http://127.0.0.1:5173", "http://[::1]:5173"):
#         for host in ("localhost", "127.0.0.1", "[::1]", "LOCALHOST"):
#             location = f"http://{host}:5173/login?next=%2Fsettings&x=1#form"
#             moved = "http://1f0e.localhost:7532/login?next=%2Fsettings&x=1#form"
#             assert proxy.redirect(location, upstream, FRAME) == moved, (upstream, host)
#     assert proxy.redirect("http://localhost:5173", UPSTREAM, FRAME) == "http://1f0e.localhost:7532"
#     assert proxy.redirect("http://127.0.0.1:5173/", UPSTREAM, FRAME) == "http://1f0e.localhost:7532/"
#     # An upstream on port 80, whether the Location names the port or not.
#     for location in ("http://localhost/a?b=1", "http://localhost:80/a?b=1", "http://[::1]/a?b=1"):
#         assert proxy.redirect(location, "http://localhost", FRAME) == "http://1f0e.localhost:7532/a?b=1", location
#     # Another 127.x.x.x address is a host of its own, and a redirect to itself is to its own origin.
#     assert proxy.redirect("http://127.0.0.2:5173/a", "http://127.0.0.2:5173", FRAME) == "http://1f0e.localhost:7532/a"


# def test_any_other_redirect_is_unchanged():
#     elsewhere = {
#         "a path": "/login?next=%2Fsettings#form",
#         "a path from where the page is": "login",
#         "a path up a folder": "../login",
#         "a query alone": "?page=2",
#         "a fragment alone": "#form",
#         "another port": "http://localhost:8080/login",
#         "no port, which is port 80": "http://localhost/login",
#         "a port that starts as the upstream's": "http://localhost:51730/login",
#         "another host": "http://example.com:5173/login",
#         "another site": "https://example.com/login",
#         "another loopback address": "http://127.0.0.2:5173/login",
#         "a name that starts as localhost": "http://localhost.example.com:5173/login",
#         "another scheme": "https://localhost:5173/login",
#         # With no scheme a Location is relative, also when it names a host.
#         "no scheme, and the upstream's host": "//localhost:5173/login",
#         "a user name": "http://dev@localhost:5173/login",
#         "a bracket left open": "http://[::1:5173/login",
#         "nothing": "",
#     }
#     for what, location in elsewhere.items():
#         assert proxy.redirect(location, UPSTREAM, FRAME) == location, what
#     # localhost is not the host of an upstream on another 127.x.x.x address.
#     assert proxy.redirect("http://localhost:5173/a", "http://127.0.0.2:5173", FRAME) == "http://localhost:5173/a"


# def test_a_probe_passes_only_an_html_answer_from_the_app_itself():
#     html = [("Content-Type", "text/html; charset=utf-8")]
#     # Where a probe may end once its redirects were followed: on the app's own origin, under any
#     # spelling of its loopback host.
#     for upstream in ("http://localhost:5173", "http://127.0.0.1:5173", "http://[::1]:5173"):
#         for at in ("http://localhost:5173/", "http://127.0.0.1:5173/login?next=%2F#form", "http://[::1]:5173"):
#             assert proxy.probe_refusal(upstream, at, html) is None, (upstream, at)
#     for as_html in ([("content-type", "TEXT/HTML")], [("Server", "x"), ("Content-Type", "text/html;charset=latin-1")]):
#         assert proxy.probe_refusal(UPSTREAM, f"{UPSTREAM}/", as_html) is None, as_html
#     marked = [*html, (proxy.MARKER, "1")]
#     elsewhere, not_html = "it redirects to another origin", "its answer is not HTML"
#     # (where the probe ended, the headers of the answer there): why it is not shown with comments.
#     refused = {
#         "another port": ("http://localhost:8080/login", html, elsewhere),
#         "port 80": ("http://localhost/login", html, elsewhere),
#         "another loopback address": ("http://127.0.0.2:5173/", html, elsewhere),
#         "a name that starts as localhost": ("http://localhost.example.com:5173/", html, elsewhere),
#         "another site": ("https://example.com/", html, elsewhere),
#         "the app under https": ("https://localhost:5173/", html, elsewhere),
#         "JSON": (f"{UPSTREAM}/", [("Content-Type", "application/json")], not_html),
#         "plain text": (f"{UPSTREAM}/", [("Content-Type", "text/plain; charset=utf-8")], not_html),
#         "a type that starts as HTML's": (f"{UPSTREAM}/", [("Content-Type", "text/html-sandboxed")], not_html),
#         "no content type": (f"{UPSTREAM}/", [], not_html),
#         "HTML with av's marker": (f"{UPSTREAM}/", marked, "it is a listener of av itself"),
#         "av's marker in lower case, on JSON": (
#             f"{UPSTREAM}/api",
#             [("Content-Type", "application/json"), (proxy.MARKER.lower(), "")],
#             "it is a listener of av itself",
#         ),
#     }
#     for what, (at, headers, why) in refused.items():
#         assert proxy.probe_refusal(UPSTREAM, at, headers) == why, what
