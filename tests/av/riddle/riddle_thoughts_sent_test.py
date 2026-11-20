"""More tests of riddle/thoughts.py: what an answer, a request, a press and a turn may hold. Pure."""

import copy

import pytest
from avlib.riddle import drawing, thoughts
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
