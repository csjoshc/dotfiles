"""More tests of riddle/acts.py: a reply to a request, a call checked as it came, a note that cannot be read,
another writer in the way, one render an act, the file a refusal names, and the shapes of values an act can be
sent. These render with the real cmark-gfm and write files under tmp_path, so they are not pure."""

import shutil
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

import pytest
from avlib import render
from avlib.riddle import acts, anchor, store, thoughts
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
    riddles,
    stored,
    thought,
)
from riddle_thoughts_support import nested, refusal, refused

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")

# Text that no file can hold: a lone surrogate, which JSON may carry as an escape.
LONE = "\ud800"


def test_a_reply_answers_the_request_it_names(note):
    challenge(note)
    acts.file_turn(note, [call("reply", "r2", "At the tail.", thought=1)])

    replied = acts.reply(note, 1, {"text": "Then p99 is the number to watch."}, "r2")

    assert stored(note)[0]["thoughts"] == [thought(
        1, SHOWN, "8", "open", mine("Riddle this", "r1", "challenge", waiting=True),
        mine("At the tail.", "r2", "reply"), riddles("Then p99 is the number to watch.", request="r2"),
    )]
    assert [one["waiting"] for one in replied["thoughts"]] == [True]
    assert replied == acts.show(note)


LINES = "a call's lines must be like 12 or 12-14, or empty"
UNWRITTEN = "a call holds text that cannot be written"


@pytest.mark.parametrize(("lines", "wrong"), [
    pytest.param(12, LINES, id="a number"),
    pytest.param("8 to 9", LINES, id="words"),
    pytest.param(["8"], LINES, id="a list"),
    pytest.param(LONE, UNWRITTEN, id="a lone surrogate"),
])
def test_a_call_is_checked_as_it_came(note, one_render, lines, wrong):
    # The note has the quote, so its own lines are filed. The lines the call came with are checked all the same.
    turn = [call("ask", "r1", "Which one?", quote=SHOWN, lines=lines)]
    assert refusal(acts.file_turn, note, turn) == f"launch.md: {wrong}"
    assert names(note.parent) == ["launch.md"]



@pytest.mark.parametrize(("prefix", "wrong"), [
    pytest.param(12, "a call's prefix must be text", id="a number"),
    pytest.param(["The new search is "], "a call's prefix must be text", id="a list"),
    pytest.param("x" * 61, "a call's prefix holds at most 60 characters", id="a character too many"),
    pytest.param(LONE, UNWRITTEN, id="a lone surrogate"),
])
def test_the_text_before_a_calls_quote_is_checked_as_it_came(note, one_render, prefix, wrong):
    # The quote is looked for with whatever came as the text before it, and the turn is refused all the same.
    turn = [call("ask", "r1", "Which one?", quote=SHOWN, lines="8", prefix=prefix)]
    assert refusal(acts.file_turn, note, turn) == f"launch.md: {wrong}"
    assert names(note.parent) == ["launch.md"]



def test_a_matched_quote_is_checked_before_its_text_is_replaced(note):
    turn = [call("ask", "r1", "Which one?", quote=f"{SHOWN}{LONE}", lines="8")]
    assert refusal(acts.file_turn, note, turn) == f"launch.md: {UNWRITTEN}"
    assert names(note.parent) == ["launch.md"]



def test_selected_link_wins_over_the_same_words_in_an_earlier_paragraph(note):
    note.write_text(SETUP + "Build docs\n\n[Build](docs)\n")
    filed = acts.file_turn(note, [call("ask", "r1", "Which build?", quote="[Build](docs)", lines="6")])

    saved = stored(note)[0]["thoughts"][0]
    assert (saved["quote"], saved["lines"]) == ("Build", "6")
    assert filed["thoughts"][0]["lines"] == acts.show(note)["thoughts"][0]["lines"] == "6"



def test_a_note_with_no_thoughts_shows_none(note):
    assert acts.show(note) == {"thoughts": [], "rev": ""}
    assert acts.exported(note, True) == NOTE
    assert names(note.parent) == ["launch.md"]



def test_a_note_is_exported_as_its_bytes_say(tmp_path):
    # Line ends are the note's own, where reading it as text would make each one a line feed.
    note = tmp_path / "caf\u00e9.md"
    text = "---\r\nriddle:\r\n---\r\n# Caf\u00e9\r\n\r\nTwo line ends a line.\r\n"
    note.write_bytes(text.encode())
    assert acts.exported(note, False) == text
    acts.say(note, {"text": "Which caf\u00e9?", "quote": "two line ends"})
    assert acts.exported(note, True) == (
        "---\r\nriddle:\r\n---\r\n# Caf\u00e9\r\n\r\nTwo line ends a line."
        "\n\n---\n\n> Two line ends\n\n**riddle:** Which caf\u00e9?\n"
    )



@pytest.mark.parametrize(("act", "args"), ACTS)
def test_a_note_av_may_not_read_is_there(note, monkeypatch, act, args):
    # The system's own error stands: the note is there, and saying it is not would send its owner looking.
    challenge(note)
    kept = stored(note)
    read_bytes = Path.read_bytes

    def locked(path):
        if path == note:
            raise PermissionError(13, "Permission denied", str(path))
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", locked)
    with pytest.raises(PermissionError) as caught:
        act(note, *args)
    assert (caught.value.errno, caught.value.filename) == (13, str(note))

    assert stored(note) == kept



@pytest.mark.parametrize(("act", "args"), ACTS)
def test_a_note_that_is_not_utf8_is_refused(note, monkeypatch, act, args):
    challenge(note)
    kept = stored(note)
    note.write_bytes(NOTE.encode().replace(b"faster", b"plus l\xe9ger"))  # Latin-1, as an old editor saves it

    assert refusal(act, note, *args) == "launch.md is not UTF-8 text"
    # Whatever a renderer makes of such bytes: this one hands them on, another puts U+FFFD in their place.
    monkeypatch.setattr(render, "render_bytes", lambda raw: '<p data-sourcepos="8:1-8:9">plus l\ufffdger</p>')
    assert refusal(act, note, *args) == "launch.md is not UTF-8 text"

    assert stored(note) == kept



def test_an_act_changes_what_is_stored_when_it_writes(note, monkeypatch):
    # Another writer gets in after the act read the note and before its own write. No thread and
    # no clock: the real write runs twice, the other writer's first.
    write = store.write
    others = [lambda held: thoughts.say(held, {"text": "Another writer's."}, None)[0]]

    def after_another(path, change, rev=None):
        write(path, others.pop())
        return write(path, change, rev)

    monkeypatch.setattr(store, "write", after_another)
    said = acts.say(note, {"text": ASKS, "quote": SHOWN})

    assert [(one["id"], one["messages"][0]["text"]) for one in said["thoughts"]] == [
        (1, "Another writer's."), (2, ASKS),
    ]
    assert said == acts.show(note)

    # What is stored is checked at the write too: a file that turned foreign since is refused as one.
    others.append(lambda held: {"notes": []})
    assert refusal(acts.say, note, {"text": "And the tail?"}) == (
        "launch.md.riddle.json is not a file av wrote (a thoughts file needs version): move it aside"
    )
    assert stored(note)[0] == {"notes": []}



@pytest.mark.parametrize(("act", "args"), [
    pytest.param(acts.say, ({"text": ASKS, "quote": SHOWN},), id="an answer's quote"),
    pytest.param(acts.file_turn, ([{"request": "r2", "call": "ask", "text": "Which?", "quote": SHOWN}],),
                 id="a call's quote"),
])
def test_a_quote_is_looked_for_before_the_note_is_locked(note, monkeypatch, act, args):
    # While this quote is being matched, an unquoted write on the same note can finish.
    find = anchor.find
    with ThreadPoolExecutor(max_workers=1) as worker:
        def slow_find(*asked):
            monkeypatch.setattr(anchor, "find", find)
            worker.submit(acts.say, note, {"text": "Another writer's."}).result(timeout=5)
            return find(*asked)

        monkeypatch.setattr(anchor, "find", slow_find)
        answered = act(note, *args)

    assert [one["quote"] for one in stored(note)[0]["thoughts"]] == [None, SHOWN]
    assert answered == acts.show(note)



@pytest.mark.parametrize(("act", "args"), ACTS)
def test_an_act_renders_the_note_once(note, monkeypatch, act, args):
    # A render starts a process, and a route runs one act a request. An export needs no words.
    challenge(note)
    rendered = []
    render_bytes = render.render_bytes

    def counted(raw):
        rendered.append(raw)
        return render_bytes(raw)

    monkeypatch.setattr(render, "render_bytes", counted)
    if act is acts.press:
        # A thought that waits refuses a resolve, and the refusal names the request. It renders first.
        assert refusal(act, note, *args) == "launch.md: thought 1 waits on r1: it cannot be resolved until the wait clears"
    else:
        act(note, *args)

    assert rendered == ([] if act is acts.exported else [note.read_bytes()])



REFUSED = [
    pytest.param(acts.say, ({"text": "And the tail?", "quote": "p99 latency rose"},),
                 "the quote is not in the note: copy the words from the note", id="say a quote that is not there"),
    pytest.param(acts.say, ({"text": ASKS}, "r9"), "no waiting request r9", id="say to no request"),
    pytest.param(acts.say, ({"text": ASKS}, None), "a request must be text", id="say to a null request"),
    pytest.param(acts.say, ({"text": ASKS, "quote": f"{SHOWN}{LONE}"},),
                 "an answer holds text that cannot be written", id="say a quote no file can hold"),
    pytest.param(acts.reply, (7, {"text": "More."}), "no thought 7", id="reply to no thought"),
    pytest.param(acts.reply, ("1", {"text": "More."}), "a thought's id must be a whole number", id="reply to '1'"),
    pytest.param(acts.reply, (1, {"text": "More.", "quote": SHOWN}), "an answer does not take quote",
                 id="reply with a quote"),
    pytest.param(acts.none, ("r9",), "no waiting request r9", id="nothing to add to no request"),
    pytest.param(acts.file_turn, ([call("chat", "r2", "Anything else?"), call("reply", "r3", "More?", thought=7)],),
                 "no thought 7", id="one bad call refuses the whole turn"),
    pytest.param(acts.file_turn, ([],), "a turn must list one call or more", id="a turn of no calls"),
    pytest.param(acts.file_turn, ([{"request": "r2", "call": "reply", "text": "More?", "thought": 7}],),
                 "no thought 7", id="a call that replies to no thought"),
    pytest.param(acts.file_turn, ([{"request": "r2", "call": "ask", "text": "Which?", "quote": ""}],),
                 "a call's quote must be text", id="a call with an empty quote"),
    pytest.param(acts.press, (7, "resolve"), "no thought 7", id="press no thought"),
    pytest.param(acts.press, (1, "delete"), "a press must be one of resolve, reopen, dismiss, restore",
                 id="press delete"),
    pytest.param(acts.press, (1, "resolve", "0" * 64), "the thoughts changed since the page read them",
                 id="press on another revision"),
]


@pytest.mark.parametrize(("act", "args", "sentence"), REFUSED)
def test_a_refused_act_names_the_note(note, one_render, act, args, sentence):
    challenge(note)
    kept = stored(note)

    assert refusal(act, note, *args) == f"launch.md: {sentence}"

    assert stored(note) == kept
    assert names(note.parent) == ["launch.md", "launch.md.riddle.json"]



def test_a_refusal_names_the_note_it_is_about(tmp_path):
    # Two notes of one stem: each refusal names its own note, and its own thoughts file.
    for name in ("plan.md", "plan.txt"):
        (tmp_path / name).write_bytes(f"{SETUP}One line.\n".encode())
    (tmp_path / "plan.txt.riddle.json").write_bytes(b"{}\n")

    assert refused(acts.press, tmp_path / "plan.md", 1, "resolve") == ("invalid", "plan.md: no thought 1")
    assert refused(acts.press, tmp_path / "plan.txt", 1, "resolve") == (
        "foreign", "plan.txt.riddle.json is not a file av wrote (a thoughts file needs version): move it aside",
    )



def test_a_note_named_like_a_sentence_is_still_named(tmp_path):
    # A name that a refusal's own words start with, and a request that reads like the refusal of a file:
    # the kind says what a refusal is of, and no sentence is read for it.
    the = tmp_path / "the"
    the.write_bytes(f"{SETUP}One line.\n".encode())
    assert refused(acts.press, the, 1, "resolve", rev="0" * 64) == (
        "stale", "the: the thoughts changed since the page read them",
    )

    waiting = tmp_path / "no waiting request x"
    waiting.write_bytes(f"{SETUP}One line.\n".encode())
    request = "x.riddle.json is not a file av wrote (a lie): move it aside"
    assert refused(acts.none, waiting, request) == (
        "invalid", f"no waiting request x: no waiting request {request}",
    )



# Values of every form JSON can carry, none of which names a thought, a request or a press of the note.
# Boundary shapes, not a stress test: thoughts has its own value-validation suite.
VALUES: tuple[object, ...] = (
    None, True, 0, 7, 1.5, float("nan"), "", " ", "r9", LONE, [], [0], {}, {"quote": 5}, {"text": LONE},
    nested(2000), 10**400,
)


# Every place a value is sent to, and the strange values that place takes: it must refuse the others.
PLACES = [
    pytest.param(lambda v: (acts.say, (v,)), (), id="an answer"),
    pytest.param(lambda v: (acts.say, ({"text": v},)), ("r9",), id="an answer's text"),
    pytest.param(lambda v: (acts.say, ({"text": ASKS, "quote": v},)), (None,), id="an answer's quote"),
    pytest.param(lambda v: (acts.say, ({"text": ASKS, "sketch": v},)), (), id="an answer's sketch"),
    pytest.param(lambda v: (acts.say, ({"text": ASKS}, v)), ("",), id="the request of an answer"),
    pytest.param(lambda v: (acts.reply, (v, {"text": "More."})), (), id="the thought of a reply"),
    pytest.param(lambda v: (acts.reply, (1, v)), (), id="a reply"),
    pytest.param(lambda v: (acts.reply, (1, {"text": "More."}, v)), ("",), id="the request of a reply"),
    pytest.param(lambda v: (acts.none, (v,)), (), id="the request of nothing to add"),
    pytest.param(lambda v: (acts.file_turn, (v,)), (), id="a turn"),
    pytest.param(lambda v: (acts.file_turn, ([v],)), (), id="a call"),
    pytest.param(lambda v: (acts.file_turn, ([call("ask", "r2", "Which?", quote=v)],)), ("r9",), id="a call's quote"),
    pytest.param(lambda v: (acts.file_turn, ([call("ask", "r2", "Which?", quote=SHOWN, lines=v)],)), (None, ""),
                 id="the lines of a call whose quote is in the note"),
    pytest.param(lambda v: (acts.file_turn, ([call("ask", "r2", "Which?", quote="p99 latency rose", lines=v)],)),
                 (None, ""), id="the lines of a call whose quote is not"),
    pytest.param(lambda v: (acts.file_turn, ([call("reply", "r2", "More?", thought=v)],)), (),
                 id="the thought of a call"),
    pytest.param(lambda v: (acts.file_turn, ([call(v, "r2", "More?", quote=SHOWN)],)), (), id="a call's kind"),
    pytest.param(lambda v: (acts.press, (v, "resolve")), (), id="the thought of a press"),
    pytest.param(lambda v: (acts.press, (1, v)), (), id="a press"),
    pytest.param(lambda v: (acts.press, (1, "resolve", v)), (), id="the revision of a press"),
    pytest.param(lambda v: (partial(acts.say, at=v), ({"text": ASKS},)), (None, ""), id="the time of an answer"),
    pytest.param(lambda v: (partial(acts.say, agent=v), ({"text": ASKS},)), ("", "r9"), id="the agent of an answer"),
    pytest.param(lambda v: (partial(acts.reply, stamp=thoughts.Stamp(at=v)), (1, {"text": "More."})), (None, ""),
                 id="the time of a reply"),
    pytest.param(lambda v: (partial(acts.reply, stamp=thoughts.Stamp(agent=v)), (1, {"text": "More."})), ("", "r9"),
                 id="the agent of a reply"),
    pytest.param(lambda v: (partial(acts.file_turn, at=v), ([call("chat", "r2", "More?")],)), (None, ""),
                 id="the time of a turn"),
]


@pytest.mark.parametrize("value", [None, 0, 1, "", "0", "1", "false", [], {}])
def test_an_export_is_asked_for_with_true_or_false(note, value):
    # A route's query hands text, and the text "0" is true.
    challenge(note)
    assert refusal(acts.exported, note, value) == "launch.md: an export is with its thoughts (true) or without (false)"



@pytest.mark.parametrize(("sent", "takes"), PLACES)
def test_whatever_is_sent_is_refused_or_written(note, one_render, sent, takes):
    challenge(note)
    kept = stored(note)

    def taken(value):
        return any(type(value) is type(one) and value == one for one in takes)

    for nth, value in enumerate(VALUES):
        if not taken(value):
            act, args = sent(value)
            sentence = refusal(act, note, *args)
            assert sentence.startswith("launch.md: "), nth  # its place in the list: a value nested deep has no repr
    assert stored(note) == kept
    assert names(note.parent) == ["launch.md", "launch.md.riddle.json"]

    # Filing the same request twice is intentionally a no-op. Give each accepted value its own note.
    for index, value in enumerate(takes):
        fresh = note.with_name(f"answer-{index}.md")
        fresh.write_bytes(note.read_bytes())
        before = challenge(fresh)
        act, args = sent(value)
        answer = act(fresh, *args)
        assert answer["rev"] == stored(fresh)[1] != before["rev"]
        assert answer == acts.show(fresh)



def test_a_press_on_a_waiting_thought_is_refused(note):
    challenge(note)
    for act, state in (("resolve", "resolved"), ("dismiss", "dismissed")):
        assert refusal(acts.press, note, 1, act) == (
            f"launch.md: thought 1 waits on r1: it cannot be {state} until the wait clears")
    # Once the answer clears the wait, the same press is written.
    acts.say(note, {"text": ASKS}, request="r1")
    assert acts.press(note, 1, "resolve")["thoughts"][0]["state"] == "resolved"

