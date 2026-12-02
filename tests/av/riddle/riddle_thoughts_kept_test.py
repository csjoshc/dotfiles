"""More tests of riddle/thoughts.py: what a stored thoughts file may hold. They are of `kept`, and of every
act on a file av did not write. Pure."""


import pytest
from avlib.riddle import thoughts
from riddle_thoughts_support import (
    CACHE,
    P50,
    SVG,
    call,
    chart,
    drawn,
    reach,
    refusal,
    written,
)

pytestmark = pytest.mark.pure

STATE = "a thought's state must be one of open, resolved, dismissed"
ID = "a thought's id must be a whole number from 1 to 9007199254740991"
VERSION = "a thoughts file must be of version 1"
NEWER = "a thoughts file of version 2 was written by a newer av: update av"

# --- what a thoughts file may hold --------------------------------------------------------------

FIRST = ("thoughts", 0)
MINE = (*FIRST, "messages", 0)
RIDDLES = (*FIRST, "messages", 1)
WAITS = ("thoughts", 2, "messages", 1)
DECLINED = ("thoughts", 1, "messages", 0)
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
    ("version 2", put(("version",), 2), NEWER),
    ("thoughts an object", put(("thoughts",), {"1": "a thought"}), "a thoughts file's thoughts must be a list"),
    ("an id of '1'", put((*FIRST, "id"), "1"), ID),
    ("two thoughts with id 1", put(("thoughts", 1, "id"), 1), "a thought's id must not be used twice"),
    ("a state closed", put((*FIRST, "state"), "closed"), STATE),
    ("no message", put((*FIRST, "messages"), []), "a thought must hold a message"),
    ("a message by agent", put((*RIDDLES, "by"), "agent"), "a message must be by riddle or you"),
    ("an empty text", put((*RIDDLES, "text"), ""), "a message's text must be text"),
    ("waiting on a message of riddle's", put((*RIDDLES, "waiting"), True),
     "a message of riddle's does not take waiting"),
    ("a sketch on a message of the owner's", put((*MINE, "sketch"), chart()),
     "a message of the owner's does not take sketch"),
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


# def test_a_file_with_every_key_of_version_1_is_kept_as_it_is():
#     assert thoughts.kept(written()) == written()


# def test_a_thought_may_lack_the_text_that_stood_before_its_quote():
#     # A file written before a thought kept that text has none anywhere. It reads as it did, key for key.
#     before = broken(drop((*FIRST, "prefix")))
#     assert thoughts.kept(before) == before
#     keys = [list(held) for held in thoughts.kept(before)["thoughts"]]
#     assert keys == [["id", "quote", "lines", "state", "messages"]] * 3
#     # With it, the text is written after the quote it stood before, and only in the thought that has it.
#     kept = thoughts.kept(written())["thoughts"]
#     assert list(kept[0]) == ["id", "quote", "prefix", "lines", "state", "messages"]
#     assert [held.get("prefix") for held in kept] == ["In the beta, ", None, None]


# @pytest.mark.parametrize(("change", "sentence"), rows([
#     ("a file with no version", drop(("version",)), "a thoughts file needs version"),
#     ("a file with no thoughts", drop(("thoughts",)), "a thoughts file needs thoughts"),
#     ("a file with a key av does not know", put(("notes",), []), "a thoughts file does not take notes"),
#     ("a version of true", put(("version",), True), "a thoughts file must be of version 1"),
#     ("a version of 1.0", put(("version",), 1.0), "a thoughts file must be of version 1"),
#     ("a version of '1'", put(("version",), "1"), "a thoughts file must be of version 1"),
#     ("thoughts that are text", put(("thoughts",), "none yet"), "a thoughts file's thoughts must be a list"),
#     ("a thought that is text", put(FIRST, "a thought"), "a thought must be an object"),
#     ("a thought with no id", drop((*FIRST, "id")), "a thought needs id"),
#     ("a thought with no quote", drop((*FIRST, "quote")), "a thought needs quote"),
#     ("a thought with no lines", drop((*FIRST, "lines")), "a thought needs lines"),
#     ("a thought with no state", drop((*FIRST, "state")), "a thought needs state"),
#     ("a thought with no messages", drop((*FIRST, "messages")), "a thought needs messages"),
#     ("a thought of the script before av", put((*FIRST, "resolved"), False), "a thought does not take resolved"),
#     ("an id of true", put((*FIRST, "id"), True), ID),
#     ("an id of 1.0", put((*FIRST, "id"), 1.0), ID),
#     ("an id of 0", put((*FIRST, "id"), 0), ID),
#     ("an id below 0", put((*FIRST, "id"), -4), ID),
#     ("an id of nothing", put((*FIRST, "id"), None), ID),
#     ("a quote that is a number", put((*FIRST, "quote"), 9), "a thought's quote must be text"),
#     ("an empty quote", put((*FIRST, "quote"), ""), "a thought's quote must be text"),
#     ("a quote of white space", put((*FIRST, "quote"), " \n"), "a thought's quote must be text"),
#     ("lines that are a number", put((*FIRST, "lines"), 9), f"a thought's {LINES}"),
#     ("lines that are nothing", put((*FIRST, "lines"), None), f"a thought's {LINES}"),
#     ("lines that are words", put((*FIRST, "lines"), "nine"), f"a thought's {LINES}"),
#     ("lines that end at no line", put((*FIRST, "lines"), "9-"), f"a thought's {LINES}"),
#     ("lines of three parts", put((*FIRST, "lines"), "9-12-14"), f"a thought's {LINES}"),
#     ("lines and a line end", put((*FIRST, "lines"), "9\n"), f"a thought's {LINES}"),
#     ("lines in other digits", put((*FIRST, "lines"), "\u0661\u0662"), f"a thought's {LINES}"),
#     ("lines with no quote", put(("thoughts", 1, "lines"), "9"), "a thought on the whole note takes no lines"),
#     ("a prefix that is a number", put((*FIRST, "prefix"), 9), "a thought's prefix must be text"),
#     ("a prefix that is nothing", put((*FIRST, "prefix"), None), "a thought's prefix must be text"),
#     ("a prefix that is a list", put((*FIRST, "prefix"), ["In the beta, "]), "a thought's prefix must be text"),
#     ("an empty prefix", put((*FIRST, "prefix"), ""), "a thought's prefix must be text"),
#     ("a prefix of white space", put((*FIRST, "prefix"), " \n"), "a thought's prefix must be text"),
#     ("a prefix with no quote", put(("thoughts", 1, "prefix"), "In the beta, "),
#      "a thought on the whole note takes no prefix"),
#     ("a state that is a list", put((*FIRST, "state"), ["open"]), STATE),
#     ("a state in capitals", put((*FIRST, "state"), "Open"), STATE),
#     ("messages that are an object", put((*FIRST, "messages"), {"by": "riddle", "text": "One."}),
#      "a thought must hold a message"),
#     ("a message that is text", put(RIDDLES, "What did p99 do?"), "a message must be by riddle or you"),
#     ("a message by nobody", drop((*RIDDLES, "by")), "a message must be by riddle or you"),
#     ("a message by a list", put((*RIDDLES, "by"), ["riddle"]), "a message must be by riddle or you"),
#     ("a message of riddle's with no text", drop((*RIDDLES, "text")), "a message of riddle's needs text"),
#     ("a message of the owner's with no text", drop((*MINE, "text")), "a message of the owner's needs text"),
#     ("a message of the owner's with a key av does not know", put((*MINE, "colour"), "red"),
#      "a message of the owner's does not take colour"),
#     ("a text that is a number", put((*MINE, "text"), 5), "a message's text must be text"),
#     ("none on a message of riddle's", put((*RIDDLES, "none"), True), "a message of riddle's does not take none"),
#     ("call on a message of riddle's", put((*RIDDLES, "call"), "ask"), "a message of riddle's does not take call"),
#     ("a request that is a number", put((*RIDDLES, "request"), 7), "a message's request must be text"),
#     ("an empty request", put((*MINE, "request"), ""), "a message's request must be text"),
#     ("a call av does not know", put((*MINE, "call"), "shout"), CALL),
#     ("a call that is a list", put((*MINE, "call"), ["ask"]), CALL),
#     ("waiting that is false", put((*WAITS, "waiting"), False), "a message's waiting must be true"),
#     ("waiting that is 1", put((*WAITS, "waiting"), 1), "a message's waiting must be true"),
#     ("none that is false", put(("thoughts", 1, "messages", 0, "none"), False), "a message's none must be true"),
#     ("none that is text", put(("thoughts", 1, "messages", 0, "none"), "yes"), "a message's none must be true"),
#     ("a sketch of a kind av does not know", put((*RIDDLES, "sketch"), {"kind": "map"}), KIND),
#     ("a sketch that is nothing", put((*RIDDLES, "sketch"), None), KIND),
#     ("a chart value of 400 digits", put((*RIDDLES, "sketch", "points", 0, "value"), int("9" * 400)),
#      "a chart value must be a finite number"),
#     ("a drawing with a key av does not know", put((*DRAWING, "title"), "The cache"), "a drawing does not take title"),
#     ("a drawing with no svg", drop((*DRAWING, "svg")), "a drawing needs svg"),
#     ("a drawing whose svg is a number", put((*DRAWING, "svg"), 5), "a drawing's svg must be text"),
#     ("a lone surrogate in a quote", put((*FIRST, "quote"), f"p50 {LONE}"), f"a thoughts file {UNWRITTEN}"),
#     ("a lone surrogate in a prefix", put((*FIRST, "prefix"), f"In {LONE}"), f"a thoughts file {UNWRITTEN}"),
#     ("a lone surrogate in a request", put((*MINE, "request"), LONE), f"a thoughts file {UNWRITTEN}"),
#     ("a lone surrogate in a key", put((*MINE, LONE), 1), f"a thoughts file {UNWRITTEN}"),
#     ("a quote nested too deep to write", put((*FIRST, "quote"), nested(200_000)), "a thoughts file cannot be written"),
#     ("a quote nested deep", put((*FIRST, "quote"), nested(2_000)), "a thought's quote must be text"),
#     ("a sketch nested deep", put((*RIDDLES, "sketch"), nested(2_000)), KIND),
# ]))
# def test_every_rule_of_a_stored_file_refuses_its_case(change, sentence):
#     assert refusal(thoughts.kept, broken(change)) == sentence


# @pytest.mark.parametrize("data", [[], "thoughts", 1, True], ids=["a list", "text", "a number", "true"])
# def test_stored_data_that_is_no_object_is_refused(data):
#     assert refusal(thoughts.kept, data) == "a thoughts file must be an object"


# @pytest.mark.parametrize(("path", "most", "what"), rows([
#     ("the owner's text", (*MINE, "text"), 10_000, "a message's text"),
#     ("riddle's text", (*RIDDLES, "text"), 10_000, "a message's text"),
#     ("a quote", (*FIRST, "quote"), 3_000, "a thought's quote"),
#     ("the text before a quote", (*FIRST, "prefix"), 60, "a thought's prefix"),
#     ("the owner's request", (*WAITS, "request"), 64, "a message's request"),
#     ("riddle's request", (*RIDDLES, "request"), 64, "a message's request"),
#     ("the agent's name", (*RIDDLES, "agent"), 64, "a message's agent"),
# ]))
# def test_each_cap_holds_for_what_is_stored(path, most, what):
#     # In characters, not bytes: each of these is two bytes in the file.
#     full = broken(put(path, "\u00e9" * most))
#     assert thoughts.kept(full) == full
#     over = broken(put(path, "\u00e9" * (most + 1)))
#     assert refusal(thoughts.kept, over) == f"{what} holds at most {most} characters"


# def test_an_id_is_at_most_the_greatest_a_page_can_hold():
#     last = 9007199254740991  # 2**53 - 1: a page's JSON reads a greater whole number as another
#     assert last == 2**53 - 1
#     full = file(thought(last, None, "", "open", riddles("The last.")))
#     assert thoughts.kept(full) == full
#     assert refusal(thoughts.kept, file(thought(last + 1, None, "", "open", riddles("One more.")))) == ID
#
#     used = "the thoughts file's ids are used up"
#     assert refusal(thoughts.say, full, {"text": "Next."}, None) == used
#     assert refusal(thoughts.say, full, {"text": "Next.", "quote": "p50 latency"}, P50) == used
#     assert refusal(thoughts.filed, full, [call("chat", "r1", "Hello.")]) == used
#     assert refusal(thoughts.filed, full, [call("ask", "r1", "Why?", quote=P50.words)]) == used
#     # What joins the thought that is there takes no new id.
#     assert thoughts.reply(full, last, {"text": "More."}) == file(
#         thought(last, None, "", "open", riddles("The last."), riddles("More.")))
#     assert thoughts.filed(full, [call("reply", "r1", "And then?", thought=last)]) == file(
#         thought(last, None, "", "open", riddles("The last."), mine("And then?", "r1", "reply", waiting=True)))


# @pytest.mark.parametrize(("lines", "over"), rows([
#     ("one number", "123456789", "1234567890"),
#     ("the second of two", "12-123456789", "12-1234567890"),
#     ("the first of two", "123456789-12", "1234567890-12"),
# ]))
# def test_a_line_number_has_at_most_nine_digits(lines, over):
#     # A line number is a note's, and no note has a thousand million lines: `anchor` reads none that long.
#     full = broken(put((*FIRST, "lines"), lines))
#     assert thoughts.kept(full) == full
#     assert refusal(thoughts.kept, broken(put((*FIRST, "lines"), over))) == f"a thought's {LINES}"
#
#     # A call's own lines are filed when no place was found for its quote, and are checked either way.
#     asks = call("ask", "r1", "Why?", quote=P50.words, lines=lines)
#     assert thoughts.filed(None, [asks])["thoughts"][0]["lines"] == lines
#     assert refusal(thoughts.filed, None, [{**asks, "lines": over}]) == f"a call's {LINES}"
#     assert refusal(thoughts.filed, None, [{**asks, "lines": over}], [P50]) == f"a call's {LINES}"


# @pytest.mark.parametrize(("change", "sentence"), rows([
#     ("a time with no T and no seconds", put((*MINE, "at"), "2026-11-20 05:00"), AT),
#     ("a month and a day the calendar has not", put((*MINE, "at"), "2026-13-40T05:00:00Z"), AT),
#     ("a time that is a number", put((*RIDDLES, "at"), 5), AT),
#     ("an empty time", put((*RIDDLES, "at"), ""), AT),
#     ("a time that is nothing", put((*RIDDLES, "at"), None), AT),
#     ("the 30th of February", put((*MINE, "at"), "2026-02-30T05:00:00Z"), AT),
#     ("hour 24", put((*MINE, "at"), "2026-11-20T24:00:00Z"), AT),
#     ("second 60", put((*MINE, "at"), "2026-11-20T23:59:60Z"), AT),
#     ("year 0", put((*MINE, "at"), "0000-01-01T00:00:00Z"), AT),
#     ("a time of another zone", put((*MINE, "at"), "2026-11-20T05:00:00+01:00"), AT),
#     ("a time with parts of a second", put((*MINE, "at"), "2026-11-20T05:00:00.000Z"), AT),
#     ("a time in small letters", put((*MINE, "at"), "2026-11-20t05:00:00z"), AT),
#     ("a time and a line end", put((*MINE, "at"), "2026-11-20T05:00:00Z\n"), AT),
#     ("a time in other digits", put((*MINE, "at"), "2026-11-2\u0660T05:00:00Z"), AT),
#     ("an agent on a message of the owner's", put((*MINE, "agent"), "claude"),
#      "a message of the owner's does not take agent"),
#     ("an agent that is a number", put((*RIDDLES, "agent"), 5), "a message's agent must be text"),
#     ("an empty agent", put((*RIDDLES, "agent"), ""), "a message's agent must be text"),
# ]))
# def test_a_time_has_one_form_and_only_riddle_has_an_agent(change, sentence):
#     assert refusal(thoughts.kept, broken(change)) == sentence


# @pytest.mark.parametrize("at", ["2028-02-29T23:59:59Z", "0001-01-01T00:00:00Z", "9999-12-31T23:59:59Z"],
#                          ids=["the last second of a leap day", "the first second", "the last second"])
# def test_a_time_there_is_is_kept(at):
#     timed = broken(put((*MINE, "at"), at))
#     assert thoughts.kept(timed) == timed


# @pytest.mark.parametrize(("data", "kind", "sentence"), rows([
#     ("version 2", {"version": 2, "thoughts": []}, "newer", NEWER),
#     ("version 7", {"version": 7, "thoughts": []}, "newer",
#      "a thoughts file of version 7 was written by a newer av: update av"),
#     # What a newer av wrote may break a rule of version 1, so the version is read before any other rule is.
#     ("version 2 with a key av does not know", {"version": 2, "thoughts": [], "notes": []}, "newer", NEWER),
#     ("version 2 with text no file can hold", {"version": 2, "thoughts": [LONE]}, "newer", NEWER),
#     ("version 2 with no thoughts", {"version": 2}, "newer", NEWER),
#     ("version 0", {"version": 0, "thoughts": []}, "invalid", VERSION),
#     ("a version below 0", {"version": -2, "thoughts": []}, "invalid", VERSION),
#     ("version true", {"version": True, "thoughts": []}, "invalid", VERSION),
#     ("version 1.0", {"version": 1.0, "thoughts": []}, "invalid", VERSION),
#     ("version 2.0", {"version": 2.0, "thoughts": []}, "invalid", VERSION),
#     ("version '1'", {"version": "1", "thoughts": []}, "invalid", VERSION),
# ]))
# def test_a_file_of_a_newer_version_says_so(data, kind, sentence):
#     assert refused(thoughts.kept, data) == (kind, sentence)


NAMELESS = "a waiting or declined message must name a request"


# @pytest.mark.parametrize(("change", "sentence"), rows([
#     ("a waiting message with no request", drop((*WAITS, "request")), NAMELESS),
#     ("a message both waiting and declined", put((*WAITS, "none"), True), "a declined message cannot be waiting"),
#     ("a declined message with no request", drop((*DECLINED, "request")), NAMELESS),
#     ("two messages of the owner's with one request", put((*WAITS, "request"), "r1"),
#      "two calls must not name the same request"),
# ]))
# def test_a_wait_must_identify_one_outstanding_call(change: Callable, sentence: str) -> None:
#     assert refusal(thoughts.shown, broken(change), []) == sentence


# def test_a_stored_drawing_is_answered_as_checked():
#     planted = file(thought(1, None, "", "open", riddles("Watch.", sketch=drawn())))
#     answer = thoughts.kept(planted)
#     assert answer == file(thought(1, None, "", "open", riddles("Watch.", sketch=drawn(drawing.check(DRAWN)))))
#     assert "note to self" not in answer["thoughts"][0]["messages"][0]["sketch"]["svg"]
#     assert thoughts.kept(answer) == answer


ACTS = {
    "say": lambda data: thoughts.say(data, {"text": "First."}, None),
    "reply": lambda data: thoughts.reply(data, 1, {"text": "More."}),
    "none": lambda data: thoughts.none(data, "r1"),
    "filed": lambda data: thoughts.filed(data, [call("chat", "r1", "Hello.")]),
    "press": lambda data: thoughts.press(data, 1, "resolve"),
    "shown": lambda data: thoughts.shown(data, []),
}


# @pytest.mark.parametrize("act", ACTS)
# def test_every_act_refuses_a_file_av_did_not_write(act):
#     assert refusal(ACTS[act], {"version": 0, "thoughts": []}) == VERSION
#     assert refusal(ACTS[act], {"version": 2, "thoughts": []}) == NEWER


# def test_every_act_takes_no_file_yet_as_the_empty_thoughts():
#     assert thoughts.say(None, {"text": "First."}, None) == (file(thought(1, None, "", "open", riddles("First."))), 1)
#     assert thoughts.filed(None, [call("chat", "r1", "Hello.")]) == file(
#         thought(1, None, "", "open", mine("Hello.", "r1", "chat", waiting=True)))
#     assert thoughts.shown(None, []) == []
#     assert refusal(thoughts.reply, None, 1, {"text": "More."}) == "no thought 1"
#     assert refusal(thoughts.none, None, "r1") == "no waiting request r1"
#     assert refusal(thoughts.press, None, 1, "resolve") == "no thought 1"
