"""riddle/thoughts.py: the thoughts of a note as data, with every act a function from thoughts to
thoughts. Pure."""


import copy
import json

import pytest
from avlib.riddle import acts, anchor, thoughts
from riddle_thoughts_support import AT, CACHE, LONE, P50, call, file, mine, refusal, refused, riddles, thought, under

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



def test_a_call_on_a_passage_keeps_the_text_that_stood_before_it():
    before = "In the beta, "
    turn = [
        call("ask", "r1", "Since when?", quote=P50.words, lines="9", prefix=before),
        # White space alone, and nothing, tell no place: the thought has no such text.
        call("draw", "r2", "Draw the cache.", quote=CACHE.words, lines="12-14", prefix=" \n"),
        call("challenge", "r3", "Riddle this", quote=CACHE.words, lines="12-14", prefix=None),
        # A chat is on the whole note and a reply joins its thought: theirs is checked, and not kept.
        call("chat", "r4", "Is the plan too long?", prefix=before),
        call("reply", "r5", "p99 rose.", thought=2, prefix=before),
    ]
    kept = file(
        thought(1, P50.words, "9", "open", mine("Since when?", "r1", "ask", waiting=True), prefix=before),
        thought(2, CACHE.words, "12-14", "open", mine("Draw the cache.", "r2", "draw", waiting=True),
                mine("p99 rose.", "r5", "reply", waiting=True)),
        thought(3, CACHE.words, "12-14", "open", mine("Riddle this", "r3", "challenge", waiting=True)),
        thought(4, None, "", "open", mine("Is the plan too long?", "r4", "chat", waiting=True)),
    )
    # Whether its words were found in the note or not: with none found, the call's own quote and lines are kept.
    for found in (None, [P50, CACHE, CACHE, None, None]):
        data = thoughts.filed(thoughts.empty(), turn, found)
        assert data == kept
        assert list(data["thoughts"][0]) == ["id", "quote", "prefix", "lines", "state", "messages"]
        assert list(data["thoughts"][1]) == ["id", "quote", "lines", "state", "messages"]
        assert thoughts.kept(data) == data  # a later read answers it
    # riddle's answer to the call joins the thought, which keeps the text.
    answered, _ = thoughts.say(kept, {"text": "In March."}, None, "r1")
    assert answered["thoughts"][0]["prefix"] == before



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



def test_two_calls_of_a_turn_with_one_request_are_refused():
    # A retry sends a turn again, never one call of it twice: dropped in silence, the second call's words are lost.
    turn = [call("chat", "r1", "Is the plan too long?"), call("chat", "r1", "And the title?")]
    assert refused(thoughts.filed, thoughts.empty(), turn) == (
        "invalid", "two calls of one turn must not carry the same request")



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



def test_an_answered_request_is_told_from_one_that_never_was():
    # r1 was answered and r2 declined: neither waits. r9 was never filed.
    stored = file(
        thought(1, CACHE.words, "12-14", "open",
                mine("Draw the cache.", "r1", "draw"), riddles("One list a word.", request="r1")),
        thought(2, None, "", "dismissed", mine("Is the plan too long?", "r2", "chat", none=True)),
    )
    before = copy.deepcopy(stored)
    for request, number in (("r1", 1), ("r2", 2)):
        again = ("answered", f"request {request} is already answered")
        assert refused(thoughts.say, stored, {"text": "Again."}, None, request=request) == again
        assert refused(thoughts.reply, stored, number, {"text": "Again."}, request=request) == again
        assert refused(thoughts.none, stored, request) == again
    never = ("invalid", "no waiting request r9")
    for data in (stored, thoughts.empty()):
        assert refused(thoughts.say, data, {"text": "Again."}, None, request="r9") == never
        assert refused(thoughts.none, data, "r9") == never
    assert refused(thoughts.reply, stored, 1, {"text": "Again."}, request="r9") == never
    assert stored == before
    # A request that a message of riddle's alone carries is one the owner never filed.
    alone = file(thought(1, None, "", "open", riddles("One list a word.", request="r9")))
    assert refused(thoughts.say, alone, {"text": "Again."}, None, request="r9") == never
    assert refused(thoughts.reply, alone, 1, {"text": "Again."}, request="r9") == never
    assert refused(thoughts.none, alone, "r9") == never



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
    # r3 was answered here. r2 waits in another thought and r9 was never filed: a reply looks in its own thought.
    assert refused(thoughts.reply, asked, 1, {"text": "Again."}, request="r3") == (
        "answered", "request r3 is already answered")
    for request in ("r2", "r9"):
        assert refused(thoughts.reply, asked, 1, {"text": "Again."}, request=request) == (
            "invalid", f"no waiting request {request}")
    # So one answered in another thought is, for a reply to this one, a request that does not wait.
    assert refused(thoughts.reply, asked, 2, {"text": "Again."}, request="r3") == ("invalid", "no waiting request r3")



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



def test_a_message_carries_its_time_and_riddles_its_agent():
    turn = [call("ask", "r1", "Why one entry?", quote=CACHE.words), call("chat", "r2", "And the title?")]
    asked = thoughts.filed(None, turn, at="2026-11-20T05:00:00Z")
    said, _ = thoughts.say(asked, {"text": "A miss is paid once."}, None, request="r1",
                           stamp=thoughts.Stamp(at="2026-11-20T05:00:09Z", agent="claude"))
    replied = thoughts.reply(said, 1, {"text": "And it is shared."},
                             stamp=thoughts.Stamp(at="2026-11-20T05:01:00Z", agent="codex"))
    declined = thoughts.none(replied, "r2")
    assert declined == file(
        thought(1, CACHE.words, "", "open",
                mine("Why one entry?", "r1", "ask", at="2026-11-20T05:00:00Z"),
                riddles("A miss is paid once.", request="r1", at="2026-11-20T05:00:09Z", agent="claude"),
                riddles("And it is shared.", at="2026-11-20T05:01:00Z", agent="codex")),
        thought(2, None, "", "dismissed", mine("And the title?", "r2", "chat", none=True, at="2026-11-20T05:00:00Z")),
    )
    # `kept` keeps each file as the act wrote it, down to the order of the keys.
    for data in (asked, said, replied, declined):
        assert json.dumps(thoughts.kept(data)) == json.dumps(data)
    assert [list(message) for message in declined["thoughts"][0]["messages"][:2]] == [
        ["by", "text", "at", "request", "call"], ["by", "text", "at", "agent", "request"]]

    # With neither, a message carries no such key.
    plain, _ = thoughts.say(thoughts.filed(None, [call("chat", "r1", "Hello.")]), {"text": "Hello."}, None)
    assert thoughts.reply(plain, 2, {"text": "Again."}) == file(
        thought(1, None, "", "open", mine("Hello.", "r1", "chat", waiting=True)),
        thought(2, None, "", "open", riddles("Hello."), riddles("Again.")),
    )

    # Each is checked as a stored one is, and an agent's name is text a file can hold.
    for at in ("2026-11-20 05:00", "2026-13-40T05:00:00Z", 5, None):
        assert refusal(thoughts.say, None, {"text": "First."}, None, stamp=thoughts.Stamp(at=at)) == AT
        assert refusal(thoughts.reply, plain, 2, {"text": "More."}, stamp=thoughts.Stamp(at=at)) == AT
        assert refusal(thoughts.filed, None, turn, at=at) == AT
    for agent, sentence in ((5, "a message's agent must be text"),
                            ("n" * 65, "a message's agent holds at most 64 characters"),
                            (LONE, "a message's agent holds text that cannot be written")):
        assert refusal(thoughts.say, None, {"text": "First."}, None, stamp=thoughts.Stamp(agent=agent)) == sentence
        assert refusal(thoughts.reply, plain, 2, {"text": "More."}, stamp=thoughts.Stamp(agent=agent)) == sentence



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
    messages = (riddles("What did p99 do?"), mine("p99 rose.", "r3", "reply"))
    other = thought(2, None, "", "resolved", riddles("On the whole note."))
    stored = file(thought(1, P50.words, "9", was, *messages), other)
    assert thoughts.press(stored, 1, act) == file(thought(1, P50.words, "9", state, *messages), other)
    assert refusal(thoughts.press, stored, 1, "delete") == "a press must be one of resolve, reopen, dismiss, restore"
    assert refusal(thoughts.press, stored, 7, act) == "no thought 7"


def test_a_press_that_closes_a_waiting_thought_is_refused():
    stored = file(thought(1, P50.words, "9", "open", mine("p99 rose.", "r3", "reply", waiting=True)))
    for act, state in (("resolve", "resolved"), ("dismiss", "dismissed")):
        assert refused(thoughts.press, stored, 1, act) == (
            "invalid", f"thought 1 waits on r3: it cannot be {state} until the wait clears")
    # Reopen and restore take it whatever it waits on.
    assert thoughts.press(stored, 1, "reopen") == stored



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



def test_shown_places_a_thought_where_the_text_before_its_words_stands():
    # The words stood in two paragraphs, on lines 5 and 9, when the owner called on the second one.
    asked = mine("Riddle this", "r1", "challenge", waiting=True)
    stored = file(
        thought(1, "one entry", "9", "open", asked, prefix="Here too "),
        thought(2, "one entry", "9", "open", riddles("Which entry?")),
    )

    def placed(*blocks):
        return [(one["here"], one["lines"]) for one in thoughts.shown(stored, list(blocks))]

    first = anchor.Block("7", "One entry serves every user.")
    second = anchor.Block("11", "Here too one entry is enough.")
    # Two lines went in above both, so each is as near line 9 now: the text before tells which was called on.
    assert placed(first, second) == [(True, "11"), (True, "7")]
    # That text was edited, or its paragraph is gone: the thought is where it would be with no such text.
    assert placed(first, anchor.Block("11", "And here one entry is enough.")) == [(True, "7"), (True, "7")]
    assert placed(first) == [(True, "7"), (True, "7")]
    assert placed(anchor.Block("7", "Nothing of the kind.")) == [(False, "9"), (False, "9")]
    # While the note is as it was, the lines place both, and a page is sent the text with the thought that has it.
    shown = thoughts.shown(stored, [anchor.Block("5", first.text), anchor.Block("9", second.text)])
    assert [(one["here"], one["lines"]) for one in shown] == [(True, "9"), (True, "9")]
    assert [one.get("prefix") for one in shown] == ["Here too ", None]



def test_orphan_reconciliation_requeues():
    data = thoughts.filed(None, [
        call("challenge", "r1", "Riddle this", quote=P50.words, lines="9"),
        call("chat", "r2", "Is the plan too long?"),
    ])
    # The thread ended in error for r1 and still runs r2: the union keeps r2 waiting and un-waits r1.
    reconciled = acts.reconciled(thoughts.kept(data), {"r2"})
    assert [message.get("waiting") for message in reconciled["thoughts"][0]["messages"]] == [None]
    assert reconciled["thoughts"][1]["messages"][0]["waiting"] is True
    # Nothing answered r1, so an answer to it is taken: the request is requeued, not refused as answered.
    answered, number = thoughts.say(reconciled, {"text": "One list a word."}, None, request="r1")
    assert number == 1
    assert answered["thoughts"][0]["messages"][-1] == riddles("One list a word.", request="r1")
    # A request the thread still runs is put back to waiting when its wait was lost from the file.
    lost = copy.deepcopy(data)
    del lost["thoughts"][1]["messages"][0]["waiting"]
    assert acts.reconciled(lost, {"r1", "r2"}) == data



def test_a_late_answer_does_not_reopen_a_reconciled_thought_the_owner_closed():
    data = thoughts.filed(None, [call("chat", "r1", "Why?")])
    cleared = acts.reconciled(data, set())
    closed = thoughts.press(cleared, 1, "resolve")
    answered, number = thoughts.say(closed, {"text": "Because."}, None, request="r1")
    assert number == 1
    # The answer is kept as the record, but the owner's resolve stands: nothing sends the request again.
    assert answered["thoughts"][0]["state"] == "resolved"
    assert answered["thoughts"][0]["messages"][-1] == riddles("Because.", request="r1")


def test_declined_persists_distinct():
    declined = thoughts.none(thoughts.filed(None, [call("chat", "r1", "What is missing?")]), "r1")
    waiting = thoughts.filed(declined, [call("ask", "r2", "Why?", quote=CACHE.words)])
    # A fresh store over the same sidecars: the file read back, and reconciliation with no thread left.
    fresh = acts.reconciled(thoughts.kept(json.loads(json.dumps(waiting))), set())
    assert fresh["thoughts"][0] == declined["thoughts"][0]
    message = fresh["thoughts"][0]["messages"][0]
    assert (message.get("none"), "waiting" in message, fresh["thoughts"][0]["state"]) == (True, False, "dismissed")
    assert thoughts.shown(fresh, [])[0]["waiting"] is False
    # The waiting thought is not stranded: no thread runs it, so its wait is cleared.
    assert "waiting" not in fresh["thoughts"][1]["messages"][0]



def test_say_names_the_thoughts_it_retires():
    stored = file(*(under(number) for number in range(1, 7)))
    resolved: list[int] = []
    data, number = thoughts.say(stored, *SIXTH, resolved=resolved)
    assert (number, resolved) == (7, [1, 2])
    assert [held["state"] for held in data["thoughts"][:3]] == ["resolved", "resolved", "open"]
    # Not given, the same act answers as it did.
    assert thoughts.say(stored, *SIXTH)[0] == data



def test_a_duplicate_challenge_surfaces_the_existing_thought():
    first = thoughts.filed(None, [call("challenge", "r1", "Riddle this", quote=P50.words, lines="9")])
    again = thoughts.filed(first, [call("challenge", "r2", "Riddle this", quote=P50.words, lines="9")])
    assert len(again["thoughts"]) == 1
    assert [message["request"] for message in again["thoughts"][0]["messages"]] == ["r1", "r2"]
    # Another passage is its own thought, and so is the same one asked again after it was resolved.
    elsewhere = thoughts.filed(again, [call("challenge", "r3", "Riddle this", quote=CACHE.words)])
    assert len(elsewhere["thoughts"]) == 2
    done = file(thought(1, P50.words, "9", "resolved", riddles("Earlier.")))
    asked = thoughts.filed(done, [call("challenge", "r2", "Riddle this", quote=P50.words, lines="9")])
    assert len(asked["thoughts"]) == 2


# A second comment on a passage whose thought is already open joins that thought, not a second card:
# filing is the backstop when the page's list is stale. Each case names its kind pair.
@pytest.mark.parametrize(("first", "second"),
                         [("ask", "ask"), ("ask", "challenge"), ("challenge", "ask")],
                         ids=["ask after ask", "challenge after ask", "ask after owner challenge"])
def test_a_second_comment_joins_the_open_thought_on_its_passage(first, second):
    opened = thoughts.filed(None, [call(first, "r1", "First.", quote=P50.words, lines="9")])
    joined = thoughts.filed(opened, [call(second, "r2", "Second.", quote=P50.words, lines="9")])
    assert len(joined["thoughts"]) == 1
    assert [message["request"] for message in joined["thoughts"][0]["messages"]] == ["r1", "r2"]


def test_an_ask_after_riddle_spoke_joins_that_open_thought_on_its_passage():
    # Riddle's own open thought on the passage takes the owner's comment the same way.
    said, _ = thoughts.say(None, {"text": "What did p99 do?", "quote": P50.words}, P50)
    joined = thoughts.filed(said, [call("ask", "r2", "And p99?", quote=P50.words, lines="9")])
    assert len(joined["thoughts"]) == 1
    assert [message["text"] for message in joined["thoughts"][0]["messages"]] == ["What did p99 do?", "And p99?"]


def test_a_draw_after_an_ask_opens_its_own_thought_on_the_passage():
    asked = thoughts.filed(None, [call("ask", "r1", "Why?", quote=P50.words, lines="9")])
    drawn = thoughts.filed(asked, [call("draw", "r2", "Draw it", quote=P50.words, lines="9")])
    assert len(drawn["thoughts"]) == 2


def test_an_ask_on_a_resolved_passage_opens_a_new_thought():
    done = file(thought(1, P50.words, "9", "resolved", riddles("Earlier.")))
    fresh = thoughts.filed(done, [call("ask", "r2", "And p99?", quote=P50.words, lines="9")])
    assert len(fresh["thoughts"]) == 2


@pytest.mark.parametrize(("first", "second", "held"),
                         [("ask", "ask", 2), ("ask", "challenge", 2), ("challenge", "ask", 2), ("challenge", "challenge", 1)],
                         ids=["one turn: ask then ask", "one turn: ask then challenge",
                              "one turn: challenge then ask", "one turn: a duplicate challenge joins"])
def test_calls_of_one_turn_on_one_passage(first, second, held):
    # Calls of the turn itself file separately, as queued drafts do - except a duplicate challenge.
    both = thoughts.filed(None, [
        call(first, "r1", "First.", quote=P50.words, lines="9"),
        call(second, "r2", "Second.", quote=P50.words, lines="9"),
    ])
    assert len(both["thoughts"]) == held


@pytest.mark.parametrize(("first_prefix", "second_prefix", "held"),
                         [("In the beta, ", "In the beta, ", 1), ("In the beta, ", "In the beta,", 2),
                          ("In the beta, ", None, 2)],
                         ids=["the same prefix joins", "a prefix missing its comma splits",
                              "a prefix against none splits"])
def test_a_second_ask_matches_the_prefix_of_its_passage_exactly(first_prefix, second_prefix, held):
    # Current behavior pin: the passage is the exact quote and prefix together. Whether matching
    # should normalize the prefix or join present with absent is the owner's to decide; this pins it until then.
    first = thoughts.filed(None, [call("ask", "r1", "Why?", quote=P50.words, lines="9", prefix=first_prefix)])
    again = thoughts.filed(first, [call("ask", "r2", "And p99?", quote=P50.words, lines="9", prefix=second_prefix)])
    assert len(again["thoughts"]) == held

