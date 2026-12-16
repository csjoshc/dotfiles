"""routes/shell.py, who a page answers: a signed id nobody forged, the hostname its shell was given, and
the same page refused at the old address or under another host. What a served page carries, and the
snapshot its event stream opens with. In-process servers; the snapshot test is not pure
since the reconnect replay renders the doc (cmark subprocess), the rest are."""

import http.client
import json

import pytest
from avlib import claude, core, deliver, kinds, render, threads
from opened import open_page
from server_support import carried, own_host, page, tags


@pytest.mark.pure
def test_page_requires_valid_signature(servers):
    c = http.client.HTTPConnection(core.HOST, core.page_port())
    c.request("GET", "/p/forged.id/")
    assert c.getresponse().status == 403


@pytest.mark.pure
def test_no_page_route_answers_a_badly_signed_id(servers, tmp_path):
    subject = tmp_path / "doc.html"
    subject.write_text("<p>x</p>")
    (tmp_path / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    signed = open_page(subject)
    routes = [
        ("GET", "/p/{}/", None),
        ("GET", "/p/{}/events", None),
        ("GET", "/p/{}/asset/pic.svg", None),
        ("GET", "/p/{}/client/shell.js", None),
        ("POST", "/p/{}/request", {"kind": "chat", "text": "filed under the real id"}),
    ]
    # a server that refused every request would pass the rest of this test, so each route answers first
    assert [page(method, path.format(signed), body, own_host(signed))[0] for method, path, body in routes] == [200] * 5
    page_id, _, signature = signed.rpartition(".")
    forged = [
        page_id,
        f"{page_id}.",
        f"{page_id}.{'0' * len(signature)}",
        f"{page_id}.{signature[:-1]}",
        f"{page_id}x.{signature}",
        f"{'0' * len(page_id)}.{signature}",
    ]
    # Under the page's own hostname, and under 127.0.0.1, where a page was before it had one.
    for host in (own_host(signed), None):
        for bad in forged:
            answers = [
                page(method, path.format(bad), {"kind": "chat", "text": "forged"} if body else None, host)[0]
                for method, path, body in routes
            ]
            assert answers == [403] * 5, (bad, host)
    assert [r.text for r in threads.Thread(str(subject)).requests.values()] == ["filed under the real id"]


@pytest.mark.pure
def test_the_old_address_of_an_html_page_redirects_to_its_hostname(servers, tmp_path):
    subject = tmp_path / "report.html"
    subject.write_text("<p>Sales rose.</p>")
    signed = open_page(subject)

    def at_the_old_address(path):
        """(status, Location, body) of a GET under 127.0.0.1, where every page was before an HTML page had a
        hostname."""
        c = http.client.HTTPConnection(core.HOST, core.page_port())
        c.request("GET", path, headers={"Host": f"127.0.0.1:{core.page_port()}"})
        answer = c.getresponse()
        return answer.status, answer.getheader("Location"), answer.read()

    for path in (f"/p/{signed}/", f"/p/{signed}/?chat=off", f"/p/{signed}"):
        status, location, body = at_the_old_address(path)
        assert 300 <= status < 400, path
        assert location == f"http://{own_host(signed)}{path}"
        assert body == b"", "the page itself is not served at the old address"
        # Where the redirect leads, the page's shell is.
        answered, _, body = page("GET", path, host=own_host(signed))
        assert answered == 200 and len(tags(body.decode(), "iframe")) == 1, path
    # Only a GET is sent on.
    assert page("POST", f"/p/{signed}/", {"kind": "chat", "text": "x"})[0] == 403
    page_id, _, signature = signed.rpartition(".")
    for bad in (page_id, f"{page_id}.{'0' * len(signature)}", f"{'0' * len(page_id)}.{signature}"):
        assert at_the_old_address(f"/p/{bad}/")[:2] == (403, None), bad
    # A request target with no slash at its start is not sent on: a browser would read what it starts with as
    # part of the host in the Location.
    status, location, _ = at_the_old_address(f"@example.com/p/{signed}/")
    assert status >= 400 and location is None


@pytest.mark.pure
def test_no_route_of_a_page_answers_under_another_host(servers, tmp_path, monkeypatch):
    # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
    # cmark-gfm is a process, which a pure test may not start, and the doc's body is not what is read here.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Plan</h1>\n")
    report, other, doc = (tmp_path / name for name in ("report.html", "other.html", "plan.md"))
    for file in (report, other):
        file.write_text("<p>Sales rose.</p>")
    doc.write_text("# Plan\n")
    (tmp_path / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    signed, signed_other, signed_doc = (open_page(file) for file in (report, other, doc))
    shell_page = ("GET", "/p/{}/", None)
    routes = [
        ("GET", "/p/{}/events", None),
        ("GET", "/p/{}/asset/pic.svg", None),
        ("GET", "/p/{}/client/shell.js", None),
        ("POST", "/p/{}/request", {"kind": "chat"}),
    ]

    def answers(routes, signed, host, text):
        return [
            page(method, path.format(signed), body and {**body, "text": text}, host)[0] for method, path, body in routes
        ]

    def filed(subject):
        return [r.text for r in threads.Thread(deliver.canonical(str(subject))).requests.values()]

    doc_host = f"127.0.0.1:{core.page_port()}"
    hostname = own_host(signed).partition(":")[0]
    assert answers([shell_page, *routes], signed, own_host(signed), "under the page's own hostname") == [200] * 5
    # The shell page is left out here: under 127.0.0.1 it is redirected, which the test above reads.
    assert answers(routes, signed, doc_host, "under 127.0.0.1") == [403] * 4
    foreign = {
        "another page's hostname": own_host(signed_other),
        "its own hostname with another port": f"{hostname}:{core.content_port()}",
        "its own hostname with no port": hostname,
    }
    for what, host in foreign.items():
        assert answers([shell_page, *routes], signed, host, f"under {what}") == [403] * 5, what
    assert filed(report) == ["under the page's own hostname"]
    assert filed(other) == []

    assert answers([shell_page, *routes], signed_doc, doc_host, "under 127.0.0.1") == [200] * 5
    named = {
        "the doc's id as a hostname": own_host(signed_doc),
        "a page's hostname": own_host(signed),
    }
    for what, host in named.items():
        assert answers([shell_page, *routes], signed_doc, host, f"under {what}") == [403] * 5, what
    assert filed(doc) == ["under 127.0.0.1"]


@pytest.mark.pure
def test_a_shell_page_may_not_be_framed(servers, tmp_path, monkeypatch):
    # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
    # cmark-gfm is a process, which a pure test may not start, and the doc's body is not what is read here.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Plan</h1>\n")
    doc, report = tmp_path / "plan.md", tmp_path / "report.html"
    doc.write_text("# Plan\n")
    report.write_text("<p>Sales rose.</p>")
    signed_doc, signed_report = open_page(doc), open_page(report)
    for signed, host in ((signed_doc, f"{core.HOST}:{core.page_port()}"), (signed_report, own_host(signed_report))):
        c = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
        c.request("GET", f"/p/{signed}/", headers={"Host": host})
        answer = c.getresponse()
        assert answer.status == 200 and b"av-panel" in answer.read()
        # One policy, and no one is in it: not the page's own origin either. No form of it posts anywhere.
        assert answer.headers.get_all("Content-Security-Policy") == ["frame-ancestors 'none'; form-action 'none'"]
        # The address holds the signed id: no other site a doc links to is told it.
        assert answer.headers.get_all("Referrer-Policy") == ["same-origin"]


@pytest.mark.pure
def test_a_served_page_carries_the_registry_limits(servers, tmp_path, monkeypatch):
    doc = tmp_path / "plan.md"
    doc.write_text("# Plan\n")
    report = tmp_path / "report.html"
    report.write_text("<html><body><p>Sales rose.</p></body></html>")
    # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
    # cmark-gfm is a process, which a pure test may not start, and the doc's body is not what is read here.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Plan</h1>\n")
    signed_doc, signed_report = open_page(doc), open_page(report)
    served = [page("GET", f"/p/{signed_doc}/"), page("GET", f"/p/{signed_report}/", host=own_host(signed_report))]
    assert [status for status, _, _ in served] == [200, 200]
    on_doc, on_page = (carried(body.decode()) for _, _, body in served)
    assert (
        on_doc
        == on_page
        == {
            "limits": kinds.LIMITS,
            "labels": kinds.LABELS,
            "summaries": kinds.SUMMARIES,
        }
    )
    # The numbers and names themselves: a registry that told its pages nothing would pass the line above.
    assert on_doc == {
        "limits": {
            "text": 10_000,
            "requests": 50,
            "args": {
                "chat": {},
                "comment": {
                    "selection": 500, "prefix": 60, "suffix": 60, "lines": 32, "route": 2048, "at": 512, "generation": 80,
                },
                "element": {
                    "selector": 1024,
                    "tag": 64,
                    "text": 200,
                    "role": 32,
                    "name": 120,
                    "path": 512,
                    "heading": 130,
                    "inside": 80,
                    "geometry": 160,
                    "snippet": 400,
                    "route": 2048,
                    "at": 512,
                    "generation": 80,
                },
                "riddle": {"call": 16, "selection": 3000, "prefix": 60, "suffix": 60, "lines": 32, "thought": 16},
            },
        },
        "labels": {"chat": "you", "comment": "comment", "element": "element", "riddle": "riddle"},
        # The arguments the panel sums a request up by, first choice first: an element by its text when it has one.
        "summaries": {
            "chat": [],
            "comment": ["selection", "lines"],
            "element": ["text", "name", "selector", "tag"],
            "riddle": ["selection", "call"],
        },
    }


def test_sse_snapshot(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/show",
        json.dumps({"path": str(subject), "harness": "claude", "session_id": "s1"}),
        {"Authorization": f"Bearer {core.token()}"},
    )
    signed = json.loads(c.getresponse().read())["id"]
    sse = http.client.HTTPConnection(core.HOST, core.page_port())
    sse.request("GET", f"/p/{signed}/events")
    r = sse.getresponse()
    assert r.status == 200
    line1 = r.fp.readline().decode()
    line2 = r.fp.readline().decode()
    assert line1.startswith("event: thread")
    snap = json.loads(line2.removeprefix("data: "))
    assert snap["replay"] is True
    assert snap["agentConnected"] is False
    sse.close()
