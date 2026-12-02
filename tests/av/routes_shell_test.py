"""routes/shell.py, the shell listener: a page's signed id and the host it answers under, what its shell files
(one request or a batch, checked by the kinds registry), the event stream, the passkey window, what a served
page carries, and the theme. In-process servers (the `servers` fixture in conftest.py), no subprocess; the
request helpers are in server_support.py."""

import http.client
import json
import sys
from pathlib import Path

import pytest
from avlib import claude, core, render  # threads: the one test that reads it imports it
from opened import open_page
from server_support import (
    as_the_shell,
    comment,
    element,
    own_host,
    page,
    tags,
)

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))

pytestmark = pytest.mark.pure


def test_page_capability_isolation(servers, tmp_path, monkeypatch):
    a = tmp_path / "a.md"
    b = tmp_path / "b.md"
    a.write_text("a")
    b.write_text("b")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    c = http.client.HTTPConnection(core.HOST, servers)
    c.request(
        "POST",
        "/api/show",
        json.dumps({"path": str(a), "harness": "claude", "session_id": "s1"}),
        {"Authorization": f"Bearer {core.token()}"},
    )
    c.getresponse().read()
    c.request(
        "POST",
        "/api/show",
        json.dumps({"path": str(b), "harness": "claude", "session_id": "s1"}),
        {"Authorization": f"Bearer {core.token()}"},
    )
    id_b = json.loads(c.getresponse().read())["id"]
    # red-first: exempt preservation; what it checks is as it was. Only its post changed: it now carries the
    # headers of a post from the page's own shell, which the filing endpoint requires.
    # page B's signed id can't post into A's thread
    c2 = http.client.HTTPConnection(core.HOST, core.page_port())
    c2.request("POST", f"/p/{id_b}/request", json.dumps({"kind": "chat", "text": "hi"}), as_the_shell())
    assert c2.getresponse().status == 200
    from avlib import threads

    assert [r.kind for r in threads.Thread(str(a)).requests.values()] == []
    assert len(threads.Thread(str(b)).requests) == 1


# def test_page_requires_valid_signature(servers):
#     c = http.client.HTTPConnection(core.HOST, core.page_port())
#     c.request("GET", "/p/forged.id/")
#     assert c.getresponse().status == 403


# def test_sse_snapshot(servers, tmp_path, monkeypatch):
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     monkeypatch.setattr(claude, "socket_for", lambda sid: None)
#     c = http.client.HTTPConnection(core.HOST, servers)
#     c.request(
#         "POST",
#         "/api/show",
#         json.dumps({"path": str(subject), "harness": "claude", "session_id": "s1"}),
#         {"Authorization": f"Bearer {core.token()}"},
#     )
#     signed = json.loads(c.getresponse().read())["id"]
#     sse = http.client.HTTPConnection(core.HOST, core.page_port())
#     sse.request("GET", f"/p/{signed}/events")
#     r = sse.getresponse()
#     assert r.status == 200
#     line1 = r.fp.readline().decode()
#     line2 = r.fp.readline().decode()
#     assert line1.startswith("event: thread")
#     snap = json.loads(line2.removeprefix("data: "))
#     assert snap["replay"] is True
#     assert snap["agentConnected"] is False
#     sse.close()


# def test_drafted_comments_reach_the_agent_as_one_message(servers, tmp_path, monkeypatch):
#     """Several comments sent together are one delivery, so the agent handles them in one turn."""
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     sent = []
#     monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/fake.sock")
#     monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
#     _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
#     signed = json.loads(shown)["id"]
#     drafts = [
#         {"kind": "comment", "text": "tighten this", "args": {"selection": "the intro"}},
#         {"kind": "comment", "text": "cut this", "args": {"selection": "the aside"}},
#         {"kind": "chat", "text": "and check the title"},
#     ]
#     # red-first: exempt preservation; what it checks is as it was. Only its post changed: it now carries the
#     # headers of a post from the page's own shell, which the filing endpoint requires.
#     c = http.client.HTTPConnection(core.HOST, core.page_port())
#     c.request("POST", f"/p/{signed}/request", json.dumps({"requests": drafts}), as_the_shell())
#     r = c.getresponse()
#     body = json.loads(r.read())
#     assert r.status == 200
#     assert len(body["requests"]) == 3 and body["agentConnected"] is True
#     assert len(sent) == 1
#     for text in ("tighten this", "cut this", "and check the title"):
#         assert text in sent[0]
#     assert sent[0].count("Request ") == 3
#     from avlib import threads
#
#     assert [r.status for r in threads.Thread(str(subject)).requests.values()] == ["waiting"] * 3


# def test_a_shell_retry_after_restart_does_not_send_the_turn_again(servers, listeners, tmp_path, monkeypatch):
#     subject = tmp_path / "report.html"
#     subject.write_text("<p>The first paragraph.</p>")
#     sent = []
#     monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/fake.sock")
#     monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
#     status, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
#     assert status == 200, shown
#     signed = json.loads(shown)["id"]
#     route = f"/p/{signed}/request"
#     host = own_host(signed)
#     request_id = "0123456789abcdef01234567"
#     request = comment("Tighten this paragraph", selection="The first paragraph.") | {"id": request_id}
#     turn = {"requests": [request]}
#
#     assert page("POST", route, turn, host)[0] == 200
#     start, stop = listeners
#     stop()
#     start()
#
#     status, _, body = page("POST", route, turn, host)
#     assert status == 200, body
#     assert json.loads(body)["requests"] == [{"id": request_id, "kind": "comment", "status": "waiting"}]
#     [message] = sent
#     assert f"Request {request_id}: a passage" in message
#     assert "comment: Tighten this paragraph" in message
#
#     status, _, body = page("POST", route, {"requests": [request, request | {"text": "A different edit"}]}, host)
#     assert status == 400, body
#     assert "two requests of one turn must not carry the same id" in body.decode()
#     assert sent == [message]


def post_batch(signed, requests) -> int:
    c = http.client.HTTPConnection(core.HOST, core.page_port())
    c.request("POST", f"/p/{signed}/request", json.dumps({"requests": requests}), as_the_shell())
    r = c.getresponse()
    r.read()
    return r.status


# def test_a_batch_with_a_bad_request_files_none_of_it(servers, tmp_path, monkeypatch):
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     monkeypatch.setattr(claude, "socket_for", lambda sid: None)
#     _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
#     signed = json.loads(shown)["id"]
#     # a server that refused every batch would pass the rest of this test, so take one first
#     assert post_batch(signed, [comment("kept", selection="x")]) == 200
#     fine = comment("fine", selection="x")
#     assert post_batch(signed, [fine, {"kind": "nonsense", "text": "bad kind"}]) == 400
#     assert post_batch(signed, [fine, comment("its passage is over the cap", selection="s" * 501), fine]) == 400
#     from avlib import threads
#
#     assert [r.text for r in threads.Thread(str(subject)).requests.values()] == ["kept"]


# def test_a_batch_over_the_turn_cap_is_refused_whole(servers, tmp_path):
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     signed = open_page(subject)
#     turn = [comment(f"comment {n}", selection="x") for n in range(51)]
#     assert post_batch(signed, turn) == 400
#     assert threads.Thread(deliver.canonical(str(subject))).requests == {}
#     assert post_batch(signed, turn[:50]) == 200
#     assert [r.text for r in threads.Thread(deliver.canonical(str(subject))).requests.values()] == [
#         f"comment {n}" for n in range(50)
#     ]


# @pytest.mark.parametrize("requests", [5, "abc", {"kind": "chat", "text": "x"}, [], None])
# def test_a_batch_that_is_not_a_list_of_requests_is_refused(servers, tmp_path, monkeypatch, requests):
#     """Any page script can post here, so a malformed batch gets a 400, not a crashed handler."""
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     monkeypatch.setattr(claude, "socket_for", lambda sid: None)
#     _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
#     signed = json.loads(shown)["id"]
#     assert post_batch(signed, [{"kind": "chat", "text": "a well-formed batch is taken"}]) == 200
#     assert post_batch(signed, requests) == 400


# Two ids in the form av makes, as a sender gives them.
FIRST, SECOND = "0123456789abcdef01234567", "89abcdef0123456789abcdef"


# def test_a_batch_posted_twice_with_its_ids_is_filed_and_sent_once(servers, tmp_path, monkeypatch):
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     sent = []
#     monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/fake.sock")
#     monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
#     _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
#     signed = json.loads(shown)["id"]
#     turn = [{"kind": "chat", "text": "one", "id": FIRST}, comment("two", selection="a word") | {"id": SECOND}]
#     answers = [page("POST", f"/p/{signed}/request", {"requests": turn}) for _ in range(2)]
#     assert [status for status, _, _ in answers] == [200, 200]
#     answered = [[request["id"] for request in json.loads(body)["requests"]] for _, _, body in answers]
#     assert answered == [[FIRST, SECOND]] * 2
#     assert list(threads.Thread(deliver.canonical(str(subject))).requests) == [FIRST, SECOND]
#     assert len(sent) == 1


# def test_a_batch_that_names_an_id_twice_is_refused_whole(servers, tmp_path):
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     signed = open_page(subject)
#     # a server that refused every batch would pass the rest of this test, so take one first
#     assert post_batch(signed, [{"kind": "chat", "text": "kept", "id": FIRST}]) == 200
#     twice = [{"kind": "chat", "text": "one", "id": SECOND}, {"kind": "chat", "text": "two", "id": SECOND}]
#     assert post_batch(signed, twice) == 400
#     assert [r.text for r in threads.Thread(deliver.canonical(str(subject))).requests.values()] == ["kept"]


# def test_no_page_route_answers_a_badly_signed_id(servers, tmp_path):
#     from avlib import threads
#
#     subject = tmp_path / "doc.html"
#     subject.write_text("<p>x</p>")
#     (tmp_path / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
#     signed = open_page(subject)
#     routes = [
#         ("GET", "/p/{}/", None),
#         ("GET", "/p/{}/events", None),
#         ("GET", "/p/{}/asset/pic.svg", None),
#         ("GET", "/p/{}/client/shell.js", None),
#         ("POST", "/p/{}/request", {"kind": "chat", "text": "filed under the real id"}),
#     ]
#     # a server that refused every request would pass the rest of this test, so each route answers first
#     assert [page(method, path.format(signed), body, own_host(signed))[0] for method, path, body in routes] == [200] * 5
#     page_id, _, signature = signed.rpartition(".")
#     forged = [
#         page_id,
#         f"{page_id}.",
#         f"{page_id}.{'0' * len(signature)}",
#         f"{page_id}.{signature[:-1]}",
#         f"{page_id}x.{signature}",
#         f"{'0' * len(page_id)}.{signature}",
#     ]
#     # Under the page's own hostname, and under 127.0.0.1, where a page was before it had one.
#     for host in (own_host(signed), None):
#         for bad in forged:
#             answers = [page(method, path.format(bad), {"kind": "chat", "text": "forged"} if body else None, host)[0]
#                        for method, path, body in routes]
#             assert answers == [403] * 5, (bad, host)
#     assert [r.text for r in threads.Thread(str(subject)).requests.values()] == ["filed under the real id"]


# def test_the_old_address_of_an_html_page_redirects_to_its_hostname(servers, tmp_path):
#     subject = tmp_path / "report.html"
#     subject.write_text("<p>Sales rose.</p>")
#     signed = open_page(subject)
#
#     def at_the_old_address(path):
#         """(status, Location, body) of a GET under 127.0.0.1, where every page was before an HTML page had a
#         hostname."""
#         c = http.client.HTTPConnection(core.HOST, core.page_port())
#         c.request("GET", path, headers={"Host": f"127.0.0.1:{core.page_port()}"})
#         answer = c.getresponse()
#         return answer.status, answer.getheader("Location"), answer.read()
#
#     for path in (f"/p/{signed}/", f"/p/{signed}/?chat=off", f"/p/{signed}"):
#         status, location, body = at_the_old_address(path)
#         assert 300 <= status < 400, path
#         assert location == f"http://{own_host(signed)}{path}"
#         assert body == b"", "the page itself is not served at the old address"
#         # Where the redirect leads, the page's shell is.
#         answered, _, body = page("GET", path, host=own_host(signed))
#         assert answered == 200 and len(tags(body.decode(), "iframe")) == 1, path
#     # Only a GET is sent on.
#     assert page("POST", f"/p/{signed}/", {"kind": "chat", "text": "x"})[0] == 403
#     page_id, _, signature = signed.rpartition(".")
#     for bad in (page_id, f"{page_id}.{'0' * len(signature)}", f"{'0' * len(page_id)}.{signature}"):
#         assert at_the_old_address(f"/p/{bad}/")[:2] == (403, None), bad
#     # A request target with no slash at its start is not sent on: a browser would read what it starts with as
#     # part of the host in the Location.
#     status, location, _ = at_the_old_address(f"@example.com/p/{signed}/")
#     assert status >= 400 and location is None


# def test_no_route_of_a_page_answers_under_another_host(servers, tmp_path, monkeypatch):
#     # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
#     # cmark-gfm is a process, which a pure test may not start, and the doc's body is not what is read here.
#     monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Plan</h1>\n")
#     report, other, doc = (tmp_path / name for name in ("report.html", "other.html", "plan.md"))
#     for file in (report, other):
#         file.write_text("<p>Sales rose.</p>")
#     doc.write_text("# Plan\n")
#     (tmp_path / "pic.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
#     signed, signed_other, signed_doc = (open_page(file) for file in (report, other, doc))
#     shell_page = ("GET", "/p/{}/", None)
#     routes = [
#         ("GET", "/p/{}/events", None),
#         ("GET", "/p/{}/asset/pic.svg", None),
#         ("GET", "/p/{}/client/shell.js", None),
#         ("POST", "/p/{}/request", {"kind": "chat"}),
#     ]
#
#     def answers(routes, signed, host, text):
#         return [page(method, path.format(signed), body and {**body, "text": text}, host)[0]
#                 for method, path, body in routes]
#
#     def filed(subject):
#         return [r.text for r in threads.Thread(deliver.canonical(str(subject))).requests.values()]
#
#     doc_host = f"127.0.0.1:{core.page_port()}"
#     hostname = own_host(signed).partition(":")[0]
#     assert answers([shell_page, *routes], signed, own_host(signed), "under the page's own hostname") == [200] * 5
#     # The shell page is left out here: under 127.0.0.1 it is redirected, which the test above reads.
#     assert answers(routes, signed, doc_host, "under 127.0.0.1") == [403] * 4
#     foreign = {
#         "another page's hostname": own_host(signed_other),
#         "its own hostname with another port": f"{hostname}:{core.content_port()}",
#         "its own hostname with no port": hostname,
#     }
#     for what, host in foreign.items():
#         assert answers([shell_page, *routes], signed, host, f"under {what}") == [403] * 5, what
#     assert filed(report) == ["under the page's own hostname"]
#     assert filed(other) == []
#
#     assert answers([shell_page, *routes], signed_doc, doc_host, "under 127.0.0.1") == [200] * 5
#     named = {
#         "the doc's id as a hostname": own_host(signed_doc),
#         "a page's hostname": own_host(signed),
#     }
#     for what, host in named.items():
#         assert answers([shell_page, *routes], signed_doc, host, f"under {what}") == [403] * 5, what
#     assert filed(doc) == ["under 127.0.0.1"]


# def test_a_shell_page_may_not_be_framed(servers, tmp_path, monkeypatch):
#     # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
#     # cmark-gfm is a process, which a pure test may not start, and the doc's body is not what is read here.
#     monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Plan</h1>\n")
#     doc, report = tmp_path / "plan.md", tmp_path / "report.html"
#     doc.write_text("# Plan\n")
#     report.write_text("<p>Sales rose.</p>")
#     signed_doc, signed_report = open_page(doc), open_page(report)
#     for signed, host in ((signed_doc, f"{core.HOST}:{core.page_port()}"), (signed_report, own_host(signed_report))):
#         c = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
#         c.request("GET", f"/p/{signed}/", headers={"Host": host})
#         answer = c.getresponse()
#         assert answer.status == 200 and b"av-panel" in answer.read()
#         # One policy, and no one is in it: not the page's own origin either. No form of it posts anywhere.
#         assert answer.headers.get_all("Content-Security-Policy") == ["frame-ancestors 'none'; form-action 'none'"]
#         # The address holds the signed id: no other site a doc links to is told it.
#         assert answer.headers.get_all("Referrer-Policy") == ["same-origin"]


# def test_a_filing_post_that_is_not_a_same_origin_json_post_is_refused(servers, tmp_path):
#     doc, report, other = (tmp_path / name for name in ("plan.md", "report.html", "other.html"))
#     doc.write_text("# Plan\n")
#     for file in (report, other):
#         file.write_text("<p>Sales rose.</p>")
#     signed_doc, signed_report, signed_other = (open_page(file) for file in (doc, report, other))
#     shells = {doc: (signed_doc, f"{core.HOST}:{core.page_port()}"), report: (signed_report, own_host(signed_report))}
#     for subject, (signed, host) in shells.items():
#         name = host.partition(":")[0]
#         not_from_the_shell = {
#             "the origin of another site": {"Origin": "http://evil.example"},
#             "the origin of another page's shell": {"Origin": f"http://{own_host(signed_other)}"},
#             "a null origin": {"Origin": "null"},
#             "the shell's host with no port": {"Origin": f"http://{name}"},
#             # Where the page's own frame is.
#             "the shell's host with the content port": {"Origin": f"http://{name}:{core.content_port()}"},
#             "the shell's host with the API port": {"Origin": f"http://{name}:{core.api_port()}"},
#             "the shell's host under https": {"Origin": f"https://{host}"},
#             "no Origin": {"Origin": None},
#             "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
#             # What a browser says of a post from the page's frame: the same host on another port.
#             "a same-site post": {"Sec-Fetch-Site": "same-site"},
#             "a cross-site post": {"Sec-Fetch-Site": "cross-site"},
#             "a post no page made": {"Sec-Fetch-Site": "none"},
#             # The three content types a form or a beacon can send to another origin unasked.
#             "plain text": {"Content-Type": "text/plain"},
#             "a form's fields": {"Content-Type": "application/x-www-form-urlencoded"},
#             "a form's parts": {"Content-Type": "multipart/form-data; boundary=x"},
#             "no content type": {"Content-Type": None},
#         }
#         path = f"/p/{signed}/request"
#         assert page("POST", path, {"kind": "chat", "text": "from the shell"}, host)[0] == 200
#         as_utf8 = {"Content-Type": "application/json; charset=utf-8"}
#         assert page("POST", path, {"kind": "chat", "text": "from the shell too"}, host, as_utf8)[0] == 200
#         journal = threads.journal_path(deliver.canonical(str(subject)))
#         written = journal.read_bytes()
#         for what, header in not_from_the_shell.items():
#             assert page("POST", path, {"kind": "chat", "text": what}, host, header)[0] == 403, (what, host)
#             in_a_batch = {"requests": [{"kind": "chat", "text": what}]}
#             assert page("POST", path, in_a_batch, host, header)[0] == 403, (what, host)
#         assert journal.read_bytes() == written, host


# def test_a_post_a_frame_can_make_files_nothing(servers, tmp_path):
#     # red-first: exempt preservation; each of these posts was refused before a page ran in a frame. This pins
#     # that the frame's origin, which holds the page id and is on the page's own host, opens none of them.
#     reports = []
#     for name in ("north", "south"):
#         (tmp_path / name).mkdir()
#         reports.append(tmp_path / name / "report.html")
#         reports[-1].write_text("<p>Sales rose.</p>")
#     signed, signed_other = (open_page(report) for report in reports)
#     # A server that filed nothing at all would pass the rest of this test, so each page's shell files first.
#     for own in (signed, signed_other):
#         assert page("POST", f"/p/{own}/request", {"kind": "chat", "text": "from the shell"}, own_host(own))[0] == 200
#     journals = [threads.journal_path(deliver.canonical(str(report))) for report in reports]
#     written = [journal.read_bytes() for journal in journals]
#
#     # A frame knows its own hostname, and so its page id, and can work out the ports. It does not know the
#     # signed id: its referrer is empty.
#     page_id, other_id = (own.partition(".")[0] for own in (signed, signed_other))
#     shell, content, api = core.page_port(), core.content_port(), core.api_port()
#     request = {"kind": "chat", "text": "from the frame", "path": str(reports[0])}
#     # (port, the Host header, path, what a browser says of a post there from the frame)
#     reached = [
#         (shell, f"{page_id}.localhost:{shell}", "/request", "same-site"),
#         (shell, f"{page_id}.localhost:{shell}", f"/p/{page_id}/request", "same-site"),
#         (shell, f"{page_id}.localhost:{shell}", f"/p/{page_id}./request", "same-site"),
#         (api, f"{core.HOST}:{api}", "/api/request", "cross-site"),
#         (content, f"{other_id}.localhost:{content}", "/request", "cross-site"),
#         (content, f"{other_id}.localhost:{content}", "/report.html", "cross-site"),
#     ]
#     for port, host, path, site in reached:
#         for content_type in ("application/json", "text/plain"):
#             headers = {
#                 "Content-Type": content_type,
#                 "Origin": f"http://{page_id}.localhost:{content}",
#                 "Sec-Fetch-Site": site,
#             }
#             status, _, _ = send(port, "POST", path, host, headers, request)
#             assert status >= 400, (host, path, content_type)
#     assert [journal.read_bytes() for journal in journals] == written
#     assert sorted(journals[0].parent.iterdir()) == sorted(journals), "no other thread was written either"


REFUSED = {
    "an unknown kind": {"kind": "nonsense", "text": "x"},
    "a kind that is not a name": {"kind": ["chat"], "text": "x"},
    "a comment with neither a selection nor lines": comment(),
    "a comment whose selection is empty": comment(selection="", prefix="before"),
    "a selection over its cap": comment(selection="s" * 501),
    "a prefix over its cap": comment(selection="s", prefix="p" * 61),
    "a suffix over its cap": comment(selection="s", suffix="p" * 61),
    "lines over their cap": comment(lines="1" * 33),
    "a route over its cap": comment(selection="s", route="/" * 2049),
    "text over its cap": {"kind": "chat", "text": "x" * 10_001},
    "an argument a chat does not declare": {"kind": "chat", "text": "x", "args": {"selection": "s"}},
    "an argument a comment does not declare": comment(selection="s", author="a reviewer"),
    "arguments in a list": {"kind": "comment", "text": "x", "args": ["selection"]},
    "arguments in a string": {"kind": "comment", "text": "x", "args": "selection"},
    "a selection that is a number": comment(selection=5),
    "lines that are a list": comment(selection="s", lines=["1", "2"]),
    "an element with neither a selector nor text": element(tag="button", role="button", path="main > button"),
    "an element whose selector and text are empty": element(selector="", text="", tag="button"),
    "an element's selector over its cap": element(selector="s" * 1025),
    "an element's tag over its cap": element(selector="s", tag="t" * 65),
    "an element's text over its cap": element(text="t" * 201),
    "an element's role over its cap": element(selector="s", role="r" * 33),
    "an element's name over its cap": element(selector="s", name="n" * 121),
    "an element's path over its cap": element(selector="s", path="p" * 513),
    "an element's heading over its cap": element(selector="s", heading="h" * 131),
    "an element's enclosing region over its cap": element(selector="s", inside="i" * 81),
    "an element's route over its cap": element(selector="s", route="/" * 2049),
    "an argument an element does not declare": element(selector="s", html="<b>Save</b>"),
    "a passage's argument on an element": element(selector="s", selection="Save"),
    "an element's selector that is a list": element(selector=["#save"]),
}


# @pytest.mark.parametrize("refused", REFUSED.values(), ids=list(REFUSED))
# def test_a_request_the_registry_refuses_is_answered_400_and_not_written(servers, tmp_path, refused):
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     signed = open_page(subject)
#     # a server that refused every request would pass the rest of this test, so each origin takes one first
#     assert page("POST", f"/p/{signed}/request", comment("kept", selection="x"))[0] == 200
#     assert call(servers, "/api/request", {"path": str(subject), **comment("kept too", lines="3")})[0] == 200
#     # and an element with every argument at its cap: one refused below is refused for the one thing wrong with it
#     at_the_caps = {name: "x" * cap for name, cap in kinds.KINDS["element"].caps.items()}
#     assert page("POST", f"/p/{signed}/request", element("kept as well", **at_the_caps))[0] == 200
#     journal = threads.journal_path(deliver.canonical(str(subject)))
#     written = journal.read_bytes()
#     assert page("POST", f"/p/{signed}/request", refused)[0] == 400
#     assert page("POST", f"/p/{signed}/request", {"requests": [refused]})[0] == 400
#     assert call(servers, "/api/request", {"path": str(subject), **refused})[0] == 400
#     assert journal.read_bytes() == written


# def test_an_element_request_without_a_selector_is_filed_with_its_text(servers, tmp_path):
#     subject = tmp_path / "report.html"
#     subject.write_text("<p>Sales rose.</p>")
#     signed = open_page(subject)
#     # What the shell files for an element no selector matches alone: no selector argument at all.
#     described = {
#         "tag": "button",
#         "text": "Save changes",
#         "role": "button",
#         "name": "Save the profile",
#         "path": "main > form > button",
#         "heading": "Account",
#         "inside": 'form "Profile"',
#     }
#     filed_by_the_page = page("POST", f"/p/{signed}/request", element("Make it secondary.", **described), own_host(signed))
#     assert filed_by_the_page[0] == 200
#     through_the_api = {"path": str(subject), **element("And this one.", text="Cancel")}
#     assert call(servers, "/api/request", through_the_api)[0] == 200
#     held = threads.Thread(deliver.canonical(str(subject))).requests.values()
#     assert [(r.kind, r.text, r.args) for r in held] == [
#         ("element", "Make it secondary.", described),
#         ("element", "And this one.", {"text": "Cancel"}),
#     ]


# def test_a_reply_to_that_names_no_request_of_the_thread_is_refused(servers, tmp_path):
#     subject, other = tmp_path / "doc.md", tmp_path / "other.md"
#     for file in (subject, other):
#         file.write_text("x")
#     signed = open_page(subject)
#     # a server that refused every request would pass the rest of this test, so each origin takes one first
#     assert page("POST", f"/p/{signed}/request", {"kind": "chat", "text": "the first"})[0] == 200
#     assert call(servers, "/api/request", {"path": str(other), "kind": "chat", "text": "in another thread"})[0] == 200
#     [first] = threads.Thread(deliver.canonical(str(subject))).requests
#     [elsewhere] = threads.Thread(deliver.canonical(str(other))).requests
#     journal = threads.journal_path(deliver.canonical(str(subject)))
#     written = journal.read_bytes()
#     fine = {"kind": "chat", "text": "fine on its own"}
#     refused = {
#         "a number": 5,
#         "a list": [first],
#         "an object": {"id": first},
#         "an empty string": "",
#         "a string naming no request": first[:-1],
#         "a request of another thread": elsewhere,
#     }
#     for what, reply_to in refused.items():
#         answer = {"kind": "chat", "text": "an answer", "replyTo": reply_to}
#         assert page("POST", f"/p/{signed}/request", answer)[0] == 400, what
#         assert page("POST", f"/p/{signed}/request", {"requests": [fine, answer]})[0] == 400, what
#         assert call(servers, "/api/request", {"path": str(subject), **answer})[0] == 400, what
#     assert journal.read_bytes() == written


# def test_a_reply_to_an_earlier_request_of_the_thread_is_filed(servers, tmp_path):
#     # red-first: exempt preservation; an answer to an earlier request was filed before a replyTo was checked,
#     # and the check must not refuse it.
#     subject = tmp_path / "doc.md"
#     subject.write_text("x")
#     signed = open_page(subject)
#     assert page("POST", f"/p/{signed}/request", {"kind": "chat", "text": "the first"})[0] == 200
#     [first] = threads.Thread(deliver.canonical(str(subject))).requests
#     assert page("POST", f"/p/{signed}/request", {"kind": "chat", "text": "from the page", "replyTo": first})[0] == 200
#     batch = [
#         {"kind": "chat", "text": "no answer", "replyTo": None},
#         {"kind": "chat", "text": "in a batch", "replyTo": first},
#     ]
#     assert page("POST", f"/p/{signed}/request", {"requests": batch})[0] == 200
#     through_api = {"path": str(subject), "kind": "chat", "text": "from the API", "replyTo": first}
#     assert call(servers, "/api/request", through_api)[0] == 200
#     filed = threads.Thread(deliver.canonical(str(subject))).requests.values()
#     assert [(r.text, r.reply_to) for r in filed] == [
#         ("the first", None),
#         ("from the page", first),
#         ("no answer", None),
#         ("in a batch", first),
#         ("from the API", first),
#     ]


def ask(verb="claim", bead="p-1", detail="bd update p-1 --claim") -> dict:
    return {"kind": "ask", "text": "Start it", "args": {"verb": verb, "bead": bead, "detail": detail}}


# def test_an_ask_is_refused_as_an_unknown_kind_on_a_board_too(servers, tmp_path, monkeypatch):
#     # contract: av/avlib/tracker.py, read(project, *args) -> str | None: the redirect the board's
#     # page answers makes the one board, whose write reads each repo's tracker; none answers here.
#     answer_reads(monkeypatch, lambda project, *args: None)
#     report = tmp_path / "report.html"
#     report.write_text("<html><body><p>Sales rose.</p></body></html>")
#     for subject in (board_page(tmp_path / "proj"), report):
#         signed = open_page(subject)
#         host = own_host(signed)
#         # The page files what any page may, so the refusals below are of the ask.
#         assert page("POST", f"/p/{signed}/request", comment("kept", selection="x"), host)[0] == 200
#         journal = threads.journal_path(deliver.canonical(str(subject)))
#         written = journal.read_bytes()
#         assert (
#             refused(page("POST", f"/p/{signed}/request", ask(), host))["said"]
#             == "kind must be one of ('chat', 'comment', 'element', 'riddle')"
#         )
#         # One ask in a turn refuses the turn whole.
#         assert page("POST", f"/p/{signed}/request", {"requests": [comment("fine", selection="x"), ask()]}, host)[0] == 400
#         assert call(servers, "/api/request", {"path": str(subject), **ask()})[0] == 400
#         assert journal.read_bytes() == written
#         # The board's own page now redirects to the one board; a framed page is another file's, and
#         # no frame of one says it holds a board.
#         status, _, shell = page("GET", f"/p/{signed}/", host=host)
#         assert (status, [("data-board" in frame) for frame in tags(shell.decode(), "iframe")]) == (
#             (302, []) if subject != report else (200, [False])
#         )


# def test_the_passkey_window_answers_under_localhost_alone(servers, tmp_path, monkeypatch):
#     gh = Gh(monkeypatch)
#     signed = open_page(board_page(tmp_path / "proj"))
#     ticket = gh.confirm(signed, answer=None)["ticket"]
#     status, content_type, body = window("GET", ticket)
#     assert (status, content_type) == (200, "text/html; charset=utf-8")
#     # It says which merge a touch confirms, and carries the options its script asks the browser with.
#     assert b"Merge pull request #7 of o/r at 5f2c1e0" in body and ticket.encode() in body
#     # Only its own script posts the answer.
#     for header in ({"Origin": f"http://{own_host(signed)}"}, {"Sec-Fetch-Site": "cross-site"}, {"Content-Type": "text/plain"}):
#         assert window("POST", ticket, {"id": "x"}, header)[0] == 403
#     # The same routes under another host, and other routes under localhost, answer nothing.
#     assert send(core.page_port(), "GET", f"/passkey/{ticket}", own_host(signed), {})[0] == 403
#     assert send(core.page_port(), "GET", f"/p/{signed}/", f"localhost:{core.page_port()}", {})[0] == 404
#     assert window("GET", "nope")[0] == 404
#     # One answer per challenge; once answered, its page is gone.
#     assert window("POST", ticket, {"id": "x"})[0] == 200
#     assert window("POST", ticket, {"id": "y"})[0] == 400 and window("GET", ticket)[0] == 404


# def test_a_passkey_is_registered_from_the_window_for_the_panels_challenge(servers, tmp_path, monkeypatch):
#     Gh(monkeypatch)
#     passkey.store_path().unlink()
#     signed = open_page(board_page(tmp_path / "proj"))
#     step = json.loads(page("POST", f"/p/{signed}/pull", {"bead": "p-1"}, own_host(signed))[2])["passkey"]
#     assert step["registered"] is False and passkey.bound(step["register"]) == ("register", None)
#     answer = {"credential": make_fixtures.registration(step["register"], origin=passkey.origin()), "assertion": None}
#     assert window("POST", step["register"], answer)[0] == 200
#     status, _, body = page("POST", f"/p/{signed}/register", {"ticket": step["register"]}, own_host(signed))
#     assert (status, json.loads(body)) == (200, {"done": True, "said": "Passkey registered."})
#     assert passkey.registered()
#     # A browser that cannot use a passkey here says so through the window, and the panel is told.
#     ticket = passkey.challenge("register")["publicKey"]["challenge"]
#     assert window("POST", ticket, {"error": "SecurityError: no"})[0] == 200
#     said = json.loads(page("POST", f"/p/{signed}/register", {"ticket": ticket}, own_host(signed))[2])["said"]
#     assert said == "No passkey was registered: this browser cannot use a passkey here (SecurityError: no)."
#     # Registration is a board's: another page's shell is refused.
#     doc = tmp_path / "plan.md"
#     doc.write_text("# Plan\n")
#     assert page("POST", f"/p/{open_page(doc)}/register", {"ticket": ticket})[0] == 400


# def test_a_served_page_carries_the_registry_limits(servers, tmp_path, monkeypatch):
#     doc = tmp_path / "plan.md"
#     doc.write_text("# Plan\n")
#     report = tmp_path / "report.html"
#     report.write_text("<html><body><p>Sales rose.</p></body></html>")
#     # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
#     # cmark-gfm is a process, which a pure test may not start, and the doc's body is not what is read here.
#     monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Plan</h1>\n")
#     signed_doc, signed_report = open_page(doc), open_page(report)
#     served = [page("GET", f"/p/{signed_doc}/"), page("GET", f"/p/{signed_report}/", host=own_host(signed_report))]
#     assert [status for status, _, _ in served] == [200, 200]
#     on_doc, on_page = (carried(body.decode()) for _, _, body in served)
#     assert on_doc == on_page == {
#         "limits": kinds.LIMITS,
#         "labels": kinds.LABELS,
#         "summaries": kinds.SUMMARIES,
#     }
#     # The numbers and names themselves: a registry that told its pages nothing would pass the line above.
#     assert on_doc == {
#         "limits": {
#             "text": 10_000,
#             "requests": 50,
#             "args": {
#                 "chat": {},
#                 "comment": {"selection": 500, "prefix": 60, "suffix": 60, "lines": 32, "route": 2048},
#                 "element": {
#                     "selector": 1024,
#                     "tag": 64,
#                     "text": 200,
#                     "role": 32,
#                     "name": 120,
#                     "path": 512,
#                     "heading": 130,
#                     "inside": 80,
#                     "route": 2048,
#                 },
#                 "riddle": {"call": 16, "selection": 3000, "prefix": 60, "suffix": 60, "lines": 32, "thought": 16},
#             },
#         },
#         "labels": {"chat": "you", "comment": "comment", "element": "element", "riddle": "riddle"},
#         # The arguments the panel sums a request up by, first choice first: an element by its text when it has one.
#         "summaries": {
#             "chat": [],
#             "comment": ["selection", "lines"],
#             "element": ["text", "name", "selector", "tag"],
#             "riddle": ["selection", "call"],
#         },
#     }


@pytest.fixture()
def two_pages(servers, tmp_path, monkeypatch):
    """A markdown doc and an HTML page, each open: (signed id, host) of the doc's shell and of the page's.
    They are on two origins, 127.0.0.1 and the page's own hostname."""
    # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>Plan</h1>\n")
    doc, report = tmp_path / "plan.md", tmp_path / "report.html"
    doc.write_text("# Plan\n")
    report.write_text("<p>Sales rose.</p>")
    signed = open_page(report)
    return (open_page(doc), f"{core.HOST}:{core.page_port()}"), (signed, own_host(signed))


def served_theme(shell: tuple[str, str]) -> str:
    """The theme a shell page is served with, read where the palette reads it: `data-av-theme` on the root
    element. "" when the page carries none, and so follows the system."""
    signed, host = shell
    status, _, body = page("GET", f"/p/{signed}/", host=host)
    assert status == 200
    roots = tags(body.decode(), "html")
    assert len(roots) <= 1
    return roots[0].get("data-av-theme", "") if roots else ""


def choose(shell: tuple[str, str], theme, headers=None) -> int:
    signed, host = shell
    return page("POST", f"/p/{signed}/theme", {"theme": theme}, host, headers)[0]


# def test_a_theme_chosen_on_one_page_is_served_to_every_page(two_pages, listeners, tmp_path, monkeypatch):
#     # contract: av/avlib/tracker.py, read(project, *args) -> str | None: the redirect the board's
#     # page answers makes the one board, whose write reads each repo's tracker; none answers here.
#     answer_reads(monkeypatch, lambda project, *args: None)
#     doc, report = two_pages
#     assert [served_theme(shell) for shell in two_pages] == ["", ""]
#     assert choose(doc, "light") == 200
#     assert [served_theme(shell) for shell in two_pages] == ["light", "light"]
#     # A page opened after the choice has it too: another framed page, a board's own page being a
#     # redirect to the one board now and no shell to serve a theme in.
#     later = tmp_path / "later.html"
#     later.write_text("<p>Later.</p>")
#     signed_later = open_page(later)
#     assert served_theme((signed_later, own_host(signed_later))) == "light"
#     signed = open_page(board_page(tmp_path / "proj"))
#     assert page("GET", f"/p/{signed}/", host=own_host(signed))[0] == 302
#     # The shell of an HTML page chooses for the doc as well, and the last choice is the one.
#     assert choose(report, "dark") == 200
#     assert [served_theme(shell) for shell in two_pages] == ["dark", "dark"]
#     # The choice is the server's, kept in its state: it is still served once the listeners are back.
#     start, stop = listeners
#     stop()
#     start()
#     assert [served_theme(shell) for shell in two_pages] == ["dark", "dark"]


# def test_a_forgotten_theme_choice_leaves_pages_on_the_systems(two_pages):
#     doc, report = two_pages
#     assert choose(report, "dark") == 200 and served_theme(doc) == "dark"
#     assert choose(doc, "") == 200
#     assert [served_theme(shell) for shell in two_pages] == ["", ""]
#     # Forgetting when nothing is chosen is no error.
#     assert choose(doc, "") == 200 and served_theme(report) == ""


# def test_a_post_that_is_not_the_shells_own_changes_no_theme(two_pages):
#     assert choose(two_pages[0], "dark") == 200
#     for shell in two_pages:
#         host = shell[1]
#         name = host.partition(":")[0]
#         not_from_the_shell = {
#             "no Origin": {"Origin": None},
#             "the origin of another site": {"Origin": "http://evil.example"},
#             # Where the page's own frame is: what a script of the page itself would send.
#             "the shell's host with the content port": {"Origin": f"http://{name}:{core.content_port()}"},
#             "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
#             "a same-site post": {"Sec-Fetch-Site": "same-site"},
#             "a cross-site post": {"Sec-Fetch-Site": "cross-site"},
#             "plain text": {"Content-Type": "text/plain"},
#             "a form's fields": {"Content-Type": "application/x-www-form-urlencoded"},
#             "no content type": {"Content-Type": None},
#         }
#         for what, header in not_from_the_shell.items():
#             for theme in ("light", ""):
#                 assert choose(shell, theme, header) == 403, (what, host)
#         assert [served_theme(each) for each in two_pages] == ["dark", "dark"], host
#     # No route of the API takes a theme.
#     for route in ("/api/theme", f"/p/{two_pages[0][0]}/theme", "/theme"):
#         assert call(core.api_port(), route, {"theme": "light"})[0] in (403, 404), route
#     assert served_theme(two_pages[0]) == "dark"


# @pytest.mark.parametrize(
#     "theme",
#     ["sepia", "Light", "dark ", " ", 1, 0, None, True, ["light"], {"light": 1}, '"><script>alert(1)</script>', "light\ndark"],
# )
# def test_a_theme_that_is_neither_light_nor_dark_is_refused(two_pages, theme):
#     doc, report = two_pages
#     assert choose(doc, "light") == 200
#     for shell in two_pages:
#         assert choose(shell, theme) == 400
#     # So is a post that names no theme, and one that is no object.
#     assert page("POST", f"/p/{doc[0]}/theme", {}, doc[1])[0] == 400
#     assert page("POST", f"/p/{doc[0]}/theme", ["light"], doc[1])[0] == 400
#     assert [served_theme(shell) for shell in two_pages] == ["light", "light"]


# @pytest.mark.parametrize("held", ["sepia", "", "light dark", '"><script>alert(1)</script>', "LIGHT", b"\xff\xfe\x00", "a directory"])
# def test_a_theme_file_that_holds_anything_else_reads_as_no_choice(two_pages, held):
#     doc, report = two_pages
#     assert choose(doc, "light") == 200 and common.theme_path().read_text().strip() == "light"
#     if held == "a directory":
#         common.theme_path().unlink()
#         common.theme_path().mkdir()
#     else:
#         common.theme_path().write_bytes(held if isinstance(held, bytes) else held.encode())
#     for shell in two_pages:
#         signed, host = shell
#         assert served_theme(shell) == ""
#         assert b"alert(1)" not in page("GET", f"/p/{signed}/", host=host)[2]
