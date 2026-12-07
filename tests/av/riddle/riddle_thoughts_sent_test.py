"""More tests of riddle/thoughts.py: what an answer, a request, a press and a turn may hold. Pure."""


import copy

import pytest
from avlib import kinds
from avlib.riddle import anchor, drawing, thoughts
from riddle_thoughts_support import (
    CACHE,
    CALL,
    DRAWN,
    KIND,
    LINES,
    LONE,
    P50,
    SVG,
    UNWRITTEN,
    call,
    chart,
    drawn,
    file,
    mine,
    nested,
    refusal,
    riddles,
    rows,
    thought,
)

pytestmark = pytest.mark.pure

PRESS = "a press must be one of resolve, reopen, dismiss, restore"
WHOLE = "a thought's id must be a whole number"


def looped():
    """A list that holds itself, which JSON cannot write."""
    value: list = []
    value.append(value)
    return value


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



def test_an_unknown_sketch_kind_names_every_kind():
    # A drawing is a sketch too, and the sentence an agent reads names it with the others.
    every = "a sketch's kind must be one of chart, flow, compare, stack, drawing"
    photo = {"kind": "photo", "src": "cache.png"}
    said = file(thought(1, None, "", "open", riddles("First.")))
    assert refusal(thoughts.say, said, {"text": "Look.", "sketch": photo}, None) == every
    assert refusal(thoughts.reply, said, 1, {"text": "Look.", "sketch": photo}) == every
    assert refusal(thoughts.kept, file(thought(1, None, "", "open", riddles("Look.", sketch=photo)))) == every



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


def test_a_say_takes_the_lines_and_the_text_before_its_quote():
    said = file(thought(1, None, "", "open", riddles("First.")))
    # Both are checked when they are there, used or not, as a call's are.
    assert refusal(thoughts.say, said, {"text": "Look.", "lines": 8}, None) == "an answer's lines must be like 12 or 12-14, or empty"
    assert refusal(thoughts.say, said, {"text": "Look.", "prefix": 8}, None) == "an answer's prefix must be text"
    assert refusal(thoughts.say, said, {"text": "Look.", "prefix": "In the beta, "}, None) == (
        "an answer on the whole note takes no prefix"
    )
    # A reply names no place of its own: its thought has one.
    assert refusal(thoughts.reply, said, 1, {"text": "Look.", "prefix": "In the beta, "}) == "an answer does not take prefix"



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
    ("a draw whose prefix is a number", [call("draw", "r1", "Draw it.", quote=P50.words, prefix=5)],
     "a call's prefix must be text"),
    ("a chat whose prefix is a list", [call("chat", "r1", "Hello.", prefix=["In the beta, "])],
     "a call's prefix must be text"),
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
    ("a lone surrogate in a prefix", [call("draw", "r1", "Draw it.", quote=P50.words, prefix=LONE)],
     f"a call {UNWRITTEN}"),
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



def test_a_turn_is_filed_with_the_places_found():
    # The page sent the words loosely and the lines of another render. What is filed is what was found.
    said = file(thought(1, CACHE.words, "12-14", "open", riddles("Who pays for a miss?")))
    loose = {"quote": "P50 latency dropped from 180ms to 120ms", "lines": "8"}
    turn = [call("challenge", "r1", "Riddle this", **loose), call("chat", "r2", "Hello.", **loose),
            call("ask", "r3", "Why?", **loose), call("draw", "r4", "Draw it.", **loose),
            call("reply", "r5", "p99 rose.", thought=1, **loose)]

    def filed_as(quote, lines):
        # A chat is on the whole note and a reply joins its thought, whatever was found for them.
        return file(
            thought(1, CACHE.words, "12-14", "open",
                    riddles("Who pays for a miss?"), mine("p99 rose.", "r5", "reply", waiting=True)),
            thought(2, quote, lines, "open", mine("Riddle this", "r1", "challenge", waiting=True)),
            thought(3, None, "", "open", mine("Hello.", "r2", "chat", waiting=True)),
            thought(4, quote, lines, "open", mine("Why?", "r3", "ask", waiting=True)),
            thought(5, quote, lines, "open", mine("Draw it.", "r4", "draw", waiting=True)),
        )

    assert thoughts.filed(said, turn, [P50] * 5) == filed_as("p50 latency dropped from 180 ms to 120 ms", "9")
    # With no place found, a call is filed with its own quote and lines, as it is with no `found` at all.
    assert thoughts.filed(said, turn, [None] * 5) == filed_as(**loose)
    assert thoughts.filed(said, turn) == filed_as(**loose)
    mixed = thoughts.filed(said, turn, [None, P50, P50, None, P50])
    assert [held["lines"] for held in mixed["thoughts"]] == ["12-14", "8", "", "9", "8"]

    # Each call is checked as it came, its own lines too, though a place was found for it.
    malformed = [{**turn[0], "lines": "nine"}, turn[1]]
    assert refusal(thoughts.filed, said, malformed, [P50, None]) == f"a call's {LINES}"
    # One entry for each call: another length is the caller's mistake, and no refusal.
    for found in ([], [P50], [P50] * 6):
        with pytest.raises(TypeError):
            thoughts.filed(said, turn, found)



def test_words_found_that_are_longer_than_a_quote_may_be_are_refused():
    # The match is by letters, so the note's words for a quote at its cap may be longer: here, by their spaces.
    quote, found = "p50" * 1_000, anchor.Found("9", " ".join(["p50"] * 1_000))
    assert (len(quote), len(found.words)) == (3_000, 3_999)
    long = "a thought's quote holds at most 3000 characters"
    assert refusal(thoughts.say, thoughts.empty(), {"text": "Look.", "quote": quote}, found) == long
    assert refusal(thoughts.filed, thoughts.empty(), [call("ask", "r1", "Why?", quote=quote)], [found]) == long



def test_a_turn_lists_at_most_fifty_calls():
    turn = [call("chat", f"r{number}", "Hello.") for number in range(1, 52)]
    filed = thoughts.filed(thoughts.empty(), turn[:50])
    assert [held["id"] for held in filed["thoughts"]] == list(range(1, 51))
    assert refusal(thoughts.filed, thoughts.empty(), turn) == "a turn lists at most 50 calls"
    # The cap is on what is sent: fifty of these the file carries, and the turn is still one call too many.
    assert refusal(thoughts.filed, filed, turn) == "a turn lists at most 50 calls"



def test_a_text_and_a_turn_are_capped_where_av_caps_a_request(monkeypatch):
    # A page files a call as one of av's requests, so riddle takes as much as av does: a change of
    # av's caps is a change of riddle's.
    monkeypatch.setattr(kinds, "TEXT_CAP", 5)
    monkeypatch.setattr(kinds, "TURN_CAP", 2)
    assert refusal(thoughts.filed, thoughts.empty(), [call("chat", "r1", "Hello!")]) == "a call's text holds at most 5 characters"
    assert refusal(thoughts.say, thoughts.empty(), {"text": "Hello!"}, None) == "an answer's text holds at most 5 characters"
    turn = [call("chat", f"r{number}", "Hi.") for number in range(1, 4)]
    assert refusal(thoughts.filed, thoughts.empty(), turn) == "a turn lists at most 2 calls"



# --- how long what is sent may be ----------------------------------------------------------------

# A request at its cap. It waits in the file each row below starts from, so an act can name it.
LONGEST = "\u00e9" * 64


def asked():
    return file(thought(1, P50.words, "9", "open", mine("Draw it.", LONGEST, "draw", waiting=True)))


@pytest.mark.parametrize(("act", "most", "what"), rows([
    ("an answer's text", lambda data, sent: thoughts.say(data, {"text": sent}, None)[0], 10_000, "an answer's text"),
    ("a reply's text", lambda data, sent: thoughts.reply(data, 1, {"text": sent}), 10_000, "an answer's text"),
    ("an answer's quote", lambda data, sent: thoughts.say(data, {"text": "Look.", "quote": sent}, P50)[0],
     3_000, "an answer's quote"),
    ("the quote of an answer to a request, which is not used",
     lambda data, sent: thoughts.say(data, {"text": "Look.", "quote": sent}, None, request=LONGEST)[0],
     3_000, "an answer's quote"),
    ("the request of an answer", lambda data, sent: thoughts.say(data, {"text": "Look."}, None, request=sent)[0],
     64, "a request"),
    ("the request of a reply", lambda data, sent: thoughts.reply(data, 1, {"text": "Look."}, request=sent),
     64, "a request"),
    ("the request of nothing to add", thoughts.none, 64, "a request"),
    ("a call's text", lambda data, sent: thoughts.filed(data, [call("chat", "r2", sent)]), 10_000, "a call's text"),
    ("a call's quote", lambda data, sent: thoughts.filed(data, [call("ask", "r2", "Why?", quote=sent)]),
     3_000, "a call's quote"),
    ("the quote of a chat, which is not used",
     lambda data, sent: thoughts.filed(data, [call("chat", "r2", "Hello.", quote=sent)]), 3_000, "a call's quote"),
    ("a call's prefix", lambda data, sent: thoughts.filed(data, [call("ask", "r2", "Why?", quote="p50", prefix=sent)]),
     60, "a call's prefix"),
    ("the prefix of a chat, which is not used",
     lambda data, sent: thoughts.filed(data, [call("chat", "r2", "Hello.", prefix=sent)]), 60, "a call's prefix"),
    # As long as the request that waits and another one: a call whose request the file carries is left out.
    ("a call's request", lambda data, sent: thoughts.filed(data, [call("chat", f"r{sent[1:]}", "Hello.")]),
     64, "a call's request"),
]))
def test_each_cap_holds_for_what_is_sent(act, most, what):
    # In characters, not bytes: each of these is two bytes in the file.
    data = asked()
    stored = act(data, "\u00e9" * most)
    assert stored != asked()
    assert thoughts.kept(stored) == stored
    assert refusal(act, data, "\u00e9" * (most + 1)) == f"{what} holds at most {most} characters"
    assert data == asked()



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

