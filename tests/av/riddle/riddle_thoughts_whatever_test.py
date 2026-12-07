"""More tests of riddle/thoughts.py: what holds for every input. No act changes what it was handed, and
whatever is sent is refused or kept. Pure."""

import copy
import json
from functools import partial

import pytest
from avlib.riddle import anchor, checks, thoughts
from riddle_thoughts_support import (
    CACHE,
    LONE,
    P50,
    call,
    chart,
    drawn,
    file,
    mine,
    nested,
    reach,
    riddles,
    thought,
    under,
    written,
)

pytestmark = pytest.mark.pure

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
    at = "2026-11-20T05:00:00Z"
    return [
        ("say", partial(thoughts.say, stamp=thoughts.Stamp(at=at, agent="claude")),
         [{"text": "Look.", "quote": "p50 latency", "sketch": drawn()}, P50]),
        ("say to a request", thoughts.say, [{"text": "Look.", "sketch": chart()}, None, "r3"]),
        ("reply", partial(thoughts.reply, stamp=thoughts.Stamp(at=at, agent="claude")),
         [3, {"text": "Look.", "sketch": chart()}, "r3"]),
        ("none", thoughts.none, ["r6"]),
        ("filed", partial(thoughts.filed, at=at), [[call("reply", "r7", "And then?", thought=1),
                                                   call("draw", "r8", "Draw it.", quote="passage 4", lines="4"),
                                                   call("ask", "r9", "Why?", quote="Passage 5", prefix="See ")],
                                                  [None, None, anchor.Found("5", "passage 5")]]),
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
            call("draw", "r7", "Draw it.", quote=CACHE.words, lines="12-14", thought=1, prefix="so "),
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



def test_whatever_is_given_for_a_time_or_an_agent_it_is_refused_or_stored():
    ends = []
    for value in STRANGE:
        ends.append(settles(partial(thoughts.say, stamp=thoughts.Stamp(at=value)), written(), {"text": "Look."}, None))
        ends.append(settles(partial(thoughts.say, stamp=thoughts.Stamp(agent=value)), written(), {"text": "Look."}, None))
        ends.append(settles(partial(thoughts.reply, stamp=thoughts.Stamp(at=value)), written(), 3, {"text": "Look."}))
        ends.append(settles(partial(thoughts.reply, stamp=thoughts.Stamp(agent=value)), written(), 3, {"text": "Look."}))
        ends.append(settles(partial(thoughts.filed, at=value), written(), [call("chat", "r9", "Hello.")]))
    assert ends.count("refused") > 80
    # "" is no time and no agent, and each other text that is not white space is an agent's name.
    assert ends.count("answered") == 5 + 2 * 6

