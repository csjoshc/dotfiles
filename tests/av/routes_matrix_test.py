"""Every route of the av server against its guards, one route at a time. The routes are read from the
server's own tables and dispatchers (routes_matrix_specs.routes), so a route added to them is asked here too,
and one the matrix has no Spec for fails by name.

For each route: one valid request, then every request it must refuse: without its credential (the bearer
token, the signed page id, the passkey challenge, the page's hostname), under another host, by another
method, with a URL too long, from another origin, with a body that is no JSON object of its length or that
lacks or mistypes a field, with a query that names nothing, on a page of another kind, for a path that leaves
its directory. Each refusal is an answer (a status, no dropped connection, no traceback, no path of the
machine) and changes nothing: no file, no tracker call, no agent, no git or gh call, no event.

In-process servers (the `servers` fixture in conftest.py) on a page of every kind
(routes_matrix_support.World); what the listeners share is in routes_middleware_test.py.
"""

import json
import urllib.parse

import pytest
from act_support import owners_passkey
from avlib import content, core, passkey
from avlib.routes import common
from fixture_upstream import Upstream
from routes_matrix_specs import SPECS, Route, _named, _table, dispatchers, fields_read, routes, spec_of
from routes_matrix_support import Request, World, ask, wrong

pytestmark = pytest.mark.pure

ROUTES = routes()
POSTS = [route for route in ROUTES if route.method == "POST"]
# The routes a file's name follows: a page's assets, the client's files, the board's built client.
FILES = [r for r in ROUTES if (r.path.endswith("/") or r.path == "/web") and r.listener != "window" and r != Route("shell", "GET", "/")]
# Methods no route takes. The base handler answers each 501, with av's marker.
NO_METHOD = ("HEAD", "PUT", "DELETE", "OPTIONS", "PATCH", "TRACE")
# Body fields the matrix does not ask: each is read under conditions another test file sets up.
NOT_ASKED = {"copy": "clipboard confirmation needs a live session (tests/av/board_ui/board_ui_actions_test.py)",
             "request": "an Allow or a Deny answers an agent that waits on a permission (tests/av/act/)",
             "confirm": "an override_blocker confirms the blocker pid its refusal named (tests/av/act/resume_refusal_test.py)"}

Case = tuple[str, Request, tuple[int, ...]]


def _fields() -> list:
    """(route, field, the set of optional fields it is of or None): every field of every body, each a case.
    The passkey window's answer has none of its own: the post that waits on it checks what it holds."""
    found = []
    for route in POSTS:
        spec = spec_of(route)
        named: list[tuple[str, int | None]] = [(name, None) for name in spec.body or {}] if route.listener != "window" else []
        named += [(name, i) for i, group in enumerate(spec.also) for name, value in group.items() if value is not None]
        found += [pytest.param(route, name, group, id=f"{route}: {name}") for name, group in named]
    return found


@pytest.fixture(scope="module")
def app():
    with Upstream() as running:
        yield running


@pytest.fixture()
def world(servers, tmp_path, monkeypatch, app):
    return World(tmp_path, monkeypatch, app)


def each(listed):
    return pytest.mark.parametrize("route", listed, ids=str)


def refused(world: World, cases: list[Case]) -> bool:
    """Whether every case was refused as it must be; the assertion names each that was not, with why."""
    assert cases
    failures = world.refuses_each(cases)
    assert not failures, "\n".join(["not refused as it must be:", *failures])
    return True


def test_every_route_the_server_dispatches_is_in_the_matrix():
    # red-first: exempt preservation; the routes are the ones the server dispatched before: this holds the matrix to them.
    # A method a listener starts to take is a dispatcher the matrix does not read yet.
    assert dispatchers() == {"api": {"do_GET", "do_POST"}, "shell": {"do_GET", "do_POST"}, "content": {"do_GET"}}
    named = {str(route) for route in ROUTES}
    assert sorted(named - set(SPECS)) == [], "routes the matrix has no Spec for (routes_matrix_specs.SPECS)"
    assert sorted(set(SPECS) - named) == [], "Specs of routes the server no longer dispatches"
    # A field a route starts to read is one the matrix does not mistype yet.
    asked = {name for spec in SPECS.values() for fields in (spec.body or {}, *spec.also) for name in fields}
    assert sorted(fields_read() - asked - set(NOT_ASKED)) == [], "body fields no Spec holds"
    assert len(named) == len(ROUTES) and {route.listener for route in ROUTES} == {"api", "shell", "window", "content"}


def _suffixed(rest: str) -> str:
    """A dispatcher that matches its routes each way one can: the matrix must name all four."""
    if rest == "/equal" or rest in ("/among",):
        return "named"
    if rest.startswith("/prefix/"):
        return "a file"
    if rest.endswith("/suffix"):
        return "a suffix"
    return "not found"


def test_the_matrix_reads_a_route_matched_by_its_end():
    # A route matched by `endswith` was answered and the matrix stayed green: it must be named too.
    assert _named(_suffixed, "rest") == ["/among", "/equal", "/prefix/", "/suffix"]



def _tabled(path: str) -> str:
    calls = {"/one": str, "/two": str}
    return "a call" if path in calls else "not found"


def test_the_matrix_reads_a_route_looked_up_in_a_table():
    # The API's posts moved into a table its dispatcher looks the path up in, and three left the matrix unseen.
    assert _table(_tabled, "calls") == ["/one", "/two"]



@each(ROUTES)
def test_a_valid_request_is_answered(world, route):
    # red-first: exempt preservation; each route answers its valid request as before: the refusals below are of a route that is reachable.
    request = world.valid(route)
    before = world.state()
    got = ask(request)
    assert wrong(got, 200) == ""
    changed = world.changed_since(before)
    assert bool(changed) == spec_of(route).writes, changed or "nothing changed, so a refusal that changes nothing proves nothing"
    if isinstance(request.body, dict) and got.headers.get_content_type() == "application/json":
        # A route that answers in words did what was asked.
        assert got.json().get("done", True) is True and got.json().get("ok", True) is True, got.body



def forged(signed: str, other: str) -> dict[str, str]:
    """What is put where a page's signed id goes, and is not one."""
    page_id, _, signature = signed.rpartition(".")
    return {
        "the page id alone": page_id,
        "no signature": f"{page_id}.",
        "a signature of zeros": f"{page_id}.{'0' * len(signature)}",
        "the signature cut short": f"{page_id}.{signature[:-1]}",
        "the signature and more": f"{signed}0",
        "another page id under the signature": f"{page_id}x.{signature}",
        "the signature of another page": f"{page_id}.{other.rpartition('.')[2]}",
        "a signature that is not ASCII": f"{page_id}.{'é' * len(signature)}",
        "a very long id": f"{'a' * 20_000}.{signature}",
        "no id": "",
    }


def without_credential(world: World, route: Route, request: Request) -> list[Case]:
    token = core.token()
    if route.listener == "api":
        bearers = {
            "no Authorization": None,
            "another token": f"Bearer {'0' * len(token)}",
            "the token cut short": f"Bearer {token[:-1]}",
            "the token and more": f"Bearer {token}0",
            "an empty bearer": "Bearer ",
            "the token under another scheme": f"Basic {token}",
            "the scheme in lower case": f"bearer {token}",
            "the token alone": token,
            "a token that is not ASCII": f"Bearer {'é' * len(token)}",
        }
        return [(what, request.but({"Authorization": value}), (401,)) for what, value in bearers.items()]
    if route.listener == "window":
        answered = world.challenge()
        assert passkey.deliver(answered, {"error": "NotAllowedError"}) == ""
        tickets = {"a challenge no one issued": "nope", "no challenge": "", "one answered already": answered,
                   "one with a slash in it": f"{world.challenge()}/x", "one that is not ASCII": "é" * 43}
        status = 404 if route.method == "GET" else 400
        return [(what, request.but(path=f"{route.path}{ticket}"), (status, 404)) for what, ticket in tickets.items()]
    if route.listener == "content":
        hosts = {"a page id no page has": f"{'0' * 24}.localhost:{world.frames}", "the id of a doc, which no frame shows": world.frame_of("doc")}
        return [(what, request.but({"Host": host}), (403,)) for what, host in hosts.items()]
    page = spec_of(route).page
    signed = getattr(world, page)
    cases: list[Case] = []
    # Under the page's own host, and under 127.0.0.1, where an id that names no page is looked for.
    for host in {world.host_of(page), world.host_of("doc")}:
        at = {"Host": host, "Origin": f"http://{host}"}
        for what, bad in forged(signed, world.report if page != "report" else world.doc).items():
            cases.append((f"{what}, under {host}", request.but(at, path=request.path.replace(signed, bad, 1)), (403,)))
        # No /p/<id> in front: the route's own name is no route of the listener. And an id the server signed
        # itself, of a page it no longer has: no page is found for it.
        not_found = 404 if host == world.host_of("doc") else 403
        cases.append((f"the route alone, under {host}", request.but(at, path=request.path.split(signed, 1)[1] or "/"), (not_found,)))
        gone = request.path.replace(signed, core.sign("0" * 24), 1)
        cases.append((f"the signed id of a page that is gone, under {host}", request.but(at, path=gone), (not_found,)))
    return cases


@each(ROUTES)
def test_no_route_answers_without_its_credential(world, route):
    assert refused(world, without_credential(world, route, world.valid(route)))



def under_another_host(world: World, route: Route, request: Request, page: str = "") -> list[Case]:
    own = str(request.headers["Host"])
    name, _, port = own.partition(":")
    hosts: dict[str, str | None] = {
        "another site": "evil.example",
        "another site on this port": f"evil.example:{port}",
        "its own name with no port": name,
        "its own name on another of av's ports": f"{name}:{world.api if int(port) != world.api else world.shell}",
        "no Host": None,
    }
    if route.listener in ("api", "content"):
        if route.listener == "api":
            hosts["localhost, which is not the address the listener is bound to by name"] = f"localhost:{port}"
        else:
            hosts["127.0.0.1, where no page's content is"] = f"{core.HOST}:{port}"
        return [(what, request.but({"Host": host}), (403,)) for what, host in hosts.items()]
    if route.listener == "window":
        # Under 127.0.0.1 the window's path names no page: not found, as any path that is no /p/<id> is.
        hosts |= {"a page's own hostname": world.host_of("report"), "127.0.0.1": world.host_of("doc")}
        return [(what, _as_if_from(request, host), (403, 404)) for what, host in hosts.items()]
    page = page or spec_of(route).page
    hosts["another page's hostname"] = world.host_of("app" if page == "report" else "report")
    if world.host_of(page) == world.host_of("doc"):
        hosts["the doc's own id as a hostname"] = f"{getattr(world, page).partition('.')[0]}.localhost:{port}"
    else:
        hosts["127.0.0.1, where a page was before it had a hostname"] = world.host_of("doc")
    cases = [(what, _as_if_from(request, host), (403,)) for what, host in hosts.items()]
    # Under localhost the listener answers the passkey window alone.
    return [*cases, ("localhost, the passkey window's host", _as_if_from(request, f"{passkey.RP_ID}:{port}"), (404,))]


def _as_if_from(request: Request, host: str | None) -> Request:
    """The request under another host, with the Origin a page served there would send: the host alone refuses it."""
    return request.but({"Host": host, "Origin": f"http://{host}" if "Origin" in request.headers and host else None})


@each(ROUTES)
def test_no_route_answers_under_another_host(world, route):
    # red-first: exempt preservation; each listener answered under its own host alone before.
    request = world.valid(route)
    if route == Route("shell", "GET", "/"):
        # The one route with another answer under 127.0.0.1: an HTML page's old address is sent on to its hostname.
        request = world.valid(route, "report")
        moved = ask(request.but({"Host": world.host_of("doc")}))
        assert (moved.status, moved.headers["Location"], moved.body) == (302, f"http://{world.host_of('report')}{request.path}", b"")
        assert refused(world, [case for case in under_another_host(world, route, request, "report") if not case[0].startswith("127.0.0.1")])
        return
    assert refused(world, under_another_host(world, route, request))



@each(ROUTES)
def test_no_route_answers_another_method_or_a_url_too_long(world, route):
    # red-first: exempt preservation; the base handler answered 501 and 414 before, and a route's name under the other method 404.
    request = world.valid(route)
    padded = request.path + ("&" if "?" in request.path else "?") + "x=" + "x" * 70_000
    cases: list[Case] = [("a URL of 70 000 characters", request.but(path=padded), (414,))]
    # An app page takes every method: each goes on to the app.
    cases += [(method, request.but(method=method), (501,)) for method in NO_METHOD if route.method != "ANY"]
    if route.method == "POST" and route.listener != "window":
        cases.append(("GET", request.but(method="GET", body=b""), (404,)))
    elif route.method == "GET" and route.listener != "window":
        # Posted as the page's own shell or the command posts: the route's name is what the listener does not have.
        cases.append(("POST", request.but(method="POST", body={}), (501 if route.listener == "content" else 404,)))
    assert refused(world, cases)



def not_from_the_shell(world: World, request: Request) -> dict[str, dict[str, object]]:
    """The headers of a post that is not the page's own shell's: each one alone refuses it."""
    host = str(request.headers["Host"])
    name = host.partition(":")[0]
    return {
        "no Origin": {"Origin": None},
        "a null origin": {"Origin": "null"},
        "the origin of another site": {"Origin": "http://evil.example"},
        "the origin of another page's shell": {"Origin": f"http://{world.host_of('app')}"},
        "its host with no port": {"Origin": f"http://{name}"},
        "its host on the content port, where its frame is": {"Origin": f"http://{name}:{world.frames}"},
        "its host on the API port": {"Origin": f"http://{name}:{world.api}"},
        "its host under https": {"Origin": f"https://{host}"},
        "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
        "a same-site post, as the page's frame makes": {"Sec-Fetch-Site": "same-site"},
        "a cross-site post": {"Sec-Fetch-Site": "cross-site"},
        "a post no page made": {"Sec-Fetch-Site": "none"},
        "plain text": {"Content-Type": "text/plain"},
        "a form's fields": {"Content-Type": "application/x-www-form-urlencoded"},
        "a form's parts": {"Content-Type": "multipart/form-data; boundary=x"},
        "no content type": {"Content-Type": None},
    }


@each([route for route in POSTS if route.listener != "api"])
def test_a_post_that_is_not_its_pages_own_is_refused(world, route):
    # red-first: exempt preservation; every post of a page was taken from its own shell alone before.
    request = world.valid(route)
    cases: list[Case] = [(what, request.but(headers), (403,)) for what, headers in not_from_the_shell(world, request).items()]
    assert refused(world, cases)



def test_a_post_from_another_origin_never_reaches_an_app(world):
    # red-first: exempt preservation; transport_test.py holds the whole rule, this is its row of the matrix.
    request = world.valid(Route("content", "ANY", "app")).but(method="POST", body=b"x=1")
    origins = {
        "another site": "http://evil.example",
        "the page's shell": f"http://{world.host_of('app')}",
        "another page's frame": f"http://{world.frame_of('report')}",
        "a null origin": "null",
    }
    assert refused(world, [(what, request.but({"Origin": origin}), (403,)) for what, origin in origins.items()])



def malformed(request: Request, needs: bool) -> list[Case]:
    """Bodies that are no JSON object, lengths that are not the body's, and, for a route that `needs` a
    field, no body at all: it reads as an empty object."""
    whole = json.dumps(request.body).encode()
    bodies = {
        "text that is not JSON": b"not json",
        "a JSON list": b"[1]",
        "a JSON string": b'"x"',
        "a JSON number": b"5",
        "JSON null": b"null",
        "an object cut short": whole[:-1],
        "bytes that are not UTF-8": b'{"x": "\xff"}',
    }
    bodies |= {"no body": b"", "an empty object": b"{}"} if needs else {}
    cases: list[Case] = [(what, request.but(body=body), (400,)) for what, body in bodies.items()]
    lengths = {
        "a length over the limit": common.BODY_CAP + 1,
        "a length that is no number": "many",
        "a negative length": -1,
        "a length shorter than the body": len(whole) - 1,
    }
    cases += [(what, request.but({"Content-Length": length}, body=whole), (400,)) for what, length in lengths.items()]
    if needs:
        # No length at all: the body is not read, and the route is asked with none.
        chunks = b"%x\r\n%s\r\n0\r\n\r\n" % (len(whole), whole)
        cases.append(("a body in chunks", request.but({"Content-Length": None, "Transfer-Encoding": "chunked"}, body=chunks), (400,)))
    # The connection ends where the body does: what came is not the body the length declared.
    return [*cases, ("a length longer than the body", request.but({"Content-Length": len(whole) + 9}, body=whole, cut=True), (400,))]


@each(POSTS)
def test_a_body_that_is_no_json_object_of_its_length_is_refused(world, route):
    spec = spec_of(route)
    assert refused(world, malformed(world.valid(route), bool(set(spec.body or {}) - set(spec.free))))



def said_no(world: World, request: Request) -> str:
    """Why a request the route answers in words was not refused, or "": 200, `done` or `ok` false, nothing changed."""
    before = world.state()
    got = ask(request)
    if got.status == 400:
        return wrong(got, 400) or world.changed_since(before)
    told = got.json() if got.status == 200 and not wrong(got, 200) else {}
    if told.get("done", told.get("ok")) is not False:
        return f"answered {got.status or 'nothing'} {got.why or got.body[:200]!r}, not a refusal in words"
    return world.changed_since(before)


def mistyped(valid: object) -> dict[str, object]:
    """What a field is given in place of its value: each of another JSON type than the field's own, and for a
    list one whose items are of another."""
    values = {"a number": 7, "a list": ["x"], "an object": {"x": 1}, "text": "x", "null": None}
    found: dict[str, object] = {what: value for what, value in values.items() if type(value) is not type(valid)}
    return found | ({"a list of lists": [["x"]]} if isinstance(valid, list) else {})


def with_also(world: World, body: dict, also: dict) -> dict:
    """A valid body with a set of its optional fields: one given as None there is left out of the body."""
    return {name: value for name, value in {**body, **world.body_of(also)}.items() if value is not None}


# Fields that name something the server holds: a value that names nothing is refused too.
NAMES = ("bead", "repo", "project", "ticket", "verb", "kind", "phase", "harness", "theme", "ids")


@pytest.mark.parametrize(("route", "name", "group"), _fields())
def test_a_body_without_a_field_or_with_one_mistyped_is_refused(world, route, name, group):
    spec = spec_of(route)
    request = world.valid(route)
    assert isinstance(request.body, dict)
    whole = with_also(world, request.body, spec.also[group]) if group is not None else request.body
    bodies = {what: {**whole, name: value} for what, value in mistyped(whole[name]).items()}
    if name in NAMES:
        bodies["a name of nothing"] = {**whole, name: ["nope-9"] if isinstance(whole[name], list) else "nope-9"}
    if name in spec.free or group is not None:
        del bodies["null"]  # the route takes a body without it, and null says the same
    else:
        bodies["no such field"] = {k: v for k, v in whole.items() if k != name}
    if name not in spec.said:
        assert refused(world, [(f"{name} as {what}", request.but(body=body), (400,)) for what, body in bodies.items()])
        return
    failures = [f"{name} as {what}: {why}" for what, body in bodies.items() if (why := said_no(world, request.but(body=body)))]
    assert not failures, "\n".join(["not refused as it must be:", *failures])



ALSO = [pytest.param(route, i, id=f"{route}: {', '.join(group)}") for route in POSTS for i, group in enumerate(spec_of(route).also)]


@pytest.mark.parametrize(("route", "group"), ALSO)
def test_a_valid_request_with_its_optional_fields_is_answered(world, route, group):
    # red-first: exempt preservation; each set of optional fields was taken before: a mistyped one above is refused for its type alone.
    spec = spec_of(route)
    request = world.valid(route)
    assert isinstance(request.body, dict)
    got = ask(request.but(body=with_also(world, request.body, spec.also[group])))
    assert wrong(got, 200) == "" and got.json().get("done", True) is True, got.body



@each([route for route in ROUTES if spec_of(route).others])
def test_a_page_of_another_kind_does_not_have_the_route(world, route):
    # red-first: exempt preservation; a board's routes were its own before.
    request = world.valid(route)  # made first: what it sets up is there before any page is asked
    others = spec_of(route).others
    cases: list[Case] = [(f"on {page}", world.valid(route, page).but(body=request.body), (status,)) for page, status in others.items()]
    assert refused(world, cases)



@each([route for route in ROUTES if spec_of(route).query])
def test_a_query_that_names_nothing_reads_nothing(world, route):
    # red-first: exempt preservation; each read answered a query it could not use with a 400, a 404 or nothing before.
    spec = spec_of(route)
    request = world.valid(route)
    base, valid = request.path.partition("?")[0], {name: world.named(value) for name, value in spec.query.items()}
    values = {"a name of nothing": "nope-9", "a NUL byte": "\0", "two dots": "../../outside.txt", "4000 characters": "a" * 4000, "no value": ""}
    cases: list[Case] = []
    for name in valid:
        if name not in spec.free:
            rest = urllib.parse.urlencode({k: v for k, v in valid.items() if k != name})
            cases.append((f"no {name}", request.but(path=f"{base}?{rest}"), (400 if route.listener == "api" else 404,)))
        # Nothing by that name is no error to every read: one may answer that it holds nothing.
        for what, value in values.items():
            asked = request.but(path=f"{base}?{urllib.parse.urlencode({**valid, name: value})}")
            cases.append((f"{name} as {what}", asked, (200, 400, 404)))
    before, failures = world.state(), []
    for what, asked, statuses in cases:
        # Whatever it answers holds nothing of the tasks and the request the valid query reads.
        why = wrong(ask(asked), *statuses, shows=(world.filed, world.ready, world.running)) or world.changed_since(before)
        failures += [f"{what}: {why}"] if why else []
    assert not failures, "\n".join(failures)



def test_a_docs_source_is_read_by_its_pages_own_shell_alone(world):
    # A GET carries no Origin and no body: what the browser says of the request's site is the source's guard.
    request = world.valid(Route("shell", "GET", "/source"))
    sites = {"no Sec-Fetch-Site": None, "a same-site read": "same-site", "a cross-site read": "cross-site", "a read no page made": "none"}
    assert refused(world, [(what, request.but({"Sec-Fetch-Site": site}), (403,)) for what, site in sites.items()])



def test_what_the_passkey_window_posts_is_checked_by_the_post_that_waits_on_it(world):
    # red-first: exempt preservation; the window's route takes any object as its answer, and each check of one was the waiting post's before.
    # A first registration: the owner a World starts enrolled is removed for this test's own store.
    assert passkey.remove() == ""
    answers = [{}, {"credential": 7}, {"credential": ["x"], "assertion": {"x": 1}}, {"credential": {"id": "x", "response": 7}}, {"error": 7}]
    window = world.valid(Route("window", "POST", "/passkey/"))
    # A registration: no passkey is stored for an answer that is no credential.
    register = world.valid(Route("shell", "POST", "/register"))
    assert isinstance(register.body, dict)
    for answer in answers:
        ticket = passkey.challenge("register")["publicKey"]["challenge"]
        assert wrong(ask(window.but(path=f"/passkey/{ticket}", body=answer)), 200) == ""
        before = world.state()
        got = ask(register.but(body={**register.body, "ticket": ticket}))
        assert wrong(got, 200) == "" and got.json()["done"] is False and world.changed_since(before) == "", (answer, got.body)
    assert not passkey.registered()
    # A merge: gh is never asked to merge for an answer that is no assertion of the owner's passkey.
    merge = world.valid(Route("shell", "POST", "/merge"))
    assert isinstance(merge.body, dict)
    beads = world.state()["the tracker"]
    for answer in answers:
        got = ask(merge.but(body={**merge.body, "ticket": owners_passkey(answer=answer)}))
        assert wrong(got, 200) == "" and got.json()["done"] is False, (answer, got.body)
    assert not [argv for argv in world.host.ran if argv[:3] == ["gh", "pr", "merge"]] and world.state()["the tracker"] == beads



def leaving(valid: str, outside: str) -> dict[str, str]:
    """What is put where a file's name goes, to reach a file outside the directory the route serves."""
    return {
        "two dots": "../outside.txt",
        "two dots, percent-encoded": "%2e%2e/outside.txt",
        "a percent-encoded slash": "..%2foutside.txt",
        "both percent-encoded": "%2e%2e%2foutside.txt",
        "encoded twice": "%252e%252e%252foutside.txt",
        "two dots after a folder": "x/../../outside.txt",
        "a backslash": "..\\outside.txt",
        "dots a filter would halve": "....//outside.txt",
        "an absolute path": outside,
        "an absolute path, percent-encoded": outside.replace("/", "%2f"),
        "a NUL byte": "%00",
        "a NUL byte after a file's name": f"{valid}%00",
        "a NUL byte before two dots": "%00/../outside.txt",
        "the directory itself": ".",
        "no name": "",
        "a dot-file": ".hidden",
        "a very long name": "a" * 5000,
        "a very deep path": "a/" * 3000 + "a",
    }


@each(FILES)
def test_a_path_that_leaves_its_directory_is_not_found(world, route):
    if route.path in ("/client/", content.PREFIX):
        world.client()
    request = world.valid(route)
    valid = spec_of(route).rest.lstrip("/")
    base = request.path.removesuffix(valid)
    assert valid and base != request.path
    paths = leaving(valid, str(world.tmp / "outside.txt"))
    assert refused(world, [(what, request.but(path=base + path), (404,)) for what, path in paths.items()])
    # The file outside is there to be found, and the route's own file still is.
    assert (world.tmp / "outside.txt").is_file() and ask(request).status == 200

