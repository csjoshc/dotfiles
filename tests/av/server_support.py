"""What server_test.py and the routes_*_test.py files share that is not a fixture: requests sent to a listener
as the `av` command sends them (api, call, show, health, open_app), as a page's shell does (page, as_the_shell,
own_host) and as the passkey window does (window); the requests a page files (comment, element); and what a served
page holds (tags, carried). The board and pull doubles are in server_doubles_support.py.

The listeners that answer are the `servers` fixture's, in conftest.py.
"""

import http.client
import json
import socket
from html.parser import HTMLParser
from pathlib import Path

# Only core at top level: this module is imported by most routes/board units, and an aggregate
# import here (act, board, pulls, passkey, runs) makes every such unit record the whole server
# stack as its input. The helpers that need those modules import them where they run, as
# conftest.py's fixtures do.
from avlib import core


def api(
    port: int, method: str, path: str, body: object = None, token: str | None = None, host: str | None = None
) -> int:
    c = http.client.HTTPConnection(core.HOST, port)
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if host is not None:
        headers["Host"] = host
    c.request(method, path, json.dumps(body) if body is not None else None, headers)
    r = c.getresponse()
    r.read()
    return r.status


def call(port: int, path: str, body: object) -> tuple[int, bytes]:
    c = http.client.HTTPConnection(core.HOST, port)
    c.request(
        "POST", path, json.dumps(body), {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"}
    )
    r = c.getresponse()
    return r.status, r.read()


def comment(text: str = "x", **args) -> dict:
    return {"kind": "comment", "text": text, "args": args}


def element(said: str = "x", /, **args) -> dict:
    """An element request. What the user said is positional only: `text` names an argument, the element's own."""
    return {"kind": "element", "text": said, "args": args}


def own_host(signed: str) -> str:
    """The Host header a browser sends for an HTML page's shell: the page id, which is the part of the signed
    id before the dot, as a hostname on the shell port."""
    return f"{signed.partition('.')[0]}.localhost:{core.page_port()}"


def as_the_shell(host: str | None = None) -> dict:
    """The headers a browser sends with a filing post a page's own shell makes: JSON, from the shell's own
    origin, which is the host the page is under: 127.0.0.1 unless the test names another."""
    origin = f"http://{host or f'{core.HOST}:{core.page_port()}'}"
    return {"Content-Type": "application/json", "Origin": origin, "Sec-Fetch-Site": "same-origin"}


def send(
    port: int, method: str, path: str, host: str, headers: dict, body: object = None
) -> tuple[int, str | None, bytes]:
    """(status, content type, body) of one request to a listener, sent under `host`. The connection goes to
    127.0.0.1 whatever the Host header names. A header whose value is None is left out."""
    data = b"" if body is None else json.dumps(body).encode()
    sent = {"Host": host, "Content-Length": len(data), **headers}
    head = f"{method} {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in sent.items() if v is not None)
    with socket.create_connection((core.HOST, port), timeout=5) as conn, conn.makefile("rb") as answer:
        # One write, where http.client makes two: a refused POST is answered with its body unread, and
        # a body that arrives after the server's one read resets the connection under the answer.
        conn.sendall(head.encode() + b"\r\n" + data)
        status = int(answer.readline().split()[1])
        content_type = http.client.parse_headers(answer)["Content-Type"]
        # The event stream never ends; its status and headers are the answer.
        return status, content_type, b"" if path.endswith("/events") else answer.read()


def page(
    method: str, path: str, body: object = None, host: str | None = None, headers: dict | None = None
) -> tuple[int, str | None, bytes]:
    """(status, content type, body) of one request to the shell port, sent under `host`: 127.0.0.1, where a
    markdown doc is, unless the test names another. It is sent as the page's own shell sends it; `headers`
    replaces a header of those, and None as its value leaves that one out."""
    host = host or f"{core.HOST}:{core.page_port()}"
    return send(core.page_port(), method, path, host, {**as_the_shell(host), **(headers or {})}, body)


def refused(answer: tuple[int, str | None, bytes]) -> dict:
    """The body the one refusal shape answers: 400 JSON of `done` and `said`."""
    status, content_type, body = answer
    assert (status, content_type) == (400, "application/json"), answer
    got = json.loads(body)
    assert got["done"] is False, got
    return got


def tags(html: str, name: str) -> list[dict]:
    """The attributes of each `name` element of a document, in document order."""
    found: list[dict] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            if tag == name:
                found.append(dict(attrs))

    Tags().feed(html)
    return found


def window(method: str, ticket: str, body: object = None, headers: dict | None = None) -> tuple[int, str | None, bytes]:
    """(status, content type, body) of a request the passkey window makes: under localhost on the shell
    port, from that origin, as a browser sends it; `headers` replaces one of those, None leaves it out."""
    host = f"localhost:{core.page_port()}"
    sent = {"Content-Type": "application/json", "Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin", **(headers or {})}
    return send(core.page_port(), method, f"/passkey/{ticket}", host, sent, body)


def carried(html: str) -> dict:
    """What a served page tells its client about requests, read where the client reads it: the
    data-av-kinds attribute of the tag that loads the client."""
    found: list[str] = []

    class Tags(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            found.extend(value for name, value in attrs if tag == "script" and name == "data-av-kinds" and value)

    Tags().feed(html)
    [data] = found
    return json.loads(data)


# An app's address. Nothing listens there, and no test asks it anything: the API binds an app
# by the admission rule alone, and the probe is the command's.
APP = "http://127.0.0.1:5173"


def open_app(port: int, project: Path, url: str = APP, **session) -> dict:
    """An app page opened through the API for a project, as `av page <url>` opens one: what the API
    answers, the shell's URL and the signed id among it."""
    status, shown = call(port, "/api/show", {"url": url, "project": str(project), **session})
    assert status == 200, shown
    return json.loads(shown)


def show(servers: int, subject: Path, **session) -> dict:
    """What /api/show answers for the file `subject`: the page's signed id, its URL and the session bound."""
    status, shown = call(servers, "/api/show", {"path": str(subject), **session})
    assert status == 200
    return json.loads(shown)


def address(shown: dict) -> tuple[str, str]:
    return shown["id"], shown["url"]


def health() -> tuple[int, dict]:
    c = http.client.HTTPConnection(core.HOST, core.api_port(), timeout=5)
    c.request("GET", "/health", headers={"Authorization": f"Bearer {core.token()}"})
    r = c.getresponse()
    status, body = r.status, r.read()
    return status, json.loads(body)
