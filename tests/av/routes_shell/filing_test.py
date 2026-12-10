"""routes/shell.py, what a page files: one request or a batch, the ids a turn carries, what the kinds
registry refuses, a reply to an earlier request, and the origin a post must come from. In-process
servers, no subprocess."""

import http.client
import json

import pytest
from avlib import claude, core, deliver, kinds, threads
from fake_bd import answer_reads
from opened import open_page
from server_doubles_support import board_page
from server_support import as_the_shell, call, comment, element, own_host, page, refused, send, tags
from shell_support import ask, post_batch

pytestmark = pytest.mark.pure

# Two ids in the form av makes, as a sender gives them.
FIRST, SECOND = "0123456789abcdef01234567", "89abcdef0123456789abcdef"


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


def test_drafted_comments_reach_the_agent_as_one_message(servers, tmp_path, monkeypatch):
    """Several comments sent together are one delivery, so the agent handles them in one turn."""
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    sent = []
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/fake.sock")
    monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
    _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
    signed = json.loads(shown)["id"]
    drafts = [
        {"kind": "comment", "text": "tighten this", "args": {"selection": "the intro"}},
        {"kind": "comment", "text": "cut this", "args": {"selection": "the aside"}},
        {"kind": "chat", "text": "and check the title"},
    ]
    # red-first: exempt preservation; what it checks is as it was. Only its post changed: it now carries the
    # headers of a post from the page's own shell, which the filing endpoint requires.
    c = http.client.HTTPConnection(core.HOST, core.page_port())
    c.request("POST", f"/p/{signed}/request", json.dumps({"requests": drafts}), as_the_shell())
    r = c.getresponse()
    body = json.loads(r.read())
    assert r.status == 200
    assert len(body["requests"]) == 3 and body["agentConnected"] is True
    assert len(sent) == 1
    for text in ("tighten this", "cut this", "and check the title"):
        assert text in sent[0]
    assert sent[0].count("Request ") == 3
    from avlib import threads

    assert [r.status for r in threads.Thread(str(subject)).requests.values()] == ["waiting"] * 3


def test_a_shell_retry_after_restart_does_not_send_the_turn_again(servers, listeners, tmp_path, monkeypatch):
    subject = tmp_path / "report.html"
    subject.write_text("<p>The first paragraph.</p>")
    sent = []
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/fake.sock")
    monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
    status, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
    assert status == 200, shown
    signed = json.loads(shown)["id"]
    route = f"/p/{signed}/request"
    host = own_host(signed)
    request_id = "0123456789abcdef01234567"
    request = comment("Tighten this paragraph", selection="The first paragraph.") | {"id": request_id}
    turn = {"requests": [request]}

    assert page("POST", route, turn, host)[0] == 200
    start, stop = listeners
    stop()
    start()

    status, _, body = page("POST", route, turn, host)
    assert status == 200, body
    assert json.loads(body)["requests"] == [{"id": request_id, "kind": "comment", "status": "waiting"}]
    [message] = sent
    assert f"Request {request_id}: a passage" in message
    assert "comment: Tighten this paragraph" in message

    status, _, body = page("POST", route, {"requests": [request, request | {"text": "A different edit"}]}, host)
    assert status == 400, body
    assert "two requests of one turn must not carry the same id" in body.decode()
    assert sent == [message]


def test_a_batch_with_a_bad_request_files_none_of_it(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
    signed = json.loads(shown)["id"]
    # a server that refused every batch would pass the rest of this test, so take one first
    assert post_batch(signed, [comment("kept", selection="x")]) == 200
    fine = comment("fine", selection="x")
    assert post_batch(signed, [fine, {"kind": "nonsense", "text": "bad kind"}]) == 400
    assert post_batch(signed, [fine, comment("its passage is over the cap", selection="s" * 501), fine]) == 400
    assert [r.text for r in threads.Thread(str(subject)).requests.values()] == ["kept"]


def test_a_batch_over_the_turn_cap_is_refused_whole(servers, tmp_path):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    signed = open_page(subject)
    turn = [comment(f"comment {n}", selection="x") for n in range(51)]
    assert post_batch(signed, turn) == 400
    assert threads.Thread(deliver.canonical(str(subject))).requests == {}
    assert post_batch(signed, turn[:50]) == 200
    assert [r.text for r in threads.Thread(deliver.canonical(str(subject))).requests.values()] == [
        f"comment {n}" for n in range(50)
    ]


@pytest.mark.parametrize("requests", [5, "abc", {"kind": "chat", "text": "x"}, [], None])
def test_a_batch_that_is_not_a_list_of_requests_is_refused(servers, tmp_path, monkeypatch, requests):
    """Any page script can post here, so a malformed batch gets a 400, not a crashed handler."""
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    monkeypatch.setattr(claude, "socket_for", lambda sid: None)
    _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
    signed = json.loads(shown)["id"]
    assert post_batch(signed, [{"kind": "chat", "text": "a well-formed batch is taken"}]) == 200
    assert post_batch(signed, requests) == 400


def test_a_batch_posted_twice_with_its_ids_is_filed_and_sent_once(servers, tmp_path, monkeypatch):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    sent = []
    monkeypatch.setattr(claude, "socket_for", lambda sid: "/tmp/fake.sock")
    monkeypatch.setattr(claude, "post", lambda sock, text: sent.append(text))
    _, shown = call(servers, "/api/show", {"path": str(subject), "harness": "claude", "session_id": "s1"})
    signed = json.loads(shown)["id"]
    turn = [{"kind": "chat", "text": "one", "id": FIRST}, comment("two", selection="a word") | {"id": SECOND}]
    answers = [page("POST", f"/p/{signed}/request", {"requests": turn}) for _ in range(2)]
    assert [status for status, _, _ in answers] == [200, 200]
    answered = [[request["id"] for request in json.loads(body)["requests"]] for _, _, body in answers]
    assert answered == [[FIRST, SECOND]] * 2
    assert list(threads.Thread(deliver.canonical(str(subject))).requests) == [FIRST, SECOND]
    assert len(sent) == 1


def test_a_batch_that_names_an_id_twice_is_refused_whole(servers, tmp_path):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    signed = open_page(subject)
    # a server that refused every batch would pass the rest of this test, so take one first
    assert post_batch(signed, [{"kind": "chat", "text": "kept", "id": FIRST}]) == 200
    twice = [{"kind": "chat", "text": "one", "id": SECOND}, {"kind": "chat", "text": "two", "id": SECOND}]
    assert post_batch(signed, twice) == 400
    assert [r.text for r in threads.Thread(deliver.canonical(str(subject))).requests.values()] == ["kept"]


def test_a_filing_post_that_is_not_a_same_origin_json_post_is_refused(servers, tmp_path):
    doc, report, other = (tmp_path / name for name in ("plan.md", "report.html", "other.html"))
    doc.write_text("# Plan\n")
    for file in (report, other):
        file.write_text("<p>Sales rose.</p>")
    signed_doc, signed_report, signed_other = (open_page(file) for file in (doc, report, other))
    shells = {doc: (signed_doc, f"{core.HOST}:{core.page_port()}"), report: (signed_report, own_host(signed_report))}
    for subject, (signed, host) in shells.items():
        name = host.partition(":")[0]
        not_from_the_shell = {
            "the origin of another site": {"Origin": "http://evil.example"},
            "the origin of another page's shell": {"Origin": f"http://{own_host(signed_other)}"},
            "a null origin": {"Origin": "null"},
            "the shell's host with no port": {"Origin": f"http://{name}"},
            # Where the page's own frame is.
            "the shell's host with the content port": {"Origin": f"http://{name}:{core.content_port()}"},
            "the shell's host with the API port": {"Origin": f"http://{name}:{core.api_port()}"},
            "the shell's host under https": {"Origin": f"https://{host}"},
            "no Origin": {"Origin": None},
            "no Sec-Fetch-Site": {"Sec-Fetch-Site": None},
            # What a browser says of a post from the page's frame: the same host on another port.
            "a same-site post": {"Sec-Fetch-Site": "same-site"},
            "a cross-site post": {"Sec-Fetch-Site": "cross-site"},
            "a post no page made": {"Sec-Fetch-Site": "none"},
            # The three content types a form or a beacon can send to another origin unasked.
            "plain text": {"Content-Type": "text/plain"},
            "a form's fields": {"Content-Type": "application/x-www-form-urlencoded"},
            "a form's parts": {"Content-Type": "multipart/form-data; boundary=x"},
            "no content type": {"Content-Type": None},
        }
        path = f"/p/{signed}/request"
        assert page("POST", path, {"kind": "chat", "text": "from the shell"}, host)[0] == 200
        as_utf8 = {"Content-Type": "application/json; charset=utf-8"}
        assert page("POST", path, {"kind": "chat", "text": "from the shell too"}, host, as_utf8)[0] == 200
        journal = threads.journal_path(deliver.canonical(str(subject)))
        written = journal.read_bytes()
        for what, header in not_from_the_shell.items():
            assert page("POST", path, {"kind": "chat", "text": what}, host, header)[0] == 403, (what, host)
            in_a_batch = {"requests": [{"kind": "chat", "text": what}]}
            assert page("POST", path, in_a_batch, host, header)[0] == 403, (what, host)
        assert journal.read_bytes() == written, host


def test_a_post_a_frame_can_make_files_nothing(servers, tmp_path):
    # red-first: exempt preservation; each of these posts was refused before a page ran in a frame. This pins
    # that the frame's origin, which holds the page id and is on the page's own host, opens none of them.
    reports = []
    for name in ("north", "south"):
        (tmp_path / name).mkdir()
        reports.append(tmp_path / name / "report.html")
        reports[-1].write_text("<p>Sales rose.</p>")
    signed, signed_other = (open_page(report) for report in reports)
    # A server that filed nothing at all would pass the rest of this test, so each page's shell files first.
    for own in (signed, signed_other):
        assert page("POST", f"/p/{own}/request", {"kind": "chat", "text": "from the shell"}, own_host(own))[0] == 200
    journals = [threads.journal_path(deliver.canonical(str(report))) for report in reports]
    written = [journal.read_bytes() for journal in journals]

    # A frame knows its own hostname, and so its page id, and can work out the ports. It does not know the
    # signed id: its referrer is empty.
    page_id, other_id = (own.partition(".")[0] for own in (signed, signed_other))
    shell, content, api = core.page_port(), core.content_port(), core.api_port()
    request = {"kind": "chat", "text": "from the frame", "path": str(reports[0])}
    # (port, the Host header, path, what a browser says of a post there from the frame)
    reached = [
        (shell, f"{page_id}.localhost:{shell}", "/request", "same-site"),
        (shell, f"{page_id}.localhost:{shell}", f"/p/{page_id}/request", "same-site"),
        (shell, f"{page_id}.localhost:{shell}", f"/p/{page_id}./request", "same-site"),
        (api, f"{core.HOST}:{api}", "/api/request", "cross-site"),
        (content, f"{other_id}.localhost:{content}", "/request", "cross-site"),
        (content, f"{other_id}.localhost:{content}", "/report.html", "cross-site"),
    ]
    for port, host, path, site in reached:
        for content_type in ("application/json", "text/plain"):
            headers = {
                "Content-Type": content_type,
                "Origin": f"http://{page_id}.localhost:{content}",
                "Sec-Fetch-Site": site,
            }
            status, _, _ = send(port, "POST", path, host, headers, request)
            assert status >= 400, (host, path, content_type)
    assert [journal.read_bytes() for journal in journals] == written
    assert sorted(journals[0].parent.iterdir()) == sorted(journals), "no other thread was written either"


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


@pytest.mark.parametrize("refused", REFUSED.values(), ids=list(REFUSED))
def test_a_request_the_registry_refuses_is_answered_400_and_not_written(servers, tmp_path, refused):
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    signed = open_page(subject)
    # a server that refused every request would pass the rest of this test, so each origin takes one first
    assert page("POST", f"/p/{signed}/request", comment("kept", selection="x"))[0] == 200
    assert call(servers, "/api/request", {"path": str(subject), **comment("kept too", lines="3")})[0] == 200
    # and an element with every argument at its cap: one refused below is refused for the one thing wrong with it
    at_the_caps = {name: "x" * cap for name, cap in kinds.KINDS["element"].caps.items()}
    assert page("POST", f"/p/{signed}/request", element("kept as well", **at_the_caps))[0] == 200
    journal = threads.journal_path(deliver.canonical(str(subject)))
    written = journal.read_bytes()
    assert page("POST", f"/p/{signed}/request", refused)[0] == 400
    assert page("POST", f"/p/{signed}/request", {"requests": [refused]})[0] == 400
    assert call(servers, "/api/request", {"path": str(subject), **refused})[0] == 400
    assert journal.read_bytes() == written


def test_an_element_request_without_a_selector_is_filed_with_its_text(servers, tmp_path):
    subject = tmp_path / "report.html"
    subject.write_text("<p>Sales rose.</p>")
    signed = open_page(subject)
    # What the shell files for an element no selector matches alone: no selector argument at all.
    described = {
        "tag": "button",
        "text": "Save changes",
        "role": "button",
        "name": "Save the profile",
        "path": "main > form > button",
        "heading": "Account",
        "inside": 'form "Profile"',
    }
    filed_by_the_page = page(
        "POST", f"/p/{signed}/request", element("Make it secondary.", **described), own_host(signed)
    )
    assert filed_by_the_page[0] == 200
    through_the_api = {"path": str(subject), **element("And this one.", text="Cancel")}
    assert call(servers, "/api/request", through_the_api)[0] == 200
    held = threads.Thread(deliver.canonical(str(subject))).requests.values()
    assert [(r.kind, r.text, r.args) for r in held] == [
        ("element", "Make it secondary.", described),
        ("element", "And this one.", {"text": "Cancel"}),
    ]


def test_a_reply_to_that_names_no_request_of_the_thread_is_refused(servers, tmp_path):
    subject, other = tmp_path / "doc.md", tmp_path / "other.md"
    for file in (subject, other):
        file.write_text("x")
    signed = open_page(subject)
    # a server that refused every request would pass the rest of this test, so each origin takes one first
    assert page("POST", f"/p/{signed}/request", {"kind": "chat", "text": "the first"})[0] == 200
    assert call(servers, "/api/request", {"path": str(other), "kind": "chat", "text": "in another thread"})[0] == 200
    [first] = threads.Thread(deliver.canonical(str(subject))).requests
    [elsewhere] = threads.Thread(deliver.canonical(str(other))).requests
    journal = threads.journal_path(deliver.canonical(str(subject)))
    written = journal.read_bytes()
    fine = {"kind": "chat", "text": "fine on its own"}
    refused = {
        "a number": 5,
        "a list": [first],
        "an object": {"id": first},
        "an empty string": "",
        "a string naming no request": first[:-1],
        "a request of another thread": elsewhere,
    }
    for what, reply_to in refused.items():
        answer = {"kind": "chat", "text": "an answer", "replyTo": reply_to}
        assert page("POST", f"/p/{signed}/request", answer)[0] == 400, what
        assert page("POST", f"/p/{signed}/request", {"requests": [fine, answer]})[0] == 400, what
        assert call(servers, "/api/request", {"path": str(subject), **answer})[0] == 400, what
    assert journal.read_bytes() == written


def test_a_reply_to_an_earlier_request_of_the_thread_is_filed(servers, tmp_path):
    # red-first: exempt preservation; an answer to an earlier request was filed before a replyTo was checked,
    # and the check must not refuse it.
    subject = tmp_path / "doc.md"
    subject.write_text("x")
    signed = open_page(subject)
    assert page("POST", f"/p/{signed}/request", {"kind": "chat", "text": "the first"})[0] == 200
    [first] = threads.Thread(deliver.canonical(str(subject))).requests
    assert page("POST", f"/p/{signed}/request", {"kind": "chat", "text": "from the page", "replyTo": first})[0] == 200
    batch = [
        {"kind": "chat", "text": "no answer", "replyTo": None},
        {"kind": "chat", "text": "in a batch", "replyTo": first},
    ]
    assert page("POST", f"/p/{signed}/request", {"requests": batch})[0] == 200
    through_api = {"path": str(subject), "kind": "chat", "text": "from the API", "replyTo": first}
    assert call(servers, "/api/request", through_api)[0] == 200
    filed = threads.Thread(deliver.canonical(str(subject))).requests.values()
    assert [(r.text, r.reply_to) for r in filed] == [
        ("the first", None),
        ("from the page", first),
        ("no answer", None),
        ("in a batch", first),
        ("from the API", first),
    ]


def test_an_ask_is_refused_as_an_unknown_kind_on_a_board_too(servers, tmp_path, monkeypatch):
    # contract: av/avlib/tracker.py, read(project, *args) -> str | None: the redirect the board's
    # page answers makes the one board, whose write reads each repo's tracker; none answers here.
    answer_reads(monkeypatch, lambda project, *args: None)
    report = tmp_path / "report.html"
    report.write_text("<html><body><p>Sales rose.</p></body></html>")
    for subject in (board_page(tmp_path / "proj"), report):
        signed = open_page(subject)
        host = own_host(signed)
        # The page files what any page may, so the refusals below are of the ask.
        assert page("POST", f"/p/{signed}/request", comment("kept", selection="x"), host)[0] == 200
        journal = threads.journal_path(deliver.canonical(str(subject)))
        written = journal.read_bytes()
        assert (
            refused(page("POST", f"/p/{signed}/request", ask(), host))["said"]
            == "kind must be one of ('chat', 'comment', 'element', 'riddle')"
        )
        # One ask in a turn refuses the turn whole.
        assert (
            page("POST", f"/p/{signed}/request", {"requests": [comment("fine", selection="x"), ask()]}, host)[0] == 400
        )
        assert call(servers, "/api/request", {"path": str(subject), **ask()})[0] == 400
        assert journal.read_bytes() == written
        # The board's own page now redirects to the one board; a framed page is another file's, and
        # no frame of one says it holds a board.
        status, _, shell = page("GET", f"/p/{signed}/", host=host)
        assert (status, [("data-board" in frame) for frame in tags(shell.decode(), "iframe")]) == (
            (302, []) if subject != report else (200, [False])
        )
