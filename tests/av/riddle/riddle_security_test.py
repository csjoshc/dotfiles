"""Who may ask what of a riddle note's server, over HTTP against real listeners: a page's routes
answer its own shell, under its own signed address and host, and nobody else; no body or query of
one note's page reaches another note; the agent's route wants the token; and the thoughts file is
its owner's alone and is the only thing a write makes."""

import http.client
import json
import os
import queue
import shutil
import stat
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from avlib import core, deliver, threads
from avlib.routes import riddle_web
from riddle_acts_support import ASKS, SHOWN
from server_support import call, open_app, own_host, page, send, show

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

# A drawing of two steps, so the page's note has an image to serve.
STAGED = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">'
    '<rect data-step="1" data-caption="One list a word." width="80" height="30" fill="var(--wash)"/>'
    '<path data-step="2" data-caption="Then the lists merge." d="M20 100 H300" stroke="var(--ink)"/></svg>'
)
FIRST, SECOND = "0123456789abcdef01234567", "89abcdef0123456789abcdef"
CHAT = {"id": FIRST, "call": "chat", "text": "Anything else?"}
REPLY = {"id": SECOND, "call": "reply", "text": "And the tail?", "thought": 1}
# Every route of a note's page: how it is asked, and the kind of answer its own shell gets.
ROUTES: dict[str, tuple[str, str, Any, str]] = {
    "thoughts": ("GET", "thoughts", None, "application/json"),
    "turn": ("POST", "turn", {"calls": [CHAT]}, "application/json"),
    "thought": ("POST", "thought", {"id": 1, "act": "resolve"}, "application/json"),
    "drawing": ("GET", "drawing/1/0/2.dark.svg", None, "image/svg+xml"),
    "export": ("GET", "export?thoughts=1", None, "text/markdown; charset=utf-8"),
    "web": ("GET", "web/assets/layout.js", None, "text/javascript"),
}
SECRET = "Only the other note says this."

def agent(servers: int, note: Path, act: str, **more: Any) -> dict[str, Any]:
    """One act of the agent's on a note, through the API with its token."""
    status, answer = call(servers, "/api/thought", {"path": str(note), "act": act, **more})
    assert status == 200, answer
    return json.loads(answer)


def held(note: Path, told: queue.Queue | None = None) -> tuple[Any, ...]:
    """Everything a refused request leaves as it was: the thoughts file as it is on disk, every file
    under the note's folder but the server's own state, the requests of the note's thread, and what
    the note's page was told."""
    file = note.with_name(f"{note.name}.riddle.json")
    on_disk = (file.read_bytes(), file.stat().st_mtime_ns, file.stat().st_ino) if file.exists() else None
    state = core.state_dir()
    files = sorted(str(found.relative_to(note.parent)) for found in note.parent.rglob("*") if state not in (found, *found.parents))
    filed = [one.id for one in threads.Thread(str(note)).requests.values()]
    return on_disk, files, filed, list(told.queue) if told else []


def asked(signed: str, name: str, host: str | None = None, headers: dict | None = None) -> tuple[int, str | None, bytes]:
    """One route asked as the page's own shell asks it, but for the `host` and the `headers` a test changes."""
    method, route, body, _ = ROUTES[name]
    return page(method, f"/p/{signed}/{route}", body, host, headers)


@pytest.fixture()
def its_page(servers, note, tmp_path, monkeypatch):
    """A riddle note with one thought, which carries a drawing, a built client of one file, and the
    note's page: its signed id and the queue of what it is told."""
    (tmp_path / "dist" / "assets").mkdir(parents=True)
    (tmp_path / "dist" / "assets" / "layout.js").write_text("export {};\n")
    # A doc's page makes its tags of the manifest's layout entry.
    (tmp_path / "dist" / ".vite").mkdir()
    (tmp_path / "dist" / ".vite" / "manifest.json").write_text(json.dumps({riddle_web.ENTRY: {"file": "assets/layout.js"}}))
    monkeypatch.setenv("AV_WEB_DIST", str(tmp_path / "dist"))
    agent(servers, note, "say", answer={"text": ASKS, "quote": SHOWN, "sketch": {"kind": "drawing", "svg": STAGED}})
    signed = show(servers, note)["id"]
    told = deliver.subscribe(signed)
    yield SimpleNamespace(signed=signed, told=told, note=note, servers=servers)
    deliver.unsubscribe(signed, told)


@pytest.fixture()
def other(its_page, tmp_path):
    """A second riddle note in the same folder, with two thoughts of its own and its own page."""
    path = tmp_path / "other.md"
    path.write_bytes(its_page.note.read_bytes())
    for text in (SECRET, f"{SECRET} Twice."):
        agent(its_page.servers, path, "say", answer={"text": text, "quote": SHOWN, "sketch": {"kind": "drawing", "svg": STAGED}})
    signed = show(its_page.servers, path)["id"]
    told = deliver.subscribe(signed)
    yield SimpleNamespace(signed=signed, told=told, note=path)
    deliver.unsubscribe(signed, told)


def test_every_route_answers_the_pages_own_shell(its_page):
    # What the refusals below are measured against: asked as the shell asks, each of the six answers.
    for name, (*_, kind) in ROUTES.items():
        status, content_type, answer = asked(its_page.signed, name)
        assert (status, content_type) == (200, kind), (name, answer)
    assert len(threads.Thread(str(its_page.note)).requests) == 1  # the turn was filed


FORGED = {
    "another page's signature": lambda page_id, sig, other: f"{page_id}.{other.partition('.')[2]}",
    "a signature one character off": lambda page_id, sig, other: f"{page_id}.{sig[:-1]}{'0' if sig[-1] != '0' else '1'}",
    "the signature backwards": lambda page_id, sig, other: f"{page_id}.{sig[::-1]}",
    "a signature one character longer": lambda page_id, sig, other: f"{page_id}.{sig}0",
    "an empty signature": lambda page_id, sig, other: f"{page_id}.",
    "no signature": lambda page_id, sig, other: page_id,
    "the id as its own signature": lambda page_id, sig, other: f"{page_id}.{page_id}",
    "another id under this signature": lambda page_id, sig, other: f"{other.partition('.')[0]}.{sig}",
}


@pytest.mark.parametrize("forgery", FORGED)
def test_a_forged_signature_is_refused_on_every_route(its_page, other, forgery):
    page_id, _, sig = its_page.signed.partition(".")
    forged = FORGED[forgery](page_id, sig, other.signed)
    assert forged not in (its_page.signed, other.signed)
    before = held(its_page.note, its_page.told), held(other.note, other.told)

    for name in ROUTES:
        assert asked(forged, name) == (403, "text/plain", b"bad page id"), name

    assert (held(its_page.note, its_page.told), held(other.note, other.told)) == before



HOSTS = {
    "localhost": lambda page_id: f"localhost:{core.page_port()}",
    "another site's name": lambda page_id: f"evil.example:{core.page_port()}",
    "the hostname an HTML page has": lambda page_id: f"{page_id}.localhost:{core.page_port()}",
    "the API's port": lambda page_id: f"{core.HOST}:{core.api_port()}",
    "the content port": lambda page_id: f"{core.HOST}:{core.content_port()}",
    "no port": lambda page_id: core.HOST,
    "the address in capitals": lambda page_id: f"LOCALHOST:{core.page_port()}",
}


@pytest.mark.parametrize("host", HOSTS)
def test_a_request_under_another_host_is_refused_on_every_route(its_page, host):
    under = HOSTS[host](its_page.signed.partition(".")[0])
    before = held(its_page.note, its_page.told)

    for name in ROUTES:
        # The headers a browser adds say the origin of that host, so the host alone is what is wrong.
        status, _, answer = asked(its_page.signed, name, host=under)
        assert status in (403, 404) and answer in (b"bad host", b"not found"), (name, status, answer)

    assert held(its_page.note, its_page.told) == before



def not_the_shell() -> dict[str, dict[str, str | None]]:
    """What a browser sends with a post that is not the page's own shell's, each in place of the shell's headers."""
    shell, content = f"{core.HOST}:{core.page_port()}", f"{core.HOST}:{core.content_port()}"
    return {
        "an opaque origin": {"Origin": "null"},
        "the page's frame, on the content port": {"Origin": f"http://{content}", "Sec-Fetch-Site": "same-site"},
        "another site": {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"},
        "the shell's origin, said to be another site's": {"Sec-Fetch-Site": "cross-site"},
        "no page at all": {"Sec-Fetch-Site": "none"},
        "the shell's origin over https": {"Origin": f"https://{shell}"},
        "the shell's origin with a path": {"Origin": f"http://{shell}/"},
        "the shell's port under localhost": {"Origin": f"http://localhost:{core.page_port()}"},
        "a form": {"Content-Type": "application/x-www-form-urlencoded"},
        "no content type": {"Content-Type": None},
    }


@pytest.mark.parametrize("sender", list(not_the_shell()))
def test_a_post_from_anything_but_the_pages_own_shell_is_refused(its_page, sender):
    before = held(its_page.note, its_page.told)

    for name in ("turn", "thought"):
        status, _, answer = asked(its_page.signed, name, headers=not_the_shell()[sender])
        assert status == 403 and answer.startswith(b"only the page's own shell"), (name, status, answer)

    assert held(its_page.note, its_page.told) == before
    # The shell's own post is taken with the character set a browser may add to its content type.
    assert asked(its_page.signed, "thought", headers={"Content-Type": "application/json; charset=utf-8"})[0] == 200



def test_no_read_gives_another_site_leave_to_see_the_answer(its_page):
    # A read is answered to whoever holds the page's signed address. What keeps another site's script
    # from the answer is the browser, which shows it none without the server's leave: no answer has it.
    elsewhere = {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"}
    reads = {name: route for name, (method, route, *_) in ROUTES.items() if method == "GET"}
    assert sorted(reads) == ["drawing", "export", "thoughts", "web"]
    for name, route in reads.items():
        conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
        try:
            conn.request("GET", f"/p/{its_page.signed}/{route}", headers=elsewhere)
            answer = conn.getresponse()
            answer.read()
            assert answer.status in (200, 403), name
            assert not [header for header in answer.headers if header.lower().startswith("access-control-")], name
        finally:
            conn.close()



def test_a_page_that_is_no_notes_has_no_image_and_no_export(its_page, tmp_path):
    report = tmp_path / "report.html"
    report.write_bytes(its_page.note.read_bytes())
    before = held(its_page.note, its_page.told)
    for signed in (show(its_page.servers, report)["id"], open_app(its_page.servers, tmp_path)["id"]):
        for name in ("drawing", "export"):
            status, _, answer = asked(signed, name, host=own_host(signed))
            assert (status, json.loads(answer)["said"]) == (400, "only a note's page has thoughts"), name
    assert held(its_page.note, its_page.told) == before
    assert not list(tmp_path.glob("report.html.riddle.json"))



CALL = {"kind": "riddle", "text": "Riddle this", "args": {"call": "chat"}}
# A comment that is filed when it is sent alone: one with no lines and no selection is refused as itself.
COMMENT = {"kind": "comment", "text": "say more", "args": {"lines": "5"}}


@pytest.mark.parametrize("layout", ["riddle", "plain"])
@pytest.mark.parametrize("body", [CALL, {"requests": [CALL]}, {"requests": [COMMENT, CALL]}], ids=["alone", "listed", "beside a comment"])
def test_a_riddle_call_is_filed_by_a_notes_turn_and_by_no_other_post(servers, note, tmp_path, layout, body):
    plain = tmp_path / "plain.md"
    plain.write_text("# Search rewrite\n\nThe new search is faster because p50 latency dropped.\n")
    file = note if layout == "riddle" else plain
    signed = show(servers, file)["id"]

    # The post every page files a comment with, asked to file a riddle call.
    status, _, answer = page("POST", f"/p/{signed}/request", body)

    assert (status, json.loads(answer)["said"]) == (400, "a riddle call is filed by a note's turn")
    assert [one.kind for one in threads.Thread(str(file)).requests.values()] == []
    assert not list(tmp_path.glob("*.riddle.json"))
    # The comment beside the call is one the same post files when the call is not there.
    assert page("POST", f"/p/{signed}/request", {"requests": [COMMENT]})[0] == 200



def test_a_riddle_call_is_not_filed_through_the_api_either(servers, note, tmp_path):
    show(servers, note)

    # With the token, as `av` and a script post a request for a file's thread.
    status, answer = call(servers, "/api/request", {"path": str(note), **CALL})

    assert (status, json.loads(answer)["said"]) == (400, "a riddle call is filed by a note's turn")
    assert [one.kind for one in threads.Thread(str(note)).requests.values()] == []
    assert not list(tmp_path.glob("*.riddle.json"))
    # A comment is filed there as it was.
    assert call(servers, "/api/request", {"path": str(note), **COMMENT})[0] == 200
    assert [one.kind for one in threads.Thread(str(note)).requests.values()] == ["comment"]



def reaching(other: Path) -> dict[str, tuple[str, str, Any]]:
    """What one note's page may send to reach another note: its path in a query or a body, and a
    thought only the other note has."""
    there = str(other)
    return {
        "its path in the thoughts' query": ("GET", f"thoughts?path={there}&note={there}&file={there}", None),
        "its path in the export's query": ("GET", f"export?thoughts=1&path={there}", None),
        "its path in a drawing's query": ("GET", f"drawing/2/0/1.dark.svg?path={there}", None),
        "its path beside the calls": ("POST", "turn", {"calls": [CHAT], "path": there}),
        "its path in a call": ("POST", "turn", {"calls": [{**CHAT, "path": there}]}),
        "its path as a call's note": ("POST", "turn", {"calls": [{**CHAT, "note": there}]}),
        "a reply to its second thought": ("POST", "turn", {"calls": [{**REPLY, "thought": 2}]}),
        "its path in a press": ("POST", "thought", {"id": 1, "act": "dismiss", "path": there}),
        "a press on its second thought": ("POST", "thought", {"id": 2, "act": "dismiss"}),
        "its path as the thought pressed": ("POST", "thought", {"id": there, "act": "dismiss"}),
        "a request that names its path": ("POST", "request", {"kind": "riddle", "text": "x", "args": {"call": "chat", "path": there}}),
    }


@pytest.mark.parametrize("attempt", list(reaching(Path("other.md"))))
def test_nothing_one_notes_page_sends_reads_or_changes_another_note(its_page, other, attempt):
    method, route, body = reaching(other.note)[attempt]
    before = held(other.note, other.told)

    status, _, answer = page(method, f"/p/{its_page.signed}/{route}", body)

    # Answered or refused, it is about the page's own note: no word of the other note's thoughts is in it.
    assert status in (200, 400, 404), (status, answer)
    assert SECRET.encode() not in answer and other.note.name.encode() not in answer.replace(str(other.note).encode(), b"")
    if status == 200 and route.startswith(("thoughts", "export")):
        assert ASKS.encode() in answer  # the page's own note, whatever the query named
    assert held(other.note, other.told) == before



NO_TOKEN = {
    "no header": lambda token, signed: {},
    "an empty bearer": lambda token, signed: {"Authorization": "Bearer "},
    "another token": lambda token, signed: {"Authorization": f"Bearer {'0' * len(token)}"},
    "the token cut short": lambda token, signed: {"Authorization": f"Bearer {token[:-1]}"},
    "the token with no scheme": lambda token, signed: {"Authorization": token},
    "the token as a password": lambda token, signed: {"Authorization": f"Basic {token}"},
    "the token in a cookie": lambda token, signed: {"Cookie": f"token={token}; Authorization=Bearer {token}"},
    "a page's signed id": lambda token, signed: {"Authorization": f"Bearer {signed}"},
    "a page's shell": lambda token, signed: {"Origin": f"http://{core.HOST}:{core.page_port()}", "Sec-Fetch-Site": "same-origin"},
}


@pytest.mark.parametrize("credential", NO_TOKEN)
def test_the_agents_route_does_nothing_without_the_token(its_page, credential):
    note, answer = str(its_page.note), {"text": "The tail, I would guess."}
    acts_sent: list[dict[str, Any]] = [
        {"path": note, "act": "say", "answer": answer},
        {"path": note, "act": "reply", "thought": 1, "answer": answer},
        {"path": note, "act": "none", "request": FIRST},
        {"path": note, "act": "resolve", "thought": 1},
        {"path": note, "act": "show"},
    ]
    headers = {"Content-Type": "application/json", **NO_TOKEN[credential](core.token(), its_page.signed)}
    before = held(its_page.note, its_page.told)

    for body in acts_sent:
        status, _, said = send(its_page.servers, "POST", "/api/thought", f"{core.HOST}:{its_page.servers}", headers, body)
        assert (status, said) == (401, b"unauthorized"), body["act"]

    assert held(its_page.note, its_page.told) == before
    # With the token the same route answers, but not under another host's name.
    bearer = {"Content-Type": "application/json", "Authorization": f"Bearer {core.token()}"}
    assert send(its_page.servers, "POST", "/api/thought", f"evil.example:{its_page.servers}", bearer, acts_sent[-1])[0] == 403
    assert send(its_page.servers, "POST", "/api/thought", f"{core.HOST}:{its_page.servers}", bearer, acts_sent[-1])[0] == 200



@pytest.mark.parametrize("first", ["the agent's thought", "the owner's turn"])
def test_the_thoughts_file_is_its_owners_alone_whoever_makes_it(servers, note, first):
    signed = show(servers, note)["id"]
    file = note.with_name(f"{note.name}.riddle.json")
    before = sorted(found.name for found in note.parent.iterdir())
    loose = os.umask(0)  # the loosest a process can be set: the file's mode is the server's choice, not the mask's
    try:
        if first == "the agent's thought":
            agent(servers, note, "say", answer={"text": ASKS, "quote": SHOWN})
        else:
            assert json.loads(page("POST", f"/p/{signed}/turn", {"calls": [CHAT]})[2])["ok"] is True
        assert stat.S_IMODE(file.stat().st_mode) == 0o600
        # Every write puts a new file there: the next one, by the other writer, is as closed.
        with file.open("rb") as previous:
            made = os.fstat(previous.fileno()).st_ino
            pressed = json.loads(page("POST", f"/p/{signed}/thought", {"id": 1, "act": "resolve"})[2])
            # A thought that waits refuses a resolve: the refusal writes nothing, and its file stays closed.
            if first == "the owner's turn":
                assert "ok" not in pressed
                assert pressed["said"].endswith(": it cannot be resolved until the wait clears")
            else:
                assert pressed["ok"] is True
            agent(servers, note, "say", answer={"text": "And the tail?", "quote": SHOWN})
            assert file.stat().st_ino != made and stat.S_IMODE(file.stat().st_mode) == 0o600
    finally:
        os.umask(loose)
    # The thoughts file is all a write left beside the note.
    assert sorted(found.name for found in note.parent.iterdir()) == sorted([*before, file.name])



def elsewhere(outside: Path) -> dict[str, tuple[str, str, Any]]:
    """What a page may send to have the server write, or read, somewhere it names."""
    there = str(outside / "x")
    return {
        "a path for a call's id": ("POST", "turn", {"calls": [{**CHAT, "id": "../outside/x"}]}),
        "an absolute path for a call's id": ("POST", "turn", {"calls": [{**CHAT, "id": there}]}),
        "a path for a call's lines": ("POST", "turn", {"calls": [{"id": FIRST, "call": "ask", "text": "x", "quote": SHOWN, "lines": "../outside/x"}]}),
        "a path for the thought replied to": ("POST", "turn", {"calls": [{**REPLY, "thought": "../outside/x"}]}),
        "a path for a call's kind": ("POST", "turn", {"calls": [{**CHAT, "call": "../outside/x"}]}),
        "a path for the thought pressed": ("POST", "thought", {"id": "../outside/x", "act": "resolve"}),
        "a path for a press": ("POST", "thought", {"id": 1, "act": "../outside/x"}),
        "a path beside a press": ("POST", "thought", {"id": 1, "act": "resolve", "file": there}),
        "a drawing's address that climbs out": ("GET", "drawing/1/0/../../../../outside/x.dark.svg", None),
        "a drawing's address with escaped dots": ("GET", "drawing/1/0/%2e%2e%2f%2e%2e%2foutside%2fx.dark.svg", None),
        "an export that names a file": ("GET", f"export?thoughts=1&file={there}&name=../outside/x", None),
        "a client file that climbs out": ("GET", "web/../../outside/x", None),
        "a client file with escaped dots": ("GET", "web/%2e%2e/outside/x", None),
        "the client's manifest folder": ("GET", "web/.vite/manifest.json", None),
    }


@pytest.mark.parametrize("attempt", list(elsewhere(Path("outside"))))
def test_a_page_cannot_name_a_place_to_write_or_read(its_page, tmp_path, attempt):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x").write_text("what is outside the note's folder")
    method, route, body = elsewhere(outside)[attempt]
    before = held(its_page.note, its_page.told)

    status, _, answer = page(method, f"/p/{its_page.signed}/{route}", body)

    refused = status in (400, 404)
    assert refused or route.startswith("export"), (status, answer)
    assert b"what is outside" not in answer
    assert held(its_page.note, its_page.told) == before
    assert sorted(found.name for found in outside.iterdir()) == ["x"] and (outside / "x").read_text() == "what is outside the note's folder"

