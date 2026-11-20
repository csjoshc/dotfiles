"""More tests of riddle/thoughts.py: what a stored thoughts file may hold. They are of `kept`, and of every
act on a file av did not write. Pure."""

from collections.abc import Callable

import pytest
from avlib.riddle import checks, drawing, thoughts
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
    reach,
    refusal,
    riddles,
    rows,
    thought,
    written,
)

pytestmark = pytest.mark.pure

STATE = "a thought's state must be one of open, resolved, dismissed"

# --- what a thoughts file may hold --------------------------------------------------------------

FIRST = ("thoughts", 0)
MINE = (*FIRST, "messages", 0)
RIDDLES = (*FIRST, "messages", 1)
WAITS = ("thoughts", 2, "messages", 1)
DRAWING = ("thoughts", 2, "messages", 0, "sketch")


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


@pytest.mark.parametrize("change", [
    drop((*WAITS, "request")),
    put((*WAITS, "none"), True),
    put((*WAITS, "request"), "r1"),
], ids=["no request", "already declined", "another call has this request"])
def test_a_wait_must_identify_one_outstanding_call(change: Callable) -> None:
    with pytest.raises(checks.Refused, match="request|waiting"):
        thoughts.shown(broken(change), [])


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
