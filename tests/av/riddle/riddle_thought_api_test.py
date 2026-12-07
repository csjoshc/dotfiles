"""POST /api/thought, the agent's way into a note's thoughts (routes/riddle.py), over http.client against the
in-process listeners (`servers`, in tests/av/conftest.py). The acts render with the real cmark-gfm and write
files under tmp_path, so these are not pure."""

import json
import queue
import re
import shutil
import subprocess
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any

import pytest
from avlib import core, deliver, kinds, registry, render, threads
from avlib.riddle import acts, thoughts
from avlib.routes import riddle as riddle_route
from riddle_acts_support import ASKS, NOTE, SHOWN, mine, riddles, stored, thought
from riddle_acts_support import call as asks
from server_support import call, page, send, show  # page: the one fixture that opens one defines its own

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

# The shell's script and the module the theme listener lives in, by name: a directory listing would
# make every module there an input of this test.
CLIENT = Path(__file__).resolve().parents[3] / "av/client"
SHELL = "".join((CLIENT / rel).read_text() for rel in ("shell.js", "shell/theme.js"))
NODE = shutil.which("node")


def post(servers: int, note: Path, act: str, **more: Any) -> dict[str, Any]:
    """What the API answers for one act on `note`: JSON under 200, the one refusal under 400."""
    status, answer = call(servers, "/api/thought", {"path": str(note), "act": act, **more})
    assert status in (200, 400), answer
    return json.loads(answer)


def shows(*held: dict[str, Any]) -> list[dict[str, Any]]:
    """Each stored thought as `show` gives it while its words are in the note on the stored lines."""
    return [{**one, "here": True, "waiting": any(m.get("waiting", False) for m in one["messages"])} for one in held]


def kept_file(note: Path) -> tuple[bytes, int, int]:
    """The thoughts file of `note` as it is on disk: equal to an earlier one while nothing wrote the file."""
    file = note.with_name(f"{note.name}.riddle.json")
    return file.read_bytes(), file.stat().st_mtime_ns, file.stat().st_ino


# The id a page makes for a call: the av request and the owner's message that waits both carry it.
CALL = "0123456789abcdef01234567"


def waits(note: Path, request: str = CALL) -> threads.Thread:
    """My call on the paragraph as a page files it: a request of the note's thread and, under the same id, the
    message in thought 1 that waits for its answer. Answers the thread as it is read then."""
    threads.Thread(str(note)).add_request("chat", "Riddle this", rid=request)
    acts.file_turn(note, [asks("challenge", request, "Riddle this", quote=SHOWN, lines="8")])
    return threads.Thread(str(note))


def phases(note: Path) -> list[tuple[list[str], str]]:
    """Each phase the note's thread was given, in order: the requests it is of, and its name."""
    return [(entry["ids"], entry["phase"]) for entry in threads.Thread(str(note)).entries if entry["type"] == "phase"]


@pytest.fixture()
def opened(servers) -> Iterator[Callable[[Path], queue.Queue]]:
    """opened(file) -> a page opened for `file`, as the queue of the events it is sent."""
    pages = []

    def page(file: Path) -> queue.Queue:
        signed = show(servers, file)["id"]
        pages.append((signed, deliver.subscribe(signed)))
        return pages[-1][1]

    yield page
    for signed, told in pages:
        deliver.unsubscribe(signed, told)


def test_say_stores_a_thought_and_names_it(servers, note):
    said = post(servers, note, "say", answer={"text": ASKS, "quote": SHOWN})

    kept, rev = stored(note)
    under_the_quote = thought(1, SHOWN, "8", "open", riddles(ASKS))  # riddle's, with the time it was written
    assert kept == {"version": 1, "thoughts": [under_the_quote]}
    assert said == {"ok": True, "thoughts": shows(under_the_quote), "rev": rev, "thought": 1}

    # A thought with no quote is on the whole note, and the answer names the new one.
    on_the_note = post(servers, note, "say", answer={"text": "And the tail?"})
    assert stored(note)[0]["thoughts"] == [under_the_quote, thought(2, None, "", "open", riddles("And the tail?"))]
    assert on_the_note["thought"] == 2


def test_a_refusal_is_an_answer_with_its_kind(servers, note, tmp_path, monkeypatch):
    def refused(kind: str, said: str) -> dict[str, Any]:
        return {"done": False, "kind": kind, "said": said}

    plain = tmp_path / "plain.md"
    plain.write_text("# Search rewrite\n\nNo setup above this.\n")
    answer = {"text": "And the tail?"}

    refusals = [
        post(servers, note, "say", answer={**answer, "quote": "p99 latency rose"}),
        post(servers, tmp_path / "gone.md", "say", answer=answer),
        post(servers, plain, "say", answer=answer),
    ]

    assert refusals == [
        refused("invalid", "launch.md: the quote is not in the note: copy the words from the note"),
        refused("missing", "gone.md is not there"),
        refused("invalid", "plain.md is not a riddle note: its front matter has no riddle: key"),
    ]
    assert list(tmp_path.glob("*.riddle.json")) == []

    # An error that is no refusal is not worded as one: the API answers it as it answers any bug.
    def breaks(raw):
        raise ValueError("a mistake of av's own")

    monkeypatch.setattr(render, "render_bytes", breaks)
    assert call(servers, "/api/thought", {"path": str(note), "act": "say", "answer": answer}) == (
        500, b"internal error",
    )
    assert list(tmp_path.glob("*.riddle.json")) == []



# A note that writes each of SIGNS: punctuation, a soft hyphen, a zero-width space, a combining accent, the
# selector of the heart, the joiner of the coder and the tone of the thumb. None shows by itself as a picture
# or a symbol, so a quote of them alone marks no passage (riddle/anchor.py).
SIGNED = (
    "---\nriddle:\n  goal: Decide by Friday\n---\n\n# Plan\n\n"
    "Ship it 👍🏽 on Friday. We ❤\ufe0f speed, the team 👩\u200d💻 agrees... cafe\u0301 first;\n"
    "soft\u00adhyphen and zero\u200bwidth (see above).\n"
)
SIGNS = [".", "...", ").", "\u00ad", "\u200b", "\u0301", "\ufe0f", "\u200d", "\U0001f3fd"]


def test_a_thought_under_signs_alone_is_refused_and_an_emoji_is_stored_whole(servers, note, opened):
    note.write_text(SIGNED)
    told = opened(note)
    assert all(sign in SIGNED for sign in SIGNS)

    refusals = {sign: post(servers, note, "say", answer={"text": ASKS, "quote": sign}) for sign in SIGNS}

    # Each would stand at its first place in the note: the first full stop, or inside the thumb. It is refused
    # as words the note does not hold are, nothing is stored, and the page is told nothing.
    not_there = {"done": False, "kind": "invalid", "said": "launch.md: the quote is not in the note: copy the words from the note"}
    assert refusals == dict.fromkeys(SIGNS, not_there)
    assert list(note.parent.glob("*.riddle.json")) == [] and list(told.queue) == []

    # An emoji quoted as its base alone is stored as the note has it, tone and joined picture too: a mark on
    # it ends after the character, not inside it.
    for base in ("👍", "👩"):
        assert post(servers, note, "say", answer={"text": ASKS, "quote": base})["ok"] is True
    assert [(one["quote"], one["lines"]) for one in stored(note)[0]["thoughts"]] == [("👍🏽", "8-9"), ("👩\u200d💻", "8-9")]



def test_say_many_files_a_batch_in_one_write(servers, note):
    answers = [{"text": ASKS, "quote": SHOWN}, {"text": "And the tail?"}, {"text": "Where?", "quote": "not in the note"}]

    said = post(servers, note, "say-many", answers=answers)

    # A bad line answers alone: the lines before and after it are filed, in one write.
    assert [one["ok"] for one in said["results"]] == [True, True, False]
    assert said["results"][2]["said"] == "launch.md: the quote is not in the note: copy the words from the note"
    kept, rev = stored(note)
    assert [(one["quote"], one["messages"][0]["text"]) for one in kept["thoughts"]] == [(SHOWN, ASKS), (None, "And the tail?")]
    # One write: every thought is in the one revision the answer names.
    assert said["rev"] == rev
    assert [one["id"] for one in said["thoughts"]] == [1, 2]


def test_say_many_answers_the_requests_its_answers_name(servers, note):
    assert waits(note).requests[CALL].status == "held"

    said = post(servers, note, "say-many", answers=[{"text": ASKS, "request": CALL}, {"text": "And the tail?"}])

    assert [one["ok"] for one in said["results"]] == [True, True]
    assert said["results"][0]["thought"] == 1
    kept, _rev = stored(note)
    assert kept["thoughts"][0]["messages"][-1] == riddles(ASKS, request=CALL)
    assert threads.Thread(str(note)).requests[CALL].status == "done"


def test_a_batch_is_bounded_as_a_turn_is(servers, note):
    over = [{"text": f"Answer {number}."} for number in range(kinds.TURN_CAP + 1)]

    said = post(servers, note, "say-many", answers=over)

    assert said == {"done": False, "kind": "invalid", "said": f"a batch lists at most {kinds.TURN_CAP} answers"}
    assert list(note.parent.glob("*.riddle.json")) == []


def test_a_doc_event_says_the_kind_of_a_refused_thoughts_file(note):
    file = note.with_name(f"{note.name}.riddle.json")
    for held, kind in ((b"{not json\n", "foreign"), (json.dumps({"version": 2, "thoughts": []}).encode(), "newer")):
        file.write_bytes(held)
        event = riddle_route.doc_event(note, note.read_bytes())
        # The text still renders; the thoughts are left out, with why and the kind the page recovers by.
        assert event["html"] and event["thoughts"] is None and event["kind"] == kind and event["said"]


def test_check_validates_and_files_nothing(servers, note):
    post(servers, note, "say", answer={"text": ASKS, "quote": SHOWN})
    before = kept_file(note)

    said = post(servers, note, "check", answers=[{"text": "And the tail?"}, {"text": "Where?", "quote": "not in the note"}])

    assert [one["ok"] for one in said["results"]] == [True, False]
    # Rendered as it would be filed: the whole-note thought after the one there.
    assert [one["id"] for one in said["thoughts"]] == [1, 2]
    assert kept_file(note) == before


def test_a_refused_thoughts_file_is_downloaded_and_started_fresh(servers, note):
    signed = show(servers, note)["id"]
    file = note.with_name(f"{note.name}.riddle.json")
    refused = b'{"version": 2, "thoughts": []}\n'
    file.write_bytes(refused)

    status, content_type, body = page("GET", f"/p/{signed}/thoughts-file")
    assert (status, content_type, body) == (200, "application/json", refused)

    status, content_type, body = page("POST", f"/p/{signed}/start-fresh", {})
    assert (status, content_type) == (200, "application/json")
    assert json.loads(body)["ok"] is True
    # The refused file is kept whole under a backup name, and a fresh one is written in its place.
    backups = sorted(note.parent.glob("*.riddle.json.*.backup"))
    assert [one.read_bytes() for one in backups] == [refused]
    assert json.loads(file.read_text()) == {"version": 1, "thoughts": []}


def test_a_thoughts_file_that_is_a_directory_is_a_refusal_in_words(servers, note):
    signed = show(servers, note)["id"]
    note.with_name(f"{note.name}.riddle.json").mkdir()

    status, content_type, body = page("GET", f"/p/{signed}/thoughts-file")

    assert status == 409 and content_type == "text/plain; charset=utf-8" and body


def test_start_fresh_refuses_a_file_that_can_be_read_now(servers, note):
    signed = show(servers, note)["id"]
    post(servers, note, "say", answer={"text": "A thought filed since the page refused."})
    before = kept_file(note)

    status, content_type, body = page("POST", f"/p/{signed}/start-fresh", {})

    refused = json.loads(body)
    assert (status, content_type) == (400, "application/json")
    assert refused["kind"] == "stale" and "can be read now" in refused["said"]
    # Nothing was moved, and no backup was made of a file that was not refused.
    assert kept_file(note) == before
    assert list(note.parent.glob("*.backup")) == []


def test_a_malformed_call_is_refused_before_any_act(servers, note, monkeypatch):
    post(servers, note, "say", answer={"text": ASKS, "quote": SHOWN})  # thought 1, for a reply to reach
    before = kept_file(note)
    rendered = []
    render_bytes = render.render_bytes

    def counted(raw):  # every act reads the note's words first
        rendered.append(raw)
        return render_bytes(raw)

    monkeypatch.setattr(render, "render_bytes", counted)
    answer = {"text": "The tail, I would guess."}
    malformed: dict[str, list[dict[str, Any]]] = {
        "path": [{"act": "say", "answer": answer}, {"path": 8, "act": "say", "answer": answer}],
        "act": [{"path": str(note), "answer": answer}, {"path": str(note), "act": "press", "thought": 1}],
        "thought": [
            {"path": str(note), "act": "reply", "thought": wrong, "answer": answer} for wrong in ("1", 1.0, True)
        ] + [{"path": str(note), "act": "resolve"}],
        "request": [{"path": str(note), "act": "none"}],
    }

    for key, bodies in malformed.items():
        for body in bodies:
            status, reason = call(servers, "/api/thought", body)
            assert status == 400 and key in reason.decode(), (body, reason)
    # With no token the call is refused with its body unread, so it is sent in one write (`send`).
    whole = {"path": str(note), "act": "reply", "thought": 1, "answer": answer}
    as_json = {"Content-Type": "application/json"}
    assert send(servers, "POST", "/api/thought", f"{core.HOST}:{servers}", as_json, whole)[0] == 401

    assert rendered == []
    assert kept_file(note) == before



def test_each_act_reaches_acts(servers, note, tmp_path):
    acts.file_turn(note, [asks("challenge", "r1", "Riddle this", quote=SHOWN, lines="8"),
                          asks("chat", "r2", "Anything else?")])

    def answers_what_is_stored(answer):
        kept, rev = stored(note)
        assert answer == {"ok": True, "thoughts": shows(*kept["thoughts"]), "rev": rev}
        return kept["thoughts"]

    replied = post(servers, note, "reply", thought=1, answer={"text": "The tail, I would guess."}, request="r1")
    assert answers_what_is_stored(replied) == [
        thought(1, SHOWN, "8", "open", mine("Riddle this", "r1", "challenge"),
                riddles("The tail, I would guess.", request="r1")),
        thought(2, None, "", "open", mine("Anything else?", "r2", "chat", waiting=True)),
    ]
    declined = post(servers, note, "none", request="r2")
    assert answers_what_is_stored(declined)[1] == thought(
        2, None, "", "dismissed", mine("Anything else?", "r2", "chat", none=True)
    )
    resolved = post(servers, note, "resolve", thought=1)
    assert [one["state"] for one in answers_what_is_stored(resolved)] == ["resolved", "dismissed"]

    before = kept_file(note)
    assert post(servers, note, "show") == resolved
    assert kept_file(note) == before
    # A note that has no thoughts yet is shown with none, and gets no file for it.
    bare = tmp_path / "bare.md"
    bare.write_text("No thoughts beside this one.\n")
    assert post(servers, bare, "show") == {"ok": True, "thoughts": [], "rev": ""}
    assert not bare.with_name("bare.md.riddle.json").exists()
    # The thread has neither request: the thoughts file is the record, and the thread is as it was.
    assert threads.Thread(str(note)).entries == []



def test_show_answers_the_agent_the_text_that_stood_before_a_thoughts_words(servers, note):
    # Two calls on the same words. The first came with the text that stood before them, as a page sends it.
    before = "The new search is "
    acts.file_turn(note, [asks("challenge", "r1", "Riddle this", quote=SHOWN, lines="8", prefix=before),
                          asks("ask", "r2", ASKS, quote=SHOWN, lines="8")])

    shown = post(servers, note, "show")

    # It is what tells the agent which place a thought is on where its words stand twice, and its request
    # said the same ("after ..."). A thought with no such text has no such key.
    assert [one.get("prefix", "(no such key)") for one in shown["thoughts"]] == [before, "(no such key)"]
    assert shown["thoughts"] == shows(*stored(note)[0]["thoughts"])
    # An answer of the agent's keeps that text too, as a call does, so its thought says where it is.
    file = kept_file(note)
    said = post(servers, note, "say", answer={"text": "And the tail?", "quote": SHOWN, "prefix": before})
    assert said["ok"] is True and said["thought"] == 3
    assert stored(note)[0]["thoughts"][2]["prefix"] == before
    assert kept_file(note) != file



def test_the_answering_harness_is_stored_as_the_agent(servers, note):
    post(servers, note, "say", answer={"text": "Before any session has the note."})
    # The note's thread is bound to a session, as opening its page from that session binds it.
    registry.note_session(registry.SessionIdentity("session-1", "codex"))
    registry.bind(str(note), "session-1")
    post(servers, note, "say", answer={"text": ASKS, "quote": SHOWN})
    post(servers, note, "reply", thought=1, answer={"text": "And the tail?"})

    assert stored(note)[0]["thoughts"] == [
        thought(1, None, "", "open", riddles("Before any session has the note."),
                riddles("And the tail?", agent="codex")),
        thought(2, SHOWN, "8", "open", riddles(ASKS, agent="codex")),
    ]



def test_an_answer_closes_the_request_it_names(servers, note):
    assert waits(note).requests[CALL].status == "held"
    post(servers, note, "say", answer={"text": "A thought of riddle's own."})  # thought 2: the last is not the call's

    said = post(servers, note, "say", answer={"text": ASKS}, request=CALL)

    answered = thought(1, SHOWN, "8", "open", mine("Riddle this", CALL, "challenge"), riddles(ASKS, request=CALL))
    kept, rev = stored(note)
    assert kept["thoughts"] == [answered, thought(2, None, "", "open", riddles("A thought of riddle's own."))]
    assert said == {"ok": True, "thoughts": shows(*kept["thoughts"]), "rev": rev, "thought": 1}
    assert [one["waiting"] for one in said["thoughts"]] == [False, False]
    assert threads.Thread(str(note)).requests[CALL].status == "done"
    assert phases(note) == [([CALL], "done")]



def test_an_answer_sent_twice_is_stored_once(servers, note, opened):
    waits(note)
    told = opened(note)
    said = post(servers, note, "say", answer={"text": ASKS}, request=CALL)
    before = kept_file(note)

    again = post(servers, note, "say", answer={"text": ASKS}, request=CALL)

    assert again == {"ok": True, "already": True, "thoughts": said["thoughts"], "rev": said["rev"]}
    assert kept_file(note) == before
    assert phases(note) == [([CALL], "done")]
    # A reply and a decline of that request were answered before as well.
    replied = post(servers, note, "reply", thought=1, answer={"text": "The tail, I would guess."}, request=CALL)
    assert replied == again == post(servers, note, "none", request=CALL)
    assert kept_file(note) == before
    # Nothing was written after the first answer, so the page was sent the thoughts once.
    sent = [thoughts_sent for name, thoughts_sent in told.queue if name == "thoughts"]
    assert sent == [{"thoughts": said["thoughts"], "rev": said["rev"]}]

    # An answer that was stored while its request was not closed: sent again, it closes the request.
    late = "89abcdef0123456789abcdef"
    acts.file_turn(note, [asks("chat", late, "Anything else?")])
    post(servers, note, "none", request=late)
    threads.Thread(str(note)).add_request("chat", "Anything else?", rid=late)
    assert post(servers, note, "none", request=late)["already"] is True
    assert phases(note) == [([CALL], "done"), ([late], "done")]



def test_the_notes_pages_are_sent_the_thoughts(servers, note, tmp_path, opened):
    other = tmp_path / "other.md"
    other.write_text(NOTE)
    told, elsewhere = opened(note), opened(other)

    said = post(servers, note, "say", answer={"text": ASKS, "quote": SHOWN})

    assert list(told.queue) == [("thoughts", {"thoughts": said["thoughts"], "rev": said["rev"]})]
    assert told.queue[0][1] == acts.show(note)
    # A read and a refusal wrote nothing, so they tell no page.
    post(servers, note, "show")
    assert post(servers, note, "reply", thought=7, answer={"text": "To no thought."})["done"] is False
    assert len(told.queue) == 1
    # Every other write tells the page as well.
    resolved = post(servers, note, "resolve", thought=1)
    assert list(told.queue)[1:] == [("thoughts", {"thoughts": resolved["thoughts"], "rev": resolved["rev"]})]
    assert list(elsewhere.queue) == []



def test_events_arrive_in_the_order_of_the_writes(servers, note, one_render, opened, monkeypatch):
    told = opened(note)
    shown = thoughts.shown

    with ThreadPoolExecutor(max_workers=1) as another:
        def answers_late(data, blocks):
            # The first write is in the file, and its answer is not made yet. A second write is sent now and
            # ends: the first one's event, sent after it, would take the second's thought back off the page.
            monkeypatch.setattr(thoughts, "shown", shown)
            second = another.submit(post, servers, note, "say", answer={"text": "The second to write."})
            wait([second], timeout=10)
            return shown(data, blocks)

        monkeypatch.setattr(thoughts, "shown", answers_late)
        post(servers, note, "say", answer={"text": "The first to write."})

    events = [[one["messages"][0]["text"] for one in sent["thoughts"]] for _, sent in told.queue]
    assert events == [["The first to write.", "The second to write."]]
    assert told.queue[-1] == ("thoughts", acts.show(note))
    assert told.queue[-1][1]["rev"] == stored(note)[1]



def test_an_event_is_sent_before_the_next_write_starts(servers, note, one_render, opened, monkeypatch):
    told = opened(note)
    pressing = show(servers, note)["id"]  # a second page of the note: the one I press a thought on
    publish = deliver.publish

    with ThreadPoolExecutor(max_workers=1) as another:
        def sends_late(signed, event, data):
            # riddle's thought is in the file, and its event is not sent yet. My press on it is sent now and
            # given time to end, which it must not: the page would be sent the thought resolved, then open.
            monkeypatch.setattr(deliver, "publish", publish)
            press = another.submit(page, "POST", f"/p/{pressing}/thought", {"id": 1, "act": "resolve"})
            wait([press], timeout=0.5)
            publish(signed, event, data)

        monkeypatch.setattr(deliver, "publish", sends_late)
        post(servers, note, "say", answer={"text": ASKS, "quote": SHOWN})

    events = [[one["state"] for one in sent["thoughts"]] for name, sent in told.queue if name == "thoughts"]
    assert events == [["open"], ["resolved"]]
    assert stored(note)[0]["thoughts"][0]["state"] == "resolved"



# Runs the shell's listener for `thoughts` as the page does, on a stream and a document that record: prints
# the detail of each `av:thoughts` event the document got.
HANDS_ON = """
const listeners = {};
const es = { addEventListener: (name, listener) => { listeners[name] = listener; } };
const document = new EventTarget();
const got = [];
document.addEventListener("av:thoughts", (event) => got.push(event.detail));
%s
listeners.thoughts({ data: process.argv[1] });
console.log(JSON.stringify(got));
"""


@pytest.mark.skipif(not NODE, reason="missing: node")
def test_the_shell_hands_the_thoughts_event_on():
    listeners = set(re.findall(r'\bes\.addEventListener\("([\w-]+)"', SHELL)) - {"open", "error"}
    assert listeners == set(deliver.EVENTS) and "thoughts" in listeners

    [listener] = re.findall(r'^es\.addEventListener\("thoughts",.*?^\}\);$', SHELL, flags=re.M | re.S)
    payload = {"thoughts": [{"id": 1, "quote": None, "messages": [{"by": "riddle", "text": "<b>&amp;"}]}], "rev": "9f"}
    assert NODE
    # boundary reason: node runs the client snippet under test
    ran = subprocess.run(
        [NODE, "-e", HANDS_ON % listener, json.dumps(payload)], capture_output=True, text=True, timeout=30
    )
    assert ran.returncode == 0, ran.stderr
    assert json.loads(ran.stdout) == [payload]

