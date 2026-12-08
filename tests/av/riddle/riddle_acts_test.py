"""riddle/acts.py: each act on a note's thoughts, as a route or the command asks for it. These
render with the real cmark-gfm and write files under tmp_path, so they are not pure."""

import copy
import hashlib
import shutil
import threading
import time
from pathlib import Path

import pytest
from avlib.riddle import acts, store, thoughts
from riddle_acts_support import (
    ACTS,
    ASKS,
    NOTE,
    SETUP,
    SHOWN,
    call,
    challenge,
    mine,
    names,
    refusal,
    refused,
    riddles,
    stored,
    thought,
)

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

NOT_IN_THE_NOTE = "launch.md: the quote is not in the note: copy the words from the note"
STALE = "launch.md: the thoughts changed since the page read them"


def shows(*held):
    """Each stored thought as `show` gives it while its words are in the note on the stored lines."""
    return [{**one, "here": True, "waiting": any(m.get("waiting", False) for m in one["messages"])} for one in held]


def test_a_quote_from_the_rendered_page_is_found(note):
    acts.say(note, {"text": ASKS, "quote": SHOWN})

    kept, rev = stored(note)
    assert kept == {"version": 1, "thoughts": [thought(1, SHOWN, "8", "open", riddles(ASKS))]}
    assert acts.show(note) == {
        "thoughts": [{**thought(1, SHOWN, "8", "open", riddles(ASKS)), "here": True, "waiting": False}],
        "rev": rev,
    }


def test_a_quote_that_is_not_in_the_note_is_refused_and_nothing_is_stored(note):
    assert refusal(acts.say, note, {"text": "And the tail?", "quote": "p99 latency rose"}) == NOT_IN_THE_NOTE
    assert names(note.parent) == ["launch.md"]



def test_the_setup_is_not_the_notes_words(note):
    # The page shows the front matter as a block of code, and a quote is never found in it.
    for setup in ("Decide by Friday", "goal: Decide by Friday", "riddle:"):
        assert refusal(acts.say, note, {"text": "Why Friday?", "quote": setup}) == NOT_IN_THE_NOTE
    assert names(note.parent) == ["launch.md"]

    # Words after the front matter are the note's, from its first line on.
    assert acts.say(note, {"text": "Of what?", "quote": "Search rewrite"})["thoughts"][0]["lines"] == "6"



def test_anchoring_uses_the_note_as_first_read(note, monkeypatch):
    read = Path.read_bytes

    def read_before_edit(path):
        raw = read(path)
        if path == note:
            note.write_text("---\n" + "# extra line\n" * 8 + f"goal: {SHOWN}\n---\n")
        return raw

    monkeypatch.setattr(Path, "read_bytes", read_before_edit)
    placed = acts.say(note, {"text": ASKS, "quote": SHOWN})["thoughts"][0]
    assert (placed["here"], placed["lines"]) == (True, "8")
    assert not acts.show(note)["thoughts"][0]["here"]



def test_no_act_changes_the_note(note):
    before = (NOTE.encode(), note.stat().st_mtime_ns, note.stat().st_ino)
    answered = []

    def act(does, *args):
        answered.append(does(note, *args))
        assert (note.read_bytes(), note.stat().st_mtime_ns, note.stat().st_ino) == before

    act(acts.file_turn, [call("challenge", "r1", "Riddle this", quote=SHOWN, lines="8"),
                         call("chat", "r2", "Anything else?")])
    act(acts.say, {"text": ASKS}, "r1")
    act(acts.reply, 1, {"text": "The tail, I would guess."})
    act(acts.none, "r2")
    act(acts.press, 1, "resolve")
    act(acts.show)
    act(acts.exported, True)

    # What the five acts made of the thoughts, so each did its own act and no other.
    kept, rev = stored(note)
    assert kept == {"version": 1, "thoughts": [
        thought(1, SHOWN, "8", "resolved", mine("Riddle this", "r1", "challenge"), riddles(ASKS, request="r1"),
                riddles("The tail, I would guess.")),
        thought(2, None, "", "dismissed", mine("Anything else?", "r2", "chat", none=True)),
    ]}
    assert answered[4] == answered[5] == {"thoughts": shows(*kept["thoughts"]), "rev": rev}
    assert names(note.parent) == ["launch.md", "launch.md.riddle.json"]



FOREIGN = [
    pytest.param(b'{"notes": []}\n', "a thoughts file needs version", id="another shape"),
    pytest.param(b"thoughts: []\n", "Expecting value: line 1 column 1 (char 0)", id="not JSON"),
    pytest.param(b"\x80\x81", None, id="not text"),
    pytest.param(b'{"version": 0, "thoughts": []}\n', "a thoughts file must be of version 1", id="another version"),
    pytest.param(b"[]\n", "a thoughts file must be an object", id="a list"),
    pytest.param(b"null\n", "a thoughts file must be an object", id="null"),
]


@pytest.mark.parametrize(("raw", "wrong"), FOREIGN)
def test_a_foreign_thoughts_file_is_refused_and_left(note, one_render, raw, wrong):
    file = note.with_name("launch.md.riddle.json")
    file.write_bytes(raw)
    if wrong is None:  # the parser's own words for bytes that are no text, as `store.read` hands them on
        sentence = refusal(store.read, note)
        assert sentence.startswith("launch.md.riddle.json is not a file av wrote ('utf-8' codec can't decode")
        assert sentence.endswith("): move it aside")
    else:
        sentence = f"launch.md.riddle.json is not a file av wrote ({wrong}): move it aside"

    # Whichever of the two says so, the store or the check of what is stored, the refusal is of one kind.
    foreign = ("foreign", sentence)
    assert refused(acts.show, note) == foreign
    assert refused(acts.say, note, {"text": "And the tail?"}) == foreign
    assert refused(acts.say, note, {"text": ASKS, "quote": SHOWN}) == foreign
    assert refused(acts.say, note, {"text": ASKS, "quote": "p99 latency rose"}) == foreign
    assert refused(acts.reply, note, 1, {"text": "The tail, I would guess."}) == foreign
    assert refused(acts.none, note, "r1") == foreign
    assert refused(acts.file_turn, note, [call("chat", "r1", "Anything else?")]) == foreign
    assert refused(acts.press, note, 1, "resolve") == foreign
    assert refused(acts.press, note, 1, "resolve", rev=hashlib.sha256(raw).hexdigest()) == foreign
    assert refused(acts.exported, note, True) == foreign
    assert refused(acts.exported, note, False) == foreign

    assert file.read_bytes() == raw
    assert names(note.parent) == ["launch.md", "launch.md.riddle.json"]



def test_a_filed_call_is_answered_in_its_thought(note):
    filed = challenge(note)

    waits = thought(1, SHOWN, "8", "open", mine("Riddle this", "r1", "challenge", waiting=True))
    assert filed == {"thoughts": [{**waits, "here": True, "waiting": True}], "rev": stored(note)[1]}
    assert filed == acts.show(note)

    said = acts.say(note, {"text": ASKS}, request="r1")

    kept, rev = stored(note)
    answered = thought(1, SHOWN, "8", "open", mine("Riddle this", "r1", "challenge"), riddles(ASKS, request="r1"))
    assert kept == {"version": 1, "thoughts": [answered]}
    assert said == {"thoughts": [{**answered, "here": True, "waiting": False}], "rev": rev}
    assert said == acts.show(note)



def test_resolve_guarded_while_waiting(note):
    challenge(note)
    assert refused(acts.press, note, 1, "resolve") == (
        "invalid", "launch.md: thought 1 waits on r1: it cannot be resolved until the wait clears")
    assert refused(acts.press, note, 1, "dismiss") == (
        "invalid", "launch.md: thought 1 waits on r1: it cannot be dismissed until the wait clears")
    # The answer clears the wait, and then the press goes through.
    acts.say(note, {"text": ASKS}, request="r1")
    assert acts.press(note, 1, "resolve")["thoughts"][0]["state"] == "resolved"


def test_a_filed_quote_is_kept_as_the_note_has_it(note):
    calls = [
        call("ask", "r1", "Which one?", quote="FASTER   because\nP50 latency", lines="3"),
        call("ask", "r2", "Since when?", quote="**faster** because [p50 latency](https://x.test/p50) dropped."),
        call("draw", "r3", "Draw the tail", quote="p99 latency rose", lines="12-14"),
    ]
    sent = copy.deepcopy(calls)

    filed = acts.file_turn(note, calls)

    assert stored(note)[0]["thoughts"] == [
        thought(1, SHOWN, "8", "open", mine("Which one?", "r1", "ask", waiting=True)),
        # Copied from the source, and filed as the page shows it. The words end at their last letter.
        thought(2, f"{SHOWN} dropped", "8", "open", mine("Since when?", "r2", "ask", waiting=True)),
        thought(3, "p99 latency rose", "12-14", "open", mine("Draw the tail", "r3", "draw", waiting=True)),
    ]
    assert [(one["id"], one["here"], one["lines"]) for one in filed["thoughts"]] == [
        (1, True, "8"), (2, True, "8"), (3, False, "12-14"),
    ]
    assert filed == acts.show(note)
    assert calls == sent  # the turn it was handed is as it was



def test_filing_and_showing_prefer_the_selected_duplicate(note):
    earlier = SETUP + "First WORDS\n\nnext paragraph.\n"
    note.write_text(earlier + "\nFirst words\n\nNEXT paragraph.\n")
    selected = call("ask", "r1", ASKS, quote="words next", lines="8-10")
    assert refusal(acts.file_turn, note, [{**selected, "lines": [8, 10]}]) == (
        "launch.md: a call's lines must be like 12 or 12-14, or empty"
    )
    filed = acts.file_turn(note, [selected])
    kept = stored(note)[0]["thoughts"][0]
    assert (kept["quote"], kept["lines"]) == ("words NEXT", "8-10")
    assert filed["thoughts"][0]["lines"] == acts.show(note)["thoughts"][0]["lines"] == "8-10"

    note.write_text(earlier)
    assert acts.show(note)["thoughts"][0]["lines"] == "4-6"



def test_a_call_on_words_that_stand_twice_is_filed_and_shown_where_the_owner_selected_them(note):
    # Line 5 holds the word twice, in other capitals: the quote that is kept tells which place was found.
    twice = SETUP + "\nWe cache results Per query or per user.\n"
    note.write_text(twice)
    second, first, edited = "We cache results Per query or ", "We cache results ", "We keep answers per day or "
    turn = [call("ask", f"r{at}", ASKS, quote="PER", lines="5", prefix=before)
            for at, before in enumerate((second, first, edited), 1)]

    filed = acts.file_turn(note, turn)

    # Each is filed as the note has it at the place its text stands before, and at the first with no such place.
    kept = stored(note)[0]["thoughts"]
    assert [(one["quote"], one["lines"], one["prefix"]) for one in kept] == [
        ("per", "5", second), ("Per", "5", first), ("Per", "5", edited),
    ]
    # A page is answered the text with each thought, and so is a later read.
    assert [one["prefix"] for one in filed["thoughts"]] == [second, first, edited]
    assert filed == acts.show(note)
    # riddle quotes words and names no place: its thought is on the first, and keeps no such text.
    said = acts.say(note, {"text": "Per what?", "quote": "per"})
    assert (said["thoughts"][3]["quote"], "prefix" in said["thoughts"][3]) == ("Per", False)
    assert "prefix" not in stored(note)[0]["thoughts"][3]

    # A paragraph goes in above: every thought is shown two lines further down, with its text as it was filed.
    note.write_text(twice.replace("\nWe cache", "\nA paragraph above it.\n\nWe cache"))
    moved = acts.show(note)["thoughts"]
    assert [(one["here"], one["lines"], one.get("prefix")) for one in moved] == [
        (True, "7", second), (True, "7", first), (True, "7", edited), (True, "7", None),
    ]
    assert stored(note)[0]["thoughts"][:3] == kept  # a read writes nothing



def test_a_press_on_what_changed_is_refused(note):
    acts.say(note, {"text": ASKS, "quote": SHOWN})
    seen = acts.show(note)["rev"]
    acts.say(note, {"text": "And the tail?"})  # the thoughts change after the page read them
    kept = stored(note)

    for old in (seen, ""):  # a page that saw one thought, and one that saw none
        assert refusal(acts.press, note, 1, "resolve", rev=old) == STALE
    assert stored(note) == kept
    assert [one["state"] for one in kept[0]["thoughts"]] == ["open", "open"]

    pressed = acts.press(note, 1, "resolve", rev=kept[1])

    assert [one["state"] for one in stored(note)[0]["thoughts"]] == ["resolved", "open"]
    assert pressed == acts.show(note)
    assert pressed["rev"] == stored(note)[1] != kept[1]
    # A press that names no revision is written whatever a page saw.
    assert [one["state"] for one in acts.press(note, 1, "reopen")["thoughts"]] == ["open", "open"]



def test_show_follows_the_note(note):
    acts.say(note, {"text": ASKS, "quote": SHOWN})
    kept = stored(note)

    def placed():
        return [(one["quote"], one["here"], one["lines"]) for one in acts.show(note)["thoughts"]]

    assert placed() == [(SHOWN, True, "8")]
    note.write_bytes(NOTE.replace("**faster** because", "quicker since").encode())
    assert placed() == [(SHOWN, False, "8")]  # the stored lines, while the words are gone
    note.write_bytes(NOTE.replace("# Search rewrite\n", "# Search rewrite\n\nTwo lines more.\n").encode())
    assert placed() == [(SHOWN, True, "10")]
    assert stored(note) == kept  # show reads: the file still says line 8



def test_exported_gives_the_note_with_its_thoughts(note):
    acts.say(note, {"text": ASKS, "quote": SHOWN})

    assert acts.exported(note, True) == f"{NOTE}\n---\n\n> {SHOWN}\n\n**riddle:** {ASKS}\n"
    assert acts.exported(note, False) == NOTE



@pytest.mark.parametrize(("act", "args"), ACTS)
def test_a_note_that_is_not_there_is_refused(note, act, args):
    challenge(note)
    folder = note.parent
    kept = (folder / "launch.md.riddle.json").read_bytes()
    note.unlink()  # its thoughts file stays: every act here would be taken were the note there
    (folder / "folder.md").mkdir()
    (folder / "file.md").write_bytes(b"A file is no folder of notes.\n")
    (folder / "loop.md").symlink_to("loop.md")
    long = "n" * 300 + ".md"  # longer than a file's name may be
    before = names(folder)

    assert refusal(act, note, *args) == "launch.md is not there"
    # Whatever the system says is in the way: a folder, a file in the path, a link to itself, a name too long.
    assert refusal(act, folder / "folder.md", *args) == "folder.md is not there"
    assert refusal(act, folder / "file.md" / "inner.md", *args) == "inner.md is not there"
    assert refusal(act, folder / "loop.md", *args) == "loop.md is not there"
    assert refusal(act, folder / long, *args) == f"{long} is not there"

    assert (folder / "launch.md.riddle.json").read_bytes() == kept
    assert names(folder) == before



def test_two_writers_lose_no_thought(note, monkeypatch):
    together = threading.Barrier(2)
    broke = []
    say = thoughts.say

    def say_in_a_moment(*args, **more):  # an act takes a moment, as one on a long file does: two writers then meet
        time.sleep(0.005)
        return say(*args, **more)

    def says(who):
        try:
            together.wait(5)
            for nth in range(10):
                acts.say(note, {"text": f"{who} {nth}"})
        except BaseException as err:  # an error in a thread fails no test by itself
            broke.append(err)

    monkeypatch.setattr(thoughts, "say", say_in_a_moment)
    writers = [threading.Thread(target=says, args=(who,)) for who in ("one", "two")]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()

    assert broke == []
    held = stored(note)[0]["thoughts"]
    assert [one["id"] for one in held] == list(range(1, 21))
    assert sorted(one["messages"][0]["text"] for one in held) == sorted(
        f"{who} {nth}" for who in ("one", "two") for nth in range(10)
    )

