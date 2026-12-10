"""The document a frame shows: a page's own bytes with the bridge tag put in its head, av's client files
under a prefix the app never sees, framing and redirects rewritten to the page's shell, and any HTML that
cannot take the tag passed through as the app sent it."""

import gzip
import threading

import fixture_upstream
import pytest
from avlib import content, core, kinds
from avlib.routes import common
from fixture_upstream import Answer
from opened import frame_host, open_page
from transport_support import AS_A_FRAME, AS_A_SCRIPT, HTML, PAGE, THEIRS, ask, open_app

pytestmark = pytest.mark.pure


def test_an_app_page_gets_the_bridge_tag_and_is_otherwise_the_upstreams(servers, upstream):
    sent_whole = Answer(headers=[HTML], body=PAGE)
    # The same page with no length declared, sent in two chunks one behind the other.
    released = threading.Event()
    released.set()
    sent_in_chunks = Answer(headers=[HTML], body=PAGE[:40], rest=PAGE[40:], release=released)
    app = open_app(upstream.origin)
    for path, answer, declared in (("/", sent_whole, True), ("/settings", sent_in_chunks, False)):
        upstream.answers[path] = answer
        status, headers, body = ask(app, path, headers=AS_A_FRAME)
        assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), path
        assert body.count(content.BRIDGE_TAG) == 1, path
        assert body.index(content.BRIDGE_TAG) < body.index(b'<script src="/app.js">'), path
        assert body.replace(content.BRIDGE_TAG, b"") == PAGE, path
        # A declared length grows by the tag. With none - the app sent chunks - no length is said:
        # the body ends where the connection closes, and nothing says it comes in chunks either.
        assert headers.get_all("Content-Length") == ([str(len(body))] if declared else None), path
        assert headers.get_all("Transfer-Encoding") is None, path
    # A document is asked for unencoded, so the tag can go into it.
    assert [request.values("Accept-Encoding") for request in upstream.requests] == [["identity"], ["identity"]]


def test_a_client_file_under_the_reserved_prefix_is_avs_on_an_app_page(servers, upstream):
    app = open_app(upstream.origin)
    files = {f"{content.PREFIX}{file.name}": file.read_bytes() for file in common.CLIENT.glob("*.js")}
    # The script the bridge tag names is one of them.
    assert any(f'src="{path}"'.encode() in content.BRIDGE_TAG for path in files)
    for path, own in files.items():
        # The app answers at the same path, as a dev server that answers every path does.
        upstream.answers[path] = THEIRS
        status, headers, body = ask(app, f"{path}?v=1", headers=AS_A_SCRIPT)
        assert (status, headers.get_content_type()) == (200, "text/javascript"), path
        assert body == own, path
    assert upstream.accepted() == 0
    # Only the prefix is reserved: the same file name anywhere else is the app's.
    upstream.answers["/scripts/bridge.js"] = THEIRS
    assert ask(app, "/scripts/bridge.js?v=1", headers=AS_A_SCRIPT)[2] == THEIRS.body
    assert upstream.accepted() == 1


def test_a_path_under_the_reserved_prefix_is_never_asked_of_the_app(servers, upstream):
    app = open_app(upstream.origin)
    # No client file: a missing one, the directory itself, and paths that leave it for a file of av's.
    for rest in ("missing.js", "", ".", "../avlib/server.py", "%2e%2e/av.py"):
        path = f"{content.PREFIX}{rest}"
        # The app would answer at the path, were it asked.
        upstream.answers[path] = THEIRS
        status, _, body = ask(app, path, headers=AS_A_SCRIPT)
        assert (status, THEIRS.body in body) == (404, False), path
    assert upstream.accepted() == 0
    # The prefix ends with its slash: the same name with nothing behind it is the app's path.
    outside = content.PREFIX.rstrip("/")
    upstream.answers[outside] = THEIRS
    assert ask(app, outside, headers=AS_A_SCRIPT)[::2] == (200, THEIRS.body)
    assert upstream.accepted() == 1


def test_any_other_method_on_the_reserved_prefix_is_refused_on_an_app_page(servers, upstream, tmp_path):
    (tmp_path / "report.html").write_text("<p>quarterly figures</p>")
    file_page = open_page(tmp_path / "report.html").partition(".")[0]
    app = open_app(upstream.origin)
    methods = ("POST", "PUT", "DELETE", "HEAD", "OPTIONS")
    # A client file, and a path that names none. The app would answer at both.
    for path in (f"{content.PREFIX}bridge.js", f"{content.PREFIX}missing.js"):
        upstream.answers[path] = THEIRS
        for method in methods:
            status, _, body = ask(app, path, method)
            # The status a file page gives the same request.
            assert status == ask(file_page, path, method)[0] == 501, (method, path)
            assert THEIRS.body not in body, (method, path)
    assert upstream.accepted() == 0
    # Outside the prefix an app page takes each of them.
    upstream.answers["/scripts/bridge.js"] = THEIRS
    for method in methods:
        assert ask(app, "/scripts/bridge.js", method)[0] == 200, method
    assert upstream.accepted() == len(methods)


def test_an_app_page_may_be_framed_only_by_its_own_shell(servers, upstream):
    its_own = [
        ("X-Frame-Options", "DENY"),
        ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"),
        ("Content-Security-Policy-Report-Only", "script-src 'self'; report-uri /csp"),
    ]
    upstream.answers["/"] = Answer(headers=[HTML, *its_own], body=PAGE)
    # Two pages of one app: each answer names its own page's shell, and so not the other's.
    for app in (open_app(upstream.origin), open_app(upstream.origin, "/code/blog")):
        status, headers, _ = ask(app)
        assert status == 200
        assert headers.get_all("Content-Security-Policy") == [
            f"frame-ancestors http://{app}.localhost:{core.page_port()}"
        ]
        assert headers.get_all("X-Frame-Options") is None
        assert headers.get_all("Content-Security-Policy-Report-Only") is None


def test_html_sent_encoded_anyway_passes_through_without_the_tag(servers, upstream):
    encoded = gzip.compress(PAGE)
    upstream.answers["/"] = Answer(
        headers=[HTML, ("Content-Encoding", "gzip"), ("Vary", "Accept-Encoding")], body=encoded
    )
    status, headers, body = ask(open_app(upstream.origin), headers=AS_A_FRAME)
    assert upstream.requests[-1].values("Accept-Encoding") == ["identity"]
    assert (status, headers.get_all("Content-Encoding")) == (200, ["gzip"])
    assert body == encoded
    assert headers.get_all("Content-Length") == [str(len(encoded))]


def test_html_over_the_cap_still_gets_the_tag_at_its_head(servers, upstream, monkeypatch):
    cap = 4096
    monkeypatch.setattr(kinds, "HEAD_CAP", cap)
    at_once = threading.Event()
    at_once.set()
    one_over, far_over = (PAGE * 100)[: cap + 1], PAGE * 3000
    over = {
        "one byte over, its length declared": Answer(headers=[HTML], body=one_over),
        "far over, its length declared": Answer(headers=[HTML], body=far_over),
        "one byte over, no length declared": Answer(
            headers=[HTML], body=one_over[:100], rest=one_over[100:], release=at_once
        ),
        "far over, no length declared": Answer(
            headers=[HTML], body=far_over[:cap], rest=far_over[cap:], release=at_once
        ),
    }
    app = open_app(upstream.origin)
    for what, answer in over.items():
        upstream.answers["/"] = answer
        status, headers, body = ask(app, headers=AS_A_FRAME)
        assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), what
        # The head is within the bound, so the tag goes in there however long the body behind it is:
        # exactly one tag, ahead of the page's first script, and the app's bytes otherwise untouched.
        assert body.count(content.BRIDGE_TAG) == 1, what
        assert body.index(content.BRIDGE_TAG) < body.index(b'<script src="/app.js">'), what
        assert body.replace(content.BRIDGE_TAG, b"") == answer.body + answer.rest, what
        # A declared length grows by the tag; chunks from the app get no length from here.
        assert headers.get_all("Content-Length") == (None if answer.release else [str(len(body))]), what


def test_a_head_after_the_bound_passes_through_untagged(servers, upstream, monkeypatch):
    cap = 4096
    monkeypatch.setattr(kinds, "HEAD_CAP", cap)
    at_once = threading.Event()
    at_once.set()
    # No closed doctype or html tag within the bound, and the head itself past it: putting the tag
    # at the start would put it before a doctype nobody has seen, and so quirks mode.
    untagged = b"x" * (cap + 100) + b'<head><script src="/app.js"></script></head>'
    # A closed html tag within the bound is a safe place, and the tag goes there.
    tagged_at_html = b"<!doctype html><html>" + b"x" * (cap + 100) + b'<head><script src="/app.js"></script></head>'
    cases = {
        "no safe place, its length declared": (Answer(headers=[HTML], body=untagged), untagged, 0, None),
        "no safe place, no length declared": (
            Answer(headers=[HTML], body=untagged[:100], rest=untagged[100:], release=at_once),
            untagged,
            0,
            None,
        ),
        "a safe place, its length declared": (Answer(headers=[HTML], body=tagged_at_html), tagged_at_html, 1, 21),
        "a safe place, no length declared": (
            Answer(headers=[HTML], body=tagged_at_html[:100], rest=tagged_at_html[100:], release=at_once),
            tagged_at_html,
            1,
            21,
        ),
    }
    app = open_app(upstream.origin)
    for what, (answer, sent, tags, at) in cases.items():
        upstream.answers["/"] = answer
        status, headers, body = ask(app, headers=AS_A_FRAME)
        assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), what
        assert body.count(content.BRIDGE_TAG) == tags, what
        if tags:
            assert body.index(content.BRIDGE_TAG) == at, what
            assert body.replace(content.BRIDGE_TAG, b"") == sent, what
        else:
            assert body == sent, what
        # A declared length counts only the tag, when one went in. Chunks get no length either way.
        expected = [str(len(body))] if answer.release is None else None
        assert headers.get_all("Content-Length") == expected, what


def test_html_a_script_fetched_passes_without_the_bridge_tag(servers, upstream):
    # A piece of HTML a script puts into the page, and a whole page a router fetches ahead of a visit.
    piece = b"<li>caf\xe9</li>"
    upstream.answers["/items"] = Answer(headers=[HTML], body=piece)
    upstream.answers["/settings"] = Answer(headers=[HTML], body=PAGE)
    app = open_app(upstream.origin)
    # What a browser sends for a fetch that takes HTML.
    as_a_fetch = [("Sec-Fetch-Dest", "empty"), ("Accept", "text/html, */*;q=0.1")]
    for path, sent in (("/items", piece), ("/settings", PAGE)):
        status, headers, body = ask(app, path, headers=as_a_fetch)
        assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), path
        assert body == sent, path
        assert headers.get_all("Content-Length") == [str(len(sent))], path
        # The same path as the document of a frame gets the tag.
        document = ask(app, path, headers=AS_A_FRAME)[2]
        assert document.count(content.BRIDGE_TAG) == 1, path
        assert document.replace(content.BRIDGE_TAG, b"") == sent, path


def test_a_part_of_an_html_document_passes_without_the_bridge_tag(servers, upstream):
    # The first bytes of the page, its head tag among them: where the tag would go in the whole of it.
    part, its_range = PAGE[:60], f"bytes 0-59/{len(PAGE)}"
    assert b"<head>" in part
    upstream.answers["/"] = Answer(206, [HTML, ("Content-Range", its_range)], part)
    status, headers, body = ask(open_app(upstream.origin), headers=[*AS_A_FRAME, ("Range", "bytes=0-59")])
    assert upstream.requests[-1].values("Range") == ["bytes=0-59"]
    assert (status, body) == (206, part)
    assert headers.get_all("Content-Range") == [its_range]
    assert headers.get_all("Content-Length") == [str(len(part))]


def test_an_html_answer_of_no_bytes_stays_empty(servers, upstream):
    at_once = threading.Event()
    at_once.set()
    empty = {
        "a length of 0 declared": Answer(headers=[HTML]),
        "no length declared": Answer(headers=[HTML], release=at_once),
    }
    app = open_app(upstream.origin)
    for what, answer in empty.items():
        upstream.answers["/"] = answer
        status, headers, body = ask(app, headers=AS_A_FRAME)
        assert (status, headers.get_all("Content-Type")) == (200, ["text/html; charset=latin-1"]), what
        assert body == b"", what
        # A length, where the answer names one, is of the body that was sent.
        assert headers.get_all("Content-Length") in (None, ["0"]), what


def test_a_redirect_to_the_apps_own_origin_stays_on_the_frame_host(servers, upstream):
    app = open_app(upstream.origin)
    # The app's own origin under each spelling of its loopback host, by each status that redirects.
    spelled = {301: "127.0.0.1", 302: "localhost", 303: "[::1]", 307: "LOCALHOST", 308: "127.0.0.1"}
    for status, host in spelled.items():
        location = f"http://{host}:{upstream.port}/login?next=%2Fsettings&x=1"
        upstream.answers["/old"] = Answer(status, [("Location", location)])
        answered, headers, _ = ask(app, "/old")
        assert answered == status
        assert headers.get_all("Location") == [f"http://{frame_host(app)}/login?next=%2Fsettings&x=1"], host


def test_a_redirect_to_another_service_is_passed_on_unchanged(servers, upstream):
    app = open_app(upstream.origin)
    with fixture_upstream.Upstream() as other:
        elsewhere = {
            "another loopback service": f"{other.origin}/callback?code=1",
            "another loopback service, by name": f"http://localhost:{other.port}/callback?code=1",
            "another site": "https://example.com/login",
            "a path, which stays on the frame host as it is": "/login?next=%2Fsettings",
        }
        for what, location in elsewhere.items():
            upstream.answers["/old"] = Answer(302, [("Location", location)])
            status, headers, _ = ask(app, "/old")
            assert (status, headers.get_all("Location")) == (302, [location]), what
        assert other.accepted() == 0
