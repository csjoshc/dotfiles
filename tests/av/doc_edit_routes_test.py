"""The edit routes of a doc page (routes/doc_edit.py, wired in routes/shell.py), its `doc` event and the
sweep of the copies: who may read and write a doc through its page, what a save answers, and what an open
page is sent. The real listeners (the `servers` fixture in conftest.py), real files under tmp_path, and the
real queue of a page's events; the request helpers are in server_support.py. Not marked pure: a save and a
publish render the doc, which starts cmark-gfm."""

import hashlib
import http.client
import json
import os
import queue
import threading
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pytest
from avlib import core, deliver, diff, registry, render, server
from avlib.routes import doc_edit
from opened import frame_host, open_page
from server_support import as_the_shell, board_page, open_app, own_host, page, send

PLAN = b"# Plan\n\nOne.\n\nTwo.\n"
WRITTEN = b"# Plan\n\nWritten.\n\nTwo.\n"


def rev(data: bytes) -> str:
    """A file's revision, worked out here: the SHA-256 of its bytes, in hex."""
    return hashlib.sha256(data).hexdigest()


def answered(kind: str | None, body: bytes) -> Any:
    """An answer's JSON, or the words of a refusal."""
    return json.loads(body) if kind == "application/json" else body.decode()


def source(signed: str, host: str | None = None) -> tuple[int, Any]:
    """(status, answer) of `GET source`, asked as a page's own shell asks: under 127.0.0.1, where a markdown
    doc is, unless the test names another host."""
    host = host or f"{core.HOST}:{core.page_port()}"
    status, kind, body = send(core.page_port(), "GET", f"/p/{signed}/source", host, {"Sec-Fetch-Site": "same-origin"})
    return status, answered(kind, body)


def save(signed: str, body: object, host: str | None = None, headers: dict | None = None) -> tuple[int, Any]:
    """(status, answer) of `POST save`, posted as a page's own shell posts; `headers` replaces one of its
    headers, and None as a value leaves that one out."""
    status, kind, answer = page("POST", f"/p/{signed}/save", body, host, headers)
    return status, answered(kind, answer)


def drew(signed: str) -> str:
    """The revision a page drew: what `source` answers it now."""
    status, answer = source(signed)
    assert status == 200, answer
    return answer["rev"]


def a_save(drawn: str) -> dict:
    """A well-formed save of PLAN's third line, from a page that drew the revision `drawn`."""
    return {"lines": "3", "was": "One.", "text": "Written.", "rev": drawn}


# What a_save is answered when it lands on PLAN, which is WRITTEN from then on.
LANDED = (200, {"ok": True, "lines": "3", "rev": rev(WRITTEN)})


def a_doc(folder: Path, data: bytes = PLAN, name: str = "plan.md") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    return path


def held(folder: Path) -> dict[str, object]:
    """Everything under a folder: each file's bytes, each link's target, each folder. A write, a temporary
    file left behind and a link replaced by a file all show here."""
    found: dict[str, object] = {}
    for path in sorted(folder.rglob("*")):
        if path.is_symlink():
            found[str(path.relative_to(folder))] = ("a link to", os.readlink(path))
        else:
            found[str(path.relative_to(folder))] = path.read_bytes() if path.is_file() else "a folder"
    return found


def copies(tmp_path: Path) -> Path:
    """Where the copies are kept: the state directory of the test is tmp_path/state (conftest.py)."""
    return tmp_path / "state" / "backups"


@pytest.fixture()
def events():
    """listen(signed): the queue of one open page, as its event stream takes it (deliver.subscribe). What a
    publish puts there is what that page is sent."""
    open_pages: list[tuple[str, queue.Queue]] = []

    def listen(signed: str) -> queue.Queue:
        open_pages.append((signed, deliver.subscribe(signed)))
        return open_pages[-1][1]

    yield listen
    for signed, waiting in open_pages:
        deliver.unsubscribe(signed, waiting)


def sent(waiting: queue.Queue) -> list[tuple[str, dict]]:
    """The events a page was sent since the last look, in order. A save publishes before it answers, and a
    publish returns once the event is in the queue, so nothing is waited for."""
    found = []
    while not waiting.empty():
        found.append(waiting.get_nowait())
    return found


def event_of(word: str) -> dict:
    """What a page is sent for a doc of a heading and the one paragraph `<word>.`: its render as cmark-gfm
    prints it, its text and its revision."""
    text = f"# Plan\n\n{word}.\n"
    html = f'<h1 data-sourcepos="1:1-1:6">Plan</h1>\n<p data-sourcepos="3:1-3:{len(word) + 1}">{word}.</p>\n'
    return {"html": html, "text": text, "rev": rev(text.encode()), "editable": True, "why": "", "layout": "plain"}


def elements(html: str) -> list[tuple[str, dict]]:
    """Each element of a document with its attributes, in document order."""
    found: list[tuple[str, dict]] = []

    class Elements(HTMLParser):
        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            found.append((tag, dict(attrs)))

    Elements().feed(html)
    return found


def test_source_answers_the_path_the_text_and_its_revision_from_one_read(servers, tmp_path):
    # A byte-order mark and CRLF ends: the text has neither, and the revision is of the bytes as they are.
    data = b"\xef\xbb\xbf# Plan\r\n\r\nOne.\r\n"
    doc = a_doc(tmp_path / "notes", data)
    # Opened through a link to its folder: the answer names the canonical path.
    (tmp_path / "way").symlink_to(tmp_path / "notes", target_is_directory=True)
    signed = open_page(tmp_path / "way" / "plan.md")
    assert source(signed) == (
        200,
        {"path": str(doc), "text": "# Plan\n\nOne.\n", "rev": rev(data), "editable": True, "why": ""},
    )

    # One read: while a writer swaps the file between two texts, each answer is one of the two, whole. An
    # answer with the text of one and the revision of the other would have come from two reads.
    texts = {rev(text.encode()): text for text in ("first\n", "second, and longer\n")}
    doc.write_text("first\n")
    stop = threading.Event()

    def swap():
        staged = tmp_path / "notes" / "staged"
        while not stop.is_set():
            for text in texts.values():
                staged.write_text(text)
                os.replace(staged, doc)

    writer = threading.Thread(target=swap)
    writer.start()
    try:
        answers = [source(signed)[1] for _ in range(40)]
    finally:
        stop.set()
        writer.join()
    assert [answer["text"] for answer in answers] == [texts.get(answer["rev"]) for answer in answers]


# def test_source_is_answered_to_the_pages_own_shell_only(servers, tmp_path):
#     doc = a_doc(tmp_path, b"# Plan\n\nThe launch code is 0451.\n")
#     signed = open_page(doc)
#     host, path = f"{core.HOST}:{core.page_port()}", f"/p/{signed}/source"
#     # What a browser says of a request, which no script can change.
#     not_the_shell = {
#         "a page of another site": "cross-site",
#         "the page's own frame, or another port of its host": "same-site",
#         "an address typed into the browser, or a request no page made": "none",
#         "no such header": None,
#     }
#     for what, site in not_the_shell.items():
#         status, kind, body = send(core.page_port(), "GET", path, host, {"Sec-Fetch-Site": site})
#         assert (status, kind) == (403, "text/plain"), what
#         assert b"0451" not in body, what
#
#     c = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
#     c.request("GET", path, headers={"Sec-Fetch-Site": "same-origin"})
#     answer = c.getresponse()
#     assert answer.status == 200 and json.loads(answer.read())["text"] == "# Plan\n\nThe launch code is 0451.\n"
#     assert answer.headers.get_content_type() == "application/json"
#     # No header that lets a page of another origin read the answer.
#     assert [name for name in answer.headers if name.lower().startswith("access-control-")] == []


# def test_only_a_markdown_doc_answers_the_edit_routes(servers, tmp_path):
#     work = tmp_path / "work"
#     html = b"<p>Sales rose.</p>\n"
#     changes = diff.page_path(work / "repo", [])
#     files = {
#         "an HTML page": a_doc(work / "site", html, "report.html"),
#         "a diff": a_doc(changes.parent, html, changes.name),
#         "a board": board_page(work / "proj"),
#     }
#     (work / "app").mkdir()
#
#     def a_save_of(file: Path) -> dict:
#         """A save that would land if the route took this page's file: of its one line, with its revision."""
#         return {"lines": "1", "was": file.read_text().rstrip("\n"), "text": "Written.", "rev": rev(file.read_bytes())}
#
#     posted = {what: (open_page(file), a_save_of(file)) for what, file in files.items()}
#     # An app has no file: its save is the form that adds a line.
#     app = open_app(servers, work / "app")["id"]
#     posted["an app"] = (app, {"lines": "1", "was": "", "text": "Written.", "rev": rev(b"")})
#     doc = a_doc(work / "notes")
#     signed = open_page(doc)
#     before = held(work)
#
#     for what, (other, body) in posted.items():
#         assert source(other, own_host(other))[0] == 404, what
#         assert save(other, body, own_host(other))[0] == 400, what
#         assert held(work) == before, what
#     assert not copies(tmp_path).exists()
#
#     read = {"path": str(doc), "text": PLAN.decode(), "rev": rev(PLAN), "editable": True, "why": ""}
#     assert source(signed) == (200, read)
#     assert save(signed, a_save(rev(PLAN))) == LANDED
#     assert held(work) == {**before, "notes/plan.md": WRITTEN}


# def test_a_save_to_a_file_av_will_not_edit_is_refused_with_its_reason(servers, tmp_path, events):
#     def a_link(doc: Path) -> None:
#         # The file it names holds the same bytes: a save that followed the link would land there.
#         named = a_doc(doc.parent / "elsewhere")
#         doc.unlink()
#         doc.symlink_to(named)
#
#     def a_folder(doc: Path) -> None:
#         doc.unlink()
#         doc.mkdir()
#
#     # What the file becomes after its page drew it, and what the save is told.
#     cases = {
#         "read-only on disk": (lambda doc: doc.chmod(0o444), "read-only on disk"),
#         "not UTF-8": (lambda doc: doc.write_bytes(b"# Plan\n\nOne.\n\nTwo, in Latin-1: caf\xe9.\n"), "not UTF-8"),
#         "gone from disk": (Path.unlink, "plan.md is gone from disk"),
#         "now a link": (a_link, "plan.md is now a link or a folder"),
#         "now a directory": (a_folder, "plan.md is now a link or a folder"),
#     }
#     told = {}
#     for what, (become, said) in cases.items():
#         folder = tmp_path / "work" / what
#         doc = a_doc(folder)
#         signed = open_page(doc)
#         waiting = events(signed)
#         body = a_save(drew(signed))
#         become(doc)
#         before = held(folder)
#         assert save(signed, body) == (400, {"done": False, "changed": False, "said": said}), what
#         assert held(folder) == before, what
#         told[what] = sent(waiting)
#     assert not copies(tmp_path).exists()
#     # The page is not told that its file is gone: the save's answer says so.
#     assert told["gone from disk"] == [] and told["now a directory"] == []


# def test_a_malformed_save_is_refused_and_nothing_is_written(servers, tmp_path):
#     folder = tmp_path / "work"
#     doc = a_doc(folder)
#     signed = open_page(doc)
#     drawn = drew(signed)
#     good = a_save(drawn)
#
#     def without(key: str) -> dict:
#         return {name: value for name, value in good.items() if name != key}
#
#     malformed: dict[str, object] = {
#         "a list": [good],
#         "a string": "lines=3&was=One.&text=Written.",
#         "no lines": without("lines"),
#         "no was": without("was"),
#         "no text": without("text"),
#         "no rev": without("rev"),
#         "lines that is a number": {**good, "lines": 3},
#         "was that is null": {**good, "was": None},
#         "text that is null": {**good, "text": None},
#         "text that is a number": {**good, "text": 0},
#         "rev that is a number": {**good, "rev": 0},
#         "line 0": {**good, "lines": "0"},
#         "a span that ends before it starts": {**good, "lines": "5-3"},
#         "letters for lines": {**good, "lines": "a-b"},
#         "a line below 1": {**good, "lines": "-1"},
#         "a span with no end": {**good, "lines": "1-"},
#         "a line number of 30 digits": {**good, "lines": "3" + "0" * 29},
#         "a line number of 10 digits": {**good, "lines": "3000000000"},
#         "a digit of another script": {**good, "lines": "\u0663"},
#         "a line end after the number": {**good, "lines": "3\n"},
#         "an empty was with a span of two lines": {**good, "lines": "3-4", "was": ""},
#         "an empty rev": {**good, "rev": ""},
#         "a rev of 63 digits": {**good, "rev": drawn[:63]},
#         "a rev of 65 digits": {**good, "rev": drawn + "0"},
#         "a rev with a letter that is no hex digit": {**good, "rev": "g" + drawn[1:]},
#         "text with a lone surrogate": {**good, "text": "Written \ud800."},
#         "was with a lone surrogate": {**good, "was": "One \udfff."},
#         "text with a CR": {**good, "text": "Written.\r"},
#         "text that starts with a BOM": {**good, "text": "\ufeffWritten."},
#     }
#     before = held(folder)
#     for what, body in malformed.items():
#         status, answer = save(signed, body)
#         assert status == 400, what
#         # The page shows the words inside a sentence of its own.
#         assert answer["said"] and not answer["said"].endswith("."), what
#         assert held(folder) == before, what
#     # Not JSON: the server is told that the body ends after its first nine bytes, `{"lines":`.
#     assert save(signed, good, headers={"Content-Length": 9})[0] == 400
#     assert held(folder) == before
#     assert not copies(tmp_path).exists()
#
#     # Each body above is this one but for what its name says, and this one is written. The hex digits of
#     # a revision are taken in either case.
#     assert save(signed, {**good, "rev": drawn.upper()}) == LANDED
#     assert doc.read_bytes() == WRITTEN
#
#     # A malformed revision is refused before the path is looked at: for a doc that is gone it is still
#     # 400, and a well-formed save there is told that the doc is gone.
#     doc.unlink()
#     assert save(signed, {**good, "rev": drawn[:63]})[0] == 400
#     assert save(signed, good) == (400, {"done": False, "changed": False, "said": "plan.md is gone from disk"})


# def test_a_body_over_the_cap_is_refused_before_it_is_read(servers, tmp_path):
#     folder = tmp_path / "work"
#     doc = a_doc(folder)
#     signed = open_page(doc)
#     body = {**a_save(drew(signed)), "text": ""}
#     body["text"] = "x" * (4_000_000 - len(json.dumps(body)))
#     assert len(json.dumps(body).encode()) == 4_000_000
#     landed = b"# Plan\n\n" + body["text"].encode() + b"\n\nTwo.\n"
#     assert save(signed, body) == (200, {"ok": True, "lines": "3", "rev": rev(landed)})
#     assert doc.read_bytes() == landed
#
#     # One byte more is refused by its length alone. The server is sent the head of the post and no byte
#     # of its body, and answers all the same: one that read before it refused would wait for the body.
#     before = held(folder)
#     assert save(signed, None, headers={"Content-Length": 4_000_001})[0] == 400
#     assert held(folder) == before


# def test_a_save_posted_again_under_its_id_is_answered_and_writes_nothing(servers, tmp_path):
#     """#538: a post whose answer never came back is sent again as it was, id and all. The id is what
#     the route remembers: the second post is answered what the first was and writes nothing."""
#     folder = tmp_path / "work"
#     doc = a_doc(folder)
#     signed = open_page(doc)
#     # A save that adds a line, where the same post reached twice would add it twice.
#     body = {"lines": "3", "was": "", "text": "New.", "rev": drew(signed), "id": "the-id-the-page-made"}
#     landed = b"# Plan\n\nNew.\nOne.\n\nTwo.\n"
#     first = (200, {"ok": True, "lines": "3", "rev": rev(landed)})
#     assert save(signed, body) == first
#     assert doc.read_bytes() == landed
#
#     # The ack lost, the page posts it again: the same answer, and the line is not added twice.
#     assert save(signed, body) == first
#     assert doc.read_bytes() == landed
#
#     # The remembered answer is the id's own, whatever the file says when the post arrives. This save
#     # is refused first: "Two." stands a line below where it names it after "New." landed, so the file
#     # changed under it. Then the change is undone, which would let the same body land; under its id
#     # the post is still answered the refusal it was given, and writes nothing.
#     refused_body = {"lines": "6", "was": "Two.", "text": "Three.", "rev": drew(signed), "id": "the-id-that-was-refused"}
#     doc.write_bytes(b"# Plan\n\nNew.\nOne.\n\nChanged.\n")
#     refused = (400, {"done": False, "changed": True, "said": "the lines changed on disk"})
#     assert save(signed, refused_body) == refused
#     doc.write_bytes(landed)
#     assert save(signed, refused_body) == refused
#     assert doc.read_bytes() == landed
#
#     # The id is what is remembered, not the body: under another id the same post is the new save it
#     # claims to be, and lands.
#     again = b"# Plan\n\nNew.\nOne.\n\nThree.\n"
#     assert save(signed, {**refused_body, "id": "the-next-save"}) == (200, {"ok": True, "lines": "6", "rev": rev(again)})
#     assert doc.read_bytes() == again
#
#     # An id that is no text is refused like any other malformed field.
#     assert save(signed, {**a_save(drew(signed)), "id": 7})[0] == 400


# def test_a_save_from_anywhere_but_the_pages_own_shell_is_refused_and_writes_nothing(servers, tmp_path):
#     folder = tmp_path / "work"
#     signed = open_page(a_doc(folder))
#     body = a_save(drew(signed))
#     site, frame = "http://evil.example", f"http://{core.HOST}:{core.content_port()}"
#     not_from_the_shell: dict[str, dict[str, str | None]] = {
#         "another site's origin": {"Origin": site},
#         "another site's origin, as a browser says of it": {"Origin": site, "Sec-Fetch-Site": "cross-site"},
#         # What a browser says of a post from a frame: the shell's host on the content port.
#         "the frame host's origin": {"Origin": frame},
#         "the frame host's origin, as a browser says of it": {"Origin": frame, "Sec-Fetch-Site": "same-site"},
#         "a same-site post": {"Sec-Fetch-Site": "same-site"},
#         "no Origin": {"Origin": None},
#         "a null origin": {"Origin": "null"},
#         # The three content types a form can post to another origin unasked.
#         "a form's fields": {"Content-Type": "application/x-www-form-urlencoded"},
#         "a form's parts": {"Content-Type": "multipart/form-data; boundary=x"},
#         "a form sent as plain text": {"Content-Type": "text/plain"},
#     }
#     before = held(folder)
#     for what, headers in not_from_the_shell.items():
#         assert save(signed, body, headers=headers)[0] == 403, what
#         assert held(folder) == before, what
#     assert not copies(tmp_path).exists()
#     # The same body from the page's own shell is written.
#     assert save(signed, body) == LANDED


# def test_a_forged_removed_or_other_pages_id_never_writes_this_file(servers, tmp_path):
#     # Two files of the same bytes: one body is a good save of either, so only the id says which is written.
#     mine, theirs = a_doc(tmp_path / "mine"), a_doc(tmp_path / "theirs")
#     signed, closed, signed_other = open_page(mine), open_page(mine), open_page(theirs)
#     body = a_save(rev(PLAN))
#     page_id, _, signature = signed.partition(".")
#     forged = {
#         "a signature of zeroes": f"{page_id}.{'0' * len(signature)}",
#         "the signature of another page": f"{page_id}.{signed_other.partition('.')[2]}",
#     }
#     for what, other in forged.items():
#         assert save(other, body)[0] == 403, what
#         assert held(tmp_path / "mine") == {"plan.md": PLAN}, what
#
#     registry.reap(set(), set(), {closed.partition(".")[0]})
#     assert save(closed, body)[0] == 404
#     assert held(tmp_path / "mine") == {"plan.md": PLAN}
#
#     assert save(signed_other, body) == LANDED
#     assert held(tmp_path / "theirs") == {"plan.md": WRITTEN}
#     assert held(tmp_path / "mine") == {"plan.md": PLAN}


# def test_no_field_of_a_save_names_the_file_to_write(servers, tmp_path):
#     work = tmp_path / "work"
#     mine, theirs = a_doc(work / "mine"), a_doc(work / "theirs")
#     signed, signed_other = open_page(mine), open_page(theirs)
#     # Each added field names the other file, which holds the same bytes: a save there would land.
#     body = {**a_save(rev(PLAN)), "path": str(theirs), "file": "../theirs/plan.md", "name": "theirs/plan.md"}
#     before = held(work)
#     aside = {
#         "a step up to another page's id": f"/p/{signed}/../{signed_other}/save",
#         "a step up from the route and back": f"/p/{signed}/save/../save",
#         "steps up from the route to the other file": f"/p/{signed}/save/../../theirs/plan.md",
#     }
#     for what, address in aside.items():
#         assert page("POST", address, body)[0] == 404, what
#         assert held(work) == before, what
#
#     status, kind, answer = page("POST", f"/p/{signed}/save?path=../theirs/plan.md", body)
#     assert (status, answered(kind, answer)) == LANDED
#     assert held(work) == {**before, "mine/plan.md": WRITTEN}


# def test_the_content_port_serves_no_edit_route(servers, tmp_path):
#     folder = tmp_path / "work"
#     doc, report = a_doc(folder), a_doc(folder, b"<p>Sales rose.</p>\n", "report.html")
#     signed, signed_report = open_page(doc), open_page(report)
#     body = a_save(drew(signed))
#     before = held(folder)
#     # (what a GET is answered, what a POST is) under each host the content port could be asked under.
#     hosts = {
#         # It serves the doc's directory to that page's frame: a file, by GET, and nothing else.
#         frame_host(signed_report.partition(".")[0]): (404, 501),
#         frame_host(signed.partition(".")[0]): (403, 501),
#         f"{core.HOST}:{core.content_port()}": (403, 501),
#     }
#     for host, refused in hosts.items():
#         for path in (f"/p/{signed}/source", "/source", f"/p/{signed}/save", "/save"):
#             asked = send(core.content_port(), "GET", path, host, {"Sec-Fetch-Site": "same-origin"})
#             posted = send(core.content_port(), "POST", path, host, as_the_shell(host), body)
#             assert (asked[0], posted[0]) == refused, (host, path)
#     assert held(folder) == before
#
#     # The shell port answers both.
#     assert source(signed)[0] == 200
#     assert save(signed, body) == LANDED


# def test_a_refusal_the_page_can_act_on_is_400_json_a_malformed_request_too_and_one_not_from_the_shell_403(servers, tmp_path):
#     doc = a_doc(tmp_path / "work")
#     signed = open_page(doc)
#     path = f"/p/{signed}/save"
#     # Its old text never stood in the file: the page can act on that, by showing what does.
#     stale = {**a_save(drew(signed)), "was": "One, as it never stood."}
#     status, kind, answer = page("POST", path, stale)
#     assert (status, kind) == (400, "application/json")
#     assert json.loads(answer) == {"done": False, "changed": True, "said": "the lines changed on disk"}
#     assert page("POST", path, {**stale, "lines": "0"})[:2] == (400, "application/json")
#     assert page("POST", path, stale, headers={"Origin": "http://evil.example"})[:2] == (403, "text/plain")
#     assert doc.read_bytes() == PLAN


# def test_an_ok_answer_names_the_lines_the_text_now_stands_on(servers, tmp_path):
#     doc = a_doc(tmp_path / "work", b"# Plan\n\none\ntwo\n\nEnd.\n")
#     signed = open_page(doc)
#     grown = b"# Plan\n\none\ntwo\nthree\nfour\n\nEnd.\n"
#     first = save(signed, {"lines": "3-4", "was": "one\ntwo", "text": "one\ntwo\nthree\nfour", "rev": drew(signed)})
#     assert first == (200, {"ok": True, "lines": "3-6", "rev": rev(grown)})
#     assert doc.read_bytes() == grown
#
#     # Empty text removes its lines and stands on none. A second save carries the revision the first answered.
#     cut = b"# Plan\n\n\nEnd.\n"
#     second = save(signed, {"lines": "3-6", "was": "one\ntwo\nthree\nfour", "text": "", "rev": first[1]["rev"]})
#     assert second == (200, {"ok": True, "lines": "", "rev": rev(cut)})
#     assert doc.read_bytes() == cut


# def test_a_save_through_the_route_keeps_the_copy(servers, tmp_path):
#     doc = a_doc(tmp_path / "work")
#     signed = open_page(doc)
#     assert save(signed, a_save(drew(signed))) == LANDED
#     assert doc.read_bytes() == WRITTEN
#     # One copy, of the bytes from before the save, named for the file after 16 hex digits of its path's hash.
#     assert {copy.name[16:]: copy.read_bytes() for copy in copies(tmp_path).iterdir()} == {"-plan.md": PLAN}


# def test_a_save_on_a_doc_opened_through_a_link_writes_the_file_the_link_names(servers, tmp_path):
#     work = tmp_path / "work"
#     named = a_doc(work / "kept")
#     link = work / "linked.md"
#     link.symlink_to(named)
#     signed = open_page(link)
#     assert source(signed)[1]["path"] == str(named)
#     assert save(signed, a_save(drew(signed))) == LANDED
#     assert held(work) == {"kept": "a folder", "kept/plan.md": WRITTEN, "linked.md": ("a link to", str(named))}


# def test_the_hourly_sweep_deletes_copies_older_than_thirty_days(servers, tmp_path):
#     # A save through the route keeps a copy of each doc.
#     for name in ("old.md", "new.md"):
#         signed = open_page(a_doc(tmp_path / "work", name=name))
#         assert save(signed, a_save(drew(signed))) == LANDED
#     [old], [new] = (list(copies(tmp_path).glob(f"*-{name}")) for name in ("old.md", "new.md"))
#     now, thirty_days = time.time(), 30 * 86400
#     for copy, age in ((old, thirty_days + 60), (new, thirty_days - 60)):
#         os.utime(copy, (now - age, now - age))
#     assert server.sweep_stale(now) == {"sessions": 0, "pages": 0, "journals": 0, "copies": 1}
#     assert list(copies(tmp_path).iterdir()) == [new]


# def test_markup_and_script_links_in_saved_text_are_not_live_in_the_render_a_page_is_sent(servers, tmp_path, events):
#     signed = open_page(a_doc(tmp_path / "work"))
#     waiting = events(signed)
#     hostile = "\n".join(
#         [
#             "<script>alert(1)</script>",
#             "",
#             "<img src=x onerror=alert(1)> beside words",
#             "",
#             '<div onclick="alert(1)">',
#             "a raw block",
#             "</div>",
#             "",
#             "[run](javascript:alert(1)) and [load](data:text/html,<script>alert(1)</script>)",
#         ]
#     )
#     assert save(signed, {**a_save(drew(signed)), "text": hostile})[1]["ok"] is True
#     [(event, told)] = sent(waiting)
#     assert event == "doc" and told["text"] == f"# Plan\n\n{hostile}\n\nTwo.\n"
#     found = elements(told["html"])
#     # The heading, the words beside the image, the two links in their paragraph, and the last paragraph:
#     # no script, no img and no div among them.
#     assert [tag for tag, _ in found] == ["h1", "p", "p", "a", "a", "p"]
#     assert {name for _, attrs in found for name in attrs} == {"data-sourcepos", "href"}
#     assert [attrs["href"] for tag, attrs in found if tag == "a"] == ["", ""]


# def test_a_save_reaches_the_file_and_then_every_open_page_of_it_once(servers, tmp_path, events):
#     doc = a_doc(tmp_path / "work")
#     one, two = open_page(doc), open_page(doc)
#     open_pages = [events(one), events(two)]
#     assert save(one, a_save(drew(one))) == LANDED
#     assert doc.read_bytes() == WRITTEN
#     for waiting in open_pages:
#         [(event, told)] = sent(waiting)
#         assert (event, told["text"], told["rev"]) == ("doc", WRITTEN.decode(), rev(WRITTEN))
#
#     # The watcher sees the file's new time at its next pass, and publishes to each page as well.
#     for signed in (one, two):
#         doc_edit.publish(signed.partition(".")[0], doc)
#     assert [sent(waiting) for waiting in open_pages] == [[], []]


# def test_a_save_checked_against_a_file_an_agent_just_wrote_is_refused_and_the_page_is_sent_that_file(
#     servers, tmp_path, events
# ):
#     doc = a_doc(tmp_path / "work")
#     signed = open_page(doc)
#     waiting = events(signed)
#     body = {**a_save(drew(signed)), "text": "One, as I have it."}
#     agents = b"# Plan\n\nOne, as the agent has it.\n\nTwo.\n"
#     doc.write_bytes(agents)
#     assert save(signed, body) == (400, {"done": False, "changed": True, "said": "the lines changed on disk"})
#     assert doc.read_bytes() == agents
#     [(event, told)] = sent(waiting)
#     assert (event, told["text"], told["rev"]) == ("doc", agents.decode(), rev(agents))


# def test_a_write_from_outside_reaches_an_open_page_with_text_revision_and_render_together(
#     servers, tmp_path, events, monkeypatch
# ):
#     doc = a_doc(tmp_path / "work")
#     signed = open_page(doc)
#     waiting, page_id = events(signed), signed.partition(".")[0]
#     doc.write_text(event_of("First")["text"])
#     doc_edit.publish(page_id, doc)
#     assert sent(waiting) == [("doc", event_of("First"))]
#
#     # A writer that writes the next text while the doc is rendered, as an agent that is still writing does.
#     # contract: av/avlib/render.py, render_markdown(path) -> str: the body HTML cmark-gfm prints, which it
#     # still prints here.
#     render_markdown = render.render_markdown
#     still_to_write: list[str] = []
#
#     def written_during(path: Path) -> str:
#         html = render_markdown(path)
#         if still_to_write:
#             path.write_text(event_of(still_to_write.pop(0))["text"])
#         return html
#
#     monkeypatch.setattr(render, "render_markdown", written_during)
#
#     # One write lands during the render: the page is sent the later file whole, not the render of one
#     # file with the text of the next.
#     still_to_write[:] = ["Second"]
#     doc_edit.publish(page_id, doc)
#     assert sent(waiting) == [("doc", event_of("Second"))]
#
#     # A write at every render is not waited out: after three renders the page is sent the last of them,
#     # with the text and the revision read after it.
#     still_to_write[:] = ["Third", "Fourth", "Fifth", "Sixth", "Seventh"]
#     doc_edit.publish(page_id, doc)
#     late = {**event_of("Fifth"), "html": event_of("Fourth")["html"]}
#     assert sent(waiting) == [("doc", late)]


# def test_a_file_whose_time_changes_and_whose_bytes_do_not_sends_no_second_event(servers, tmp_path, events):
#     doc = a_doc(tmp_path / "work", event_of("First")["text"].encode())
#     signed = open_page(doc)
#     waiting, page_id = events(signed), signed.partition(".")[0]
#     doc_edit.publish(page_id, doc)
#     assert sent(waiting) == [("doc", event_of("First"))]
#
#     os.utime(doc, (1_600_000_000, 1_600_000_000))
#     doc_edit.publish(page_id, doc)
#     assert sent(waiting) == []
#
#     # Changed bytes are sent again.
#     doc.write_text(event_of("Second")["text"])
#     doc_edit.publish(page_id, doc)
#     assert sent(waiting) == [("doc", event_of("Second"))]


def test_page_ids_and_save_answers_are_kept_bounded(monkeypatch):
    """A page id and a save's id outlive the page in a long run: both maps are kept bounded, and the
    pages av still serves keep their place first."""
    monkeypatch.setattr(doc_edit, "_PAGES_KEPT", 2)
    monkeypatch.setattr(doc_edit, "_FILES_KEPT", 1)
    page_ids = {"p1": 1, "p2": 2, "gone": 3}
    doc_edit._trim(page_ids, 2, {"p1", "p2"})  # the page av no longer serves goes first
    assert page_ids == {"p1": 1, "p2": 2}
    page_ids = {"a": 1, "b": 2, "c": 3}
    doc_edit._trim(page_ids, 2, {"a", "b", "c"})  # all served: the oldest goes, so the map stays bounded
    assert page_ids == {"b": 2, "c": 3}
    doc_edit._SAVED.clear()
    doc_edit._keep(Path("/tmp/one.md"), "s1", {"ok": True})
    doc_edit._keep(Path("/tmp/two.md"), "s2", {"ok": True})
    assert set(doc_edit._SAVED) == {Path("/tmp/two.md")}
