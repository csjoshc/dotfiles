"""riddle/thoughts.py: the thoughts of a note as data, with every act a function from thoughts to
thoughts. Pure."""

import pytest
from avlib.riddle import anchor, thoughts
from riddle_thoughts_support import CACHE, P50, call, file, mine, refusal, riddles, thought, under

pytestmark = pytest.mark.pure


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


def test_declining_one_request_keeps_the_other_request_visible() -> None:
    data = thoughts.filed(None, [call("chat", "r1", "What is missing?")])
    data = thoughts.filed(data, [call("reply", "r2", "What else?", thought=1)])
    declined = thoughts.none(data, "r1")
    shown, = thoughts.shown(declined, [])
    assert (shown["state"], shown["waiting"]) == ("open", True)
    assert thoughts.none(declined, "r2")["thoughts"][0]["state"] == "dismissed"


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
