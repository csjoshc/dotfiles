"""The app proxy's decisions, as plain functions: which upstream av may forward to and at which
addresses, which request is refused for its Origin, which headers each side gets, which answer is
held for the bridge tag, where a redirect points, and which answer to the probe of `av page` is an
app's page. No socket, no registry read and no environment read here: av's ports, the frame host and
the shell's origin come in as arguments. The transport that moves the bytes (transport.py) calls
these in a fixed order.

A running app is shown in a frame under a page's own hostname, as an HTML file is (content.py). The
frame host, `<page id>.localhost:<content port>`, forwards each request to the app, the upstream."""

from __future__ import annotations

import ipaddress
from collections.abc import Collection
from urllib.parse import urlsplit

# Headers as they were sent: a name can repeat, and the order is kept.
Headers = list[tuple[str, str]]

# The header every listener of av answers with. `upstream_origin` refuses av's own ports; this is the
# second guard, for an av server started on other ports.
MARKER = "X-Av-Listener"

_LOOPBACK_V4 = ipaddress.ip_network("127.0.0.0/8")

_FRAMING = frozenset({
    "content-security-policy",
    "content-security-policy-report-only",
    "x-frame-options",
})

_HOP_BY_HOP = frozenset({
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
})


def loopback(host: str) -> str | None:
    """The one spelling of a loopback host, or None for any other host. `host` is as urlsplit gives
    it: lower case, no brackets. `localhost`, 127.0.0.1 and ::1 are one host, spelled `localhost`.
    Any other 127.x.x.x address is a host of its own, since another service can listen there. Only
    these spellings count, and nothing is looked up: a name can point anywhere, and can change after
    it was checked."""
    if host in ("localhost", "127.0.0.1", "::1"):
        return "localhost"
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:  # a name, or an address not written as four decimal parts
        return None
    return host if address in _LOOPBACK_V4 else None


def _http_authority(url: str) -> tuple[str, int] | None:
    """(host, port) of an absolute http:// URL, the host as urlsplit gives it and the port 80 when the
    URL names none. None for another scheme, no host, a user name, or a port that is no port."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:  # a bracket with no IPv6 address in it, or a port out of range
        return None
    if parts.scheme != "http" or not parts.hostname or "@" in parts.netloc or port == 0:
        return None
    return parts.hostname, port or 80


def upstream_origin(url: str, av_ports: Collection[int]) -> str | None:
    """The origin of the app a URL names, when av may forward to it: `http://` on a loopback host, by
    one of the spellings `loopback` takes, on a port that is not one of av's own. None for any other
    URL. The origin is built from what was checked, so the transport connects to the host and port
    this decision was made about, not to a second reading of the URL. Port 80 is not named in it,
    as a browser writes an origin."""
    authority = _http_authority(url)
    if authority is None or loopback(authority[0]) is None or authority[1] in av_ports:
        return None
    host, port = authority
    name = f"[{host}]" if ":" in host else host
    return f"http://{name}" if port == 80 else f"http://{name}:{port}"


def addresses(upstream: str) -> list[tuple[str, int]]:
    """Where the transport connects for an upstream origin: each (address, port) to try, in order.
    `localhost` is both loopback addresses, since a dev server may listen on either alone, and it is
    never looked up: a hosts file can point the name anywhere. Any other loopback host is the address
    it spells. Empty for a URL that names no loopback host, so a connection only ever goes to one."""
    authority = _http_authority(upstream)
    if authority is None or loopback(authority[0]) is None:
        return []
    host, port = authority
    return [("::1", port), ("127.0.0.1", port)] if host == "localhost" else [(host, port)]


def _values(headers: Headers, name: str) -> list[str]:
    """Each value of the header `name`, in the order sent. Header names compare without regard to case."""
    return [value for sent, value in headers if sent.lower() == name.lower()]


def from_av(headers: Headers) -> bool:
    """Whether an answer carries av's marker header, whatever its value: it came from one of av's own
    listeners, and such an answer is never passed on."""
    return bool(_values(headers, MARKER))


def origin_ok(headers: Headers, frame_host: str) -> bool:
    """Whether a request to a frame host may be forwarded, by its Origin: no Origin, or the frame
    host's own. A WebSocket upgrade gets the same rule, since a browser sends its Origin with one.
    Any other Origin is another site's page asking for the app, and is refused before the upstream
    hears of it.

    One more passes: `null`, when Sec-Fetch-Site says `same-origin`. A page served with
    Referrer-Policy: no-referrer posts its own forms with that Origin. Sec-Fetch-Site is the
    browser's own word for who asks, which no script can set; from any other page it says
    otherwise, and `null` stays refused."""
    own_page = _values(headers, "Sec-Fetch-Site") == ["same-origin"]
    return all(
        origin == f"http://{frame_host}" or (origin == "null" and own_page) for origin in _values(headers, "Origin")
    )


def _bare(value: str) -> str:
    """A header value as it is compared: in lower case and without its parameters."""
    return value.partition(";")[0].strip().lower()


def _listed(headers: Headers, name: str) -> set[str]:
    """What the header `name` lists: each comma-separated part of each of its values."""
    return {_bare(part) for value in _values(headers, name) for part in value.split(",")}


def _hop_by_hop(headers: Headers) -> set[str]:
    """The names, in lower case, of the headers that are for one connection and not for the far end:
    the fixed ones, and each one a Connection header names."""
    return {*_HOP_BY_HOP, *_listed(headers, "Connection")}


def _moved(url: str, origin: str, to: str) -> str:
    """`url` on the origin `to` when it is on `origin`, with what follows the origin kept to the
    letter; any other `url` unchanged."""
    rest = url[len(origin) :]
    return to + rest if url.startswith(origin) and rest[:1] in ("", "/", "?", "#") else url


def is_upgrade(headers: Headers) -> bool:
    """Whether a request asks to become a WebSocket: `Upgrade: websocket`, and a Connection header
    that names `upgrade`."""
    return "websocket" in _listed(headers, "Upgrade") and "upgrade" in _listed(headers, "Connection")


def is_document(headers: Headers) -> bool:
    """Whether a request is for a document, what a frame or a tab shows: Sec-Fetch-Dest says so, and
    for a client that sends none, an Accept that names text/html."""
    wanted = _listed(headers, "Sec-Fetch-Dest")
    if wanted:
        return not wanted.isdisjoint(("document", "iframe", "frame"))
    return "text/html" in _listed(headers, "Accept")


def request_headers(headers: Headers, frame_host: str, upstream: str) -> Headers:
    """The headers the upstream gets for a request that came to a frame host, `upstream` being its
    origin as `upstream_origin` gave it. Hop-by-hop headers are gone, but an upgrade keeps Connection and
    Upgrade, which its handshake is made of. Host is the upstream's own, since a dev server checks
    it. An Origin or a Referer that names the frame host names the upstream, as if the page had been
    opened there; an Origin of `null` is what the app gets from such a page opened there, and goes on
    as it is. A document request asks for an unencoded body, so the bridge tag can be added to it.
    Every other header is as it was sent, in the order sent."""
    frame = f"http://{frame_host}"
    document = is_document(headers)
    gone = _hop_by_hop(headers) | {"host"}
    if is_upgrade(headers):
        gone -= {"connection", "upgrade"}
    if document:
        gone.add("accept-encoding")
    out = [("Host", upstream.removeprefix("http://"))]
    for name, value in headers:
        lower = name.lower()
        if lower in gone:
            continue
        if lower == "origin" and value == frame:
            value = upstream
        elif lower == "referer":
            value = _moved(value, frame, upstream)
        out.append((name, value))
    return [*out, ("Accept-Encoding", "identity")] if document else out


def request_body(headers: Headers) -> tuple[int | None, bool]:
    """Where the body of a request ends, for the transport to say again to the upstream: (its length
    in bytes, whether it comes in chunks). A request that says neither has no body: (None, False).
    ValueError for one that says two things, or one thing no length can be read from: two lengths
    that differ, a length and chunks, a length not in digits, an encoding other than chunked. The
    upstream could read such a body another way than the transport, and take what is left of it for
    a request of its own."""
    lengths = {value.strip() for value in _values(headers, "Content-Length")}
    codings = [value.strip().lower() for value in _values(headers, "Transfer-Encoding")]
    if codings:
        if lengths or codings != ["chunked"]:
            raise ValueError("a body comes in chunks or with one length, not both, and in no other encoding")
        return None, True
    if not lengths:
        return None, False
    length = lengths.pop()
    if lengths or not (length.isascii() and length.isdigit()):
        raise ValueError("a body has one length, in digits")
    return int(length), False


def is_html(headers: Headers) -> bool:
    """Whether an answer is an HTML document: its Content-Type has the media type text/html, whatever
    its parameters or letter case."""
    return {_bare(value) for value in _values(headers, "Content-Type")} == {"text/html"}


def response_headers(headers: Headers, shell_origin: str) -> Headers:
    """The headers the client gets for an answer of the upstream. Hop-by-hop headers are gone. On an
    HTML document, what the app says about framing and its whole CSP are gone too, and one policy
    lets the page's shell alone put it in a frame: the form a file page gets. The whole CSP, so that
    no script-src of the app stops the bridge. Any other answer keeps them as the upstream sent them."""
    gone = _hop_by_hop(headers)
    if not is_html(headers):
        return [(name, value) for name, value in headers if name.lower() not in gone]
    gone |= _FRAMING
    kept = [(name, value) for name, value in headers if name.lower() not in gone]
    return [*kept, ("Content-Security-Policy", f"frame-ancestors {shell_origin}")]


def buffered(asked: Headers, status: int, headers: Headers, length: int | None, cap: int) -> bool:
    """Whether an answer is held back so the bridge tag can go into it: a whole HTML document, sent
    for a document request, that is not content-encoded and declares a length of one byte up to
    `cap`. `asked` is the request's headers and `status` the answer's: HTML a script fetched is that
    script's to read, and a 206 is a part of a document, placed by its Content-Range. `length` is
    None when the answer declares none: it is then read until it ends or passes the cap, and only the
    transport sees whether it held a byte. Any other answer is passed on as it arrives."""
    if not is_document(asked) or status == 206 or not is_html(headers) or _values(headers, "Content-Encoding"):
        return False
    return length is None or 0 < length <= cap


def same_app(url: str, upstream: str) -> bool:
    """Whether an absolute URL is on an upstream's own origin, under any spelling of its loopback
    host: http://, the same port, and one host."""
    to, own = _http_authority(url), _http_authority(upstream)
    if to is None or own is None or to[1] != own[1]:
        return False
    # One host under each of its loopback spellings; any other host has only its own.
    return (loopback(to[0]) or to[0]) == (loopback(own[0]) or own[0])


def redirect(location: str, upstream: str, frame_host: str) -> str:
    """Where a redirect of the upstream points for the client. A Location on the upstream's own
    origin, under any spelling of its loopback host, points at the frame host with its path, query
    and fragment kept, so the app stays in its frame. Any other is unchanged: a relative one stays
    on the frame host as it is, and one to another service leaves it, which the shell reports."""
    return urlsplit(location)._replace(netloc=frame_host).geturl() if same_app(location, upstream) else location


def probe_refusal(upstream: str, url: str, headers: Headers) -> str | None:
    """Why `av page` does not show an app with comments, by where its probe ended: `url` is where the
    last answer came from, or where a redirect pointed that was not followed, and `headers` are that
    answer's. None for a page av can show: on the app's own origin, an HTML document, and no answer
    of av itself. The status is not judged: an app's own error page is HTML, and the user can go on
    from it in the frame."""
    if not same_app(url, upstream):
        return "it redirects to another origin"
    if from_av(headers):
        return "it is a listener of av itself"
    if not is_html(headers):
        return "its answer is not HTML"
    return None
