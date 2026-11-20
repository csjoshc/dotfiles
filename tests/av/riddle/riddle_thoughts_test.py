"""riddle/thoughts.py: the thoughts of a note as data, with every act a function from thoughts to
thoughts. Pure."""

import copy
import json

import pytest
from avlib.riddle import anchor, checks, drawing, thoughts

pytestmark = pytest.mark.pure

# Where two quotes stand in a note, as `anchor.find` answers: the lines, and the words as the page shows them.
P50 = anchor.Found("9", "p50 latency dropped from 180 ms to 120 ms")
CACHE = anchor.Found("12-14", "One entry serves every user")


# A drawing as an agent writes one, with a comment that `drawing.check` does not write back.
SVG = 'xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200"'
DRAWN = (f'<svg {SVG}><!-- a note to self --><g data-step="1" data-caption="One list a word.">'
         '<rect width="80" height="30"/></g></svg>')
# Text that no file can hold: a lone surrogate, which JSON may carry as an escape.
LONE = "\ud800"

KIND = "a sketch's kind must be one of chart, flow, compare, stack"
CALL = "a call must be one of challenge, ask, draw, reply, chat"
PRESS = "a press must be one of resolve, reopen, dismiss, restore"
WHOLE = "a thought's id must be a whole number"
STATE = "a thought's state must be one of open, resolved, dismissed"
UNWRITTEN = "holds text that cannot be written"
LINES = "lines must be like 12 or 12-14, or empty"


def chart(**more):
    return {"kind": "chart", "type": "bar", "unit": "ms",
            "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}], **more}


def drawn(svg=DRAWN, **more):
    return {"kind": "drawing", "svg": svg, **more}


def nested(deep):
    """A list in a list, `deep` times: past some depth JSON cannot write it, and a copy by recursion fails sooner."""
    value: list = []
    for _ in range(deep):
        value = [value]
    return value


def looped():
    """A list that holds itself, which JSON cannot write."""
    value: list = []
    value.append(value)
    return value


def rows(table):
    """Each (name, ...) of `table` as a test row of that name."""
    return [pytest.param(*row[1:], id=row[0]) for row in table]


def riddles(text, **more):
    return {"by": "riddle", "text": text, **more}


def mine(text, request, kind, **more):
    return {"by": "you", "text": text, "request": request, "call": kind, **more}


def call(kind, request, text, **more):
    return {"request": request, "call": kind, "text": text, **more}


def thought(number, quote, lines, state, *messages):
    return {"id": number, "quote": quote, "lines": lines, "state": state, "messages": list(messages)}


def file(*held):
    return {"version": 1, "thoughts": list(held)}


def refusal(act, *args, **kwargs):
    """The sentence `act` refuses with, or "(not refused)". Anything else it raises fails the test.

    A sentence is for the owner or the agent to read, so one that could not be written fails too.
    """
    try:
        act(*args, **kwargs)
    except checks.Refused as refused:
        return str(refused).encode().decode()
    return "(not refused)"


def test_a_thought_is_kept_under_the_words_the_page_shows():
    # The agent copied the words loosely. What is kept is what was found: the words as the page shows them.
    answer = {"text": "What did p99 do?", "quote": "P50 latency dropped from 180ms to 120ms"}
    data, first = thoughts.say(thoughts.empty(), answer, P50)
    assert first == 1
    assert data == file(thought(1, "p50 latency dropped from 180 ms to 120 ms", "9", "open",
                                riddles("What did p99 do?")))
    assert list(data["thoughts"][0]) == ["id", "quote", "lines", "state", "messages"]

    data, second = thoughts.say(data, {"text": "Who pays for a miss?", "quote": "one entry serves every user"}, CACHE)
    assert second == 2
    assert data == file(
        thought(1, "p50 latency dropped from 180 ms to 120 ms", "9", "open", riddles("What did p99 do?")),
        thought(2, "One entry serves every user", "12-14", "open", riddles("Who pays for a miss?")),
    )
    # The first went through `kept` on its way into the second call, and keeps the order its keys are written in.
    assert [list(held) for held in data["thoughts"]] == [["id", "quote", "lines", "state", "messages"]] * 2


def test_a_quote_that_was_not_found_is_refused():
    answer = {"text": "What did p99 do?", "quote": "p99 latency rose"}
    assert refusal(thoughts.say, thoughts.empty(), answer, None) == (
        "the quote is not in the note: copy the words from the note")


def test_a_thought_on_the_whole_note_needs_no_quote():
    data, number = thoughts.say(thoughts.empty(), {"text": "The plan names no owner."}, None)
    assert number == 1
    assert data == file(thought(1, None, "", "open", riddles("The plan names no owner.")))


def test_the_thoughts_of_a_note_with_none_are_new_each_time():
    first = thoughts.empty()
    assert first == {"version": 1, "thoughts": []}
    first["thoughts"].append("changed")
    assert thoughts.empty() == {"version": 1, "thoughts": []}
    assert thoughts.OPEN == 5
    assert thoughts.CALLS == ("challenge", "ask", "draw", "reply", "chat")


def test_a_new_id_is_one_more_than_the_greatest_in_the_file():
    # A dismissed thought stays in the file, so its id is not given out again: 6, not 3 or 4.
    stored = file(thought(5, None, "", "dismissed", riddles("Gone.")), thought(2, None, "", "open", riddles("Here.")))
    data, number = thoughts.say(stored, {"text": "Next."}, None)
    assert number == 6
    assert [held["id"] for held in data["thoughts"]] == [5, 2, 6]


def test_a_filed_turn_shows_my_messages_as_waiting():
    said = file(thought(1, P50.words, "9", "resolved", riddles("What did p99 do?")))
    turn = [
        call("draw", "r1", "Draw the cache.", quote="One entry serves every user", lines="12-14"),
        call("chat", "r2", "Is the plan too long?"),
        call("reply", "r3", "p99 rose.", thought=1),
    ]
    assert thoughts.filed(said, turn) == file(
        thought(1, P50.words, "9", "open", riddles("What did p99 do?"), mine("p99 rose.", "r3", "reply", waiting=True)),
        thought(2, "One entry serves every user", "12-14", "open", mine("Draw the cache.", "r1", "draw", waiting=True)),
        thought(3, None, "", "open", mine("Is the plan too long?", "r2", "chat", waiting=True)),
    )


def test_a_challenge_and_an_ask_open_a_thought_under_their_quote():
    turn = [
        call("challenge", "r1", "Riddle this", quote=P50.words, lines="9"),
        call("ask", "r2", "Why one entry?", quote=CACHE.words),  # the page gave no lines
    ]
    data = thoughts.filed(thoughts.empty(), turn)
    assert data == file(
        thought(1, P50.words, "9", "open", mine("Riddle this", "r1", "challenge", waiting=True)),
        thought(2, CACHE.words, "", "open", mine("Why one entry?", "r2", "ask", waiting=True)),
    )
    assert list(data["thoughts"][0]) == ["id", "quote", "lines", "state", "messages"]


def test_a_turn_filed_twice_is_filed_once():
    said = file(thought(1, P50.words, "9", "open", riddles("What did p99 do?")))
    turn = [
        call("draw", "r1", "Draw the cache.", quote=CACHE.words, lines="12-14"),
        call("chat", "r2", "Is the plan too long?"),
        call("reply", "r3", "p99 rose.", thought=1),
    ]
    once = thoughts.filed(said, turn)
    assert len(once["thoughts"]) == 3
    assert thoughts.filed(once, turn) == once
    # A turn that holds one call the file carries and one it does not files the new one alone.
    more = thoughts.filed(once, [turn[1], call("chat", "r4", "And the title?")])
    assert more == file(
        *once["thoughts"], thought(4, None, "", "open", mine("And the title?", "r4", "chat", waiting=True)))


def test_two_calls_of_a_turn_with_one_request_are_filed_once():
    turn = [call("chat", "r1", "Is the plan too long?"), call("chat", "r1", "Is the plan too long?")]
    assert thoughts.filed(thoughts.empty(), turn) == file(
        thought(1, None, "", "open", mine("Is the plan too long?", "r1", "chat", waiting=True)))


def test_a_call_av_does_not_know_is_refused():
    said = file(thought(1, P50.words, "9", "open", riddles("What did p99 do?")))
    assert refusal(thoughts.filed, said, [call("shout", "r1", "Louder.")]) == (
        "a call must be one of challenge, ask, draw, reply, chat")
    assert refusal(thoughts.filed, said, [call("reply", "r1", "p99 rose.", thought=7)]) == "no thought 7"
    assert refusal(thoughts.filed, said, [call("draw", "r1", "Draw the cache.")]) == (
        "a challenge, an ask and a draw each need a quote")


def test_an_answer_to_a_request_joins_its_thought():
    asked = thoughts.filed(thoughts.empty(), [
        call("chat", "r0", "Is the plan too long?"),
        call("draw", "r1", "Draw the cache.", quote=CACHE.words, lines="12-14"),
        call("chat", "r2", "And the title?"),
    ])
    # The answer names a quote of its own, found elsewhere in the note. The thought keeps the one it has.
    data, number = thoughts.say(asked, {"text": "One list a word.", "quote": "p50 latency"}, P50, request="r1")
    assert number == 2
    assert data == file(
        thought(1, None, "", "open", mine("Is the plan too long?", "r0", "chat", waiting=True)),
        thought(2, CACHE.words, "12-14", "open",
                mine("Draw the cache.", "r1", "draw"), riddles("One list a word.", request="r1")),
        thought(3, None, "", "open", mine("And the title?", "r2", "chat", waiting=True)),
    )


def test_an_answer_to_a_request_opens_its_thought_and_needs_no_quote_of_the_note():
    asked = file(thought(1, CACHE.words, "12-14", "dismissed", mine("Draw the cache.", "r1", "draw", waiting=True)))
    data, number = thoughts.say(asked, {"text": "One list a word.", "quote": "words the note does not hold"},
                                None, request="r1")
    assert number == 1
    assert data == file(thought(1, CACHE.words, "12-14", "open",
                                mine("Draw the cache.", "r1", "draw"), riddles("One list a word.", request="r1")))


def test_a_request_that_does_not_wait_is_refused():
    answered = file(thought(1, CACHE.words, "12-14", "open",
                            mine("Draw the cache.", "r9", "draw"), riddles("One list a word.", request="r9")))
    for stored in (thoughts.empty(), answered):  # never filed, and filed but answered: neither waits
        assert refusal(thoughts.say, stored, {"text": "Again."}, None, request="r9") == "no waiting request r9"
        assert refusal(thoughts.none, stored, "r9") == "no waiting request r9"


def test_a_reply_reopens_its_thought():
    said = file(thought(1, P50.words, "9", "resolved", riddles("What did p99 do?")))
    assert thoughts.reply(said, 1, {"text": "And the tail?"}) == file(
        thought(1, P50.words, "9", "open", riddles("What did p99 do?"), riddles("And the tail?")))

    asked = file(
        thought(1, P50.words, "9", "dismissed",
                riddles("What did p99 do?"), mine("p99 rose.", "r3", "reply", waiting=True)),
        thought(2, None, "", "open", mine("Is the plan too long?", "r2", "chat", waiting=True)),
    )
    assert thoughts.reply(asked, 1, {"text": "By how much?"}, request="r3") == file(
        thought(1, P50.words, "9", "open", riddles("What did p99 do?"),
                mine("p99 rose.", "r3", "reply"), riddles("By how much?", request="r3")),
        thought(2, None, "", "open", mine("Is the plan too long?", "r2", "chat", waiting=True)),
    )

    assert refusal(thoughts.reply, said, 7, {"text": "And the tail?"}) == "no thought 7"


def test_a_reply_to_a_request_that_does_not_wait_in_its_thought_is_refused():
    asked = file(
        thought(1, P50.words, "9", "open", riddles("What did p99 do?"), mine("p99 rose.", "r3", "reply"),
                riddles("By how much?", request="r3")),
        thought(2, None, "", "open", mine("Is the plan too long?", "r2", "chat", waiting=True)),
    )
    # r3 was answered, r2 waits in another thought, and r9 was never filed.
    for request in ("r3", "r2", "r9"):
        assert refusal(thoughts.reply, asked, 1, {"text": "Again."}, request=request) == f"no waiting request {request}"


def test_nothing_to_add_closes_the_request():
    asked = file(
        thought(1, P50.words, "9", "resolved",
                riddles("What did p99 do?"), mine("p99 rose.", "r3", "reply", waiting=True)),
        thought(2, CACHE.words, "12-14", "open", mine("Draw the cache.", "r1", "draw", waiting=True)),
    )
    declined = thoughts.none(asked, "r1")
    assert declined == file(
        asked["thoughts"][0],
        thought(2, CACHE.words, "12-14", "dismissed", mine("Draw the cache.", "r1", "draw", none=True)),
    )
    # riddle spoke in thought 1, so it stays as it was: resolved.
    assert thoughts.none(declined, "r3") == file(
        thought(1, P50.words, "9", "resolved",
                riddles("What did p99 do?"), mine("p99 rose.", "r3", "reply", none=True)),
        declined["thoughts"][1],
    )


def under(number, *more, state="open"):
    """A thought riddle said under a quote of its own."""
    return thought(number, f"passage {number}", str(number), state, riddles(f"Thought {number}."), *more)


def states(data):
    """The state of each thought in the file's order, which here is the order of the ids from 1."""
    assert [held["id"] for held in data["thoughts"]] == list(range(1, len(data["thoughts"]) + 1))
    return " ".join(held["state"] for held in data["thoughts"])


SIXTH = ({"text": "One more.", "quote": "p50 latency"}, P50)


def test_past_five_open_the_oldest_unanswered_retires():
    stored = file(
        under(1),
        under(2, mine("I disagree.", "r2", "reply")),
        under(3),
        thought(4, None, "", "open", riddles("On the whole note.")),
        under(5),
        under(6),
    )
    data, number = thoughts.say(stored, *SIXTH)
    assert number == 7
    assert states(data) == "resolved open open open open open open"


def test_up_to_five_open_none_retires():
    for older in (1, 3, 4):
        data, _ = thoughts.say(file(*(under(number) for number in range(1, older + 1))), *SIXTH)
        assert states(data) == " ".join(["open"] * (older + 1))


def test_a_thought_that_is_not_open_is_neither_counted_nor_retired():
    closed = [under(1, state="dismissed"), under(2, state="resolved")]
    data, _ = thoughts.say(file(*closed, *(under(number) for number in range(3, 8))), *SIXTH)
    assert states(data) == "dismissed resolved resolved open open open open open"


def test_the_new_thought_is_never_the_one_retired():
    answered = [under(number, mine("I disagree.", f"r{number}", "reply")) for number in range(1, 6)]
    data, _ = thoughts.say(file(*answered), *SIXTH)
    assert states(data) == "open open open open open open"


def test_the_oldest_retire_until_five_are_open_or_none_is_left():
    # Presses can reopen more than five. Seven open and the new one: three retire, and five are open.
    data, _ = thoughts.say(file(*(under(number) for number in range(1, 8))), *SIXTH)
    assert states(data) == "resolved resolved resolved open open open open open"
    # Of seven open, I answered all but the second and the fourth: those two retire, and six stay open.
    held = [under(n) if n in (2, 4) else under(n, mine("I disagree.", f"r{n}", "reply")) for n in range(1, 8)]
    data, _ = thoughts.say(file(*held), *SIXTH)
    assert states(data) == "open resolved open resolved open open open open"


def test_only_a_new_thought_under_a_quote_retires_any():
    six = [under(number) for number in range(1, 7)]
    data, _ = thoughts.say(file(*six), {"text": "On the whole note."}, None)
    assert states(data) == "open open open open open open open"
    # An answer to a request opens the thought of my call, the sixth open under a quote. None retires.
    asked = file(*six[:5], thought(6, "passage 6", "6", "dismissed", mine("Draw it.", "r6", "draw", waiting=True)))
    data, _ = thoughts.say(asked, {"text": "Drawn."}, None, request="r6")
    assert states(data) == "open open open open open open"


@pytest.mark.parametrize(("was", "act", "state"), [
    ("open", "resolve", "resolved"),
    ("open", "dismiss", "dismissed"),
    ("resolved", "reopen", "open"),
    ("dismissed", "restore", "open"),
])
def test_a_press_changes_only_the_state(was, act, state):
    messages = (riddles("What did p99 do?"), mine("p99 rose.", "r3", "reply", waiting=True))
    other = thought(2, None, "", "resolved", riddles("On the whole note."))
    stored = file(thought(1, P50.words, "9", was, *messages), other)
    assert thoughts.press(stored, 1, act) == file(thought(1, P50.words, "9", state, *messages), other)
    assert refusal(thoughts.press, stored, 1, "delete") == "a press must be one of resolve, reopen, dismiss, restore"
    assert refusal(thoughts.press, stored, 7, act) == "no thought 7"


def test_shown_says_whether_the_words_are_here():
    first = thought(1, P50.words, "9", "open", riddles("What did p99 do?"))
    # Of its two messages one waits, so the thought does.
    whole = thought(2, None, "", "open", mine("Is the plan too long?", "r2", "chat", waiting=True),
                    riddles("Which part?"), mine("The middle.", "r4", "reply"))
    third = thought(3, CACHE.words, "12-14", "dismissed", mine("Draw the cache.", "r1", "draw", none=True))
    stored = file(first, whole, third)
    # The note as edited since: the first passage moved down, and the second now runs over two blocks.
    here = [
        anchor.Block("3", "Results"),
        anchor.Block("11", "In the beta, p50 latency dropped from 180 ms to 120 ms."),
        anchor.Block("15-16", "One entry serves"),
        anchor.Block("17", "every user, so a miss is paid once."),
    ]
    gone = [anchor.Block("3", "Results")]
    with_words = [
        {**first, "here": True, "lines": "11", "waiting": False},
        {**whole, "here": True, "lines": "", "waiting": True},
        {**third, "here": True, "lines": "15-17", "waiting": False},
    ]
    assert thoughts.shown(stored, here) == with_words
    assert thoughts.shown(stored, gone) == [
        {**first, "here": False, "lines": "9", "waiting": False},
        {**whole, "here": True, "lines": "", "waiting": True},
        {**third, "here": False, "lines": "12-14", "waiting": False},
    ]
    assert thoughts.shown(stored, here) == with_words  # the words are back
    assert thoughts.shown(stored, []) == thoughts.shown(stored, gone)


# --- what a thoughts file may hold --------------------------------------------------------------


def written():
    """A file as av writes it, with every key a file of version 1 may hold."""
    return file(
        thought(1, P50.words, "9", "open",
                mine("Riddle this", "r1", "challenge"),
                riddles("What did p99 do?", request="r1", sketch=chart())),
        thought(2, None, "", "dismissed", mine("Is the plan too long?", "r2", "chat", none=True)),
        thought(3, CACHE.words, "12-14", "resolved",
                riddles("One list a word.", sketch=drawn(drawing.check(DRAWN))),
                mine("Draw the tail.", "r3", "reply", waiting=True)),
    )


FIRST = ("thoughts", 0)
MINE = (*FIRST, "messages", 0)
RIDDLES = (*FIRST, "messages", 1)
WAITS = ("thoughts", 2, "messages", 1)
DRAWING = ("thoughts", 2, "messages", 0, "sketch")


def reach(data, path):
    for step in path:
        data = data[step]
    return data


def put(path, value):
    """A change to stored data: what is at `path` becomes `value`."""
    def change(data):
        reach(data, path[:-1])[path[-1]] = value
    return change


def drop(path):
    """A change to stored data: the key at `path` goes."""
    def change(data):
        del reach(data, path[:-1])[path[-1]]
    return change


def broken(change):
    data = written()
    change(data)
    return data


# A file that breaks one rule, twelve times over, each with the sentence that names the rule.
LISTED = [
    ("version 2", put(("version",), 2), "a thoughts file must be of version 1"),
    ("thoughts an object", put(("thoughts",), {"1": "a thought"}), "a thoughts file's thoughts must be a list"),
    ("an id of '1'", put((*FIRST, "id"), "1"), "a thought's id must be a whole number from 1"),
    ("two thoughts with id 1", put(("thoughts", 1, "id"), 1), "a thought's id must not be used twice"),
    ("a state closed", put((*FIRST, "state"), "closed"), STATE),
    ("no message", put((*FIRST, "messages"), []), "a thought must hold a message"),
    ("a message by agent", put((*RIDDLES, "by"), "agent"), "a message must be by riddle or you"),
    ("an empty text", put((*RIDDLES, "text"), ""), "a message's text must be text"),
    ("waiting on a message of riddle's", put((*RIDDLES, "waiting"), True),
     "a message of riddle's does not take waiting"),
    ("a sketch on a message of mine", put((*MINE, "sketch"), chart()), "a message of mine does not take sketch"),
    ("a chart of one point", put((*RIDDLES, "sketch", "points"), [{"label": "before", "value": 180}]),
     "chart points must list 2 to 12"),
    ("a drawing with a script", put((*DRAWING, "svg"), f"<svg {SVG}><script>go()</script></svg>"),
     "<script> is not allowed: shapes and text only"),
]


def test_a_file_av_did_not_write_is_refused():
    assert thoughts.kept(None) == {"version": 1, "thoughts": []}

    data, _ = thoughts.say(thoughts.empty(), {"text": "Watch.", "quote": "p50 latency", "sketch": drawn()}, P50)
    data = thoughts.filed(data, [
        call("draw", "r1", "Draw the cache.", quote=CACHE.words, lines="12-14"),
        call("reply", "r2", "p99 rose.", thought=1),
    ])
    data = thoughts.none(data, "r1")
    assert [len(held["messages"]) for held in data["thoughts"]] == [2, 1]
    assert thoughts.kept(data) == data

    for name, change, sentence in LISTED:
        assert refusal(thoughts.kept, broken(change)) == sentence, name


def test_a_file_with_every_key_of_version_1_is_kept_as_it_is():
    assert thoughts.kept(written()) == written()


@pytest.mark.parametrize(("change", "sentence"), rows([
    ("a file with no version", drop(("version",)), "a thoughts file needs version"),
    ("a file with no thoughts", drop(("thoughts",)), "a thoughts file needs thoughts"),
    ("a file with a key av does not know", put(("notes",), []), "a thoughts file does not take notes"),
    ("a version of true", put(("version",), True), "a thoughts file must be of version 1"),
    ("a version of 1.0", put(("version",), 1.0), "a thoughts file must be of version 1"),
    ("a version of '1'", put(("version",), "1"), "a thoughts file must be of version 1"),
    ("thoughts that are text", put(("thoughts",), "none yet"), "a thoughts file's thoughts must be a list"),
    ("a thought that is text", put(FIRST, "a thought"), "a thought must be an object"),
    ("a thought with no id", drop((*FIRST, "id")), "a thought needs id"),
    ("a thought with no quote", drop((*FIRST, "quote")), "a thought needs quote"),
    ("a thought with no lines", drop((*FIRST, "lines")), "a thought needs lines"),
    ("a thought with no state", drop((*FIRST, "state")), "a thought needs state"),
    ("a thought with no messages", drop((*FIRST, "messages")), "a thought needs messages"),
    ("a thought of the script before av", put((*FIRST, "resolved"), False), "a thought does not take resolved"),
    ("an id of true", put((*FIRST, "id"), True), "a thought's id must be a whole number from 1"),
    ("an id of 1.0", put((*FIRST, "id"), 1.0), "a thought's id must be a whole number from 1"),
    ("an id of 0", put((*FIRST, "id"), 0), "a thought's id must be a whole number from 1"),
    ("an id below 0", put((*FIRST, "id"), -4), "a thought's id must be a whole number from 1"),
    ("an id of nothing", put((*FIRST, "id"), None), "a thought's id must be a whole number from 1"),
    ("a quote that is a number", put((*FIRST, "quote"), 9), "a thought's quote must be text"),
    ("an empty quote", put((*FIRST, "quote"), ""), "a thought's quote must be text"),
    ("a quote of white space", put((*FIRST, "quote"), " \n"), "a thought's quote must be text"),
    ("lines that are a number", put((*FIRST, "lines"), 9), f"a thought's {LINES}"),
    ("lines that are nothing", put((*FIRST, "lines"), None), f"a thought's {LINES}"),
    ("lines that are words", put((*FIRST, "lines"), "nine"), f"a thought's {LINES}"),
    ("lines that end at no line", put((*FIRST, "lines"), "9-"), f"a thought's {LINES}"),
    ("lines of three parts", put((*FIRST, "lines"), "9-12-14"), f"a thought's {LINES}"),
    ("lines and a line end", put((*FIRST, "lines"), "9\n"), f"a thought's {LINES}"),
    ("lines in other digits", put((*FIRST, "lines"), "\u0661\u0662"), f"a thought's {LINES}"),
    ("lines with no quote", put(("thoughts", 1, "lines"), "9"), "a thought on the whole note takes no lines"),
    ("a state that is a list", put((*FIRST, "state"), ["open"]), STATE),
    ("a state in capitals", put((*FIRST, "state"), "Open"), STATE),
    ("messages that are an object", put((*FIRST, "messages"), {"by": "riddle", "text": "One."}),
     "a thought must hold a message"),
    ("a message that is text", put(RIDDLES, "What did p99 do?"), "a message must be by riddle or you"),
    ("a message by nobody", drop((*RIDDLES, "by")), "a message must be by riddle or you"),
    ("a message by a list", put((*RIDDLES, "by"), ["riddle"]), "a message must be by riddle or you"),
    ("a message of riddle's with no text", drop((*RIDDLES, "text")), "a message of riddle's needs text"),
    ("a message of mine with no text", drop((*MINE, "text")), "a message of mine needs text"),
    ("a message of mine with a key av does not know", put((*MINE, "colour"), "red"),
     "a message of mine does not take colour"),
    ("a text that is a number", put((*MINE, "text"), 5), "a message's text must be text"),
    ("none on a message of riddle's", put((*RIDDLES, "none"), True), "a message of riddle's does not take none"),
    ("call on a message of riddle's", put((*RIDDLES, "call"), "ask"), "a message of riddle's does not take call"),
    ("a request that is a number", put((*RIDDLES, "request"), 7), "a message's request must be text"),
    ("an empty request", put((*MINE, "request"), ""), "a message's request must be text"),
    ("a call av does not know", put((*MINE, "call"), "shout"), CALL),
    ("a call that is a list", put((*MINE, "call"), ["ask"]), CALL),
    ("waiting that is false", put((*WAITS, "waiting"), False), "a message's waiting must be true"),
    ("waiting that is 1", put((*WAITS, "waiting"), 1), "a message's waiting must be true"),
    ("none that is false", put(("thoughts", 1, "messages", 0, "none"), False), "a message's none must be true"),
    ("none that is text", put(("thoughts", 1, "messages", 0, "none"), "yes"), "a message's none must be true"),
    ("a sketch of a kind av does not know", put((*RIDDLES, "sketch"), {"kind": "map"}), KIND),
    ("a sketch that is nothing", put((*RIDDLES, "sketch"), None), KIND),
    ("a chart value of 400 digits", put((*RIDDLES, "sketch", "points", 0, "value"), int("9" * 400)),
     "a chart value must be a finite number"),
    ("a drawing with a key av does not know", put((*DRAWING, "title"), "The cache"), "a drawing does not take title"),
    ("a drawing with no svg", drop((*DRAWING, "svg")), "a drawing needs svg"),
    ("a drawing whose svg is a number", put((*DRAWING, "svg"), 5), "a drawing's svg must be text"),
    ("a lone surrogate in a quote", put((*FIRST, "quote"), f"p50 {LONE}"), f"a thoughts file {UNWRITTEN}"),
    ("a lone surrogate in a request", put((*MINE, "request"), LONE), f"a thoughts file {UNWRITTEN}"),
    ("a lone surrogate in a key", put((*MINE, LONE), 1), f"a thoughts file {UNWRITTEN}"),
    ("a quote nested too deep to write", put((*FIRST, "quote"), nested(200_000)), "a thoughts file cannot be written"),
    ("a quote nested deep", put((*FIRST, "quote"), nested(2_000)), "a thought's quote must be text"),
    ("a sketch nested deep", put((*RIDDLES, "sketch"), nested(2_000)), KIND),
]))
def test_every_rule_of_a_stored_file_refuses_its_case(change, sentence):
    assert refusal(thoughts.kept, broken(change)) == sentence


@pytest.mark.parametrize("data", [[], "thoughts", 1, True], ids=["a list", "text", "a number", "true"])
def test_stored_data_that_is_no_object_is_refused(data):
    assert refusal(thoughts.kept, data) == "a thoughts file must be an object"


def test_a_stored_drawing_is_answered_as_checked():
    planted = file(thought(1, None, "", "open", riddles("Watch.", sketch=drawn())))
    answer = thoughts.kept(planted)
    assert answer == file(thought(1, None, "", "open", riddles("Watch.", sketch=drawn(drawing.check(DRAWN)))))
    assert "note to self" not in answer["thoughts"][0]["messages"][0]["sketch"]["svg"]
    assert thoughts.kept(answer) == answer


ACTS = {
    "say": lambda data: thoughts.say(data, {"text": "First."}, None),
    "reply": lambda data: thoughts.reply(data, 1, {"text": "More."}),
    "none": lambda data: thoughts.none(data, "r1"),
    "filed": lambda data: thoughts.filed(data, [call("chat", "r1", "Hello.")]),
    "press": lambda data: thoughts.press(data, 1, "resolve"),
    "shown": lambda data: thoughts.shown(data, []),
}


@pytest.mark.parametrize("act", ACTS)
def test_every_act_refuses_a_file_av_did_not_write(act):
    assert refusal(ACTS[act], {"version": 2, "thoughts": []}) == "a thoughts file must be of version 1"


def test_every_act_takes_no_file_yet_as_the_empty_thoughts():
    assert thoughts.say(None, {"text": "First."}, None) == (file(thought(1, None, "", "open", riddles("First."))), 1)
    assert thoughts.filed(None, [call("chat", "r1", "Hello.")]) == file(
        thought(1, None, "", "open", mine("Hello.", "r1", "chat", waiting=True)))
    assert thoughts.shown(None, []) == []
    assert refusal(thoughts.reply, None, 1, {"text": "More."}) == "no thought 1"
    assert refusal(thoughts.none, None, "r1") == "no waiting request r1"
    assert refusal(thoughts.press, None, 1, "resolve") == "no thought 1"


# --- an answer, and its sketch ------------------------------------------------------------------


def test_an_answers_sketch_is_checked():
    data, _ = thoughts.say(thoughts.empty(), {"text": "Look.", "sketch": chart()}, None)
    assert data == file(thought(1, None, "", "open", riddles("Look.", sketch=chart())))

    data, _ = thoughts.say(thoughts.empty(), {"text": "Watch.", "sketch": drawn()}, None)
    assert data == file(thought(1, None, "", "open", riddles("Watch.", sketch=drawn(drawing.check(DRAWN)))))
    assert "note to self" in DRAWN
    assert "note to self" not in data["thoughts"][0]["messages"][0]["sketch"]["svg"]

    one_point = chart(points=[{"label": "before", "value": 180}])
    assert refusal(thoughts.say, thoughts.empty(), {"text": "Look.", "sketch": one_point}, None) == (
        "chart points must list 2 to 12")
    clicked = drawn(DRAWN.replace("<rect ", '<rect onclick="go()" '))
    assert refusal(thoughts.say, thoughts.empty(), {"text": "Watch.", "sketch": clicked}, None) == (
        "event handler onclick is not allowed")


@pytest.mark.parametrize("sketch", [
    chart(title="p50 in the beta"),
    {"kind": "flow", "steps": ["Look up each word's list", "Keep what is in both lists"]},
    {"kind": "compare", "columns": [{"label": "Per query", "items": ["One entry serves every user"]},
                                    {"label": "Per user", "items": ["Ranking stays personal"]}]},
    {"kind": "stack", "frames": [{"call": "fib(3)", "returns": "2"}, {"call": "fib(2)"}]},
], ids=["chart", "flow", "compare", "stack"])
def test_a_reply_and_an_answer_to_a_request_carry_a_sketch_as_given(sketch):
    asked = file(thought(1, P50.words, "9", "open", mine("Draw it.", "r1", "draw", waiting=True)))
    expected = file(thought(1, P50.words, "9", "open", mine("Draw it.", "r1", "draw"),
                            riddles("Look.", request="r1", sketch=copy.deepcopy(sketch))))
    assert thoughts.reply(asked, 1, {"text": "Look.", "sketch": sketch}, request="r1") == expected
    assert thoughts.say(asked, {"text": "Look.", "sketch": sketch}, None, request="r1") == (expected, 1)


def test_a_replys_drawing_is_stored_as_checked():
    said = file(thought(1, None, "", "open", riddles("First.")))
    assert thoughts.reply(said, 1, {"text": "Watch.", "sketch": drawn()}) == file(
        thought(1, None, "", "open", riddles("First."), riddles("Watch.", sketch=drawn(drawing.check(DRAWN)))))


# What `say` and `reply` both refuse in an answer.
ANSWERS = [
    ("an answer that is text", "What did p99 do?", "an answer must be an object"),
    ("an answer that is a list", [{"text": "What did p99 do?"}], "an answer must be an object"),
    ("an answer that is nothing", None, "an answer must be an object"),
    ("no text", {"sketch": chart()}, "an answer needs text"),
    ("a key av does not know", {"text": "Look.", "colour": "red"}, "an answer does not take colour"),
    ("a text that is a number", {"text": 5}, "an answer's text must be text"),
    ("a text that is nothing", {"text": None}, "an answer's text must be text"),
    ("an empty text", {"text": ""}, "an answer's text must be text"),
    ("a text of white space", {"text": " \n"}, "an answer's text must be text"),
    ("a text that is a list", {"text": ["Look."]}, "an answer's text must be text"),
    ("a sketch that is nothing", {"text": "Look.", "sketch": None}, KIND),
    ("a sketch that is text", {"text": "Look.", "sketch": "chart"}, KIND),
    ("a sketch of a kind av does not know", {"text": "Look.", "sketch": {"kind": "map"}}, KIND),
    ("a sketch whose kind is a list", {"text": "Look.", "sketch": {"kind": ["chart"]}}, KIND),
    ("a chart with a key av does not know", {"text": "Look.", "sketch": chart(colour="red")},
     "a chart does not take colour"),
    ("a chart value that is no number", {"text": "Look.", "sketch": chart(points=[
        {"label": "before", "value": float("nan")}, {"label": "after", "value": 120}])},
     "a chart value must be a finite number"),
    ("a chart value past every number", {"text": "Look.", "sketch": chart(points=[
        {"label": "before", "value": float("inf")}, {"label": "after", "value": 120}])},
     "a chart value must be a finite number"),
    ("a chart value that is true", {"text": "Look.", "sketch": chart(points=[
        {"label": "before", "value": True}, {"label": "after", "value": 120}])},
     "a chart value must be a finite number"),
    ("a drawing with a key av does not know", {"text": "Watch.", "sketch": drawn(title="The cache")},
     "a drawing does not take title"),
    ("a drawing with no svg", {"text": "Watch.", "sketch": {"kind": "drawing"}}, "a drawing needs svg"),
    ("a drawing whose svg is a number", {"text": "Watch.", "sketch": drawn(5)}, "a drawing's svg must be text"),
    ("a drawing that declares an entity",
     {"text": "Watch.", "sketch": drawn(f'<!DOCTYPE svg [<!ENTITY a "aaaa">]><svg {SVG}><text>&a;</text></svg>')},
     "a DOCTYPE or entity declaration is not allowed"),
    ("a drawing with a script", {"text": "Watch.", "sketch": drawn(f"<svg {SVG}><script>go()</script></svg>")},
     "<script> is not allowed: shapes and text only"),
    ("a lone surrogate in a key", {"text": "Look.", LONE: 1}, f"an answer {UNWRITTEN}"),
    ("a lone surrogate in a drawing", {"text": "Watch.", "sketch": drawn(DRAWN.replace("One list", LONE))},
     f"an answer {UNWRITTEN}"),
    ("a lone surrogate in a compare item", {"text": "Look.", "sketch": {"kind": "compare", "columns": [
        {"label": "Per query", "items": [LONE]}, {"label": "Per user", "items": ["Ranking stays personal"]}]}},
     f"an answer {UNWRITTEN}"),
    ("a text nested too deep to write", {"text": nested(200_000)}, "an answer cannot be written"),
    ("an answer nested too deep to write", nested(200_000), "an answer cannot be written"),
    ("a sketch that holds itself", {"text": "Look.", "sketch": looped()}, "an answer cannot be written"),
    ("a sketch that is no JSON", {"text": "Look.", "sketch": {"chart"}}, "an answer cannot be written"),
    ("a text nested deep", {"text": nested(2_000)}, "an answer's text must be text"),
    ("a sketch nested deep", {"text": "Look.", "sketch": nested(2_000)}, KIND),
    ("an answer nested deep", nested(2_000), "an answer must be an object"),
]


@pytest.mark.parametrize(("answer", "sentence"), rows(ANSWERS))
def test_every_rule_of_an_answer_refuses_its_case(answer, sentence):
    said = file(thought(1, None, "", "open", riddles("First."), mine("Draw it.", "r1", "draw", waiting=True)))
    assert refusal(thoughts.say, said, answer, None) == sentence
    assert refusal(thoughts.say, said, answer, None, request="r1") == sentence
    assert refusal(thoughts.reply, said, 1, answer) == sentence
    assert refusal(thoughts.reply, said, 1, answer, request="r1") == sentence


@pytest.mark.parametrize("quote", [5, "", " \n", ["p50 latency"], {"words": "p50 latency"}, False, nested(2_000)],
                         ids=["a number", "empty", "white space", "a list", "an object", "false", "nested deep"])
def test_an_answers_quote_is_text_whether_it_is_used_or_not(quote):
    asked = file(thought(1, None, "", "open", mine("Draw it.", "r1", "draw", waiting=True)))
    answer = {"text": "Look.", "quote": quote}
    assert refusal(thoughts.say, asked, answer, P50) == "an answer's quote must be text"
    assert refusal(thoughts.say, asked, answer, P50, request="r1") == "an answer's quote must be text"


def test_a_quote_of_nothing_is_no_quote():
    data, _ = thoughts.say(thoughts.empty(), {"text": "The plan names no owner.", "quote": None}, P50)
    assert data == file(thought(1, None, "", "open", riddles("The plan names no owner.")))


def test_a_reply_takes_no_quote():
    said = file(thought(1, None, "", "open", riddles("First.")))
    answer = {"text": "More.", "quote": "p50 latency"}
    assert refusal(thoughts.reply, said, 1, answer) == "an answer does not take quote"


# --- a request, a thought's id and a press, as an agent or a page names them -----------------------


@pytest.mark.parametrize(("request_", "sentence"), rows([
    ("a number", 7, "a request must be text"),
    ("nothing", None, "a request must be text"),
    ("true", True, "a request must be text"),
    ("a list", ["r1"], "a request must be text"),
    ("an object", {"request": "r1"}, "a request must be text"),
    ("white space", " ", "a request must be text"),
    ("nested too deep to write", nested(200_000), "a request must be text"),
    ("a lone surrogate", f"r1{LONE}", f"a request {UNWRITTEN}"),
]))
def test_a_request_is_text_that_can_be_written(request_, sentence):
    asked = file(thought(1, None, "", "open", mine("Draw it.", "r1", "draw", waiting=True)))
    assert refusal(thoughts.say, asked, {"text": "Look."}, None, request=request_) == sentence
    assert refusal(thoughts.reply, asked, 1, {"text": "Look."}, request=request_) == sentence
    assert refusal(thoughts.none, asked, request_) == sentence


def test_nothing_to_add_needs_a_request():
    asked = file(thought(1, None, "", "open", mine("Draw it.", "r1", "draw", waiting=True)))
    assert refusal(thoughts.none, asked, "") == "a request must be text"


@pytest.mark.parametrize(("number", "sentence"), rows([
    ("text", "1", WHOLE),
    ("a number with a point", 1.0, WHOLE),
    ("true", True, WHOLE),
    ("nothing", None, WHOLE),
    ("a list", [1], WHOLE),
    ("an object", {"id": 1}, WHOLE),
    ("not a number", float("nan"), WHOLE),
    ("nested too deep to write", nested(200_000), WHOLE),
    ("0", 0, "no thought 0"),
    ("below 0", -1, "no thought -1"),
    ("one past the last", 2, "no thought 2"),
    ("400 digits", int("9" * 400), "no thought " + "9" * 400),
]))
def test_a_thought_is_named_by_a_whole_number_that_is_there(number, sentence):
    said = file(thought(1, None, "", "open", riddles("First.")))
    assert refusal(thoughts.reply, said, number, {"text": "More."}) == sentence
    assert refusal(thoughts.press, said, number, "resolve") == sentence


def test_a_whole_number_too_long_to_write_is_refused():
    # Python writes no whole number past its limit of digits, so no sentence can name this one.
    huge = 10 ** 5000
    said = file(thought(1, None, "", "open", riddles("First.")))
    assert refusal(thoughts.press, said, huge, "resolve") == WHOLE
    assert refusal(thoughts.reply, said, huge, {"text": "More."}) == WHOLE
    assert refusal(thoughts.filed, said, [call("reply", "r1", "And then?", thought=huge)]) == "a call cannot be written"
    sketch = chart(points=[{"label": "before", "value": huge}, {"label": "after", "value": 120}])
    assert refusal(thoughts.say, said, {"text": "Look.", "sketch": sketch}, None) == "an answer cannot be written"
    assert refusal(thoughts.kept, file(thought(huge, None, "", "open", riddles("First.")))) == (
        "a thoughts file cannot be written")


@pytest.mark.parametrize("act", rows([
    ("delete", "delete"),
    ("capitals", "Resolve"),
    ("a state", "resolved"),
    ("empty", ""),
    ("nothing", None),
    ("a number", 5),
    ("true", True),
    ("a list", ["resolve"]),
    ("an object", {"resolve": 1}),
    ("nested deep", nested(2_000)),
]))
def test_a_press_av_does_not_know_is_refused(act):
    said = file(thought(1, None, "", "open", riddles("First.")))
    assert refusal(thoughts.press, said, 1, act) == PRESS


# --- a turn of mine -----------------------------------------------------------------------------

QUOTED = "a challenge, an ask and a draw each need a quote"


def lined(lines):
    """A draw on a passage, with the lines the page says it is on."""
    return call("draw", "r1", "Draw it.", quote=P50.words, lines=lines)


@pytest.mark.parametrize(("calls", "sentence"), rows([
    ("a turn that is nothing", None, "a turn must list one call or more"),
    ("a turn that is one call", call("chat", "r1", "Hello."), "a turn must list one call or more"),
    ("a turn that is text", "chat", "a turn must list one call or more"),
    ("a turn with no call", [], "a turn must list one call or more"),
    ("a call that is nothing", [None], "a call must be an object"),
    ("a call that is text", ["chat"], "a call must be an object"),
    ("a call that is a list", [[call("chat", "r1", "Hello.")]], "a call must be an object"),
    ("a call with no request", [{"call": "chat", "text": "Hello."}], "a call needs request"),
    ("a call with no call", [{"request": "r1", "text": "Hello."}], "a call needs call"),
    ("a call with no text", [{"request": "r1", "call": "chat"}], "a call needs text"),
    ("a call with a key av does not know", [call("chat", "r1", "Hello.", colour="red")], "a call does not take colour"),
    ("a request that is a number", [call("chat", 7, "Hello.")], "a call's request must be text"),
    ("an empty request", [call("chat", "", "Hello.")], "a call's request must be text"),
    ("a request that is nothing", [call("chat", None, "Hello.")], "a call's request must be text"),
    ("a text that is a number", [call("chat", "r1", 5)], "a call's text must be text"),
    ("an empty text", [call("chat", "r1", "")], "a call's text must be text"),
    ("a kind in capitals", [call("Chat", "r1", "Hello.")], CALL),
    ("a kind that is a list", [call(["chat"], "r1", "Hello.")], CALL),
    ("a kind that is nothing", [call(None, "r1", "Hello.")], CALL),
    ("a draw whose quote is a number", [call("draw", "r1", "Draw it.", quote=5)], "a call's quote must be text"),
    ("a draw whose quote is empty", [call("draw", "r1", "Draw it.", quote="")], "a call's quote must be text"),
    ("a chat whose quote is a number", [call("chat", "r1", "Hello.", quote=5)], "a call's quote must be text"),
    ("a draw whose lines are a number", [lined(9)], f"a call's {LINES}"),
    ("a draw whose lines are words", [lined("nine")], f"a call's {LINES}"),
    ("a draw whose lines end at no line", [lined("9-")], f"a call's {LINES}"),
    ("a draw whose lines say more", [lined("9; and more")], f"a call's {LINES}"),
    ("a reply whose lines are a list", [call("reply", "r1", "And then?", thought=1, lines=["9"])], f"a call's {LINES}"),
    ("a chat whose thought is text", [call("chat", "r1", "Hello.", thought="1")], WHOLE),
    ("a draw whose thought is true", [call("draw", "r1", "Draw it.", quote=P50.words, thought=True)], WHOLE),
    ("a reply to no thought", [call("reply", "r1", "And then?")], "a reply needs a thought"),
    ("a reply to a thought of nothing", [call("reply", "r1", "And then?", thought=None)], "a reply needs a thought"),
    ("a reply whose thought is text", [call("reply", "r1", "And then?", thought="1")], WHOLE),
    ("a reply whose thought has a point", [call("reply", "r1", "And then?", thought=1.0)], WHOLE),
    ("a reply whose thought is a list", [call("reply", "r1", "And then?", thought=[1])], WHOLE),
    ("a reply to a thought that is not there", [call("reply", "r1", "And then?", thought=2)], "no thought 2"),
    ("a reply to thought 0", [call("reply", "r1", "And then?", thought=0)], "no thought 0"),
    ("a challenge with no quote", [call("challenge", "r1", "Riddle this")], QUOTED),
    ("an ask with no quote", [call("ask", "r1", "Why?")], QUOTED),
    ("a draw whose quote is nothing", [call("draw", "r1", "Draw it.", quote=None, lines="9")], QUOTED),
    ("a call av takes and one it does not", [call("chat", "r1", "Hello."), call("shout", "r2", "Louder.")], CALL),
    ("a lone surrogate in a quote", [call("draw", "r1", "Draw it.", quote=f"p50 {LONE}")], f"a call {UNWRITTEN}"),
    ("a lone surrogate in a request", [call("chat", LONE, "Hello.")], f"a call {UNWRITTEN}"),
    ("a lone surrogate in a key", [call("chat", "r1", "Hello.", **{LONE: 1})], f"a call {UNWRITTEN}"),
    ("a text nested too deep to write", [call("chat", "r1", nested(200_000))], "a call cannot be written"),
    ("a turn nested too deep to write", nested(200_000), "a call cannot be written"),
    ("a text nested deep", [call("chat", "r1", nested(2_000))], "a call's text must be text"),
    ("a turn nested deep", nested(2_000), "a call must be an object"),
]))
def test_every_rule_of_a_turn_refuses_its_case(calls, sentence):
    said = file(thought(1, None, "", "open", riddles("First.")))
    assert refusal(thoughts.filed, said, calls) == sentence


def test_a_call_carries_what_its_kind_does_not_read():
    # A call may have a quote, lines and a thought. A chat reads none of them, and a reply reads the thought alone.
    said = file(thought(1, P50.words, "9", "open", riddles("What did p99 do?")))
    turn = [
        call("chat", "r1", "Is the plan too long?", quote=CACHE.words, lines="12-14", thought=1),
        call("reply", "r2", "p99 rose.", thought=1, quote=CACHE.words, lines="12-14"),
        call("ask", "r3", "Why one entry?", quote=CACHE.words, lines=None, thought=None),
    ]
    assert thoughts.filed(said, turn) == file(
        thought(1, P50.words, "9", "open", riddles("What did p99 do?"), mine("p99 rose.", "r2", "reply", waiting=True)),
        thought(2, None, "", "open", mine("Is the plan too long?", "r1", "chat", waiting=True)),
        thought(3, CACHE.words, "", "open", mine("Why one entry?", "r3", "ask", waiting=True)),
    )


def test_a_call_the_file_carries_is_still_checked():
    filed = thoughts.filed(thoughts.empty(), [call("chat", "r1", "Hello.")])
    assert refusal(thoughts.filed, filed, [call("reply", "r1", "Hello.", thought=7)]) == "no thought 7"
    assert refusal(thoughts.filed, filed, [call("draw", "r1", "Hello.")]) == QUOTED


# --- text that cannot be written, and a number too large -----------------------------------------


def test_text_that_cannot_be_written_is_refused():
    said = file(thought(1, None, "", "open", riddles("First.")))
    flow = {"kind": "flow", "steps": ["Look up each word's list", f"Keep {LONE}"]}
    labelled = chart(points=[{"label": f"before {LONE}", "value": 180}, {"label": "after", "value": 120}])
    for answer in ({"text": f"p99 {LONE}"}, {"text": "Look.", "sketch": labelled}, {"text": "Look.", "sketch": flow}):
        assert refusal(thoughts.say, said, answer, None) == "an answer holds text that cannot be written"
        assert refusal(thoughts.reply, said, 1, answer) == "an answer holds text that cannot be written"
    assert refusal(thoughts.filed, said, [call("chat", "r1", f"Why {LONE}?")]) == (
        "a call holds text that cannot be written")
    planted = file(thought(1, None, "", "open", riddles(f"p99 {LONE}")))
    assert refusal(thoughts.kept, planted) == "a thoughts file holds text that cannot be written"


def test_a_quote_that_cannot_be_written_is_refused_though_it_was_found():
    # The match is by letters, so a quote with a lone surrogate in it is found. The answer still holds it.
    answer = {"text": "What did p99 do?", "quote": f"p50 latency{LONE}"}
    assert refusal(thoughts.say, thoughts.empty(), answer, P50) == "an answer holds text that cannot be written"


def test_a_chart_value_too_large_is_refused():
    points = [{"label": "before", "value": int("9" * 400)}, {"label": "after", "value": 120}]
    answer = {"text": "Look.", "sketch": {"kind": "chart", "type": "line", "points": points}}
    assert refusal(thoughts.say, thoughts.empty(), answer, None) == "a chart value must be a finite number"


# --- nothing is changed, and nothing is shared ---------------------------------------------------


def busy():
    """Five open thoughts under quotes, one on the whole note, two requests of mine that wait, and a
    drawing stored with its comment, which `kept` would write back without it."""
    return file(
        under(1),
        thought(2, "passage 2", "2", "open", riddles("Watch.", sketch=drawn())),
        under(3, mine("Draw it.", "r3", "draw", waiting=True)),
        under(4),
        under(5),
        thought(6, None, "", "open", mine("Is the plan too long?", "r6", "chat", waiting=True)),
    )


def wreck(value):
    """Empties every object and list in `value`, in place, the deepest first."""
    for part in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
        wreck(part)
    if isinstance(value, (dict, list)):
        value.clear()


def each_act():
    """Every act as (name, function, what it is handed after the data): each changes `busy()`."""
    blocks = [anchor.Block("2", "passage 2")]
    return [
        ("say", thoughts.say, [{"text": "Look.", "quote": "p50 latency", "sketch": drawn()}, P50]),
        ("say to a request", thoughts.say, [{"text": "Look.", "sketch": chart()}, None, "r3"]),
        ("reply", thoughts.reply, [3, {"text": "Look.", "sketch": chart()}, "r3"]),
        ("none", thoughts.none, ["r6"]),
        ("filed", thoughts.filed, [[call("reply", "r7", "And then?", thought=1),
                                   call("draw", "r8", "Draw it.", quote="passage 4", lines="4")]]),
        ("press", thoughts.press, [1, "dismiss"]),
        ("shown", thoughts.shown, [blocks]),
        ("kept", thoughts.kept, []),
    ]


def held(answer):
    """The thoughts an act answered: `say` answers its data with an id, and `shown` answers a list."""
    data = answer[0] if isinstance(answer, tuple) else answer
    return data if isinstance(data, list) else data["thoughts"]


def test_no_act_changes_what_it_was_handed():
    for name, act, handed in each_act():
        data = busy()
        before = copy.deepcopy(handed)
        answer = act(data, *handed)
        # The act did change something, in what it answered: what follows is said of a real change.
        assert held(answer) != busy()["thoughts"], name
        assert data == busy(), name
        assert handed == before, name
        wreck(held(answer))
        assert data == busy(), name
        assert handed == before, name


def test_what_an_act_answers_shares_nothing_with_what_it_was_handed():
    for name, act, handed in each_act():
        data = busy()
        answer = act(data, *handed)
        expected = copy.deepcopy(held(answer))
        assert len(expected) >= 6, name
        wreck(data)
        wreck(handed)
        assert held(answer) == expected, name


def test_what_every_act_answers_is_a_file_kept_takes():
    for name, act, handed in each_act():
        if name not in ("shown", "kept"):
            answer = act(busy(), *handed)
            data = answer[0] if isinstance(answer, tuple) else answer
            assert len(data["thoughts"]) >= 6, name
            # As it is, down to the order of the keys: a revision is made of the bytes that are written.
            assert json.dumps(thoughts.kept(data)) == json.dumps(data), name


# --- whatever is sent ---------------------------------------------------------------------------

# Values of every type JSON can carry, some of them right in one place and wrong in every other.
STRANGE = [None, True, 0, 1, 7, -1, 1.5, float("nan"), int("9" * 400), "", " ", "x", "9", "r1", "chat", "you", "open",
           LONE, [], {}, ["x"], [{}], {"kind": "drawing"}, {"by": "riddle", "text": "x"}, nested(2_000)]


def places(value, path=()):
    """The path to every part of `value`: each key of each object and each item of each list."""
    yield path
    for step, part in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
        yield from places(part, (*path, step))


def strangely(make):
    """What `make` answers, over and over: with each strange value in each place, with each key gone, and
    with a key av does not know in each object."""
    for path in places(make()):
        if not path:
            yield from STRANGE
            continue
        for value in STRANGE:
            sent = make()
            reach(sent, path[:-1])[path[-1]] = value
            yield sent
        sent = make()
        if isinstance(reach(sent, path[:-1]), dict):
            del reach(sent, path[:-1])[path[-1]]
            yield sent
        sent = make()
        if isinstance(reach(sent, path), dict):
            reach(sent, path)["colour"] = "red"
            yield sent


def settles(act, *handed):
    """`act` refuses with a sentence, or answers thoughts that `kept` takes as they are and that the store
    can write. It returns which; anything else `act` raises fails the test."""
    try:
        answer = act(*handed)
    except checks.Refused as refused:
        assert str(refused).encode()
        return "refused"
    data = answer[0] if isinstance(answer, tuple) else answer
    assert thoughts.kept(data) == data
    assert json.dumps(data, indent=1, ensure_ascii=False, allow_nan=False).encode()
    return "answered"


def test_whatever_a_file_holds_it_is_refused_or_kept_as_a_file_the_store_can_write():
    ends = [settles(thoughts.kept, data) for data in strangely(written)]
    assert ends.count("refused") > 1000
    assert ends.count("answered") > 100


def test_whatever_an_answer_holds_it_is_refused_or_stored_as_a_file_the_store_can_write():
    def answer():
        return {"text": "Look.", "quote": "p50 latency", "sketch": chart(title="p50 in the beta")}

    ends = []
    for sent in strangely(answer):
        ends.append(settles(thoughts.say, written(), sent, P50))
        ends.append(settles(thoughts.say, written(), sent, None, "r3"))
        ends.append(settles(thoughts.reply, written(), 3, sent, "r3"))
    assert ends.count("refused") > 500
    assert ends.count("answered") > 50


def test_whatever_a_turn_holds_it_is_refused_or_filed_as_a_file_the_store_can_write():
    def turn():
        return [
            call("draw", "r7", "Draw it.", quote=CACHE.words, lines="12-14", thought=1),
            call("reply", "r8", "And then?", thought=3, quote=P50.words, lines=""),
            call("chat", "r9", "Hello."),
        ]

    ends = [settles(thoughts.filed, written(), sent) for sent in strangely(turn)]
    assert ends.count("refused") > 200
    assert ends.count("answered") > 50


def test_whatever_names_a_request_a_thought_or_a_press_it_is_refused_or_done():
    ends = []
    for value in STRANGE:
        ends.append(settles(thoughts.say, written(), {"text": "Look."}, None, value))
        ends.append(settles(thoughts.reply, written(), 3, {"text": "Look."}, value))
        ends.append(settles(thoughts.none, written(), value))
        ends.append(settles(thoughts.reply, written(), value, {"text": "Look."}))
        ends.append(settles(thoughts.press, written(), value, "resolve"))
        ends.append(settles(thoughts.press, written(), 3, value))
    assert ends.count("refused") > 100
    assert ends.count("answered") >= 3
