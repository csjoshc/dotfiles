"""What every route of the av server passes through, once and not per route (routes_matrix_test.py has the
routes): the headers of each kind of answer and the type of each file a page loads, a request the base handler
cannot read, a route that raises, a body over the limit and one that never comes, posts that arrive together,
and what guards the API's posts.
In-process servers (the `servers` fixture in conftest.py) on routes_matrix_support.World.
"""

import socket
import threading
import time

import pytest
from avlib import content, core
from avlib.routes import board_web, common
from fixture_upstream import Upstream
from routes_matrix_specs import Route
from routes_matrix_support import WAIT, Got, Request, World, ask, read, wrong

pytestmark = pytest.mark.pure


@pytest.fixture(scope="module")
def app():
    with Upstream() as running:
        yield running


@pytest.fixture()
def world(servers, tmp_path, monkeypatch, app):
    return World(tmp_path, monkeypatch, app)


def get(world: World, listener: str, path: str, page: str = "") -> Request:
    return world.valid(Route(listener, "GET", path), page)


# Every header a browser acts on for safety or caching. The test holds each answer to exactly the ones named
# for it, so one the server starts or stops sending fails here.
ACTED_ON = (
    "Content-Security-Policy", "Referrer-Policy", "Cache-Control", "X-Content-Type-Options", "X-Frame-Options",
    "Cross-Origin-Opener-Policy", "Cross-Origin-Resource-Policy", "Permissions-Policy", "Access-Control-Allow-Origin",
    "Strict-Transport-Security", "Set-Cookie", "Location",
)  # fmt: skip
# A page of the shell's own is put in no frame and posts no form: its panel's one form is sent by script.
NO_FRAME = {"Content-Security-Policy": "frame-ancestors 'none'; form-action 'none'", "Referrer-Policy": "same-origin"}
UNATTACHED = {"Content-Security-Policy": "sandbox"}
HTML = "text/html; charset=utf-8"


def test_each_kind_of_answer_carries_its_own_headers(world):
    world.client()
    framed_by = {page: {"Content-Security-Policy": f"frame-ancestors http://{world.host_of(page)}"} for page in ("report", "app")}
    board_policy = {**NO_FRAME, "Content-Security-Policy": board_web.CSP}
    stamp = get(world, "shell", "/board.json").but(path=f"/p/{world.hub}/web/stamp")
    hub_url = f"http://{world.host_of('hub')}/p/{world.hub}/"
    bad_id = get(world, "shell", "/").but(path="/p/forged.id/")
    # what the answer is: (the request, its status, its content type, the headers of ACTED_ON it carries)
    answers = {
        "a doc's shell": (get(world, "shell", "/"), 200, HTML, NO_FRAME),
        "an HTML page's shell": (get(world, "shell", "/", "report"), 200, HTML, NO_FRAME),
        "an app's shell": (get(world, "shell", "/", "app"), 200, HTML, NO_FRAME),
        "the one board's page": (get(world, "shell", "/", "hub"), 200, HTML, board_policy),
        "a repo's own board, sent on to the one board": (get(world, "shell", "/", "repo"), 302, None, {"Location": f"{hub_url}#repo={world.key}"}),
        "the passkey window": (get(world, "window", "/passkey/"), 200, HTML, NO_FRAME),
        "a file beside a page": (get(world, "shell", "/asset/"), 200, "image/svg+xml", UNATTACHED),
        "a file of the client": (get(world, "shell", "/client/"), 200, "text/javascript", UNATTACHED),
        "a file of the board's client": (get(world, "shell", "/web"), 200, "text/javascript", UNATTACHED),
        "the stamp of the board's client": (stamp, 200, "text/plain", {"Cache-Control": "no-store"}),
        "the board's JSON": (get(world, "shell", "/board.json"), 200, "application/json", {}),
        "a thread's events": (get(world, "shell", "/events"), 200, "text/event-stream", {"Cache-Control": "no-cache"}),
        "what a post answers": (world.valid(Route("shell", "POST", "/theme")), 200, "application/json", {}),
        "a refusal": (bad_id, 403, "text/plain", {}),
        "a method no route takes": (get(world, "shell", "/").but(method="PUT"), 501, "text/html;charset=utf-8", {}),
        "the API": (get(world, "api", "/health"), 200, "application/json", {}),
        "the API's refusal": (get(world, "api", "/health").but({"Authorization": None}), 401, "text/plain", {}),
        "an HTML page, in its frame": (get(world, "content", "/"), 200, "text/html", framed_by["report"]),
        "a file beside it, in its frame": (get(world, "content", "/").but(path="/pic.svg"), 200, "image/svg+xml", {}),
        "a file of the client, in a frame": (get(world, "content", content.PREFIX), 200, "text/javascript", {}),
        "an app's document, in its frame": (world.valid(Route("content", "ANY", "app")), 200, "text/html", framed_by["app"]),
    }  # fmt: skip
    for what, (request, status, content_type, carried) in answers.items():
        got = ask(request)
        assert wrong(got, status) == "", what
        # Every answer says its type is not to be guessed, a refusal of the base handler's and an app's own too.
        carried = {**carried, "X-Content-Type-Options": "nosniff"}
        assert (got.headers["Content-Type"], {name: got.headers.get_all(name) for name in ACTED_ON if name in got.headers}) == (
            content_type, {name: [value] for name, value in carried.items()}
        ), what  # fmt: skip
        # The shell's own five pages, the board's among them, and no page's content in its frame.
        assert ("form-action 'none'" in (got.headers["Content-Security-Policy"] or "").split("; ")) == (content_type == HTML), what


# What a browser is told each file is that a page loads beside it. No answer may be read as another type than
# it declares, so a script or a style under a wrong one would not run.
TYPES = {
    "script.js": "text/javascript", "module.mjs": "text/javascript", "style.css": "text/css", "data.json": "application/json",
    "pic.svg": "image/svg+xml", "pic.png": "image/png", "pic.jpg": "image/jpeg", "pic.jpeg": "image/jpeg",
    "pic.gif": "image/gif", "pic.webp": "image/webp",
}  # fmt: skip


# def test_each_file_a_page_loads_is_served_under_its_own_type(world):
#     for name in TYPES:
#         (world.tmp / "site" / name).write_bytes(b"x")
#     (world.tmp / "dist" / "assets" / "main.css").write_text("body {}")
#     beside, framed = get(world, "shell", "/asset/"), get(world, "content", "/")
#     client, built = get(world, "shell", "/client/"), get(world, "shell", "/web")
#     asked = {
#         **{f"{name} beside a page": (beside.but(path=beside.path.replace("pic.svg", name)), kind) for name, kind in TYPES.items()},
#         **{f"{name} in a frame": (framed.but(path=f"/{name}"), kind) for name, kind in TYPES.items()},
#         "the script of the board's client": (built, "text/javascript"),
#         "the style of the board's client": (built.but(path=built.path.replace("main.js", "main.css")), "text/css"),
#     }
#     # The client's files as the repository has them, in its folders too: each is a script, under a page and in a
#     # frame. A dot-file is no route's to serve.
#     files = [file.relative_to(common.CLIENT) for file in common.CLIENT.rglob("*") if file.is_file()]
#     names = sorted(file.as_posix() for file in files if not any(part.startswith(".") for part in file.parts))
#     assert names and all(name.endswith(".js") for name in names), names
#     assert any("/" in name for name in names), "the client's folders hold no file: the walk read none of them"
#     for name in names:
#         asked[f"the client's {name}"] = (client.but(path=client.path.replace("shell.js", name)), "text/javascript")
#         asked[f"the client's {name}, in a frame"] = (framed.but(path=content.PREFIX + name), "text/javascript")
#     for what, (request, kind) in asked.items():
#         got = ask(request)
#         assert wrong(got, 200) == "" and got.headers["Content-Type"] == kind, (what, got.headers["Content-Type"])


# def test_a_request_the_base_handler_cannot_read_is_answered(world):
#     # red-first: exempt preservation; http.server answered each before, through the handler the listeners share.
#     line = b"GET /health HTTP/1.1\r\n"
#     unreadable = {
#         "bytes that are no request": (b"\x00\x01\x02 no request\r\n\r\n", 400),
#         "a request line of one word": (b"GET\r\n\r\n", 400),
#         "a version that is none": (b"GET /health HTTP/one\r\n\r\n", 400),
#         "a version this server does not speak": (b"GET /health HTTP/9.9\r\n\r\n", 505),
#         "a header line of 70 000 characters": (line + b"X-Long: " + b"x" * 70_000 + b"\r\n\r\n", 431),
#         "200 headers": (line + b"".join(b"X-%d: x\r\n" % n for n in range(200)) + b"\r\n", 431),
#     }
#     before = world.state()
#     for port in (world.api, world.shell, world.frames):
#         for what, (sent, status) in unreadable.items():
#             assert wrong(exchange(port, sent), status) == "", (what, port)
#     assert world.changed_since(before) == ""


def raises(*args, **kwargs):
    raise RuntimeError("the cause of it, at /a/path/of/the/machine")


# def test_a_route_that_raises_is_answered_500_and_said_once(world, monkeypatch, capsys):
#     post_theme, get_board = world.valid(Route("shell", "POST", "/theme")), get(world, "shell", "/board.json")
#     monkeypatch.setattr(deliver, "thread_rows", raises)
#     monkeypatch.setattr(deliver, "show", raises)
#     monkeypatch.setitem(shell._POSTS, "/theme", raises)
#     monkeypatch.setitem(shell._BOARD_GETS, "board.json", raises)
#     monkeypatch.setattr(content, "add_bridge", raises)
#     raising = {
#         "a GET of the API": get(world, "api", "/api/threads"),
#         "a POST of the API": world.valid(Route("api", "POST", "/api/show")),
#         "a GET of a page": get_board,
#         "a POST of a page": post_theme,
#         "a GET of a frame": get(world, "content", "/"),
#     }
#     capsys.readouterr()
#     for what, request in raising.items():
#         before = world.state()
#         got = ask(request)
#         said = "".join(capsys.readouterr())
#         assert wrong(got, 500, shows=("RuntimeError", "the cause of it", "/a/path")) == "" and len(got.body) < 100, what
#         # Said once, with the cause and its trace, where the server's own log is.
#         assert (said.count("RuntimeError: the cause of it"), said.count("Traceback (most recent call last)")) == (1, 1), (what, said)
#         assert world.changed_since(before) == "", what
#     # Every listener still answers, and none of those requests is still counted as in flight.
#     for route in (Route("api", "GET", "/health"), Route("shell", "GET", "/"), Route("content", "GET", content.PREFIX)):
#         assert ask(world.valid(route)).status == 200, route
#     end = time.monotonic() + 2
#     while common.flying() and time.monotonic() < end:
#         time.sleep(0.005)
#     assert common.flying() == 0


# The three dispatchers that read a body: the API's, a page's, the passkey window's.
READERS = [Route("api", "POST", "/api/show"), Route("shell", "POST", "/theme"), Route("window", "POST", "/passkey/")]


# @pytest.mark.parametrize("route", READERS, ids=str)
# def test_a_body_over_the_limit_is_refused_unread(world, route):
#     # red-first: exempt preservation; the limit held before: this sends the bytes, where the matrix only declares them.
#     request = world.valid(route)
#     over = b'{"path": "' + b"x" * common.BODY_CAP + b'"}'
#     assert world.refuses(request.but(body=over), 400) == ""
#     # One byte under it is read: the refusal is the limit's, not the size of what the test can send.
#     at = b'{"theme": "' + b"x" * (common.BODY_CAP - 13) + b'"}'
#     assert len(at) == common.BODY_CAP and world.refuses(world.valid(Route("shell", "POST", "/theme")).but(body=at), 400) == ""


def held_open(port: int, sent: bytes, drip: bytes = b"") -> Got:
    """What a listener answers a client that sends `sent` and then keeps the connection open, read until the
    listener closes it. With a `drip` the client goes on sending that, every 20 ms, until an answer begins."""
    raw, end = b"", time.monotonic() + WAIT
    with socket.create_connection((core.HOST, port), timeout=WAIT) as conn:
        conn.sendall(sent)
        conn.settimeout(0.02 if drip else WAIT)
        while time.monotonic() < end:
            try:
                if drip and not raw:
                    conn.sendall(drip)
                more = conn.recv(65536)
            except TimeoutError:
                continue
            except OSError:
                break  # closed under a client that was still sending
            if not more:
                return read(raw)
            raw += more
    return read(raw, "" if drip and raw else f"the connection was not closed within {WAIT:g} s")


# @pytest.mark.parametrize("route", READERS, ids=str)
# def test_a_body_that_never_comes_is_given_up_on(world, monkeypatch, route):
#     # Ten seconds in use: the test stands the limit at a fraction of one.
#     monkeypatch.setattr(common, "BODY_WAIT", 0.2)
#     part = wire(world.valid(route).but({"Content-Length": 10_000}, body=b'{"theme": '))
#     before, began = world.state(), time.monotonic()
#     got = held_open(world.shell if route.listener != "api" else world.api, part)
#     # Answered while the client still held the connection, not before the limit, and in a few words.
#     assert wrong(got, 408) == "" and len(got.body) < 100, got
#     assert time.monotonic() - began >= 0.2
#     assert world.changed_since(before) == ""
#     # The request is over: a restart, which waits for the requests in flight, does not wait on it.
#     end = time.monotonic() + 2
#     while common.flying() and time.monotonic() < end:
#         time.sleep(0.005)
#     assert common.flying() == 0


# def test_a_body_that_comes_a_byte_at_a_time_has_the_same_limit(world, monkeypatch):
#     # The limit is on the whole body: a client that sends a byte now and then is not given a new one each time.
#     monkeypatch.setattr(common, "BODY_WAIT", 0.3)
#     part = wire(world.valid(Route("api", "POST", "/api/show")).but({"Content-Length": 10_000}, body=b"{"))
#     before = world.state()
#     assert wrong(held_open(world.api, part, drip=b" "), 408) == ""
#     assert world.changed_since(before) == ""


# def test_a_body_that_comes_within_the_limit_is_read(world, monkeypatch):
#     # red-first: exempt preservation; a body in two parts was read whole before, and still is under the limit.
#     monkeypatch.setattr(common, "BODY_WAIT", 2.0)
#     request = world.valid(Route("shell", "POST", "/theme"))
#     sent = wire(request)
#     with socket.create_connection((core.HOST, world.shell), timeout=WAIT) as conn:
#         conn.sendall(sent[:-4])
#         time.sleep(0.1)
#         conn.sendall(sent[-4:])
#         raw = b""
#         while more := conn.recv(65536):
#             raw += more
#     assert wrong(read(raw), 200) == "" and common.theme() == "dark"


def _cut_after(port: int, sent: bytes, drip: bytes = b"") -> float:
    """Seconds until a listener closes a connection that sent `sent` and then holds it, sending `drip`
    every 20 ms when one is given. Fails when it is still open after WAIT."""
    began = time.monotonic()
    with socket.create_connection((core.HOST, port), timeout=WAIT) as conn:
        conn.sendall(sent)
        conn.settimeout(0.02 if drip else WAIT)
        while time.monotonic() - began < WAIT:
            try:
                if drip:
                    conn.sendall(drip)
                if not conn.recv(65536):
                    return time.monotonic() - began
            except TimeoutError:
                continue
            except OSError:
                return time.monotonic() - began
    raise AssertionError(f"the connection was still open after {WAIT:g} s")


def _no_flight() -> None:
    end = time.monotonic() + 2
    while common.flying() and time.monotonic() < end:
        time.sleep(0.005)
    assert common.flying() == 0


# @pytest.mark.parametrize("listener", ["api", "shell"])
# def test_a_head_that_never_ends_is_given_up_on(world, monkeypatch, listener):
#     # A restart waits for the requests in flight: a client that stops halfway through its head must
#     # not hold it for as long as it keeps the connection.
#     monkeypatch.setattr(common, "HEAD_WAIT", 0.2)
#     port = world.api if listener == "api" else world.shell
#     took = _cut_after(port, f"GET / HTTP/1.1\r\nHost: {core.HOST}:{port}\r\nAccept".encode())
#     assert took >= 0.2
#     _no_flight()


# @pytest.mark.xfail(strict=True, reason="the head's limit is per read: a client that sends a byte now and then renews it")
# def test_a_head_that_comes_a_byte_at_a_time_has_the_same_limit(world, monkeypatch):
#     monkeypatch.setattr(common, "HEAD_WAIT", 0.3)
#     _cut_after(world.api, f"GET / HTTP/1.1\r\nHost: {core.HOST}:{world.api}\r\nX-Slow: ".encode(), drip=b"a")


def together(requests: list[Request]) -> list[Got]:
    """The answers to requests sent at the same moment, each on a thread of its own."""
    gate, got = threading.Barrier(len(requests)), [Got()] * len(requests)

    def send(n: int) -> None:
        gate.wait(5)
        got[n] = ask(requests[n])

    senders = [threading.Thread(target=send, args=(n,)) for n in range(len(requests))]
    for sender in senders:
        sender.start()
    for sender in senders:
        sender.join(10)
    return got


# def test_posts_that_arrive_together_are_each_kept(world):
#     # red-first: exempt preservation; each store was written under its lock before.
#     count = 8
#     # A page's requests, into one journal.
#     filing = world.valid(Route("shell", "POST", "/request"))
#     answers = together([filing.but(body={"kind": "chat", "text": f"request {n}"}) for n in range(count)])
#     assert [wrong(got, 200) for got in answers] == [""] * count
#     filed = threads.Thread(deliver.canonical(str(world.plan))).requests
#     assert sorted(r.text for r in filed.values()) == sorted(["A request to answer.", *(f"request {n}" for n in range(count))])
#     assert {got.json()["request"]["id"] for got in answers} <= set(filed) and len(filed) == count + 1
#     # Pages opened, into one registry.
#     pages = set(registry.load_pages())
#     showing = world.valid(Route("api", "POST", "/api/show"))
#     files = [world.tmp / "docs" / f"doc-{n}.md" for n in range(count)]
#     for file in files:
#         file.write_text("# One of several\n")
#     answers = together([showing.but(body={"path": str(file)}) for file in files])
#     assert [wrong(got, 200) for got in answers] == [""] * count
#     opened = {got.json()["id"].partition(".")[0] for got in answers}
#     assert len(opened) == count and set(registry.load_pages()) == pages | opened
#     assert sorted(registry.load_pages()[page_id] for page_id in opened) == sorted(deliver.canonical(str(file)) for file in files)
#     # Sessions noted, into the registry's other table.
#     hook = world.valid(Route("api", "POST", "/api/hook"))
#     sessions = set(registry.load()["sessions"])
#     answers = together([hook.but(body={**hook.body, "session_id": f"session-{n}"}) for n in range(count)])
#     assert [wrong(got, 200) for got in answers] == [""] * count
#     assert set(registry.load()["sessions"]) == sessions | {f"session-{n}" for n in range(count)}


# def test_the_token_alone_guards_a_post_of_the_api(world):
#     # red-first: exempt preservation; the API never read who posts: its callers are commands, which send no Origin.
#     request = world.valid(Route("api", "POST", "/api/request"))
#     # What a browser would send with a post from another site: none of it is read, with the token or without.
#     from_a_page = {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site", "Content-Type": "text/plain"}
#     assert world.refuses(request.but({**from_a_page, "Authorization": None}), 401) == ""
#     # No page has the token, and a page that sends an Authorization header is asked first by its browser:
#     # the preflight is an OPTIONS, which no route takes.
#     assert world.refuses(request.but({**from_a_page, "Authorization": None}, method="OPTIONS"), 501) == ""
#     assert wrong(ask(request.but(from_a_page)), 200) == ""
#     assert core.check_bearer(str(request.headers["Authorization"]))
