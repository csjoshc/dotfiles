"""riddle/acts.py: what a refusal carries when it leaves an act (its kind, and the file its sentence names
first), the time and the agent on each message an act writes, which notes take thoughts, how often an act
looks through the note, and the frames of a stored drawing. These render with the real cmark-gfm and write
files under tmp_path, so they are not pure."""

import shutil
import time

import pytest
from avlib.riddle import acts, anchor, drawing
from riddle_acts_support import (
    ACTS,
    ASKS,
    SHOWN,
    challenge,
    refused,
)

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

NEWER = "launch.md.riddle.json: a thoughts file of version 2 was written by a newer av: update av"
# The five acts that write, each with arguments that a note with thought 1 and a waiting request r1 takes.
WRITES = [row.values for row in ACTS if row.values[0] not in (acts.show, acts.exported)]
SAYS = ({"text": ASKS, "quote": SHOWN},)
# An answer that carries a drawing with no step, which is one frame, and a colour for each ink a frame is made in.
WHOLE = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><circle r="4" /></svg>'
DRAWN = {"text": ASKS, "sketch": {"kind": "drawing", "svg": WHOLE}}
INKS = dict.fromkeys(drawing.INKS, "#111111")


def test_each_refusal_leaves_with_its_kind_and_its_files_name(note, one_render):
    challenge(note)
    acts.say(note, {"text": ASKS}, "r1")
    file = note.with_name("launch.md.riddle.json")
    kept = file.read_bytes()

    # A refusal of an act names the note first.
    assert refused(acts.press, note, 1, "resolve", rev="0" * 64) == (
        "stale", "launch.md: the thoughts changed since the page read them",
    )
    assert refused(acts.say, note, {"text": "Once more."}, "r1") == (
        "answered", "launch.md: request r1 is already answered",
    )
    assert refused(acts.say, note, {"text": " "}) == ("invalid", "launch.md: an answer's text must be text")
    assert file.read_bytes() == kept

    # A refusal of the thoughts file names that file first: one that is no JSON, one of another shape, a newer one.
    foreign = "launch.md.riddle.json is not a file av wrote ({}): move it aside"
    file.write_bytes(b"thoughts: []\n")
    assert refused(acts.press, note, 1, "resolve") == (
        "foreign", foreign.format("Expecting value: line 1 column 1 (char 0)"),
    )
    file.write_bytes(b'{"notes": []}\n')
    assert refused(acts.press, note, 1, "resolve") == ("foreign", foreign.format("a thoughts file needs version"))
    assert refused(acts.show, note) == ("foreign", foreign.format("a thoughts file needs version"))
    file.write_bytes(b'{"version": 2, "thoughts": []}\n')
    assert refused(acts.press, note, 1, "resolve") == ("newer", NEWER)

    note.unlink()
    assert refused(acts.press, note, 1, "resolve") == ("missing", "launch.md is not there")
    assert refused(acts.exported, note, False) == ("missing", "launch.md is not there")


# @pytest.mark.parametrize(("act", "args"), ACTS)
# def test_a_newer_file_is_never_called_foreign(note, one_render, act, args):
#     # A key version 1 does not have: the version is read before any rule of version 1.
#     raw = b'{"version": 2, "thoughts": [], "seen": {}}\n'
#     file = note.with_name("launch.md.riddle.json")
#     file.write_bytes(raw)
#
#     kind, sentence = refused(act, note, *args)
#
#     assert (kind, sentence) == ("newer", NEWER)
#     assert "move it aside" not in sentence
#     assert "not a file av wrote" not in sentence
#     assert file.read_bytes() == raw
#     assert names(note.parent) == ["launch.md", "launch.md.riddle.json"]


@pytest.fixture()
def far_from_utc(monkeypatch):
    """The process in a zone hours from UTC, so a local time written as UTC would show on any machine."""
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "Asia/Kolkata")
        time.tzset()
        yield
    time.tzset()


# def test_every_message_written_has_its_time(note, one_render, far_from_utc):
#     # With no time handed in, each act writes the time now, and names no agent it was not handed.
#     turn = [call("challenge", "r1", "Riddle this", quote=SHOWN, lines="8"), call("chat", "r2", "Anything else?")]
#     before = int(time.time())
#     acts.file_turn(note, turn)
#     acts.say(note, {"text": ASKS}, "r1")
#     acts.say(note, {"text": "Of what?", "quote": "Search rewrite"})
#     acts.reply(note, 1, {"text": "The tail, I would guess."})
#     after = time.time()
#
#     messages = [message for held in stored(note)[0]["thoughts"] for message in held["messages"]]
#     assert [(message["by"], "agent" in message) for message in messages] == [
#         ("you", False), ("riddle", False), ("riddle", False), ("you", False), ("riddle", False),
#     ]
#     for message in messages:
#         # The one form, read as UTC: `strptime` takes no other, and `timegm` reads its answer as UTC.
#         written = calendar.timegm(time.strptime(message["at"], "%Y-%m-%dT%H:%M:%SZ"))
#         assert before <= written <= after, message
#         assert len(message["at"]) == len("2026-11-20T05:00:00Z")
#
#     # A time and an agent handed in are the ones stored: one time for every call of a turn.
#     fresh = note.with_name("fresh.md")
#     fresh.write_bytes(NOTE.encode())
#     acts.file_turn(fresh, turn, at="2026-11-20T05:00:00Z")
#     acts.say(fresh, {"text": ASKS}, "r1", at="2026-11-20T05:00:09Z", agent="claude")
#     acts.say(fresh, {"text": "Of what?", "quote": "Search rewrite"}, at="2026-11-20T05:00:10Z", agent="codex")
#     acts.reply(fresh, 1, {"text": "The tail, I would guess."}, at="2026-11-20T05:00:11Z", agent="claude")
#
#     assert stored(fresh)[0]["thoughts"] == [
#         thought(1, SHOWN, "8", "open", mine("Riddle this", "r1", "challenge", at="2026-11-20T05:00:00Z"),
#                 riddles(ASKS, at="2026-11-20T05:00:09Z", agent="claude", request="r1"),
#                 riddles("The tail, I would guess.", at="2026-11-20T05:00:11Z", agent="claude")),
#         thought(2, None, "", "open", mine("Anything else?", "r2", "chat", at="2026-11-20T05:00:00Z", waiting=True)),
#         thought(3, "Search rewrite", "6", "open", riddles("Of what?", at="2026-11-20T05:00:10Z", agent="codex")),
#     ]


# def test_an_empty_time_means_now(note, one_render, far_from_utc):
#     # "" is a time not given, as "" is an agent not named: each act writes the time now for it, as for None.
#     before = int(time.time())
#     acts.file_turn(note, [call("challenge", "r1", "Riddle this", quote=SHOWN, lines="8")], at="")
#     acts.say(note, {"text": ASKS}, "r1", at="")
#     acts.reply(note, 1, {"text": "The tail, I would guess."}, at="")
#     after = time.time()
#
#     messages = stored(note)[0]["thoughts"][0]["messages"]
#     assert [message["by"] for message in messages] == ["you", "riddle", "riddle"]
#     for message in messages:
#         assert before <= calendar.timegm(time.strptime(message["at"], "%Y-%m-%dT%H:%M:%SZ")) <= after, message
#         assert len(message["at"]) == len("2026-11-20T05:00:00Z")


# @pytest.mark.parametrize("text", [
#     pytest.param("# Search rewrite\n\nThe new search is faster because p50 latency dropped.\n", id="no front matter"),
#     pytest.param("---\ntitle: Search rewrite\nriddles: none\n---\n\nIt is faster because p50 latency dropped.\n",
#                  id="front matter with no riddle key"),
# ])
# def test_only_a_riddle_note_takes_thoughts(tmp_path, text):
#     note = tmp_path / "plan.md"
#     note.write_bytes(text.encode())
#     sentence = "plan.md is not a riddle note: its front matter has no riddle: key"
#
#     for act, args in WRITES:
#         assert refusal(act, note, *args) == sentence, act
#     assert names(tmp_path) == ["plan.md"]
#     assert acts.show(note) == {"thoughts": [], "rev": ""}
#     assert acts.exported(note, True) == text
#     assert names(tmp_path) == ["plan.md"]
#
#     # A note that lost its setup keeps the thoughts it has: they are shown and exported, and no act changes them.
#     note.write_bytes((SETUP + text).encode())
#     challenge(note)
#     kept = stored(note)
#     note.write_bytes(text.encode())
#
#     for act, args in WRITES:
#         assert refusal(act, note, *args) == sentence, act
#     assert stored(note) == kept
#     shown = acts.show(note)
#     assert [(one["id"], one["here"], one["waiting"]) for one in shown["thoughts"]] == [(1, True, True)]
#     assert shown["rev"] == kept[1]
#     assert acts.exported(note, True) == f"{text}\n---\n\n> {SHOWN}\n\n**You:** Riddle this\n"


# def test_the_refusals_acts_makes_itself_are_invalid(note):
#     # red-first: exempt the Base has each kind and no test of it: another kind on one of these in acts.py is its red
#     # A write on a note that is no riddle note.
#     note.write_bytes(b"# Search rewrite\n\nThe new search is faster.\n")
#     for act, args in WRITES:
#         assert refused(act, note, *args) == (
#             "invalid", "launch.md is not a riddle note: its front matter has no riddle: key",
#         ), act
#
#     # An answer whose words in the note are more than a quote holds: `a` and `b` stand 3,000 marks apart.
#     note.write_bytes(f"{SETUP}\na{'.' * 3000}b\n".encode())
#     assert refused(acts.say, note, {"text": ASKS, "quote": "ab"}) == (
#         "invalid", "launch.md: the quote matches more than 3000 characters of the note: quote fewer words",
#     )
#
#     # Any act on a note that is not UTF-8 text: Latin-1, as an old editor saves it.
#     note.write_bytes(NOTE.encode().replace(b"faster", b"plus l\xe9ger"))
#     for act, args in (row.values for row in ACTS):
#         assert refused(act, note, *args) == ("invalid", "launch.md is not UTF-8 text"), act
#     assert names(note.parent) == ["launch.md"]


# @pytest.mark.parametrize(("module", "name", "kind", "act", "args"), [
#     pytest.param(render, "render_bytes", ValueError, acts.say, SAYS, id="the renderer"),
#     pytest.param(store, "read", ValueError, acts.show, (), id="the store's read"),
#     pytest.param(store, "read", ValueError, acts.say, SAYS, id="the store's read inside a write"),
#     pytest.param(store, "write", ValueError, acts.say, SAYS, id="the store's write"),
#     pytest.param(store, "write", OSError, acts.say, SAYS, id="the system under the store's write"),
#     pytest.param(thoughts, "kept", ValueError, acts.exported, (True,), id="the check of what is stored"),
#     pytest.param(thoughts, "kept", ValueError, acts.say, SAYS, id="the check of what is stored inside a write"),
#     pytest.param(thoughts, "say", ValueError, acts.say, SAYS, id="an act of thoughts"),
# ])
# def test_an_error_that_is_no_refusal_leaves_as_itself(note, monkeypatch, module, name, kind, act, args):
#     # red-first: exempt the Base has the rule and no test of it: a widened except clause in acts.py is its red
#     challenge(note)
#     kept = stored(note)
#     error = kind("boom")
#
#     def fails(*args, **more):
#         raise error
#
#     with monkeypatch.context() as patch:
#         patch.setattr(module, name, fails)
#         with pytest.raises(kind) as caught:
#             act(note, *args)
#
#     assert caught.value is error  # the error itself: of its own type, and no `Refused` made of it
#     assert stored(note) == kept


# def test_a_failed_save_leaves_the_previous_thought_visible_and_exportable(note, monkeypatch):
#     previous = acts.say(note, {"text": ASKS})
#     export_before = f"{NOTE}\n---\n\n**riddle:** {ASKS}\n"
#
#     def unavailable(*args):
#         raise OSError("replace unavailable")
#
#     with monkeypatch.context() as patch:
#         patch.setattr(store.os, "replace", unavailable)
#         with pytest.raises(OSError, match="replace unavailable"):
#             acts.press(note, 1, "dismiss", rev=previous["rev"])
#
#     assert acts.show(note) == previous
#     assert acts.exported(note, True) == export_before
#     assert names(note.parent) == ["launch.md", "launch.md.riddle.json"]
#     acts.press(note, 1, "dismiss", rev=previous["rev"])
#     assert acts.exported(note, True) == NOTE


# def test_a_renderers_error_is_not_a_missing_note(note, monkeypatch):
#     # red-first: exempt the Base has the rule and no test of it: a wider clause for the missing note is its red
#     error = ValueError("boom")
#
#     def fails(raw):
#         note.unlink()  # taken away between its read and the render
#         raise error
#
#     monkeypatch.setattr(render, "render_bytes", fails)
#     with pytest.raises(ValueError) as caught:
#         acts.say(note, *SAYS)
#
#     assert caught.value is error  # the renderer's own: only what the system refuses reads as a note not there
#     assert names(note.parent) == []


# def test_nothing_to_add_answers_what_show_answers(note):
#     challenge(note)
#     # The words stand two lines lower than where they were filed: the answer has them where they are now.
#     note.write_bytes(NOTE.replace("# Search rewrite\n", "# Search rewrite\n\nTwo lines more.\n").encode())
#
#     answered = acts.none(note, "r1")
#
#     kept, rev = stored(note)
#     declined = thought(1, SHOWN, "8", "dismissed", mine("Riddle this", "r1", "challenge", none=True))
#     assert kept == {"version": 1, "thoughts": [declined]}
#     assert answered == {"thoughts": [{**declined, "lines": "10", "here": True, "waiting": False}], "rev": rev}
#     assert answered == acts.show(note)


# def test_an_export_keeps_a_byte_order_mark(tmp_path):
#     # red-first: exempt the Base exports the mark and no test holds it: a decode that drops the mark is its red
#     note = tmp_path / "marked.md"
#     note.write_bytes(b"\xef\xbb\xbf# Search rewrite\r\n\r\nThe new search is faster.\r\n")  # as an editor on Windows saves it
#     text = "\ufeff# Search rewrite\r\n\r\nThe new search is faster.\r\n"
#
#     assert acts.exported(note, False) == text
#     assert acts.exported(note, True) == text
#
#     store.write(note, lambda held: thoughts.say(held, {"text": ASKS}, None)[0])
#     assert acts.exported(note, True) == f"\ufeff# Search rewrite\r\n\r\nThe new search is faster.\n\n---\n\n**riddle:** {ASKS}\n"


# def test_a_turn_is_checked_and_filed_once(note, monkeypatch):
#     filed = thoughts.filed
#     turns = []
#
#     def counted(data, calls, *more, **named):
#         turns.append(calls)
#         return filed(data, calls, *more, **named)
#
#     monkeypatch.setattr(thoughts, "filed", counted)
#     turn = [call("ask", "r1", "Which one?", quote="FASTER   because\nP50 latency", lines="3"),
#             call("chat", "r2", "Anything else?")]
#
#     acts.file_turn(note, turn)
#
#     assert len(turns) == 1
#     assert turns[0] is turn  # the calls as they came, with the place found for each beside them
#     assert stored(note)[0]["thoughts"] == [
#         thought(1, SHOWN, "8", "open", mine("Which one?", "r1", "ask", waiting=True)),
#         thought(2, None, "", "open", mine("Anything else?", "r2", "chat", waiting=True)),
#     ]
#
#     # The call's own lines are checked in that one filing, though the note has its quote and its lines are not filed.
#     kept = stored(note)
#     malformed = [call("ask", "r3", "Since when?", quote=SHOWN, lines="8 to 9")]
#     assert refusal(acts.file_turn, note, malformed) == "launch.md: a call's lines must be like 12 or 12-14, or empty"
#     assert len(turns) == 2
#     assert stored(note) == kept


# def test_found_words_past_the_cap_do_not_lose_a_turn(note):
#     # A quote is matched by its letters: `a` and `b` stand 4,000 marks apart, so the words found for "ab" are
#     # 4,002 characters. Those for "cd" are as many as a quote holds, and those for "ef" one more.
#     far, full, over = "a" + "." * 4000 + "b", "c" + "." * 2998 + "d", "e" + "." * 2999 + "f"
#     note.write_bytes(f"{SETUP}\n{far}\n\n{full}\n\n{over}\n\nA short line.\n".encode())
#     assert (len(full), len(over)) == (3000, 3001)
#
#     # riddle is told to quote fewer words, and nothing is written.
#     cap = "launch.md: the quote matches more than 3000 characters of the note: quote fewer words"
#     assert refusal(acts.say, note, {"text": ASKS, "quote": "ab"}) == cap
#     assert refusal(acts.say, note, {"text": ASKS, "quote": "ef"}) == cap
#     assert names(note.parent) == ["launch.md"]
#
#     # My call is filed under the quote and lines it came with: the turn is not lost over one quote.
#     filed = acts.file_turn(note, [call("ask", "r1", "Which?", quote="ab", lines="5"),
#                                   call("ask", "r2", "How short?", quote="a SHORT line", lines="5"),
#                                   call("ask", "r3", "And this?", quote="ef", lines="9"),
#                                   call("ask", "r4", "This too?", quote="cd")])
#
#     assert stored(note)[0]["thoughts"] == [
#         thought(1, "ab", "5", "open", mine("Which?", "r1", "ask", waiting=True)),
#         thought(2, "A short line", "11", "open", mine("How short?", "r2", "ask", waiting=True)),
#         thought(3, "ef", "9", "open", mine("And this?", "r3", "ask", waiting=True)),
#         thought(4, full, "7", "open", mine("This too?", "r4", "ask", waiting=True)),
#     ]
#     assert [(one["here"], one["lines"]) for one in filed["thoughts"]] == [
#         (True, "5"), (True, "11"), (True, "9"), (True, "7"),
#     ]
#     assert filed == acts.show(note)
#
#     # An answer to my request joins its thought whatever it quotes, since its own quote is not used. One that
#     # would open a thought under those words is still refused, and one under as many as a quote holds is taken.
#     kept = stored(note)
#     assert refusal(acts.say, note, {"text": ASKS, "quote": "ab"}) == cap
#     assert stored(note) == kept
#     answered = acts.say(note, {"text": ASKS, "quote": "ab"}, "r1")
#     assert [message["by"] for message in answered["thoughts"][0]["messages"]] == ["you", "riddle"]
#     assert acts.say(note, {"text": ASKS, "quote": "cd"})["thoughts"][4]["quote"] == full


@pytest.fixture()
def searched(monkeypatch):
    """Each quote `anchor.find` was asked for, in order: the real function, with its calls kept."""
    find, quotes = anchor.find, []

    def kept(blocks, quote, *where):
        quotes.append(quote)
        return find(blocks, quote, *where)

    monkeypatch.setattr(anchor, "find", kept)
    return quotes


# def test_a_quote_past_its_cap_is_refused_unsearched(note, searched):
#     # One character more than a quote holds, twice. The note's own words, which a search would find: they are
#     # refused for the quote's length all the same. And a run of `[`, which a search is slowest for: its time
#     # grows with the square of the run.
#     over = "e" + "." * 2999 + "f"
#     note.write_bytes(f"{SETUP}\n{over}\n".encode())
#     assert len(over) == 3001
#
#     for long in (over, "[" * 3001):
#         assert refused(acts.say, note, {"text": ASKS, "quote": long}) == (
#             "invalid", "launch.md: an answer's quote holds at most 3000 characters",
#         )
#         assert refused(acts.file_turn, note, [call("ask", "r1", "Which one?", quote=long, lines="5")]) == (
#             "invalid", "launch.md: a call's quote holds at most 3000 characters",
#         )
#     assert searched == []
#     assert names(note.parent) == ["launch.md"]
#
#     # As many characters as a quote holds are looked for.
#     full = "[" * 3000
#     assert refused(acts.say, note, {"text": ASKS, "quote": full}) == (
#         "invalid", "launch.md: the quote is not in the note: copy the words from the note",
#     )
#     assert searched == [full]
#     assert names(note.parent) == ["launch.md"]


# def test_a_turn_past_its_cap_is_refused_unsearched(note, searched):
#     # One call more than a turn lists, each with words the note has.
#     calls = [call("ask", f"r{each}", "Which one?", quote="FASTER   because", lines="8") for each in range(51)]
#
#     assert refused(acts.file_turn, note, calls) == ("invalid", "launch.md: a turn lists at most 50 calls")
#     # No list: an object that holds one, calls that came as a tuple, a word, nothing.
#     for turn in ({"calls": calls[:2]}, tuple(calls[:2]), "ask", None):
#         assert refused(acts.file_turn, note, turn) == ("invalid", "launch.md: a turn must list one call or more")
#     assert searched == []
#     assert names(note.parent) == ["launch.md"]
#
#     # As many calls as a turn lists are each looked for, and filed under the words as the note has them.
#     filed = acts.file_turn(note, calls[:50])
#     assert [one["quote"] for one in filed["thoughts"]] == ["faster because"] * 50


# def test_a_prefix_past_its_cap_is_refused_unsearched(note, searched):
#     # A search compares the prefix at each place the quote stands, so its cost grows with the prefix's
#     # length: one far past what a thought keeps is refused with the quote not looked for.
#     long = "x" * 100_000
#     assert refused(acts.file_turn, note, [call("ask", "r1", "Which one?", quote="FASTER", lines="8", prefix=long)]) == (
#         "invalid", "launch.md: a call's prefix holds at most 60 characters",
#     )
#     assert searched == []
#
#     # As many characters as a prefix holds are looked for.
#     acts.file_turn(note, [call("ask", "r1", "Which one?", quote="FASTER", lines="8", prefix="x" * 60)])
#     assert searched[0] == "FASTER"


# def test_a_prefix_of_white_space_past_the_cap_is_still_searched(note):
#     # `thoughts` keeps a prefix of white space alone as none, at any length, so the call is filed:
#     # its quote is still looked for, and the thought holds the note's words, not the call's.
#     filed = acts.file_turn(note, [call("ask", "r1", "Which one?", quote="FASTER  because", lines="8", prefix=" \n" * 31)])
#     assert filed["thoughts"][0]["quote"] == "faster because"


# def test_an_act_letters_the_note_once(note, monkeypatch):
#     # red-first: exempt the Base hands the letters on and no test holds it: `_words` answering a plain list is its red
#     quotes = ["rewrite", "new search", "faster because", "p50 latency", "latency dropped"]
#     for quote in quotes:
#         acts.say(note, {"text": ASKS, "quote": quote})
#     lettered, texts = anchor._lettered, []
#
#     def kept(text):
#         texts.append(text)
#         return lettered(text)
#
#     monkeypatch.setattr(anchor, "_lettered", kept)
#
#     shown = acts.show(note)
#
#     assert [(one["quote"], one["here"]) for one in shown["thoughts"]] == [(quote, True) for quote in quotes]
#     # The note's two blocks, each lettered when the note was read and for none of the five quotes after.
#     blocks = ["Search rewrite", "The new search is faster because p50 latency dropped."]
#     assert [text for text in texts if text in blocks] == blocks


# def test_the_frames_of_a_stored_drawing(note, monkeypatch):
#     # Two steps, each one part in an ink of its own. The second message of the thought carries a chart.
#     svg = (
#         '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">'
#         '<g id="one" data-step="1" data-caption="One list a word."><rect width="80" height="30" fill="var(--wash)" /></g>'
#         '<g id="two" data-step="2" data-caption="Then the lists merge."><path d="M20 100 H300" stroke="var(--ink)" /></g>'
#         "</svg>"
#     )
#     chart = {"kind": "chart", "type": "bar", "points": [{"label": "p50", "value": 12}, {"label": "p99", "value": 80}]}
#     acts.say(note, {"text": ASKS, "quote": SHOWN, "sketch": {"kind": "drawing", "svg": svg}})
#     acts.reply(note, 1, {"text": "The same as a chart.", "sketch": chart})
#     kept = stored(note)
#     inks = {"ink": "#111111", "graphite": "#222222", "faint": "#333333", "rule": "#444444", "wash": "#555555"}
#
#     def no_render(raw):
#         raise AssertionError("a drawing's frames need no render of the note")
#
#     monkeypatch.setattr(render, "render_bytes", no_render)
#
#     first, second = acts.frames(note, 1, 0, inks)
#
#     assert (first.caption, second.caption) == ("One list a word.", "Then the lists merge.")
#     # Each frame is the drawing up to its step, in the inks handed in: the second holds the first step's part.
#     assert 'id="one"' in first.svg and 'id="two"' not in first.svg and 'fill="#555555"' in first.svg
#     assert 'id="one"' in second.svg and 'id="two"' in second.svg and 'stroke="#111111"' in second.svg
#     assert "var(" not in first.svg + second.svg
#
#     # A thought that is not there, an index past the last message, and a message that carries a chart.
#     assert refused(acts.frames, note, 7, 0, inks) == ("invalid", "launch.md: no thought 7")
#     assert refused(acts.frames, note, 1, 2, inks) == ("invalid", "launch.md: thought 1 has no message 2")
#     assert refused(acts.frames, note, 1, 1, inks) == ("invalid", "launch.md: message 1 of thought 1 carries no drawing")
#     assert stored(note) == kept


# def test_a_negative_message_index_has_no_frames(note, one_render):
#     # red-first: exempt the Base has the rule and no test of it: an index held to the last message only is its red
#     # Three messages, and the first and the last carry a drawing: the two that -3 and -1 name, counted from the end.
#     acts.say(note, DRAWN)
#     acts.reply(note, 1, {"text": "The tail, I would guess."})
#     acts.reply(note, 1, DRAWN)
#     kept = stored(note)
#     assert [len(acts.frames(note, 1, at, INKS)) for at in (0, 2)] == [1, 1]
#
#     assert refused(acts.frames, note, 1, -1, INKS) == ("invalid", "launch.md: thought 1 has no message -1")
#     assert refused(acts.frames, note, 1, -3, INKS) == ("invalid", "launch.md: thought 1 has no message -3")
#     assert stored(note) == kept


# def test_frames_reads_the_stored_file_as_every_act_does(note):
#     # red-first: exempt the Base has the rule and no test of it: frames made of the file as it was read is its red
#     acts.say(note, DRAWN)
#     file = note.with_name("launch.md.riddle.json")
#     written = json.loads(file.read_bytes())
#     assert len(acts.frames(note, 1, 0, INKS)) == 1
#
#     # The file with a key that version 1 does not have, and the file as a newer av's. Both hold thought 1 and its
#     # drawing as av wrote them, so only the check of what is stored stands between them and a frame.
#     foreign = "launch.md.riddle.json is not a file av wrote (a thoughts file does not take seen): move it aside"
#     for held, said in (({**written, "seen": {}}, ("foreign", foreign)), ({**written, "version": 2}, ("newer", NEWER))):
#         raw = json.dumps(held).encode()
#         file.write_bytes(raw)
#         assert refused(acts.frames, note, 1, 0, INKS) == refused(acts.show, note) == said
#         assert file.read_bytes() == raw
#     assert names(note.parent) == ["launch.md", "launch.md.riddle.json"]
