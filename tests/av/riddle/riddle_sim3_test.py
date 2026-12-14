"""Whole conversations on a riddle note in one process (sim_support.py), where the owner and the note do not
stand still between a turn and its answer: riddle speaks first and the thought is talked through, the cap of
open thoughts, a press or an edit of the note while a call waits, a note that is no riddle note or stops being
one, and what each page is told. riddle_sim_test.py has each call answered by its policy. The first render of
a note starts cmark-gfm, so these are not pure."""

import hashlib
import shutil

import pytest
from riddle_acts_support import mine, thought
from sim_support2 import ARABIC, BINARY, CACHE, COSTS, INDEX, NOTE, P50, SAFE, called, said, shows

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
pytest_plugins = ("sim_support",)  # the fixtures: a note with its page, its owner, a bound session and its agent

NOT_THERE = "launch.md: the quote is not in the note: copy the words from the note"
NO_KEY = "is not a riddle note: its front matter has no riddle: key"


def refusal(said: str) -> dict[str, object]:
    return {"ok": False, "kind": "invalid", "said": said}


def test_riddle_speaks_first_and_the_thought_is_talked_through_resolved_and_reopened(world):
    owner, agent = world.owner, world.agent
    agent.policy["reply"] = "resolve-after"

    first = agent.speaks(BINARY.quote)

    opened = thought(1, BINARY.quote, "10", "open", said("riddle 1: on its own"))
    assert agent.sent[0].body == {
        "path": str(world.note), "act": "say", "answer": {"text": "riddle 1: on its own", "quote": BINARY.quote},
    }  # fmt: skip
    assert first == {"ok": True, "thoughts": shows(opened), "rev": owner.now()["rev"], "thought": 1}
    assert world.stored() == [opened]
    # It answers no request: none is filed, and the session is sent nothing.
    assert world.statuses() == {} and world.deliveries == []
    assert world.heard() == [owner.now()]

    # The owner answers the thought. riddle replies in it, and resolves it once the reply is stored.
    reply = owner.call("reply", "Sorted only?", 1)
    owner.turn(reply)
    assert world.stored()[0]["messages"][1:] == [mine("Sorted only?", reply["id"], "reply", waiting=True)]
    replied, resolved = agent.works()
    talk = [said("riddle 1: on its own"), mine("Sorted only?", reply["id"], "reply"), said("riddle 2: reply", reply["id"])]
    assert [sent.body["act"] for sent in agent.sent[1:]] == ["reply", "resolve"]
    assert agent.sent[2].body == {"path": str(world.note), "act": "resolve", "thought": 1}
    assert replied["thoughts"] == shows(thought(1, BINARY.quote, "10", "open", *talk))
    assert resolved == {"ok": True, "thoughts": shows(thought(1, BINARY.quote, "10", "resolved", *talk)), "rev": owner.now()["rev"]}
    assert world.stored()[0]["state"] == "resolved"
    assert world.statuses() == {reply["id"]: "done"}

    # A later reply of the owner's opens the thought again. They cannot resolve it while the reply
    # waits: the press is refused, and riddle's answer opens it once more.
    later = owner.call("reply", "And unsorted?", 1)
    owner.turn(later)
    assert (world.stored()[0]["state"], owner.now()["thoughts"][0]["waiting"]) == ("open", True)
    assert owner.press(1, "resolve") == refusal(
        f"launch.md: thought 1 waits on {later['id']}: it cannot be resolved until the wait clears")
    agent.policy["reply"] = "text"
    world.sent()
    agent.works()
    talk += [mine("And unsorted?", later["id"], "reply"), said("riddle 3: reply", later["id"])]
    assert world.stored() == [thought(1, BINARY.quote, "10", "open", *talk)]
    assert world.heard() == [owner.now()]
    assert world.statuses() == {reply["id"]: "done", later["id"]: "done"}


def test_a_sixth_thought_of_riddles_resolves_the_oldest_one_the_owner_never_answered(world):
    owner, agent = world.owner, world.agent
    for passage in (P50, BINARY, INDEX, CACHE, SAFE):
        agent.speaks(passage.quote)
    agent.speaks(None)  # thought 6, on the whole note: it stands under no quote, and is no part of the five
    owner.turn(owner.call("reply", "At the middle.", 1))  # the owner answers the oldest
    agent.works()
    assert [one["state"] for one in world.stored()] == ["open"] * 6
    world.sent()

    sixth = agent.speaks(COSTS.quote)

    # Thought 1 is the oldest, and the owner answered it: the oldest they never answered is thought 2.
    assert sixth["thought"] == 7
    assert [one["state"] for one in world.stored()] == ["open", "resolved", "open", "open", "open", "open", "open"]
    assert world.stored()[1] == thought(2, BINARY.quote, "10", "resolved", said("riddle 2: on its own"))
    assert world.heard() == [{**owner.now(), "resolved": [2]}]
    # The next one resolves the next oldest.
    assert agent.speaks(ARABIC.quote)["thought"] == 8
    assert [one["id"] for one in world.stored() if one["state"] == "resolved"] == [2, 3]

    # The owner reopens one, which makes six under quotes. riddle's next thought leaves five again: the two
    # oldest the owner never answered go, and the one just said is never one of them.
    owner.press(2, "reopen")
    assert [one["id"] for one in world.stored() if one["state"] == "resolved"] == [3]
    assert agent.speaks(P50.quote)["thought"] == 9
    states = {one["id"]: one["state"] for one in world.stored()}
    assert [number for number, state in states.items() if state == "resolved"] == [2, 3, 4]
    assert [number for number, state in states.items() if state == "open"] == [1, 5, 6, 7, 8, 9]



@pytest.mark.parametrize(
    ("presses", "guarded"),
    [
        (("resolve",), ("resolve",)),
        (("resolve", "reopen"), ("resolve",)),
        (("dismiss",), ("dismiss",)),
        (("dismiss", "restore"), ("dismiss",)),
    ],
    ids=["resolve", "resolve-reopen", "dismiss", "dismiss-restore"],
)
def test_an_answer_lands_on_its_thought_whatever_the_owner_pressed_meanwhile(presses, guarded, world):
    owner, agent = world.owner, world.agent
    first, second = owner.call("challenge", "Riddle this", P50), owner.call("ask", "On any list?", BINARY)
    owner.turn(first, second)
    agent.reads()

    for act in presses:
        answer = owner.press(1, act)
        if act in guarded:
            # The call still waits: closing the thought is refused, and the refusal names the request.
            closed = "resolved" if act == "resolve" else "dismissed"
            assert answer == refusal(
                f"launch.md: thought 1 waits on {first['id']}: it cannot be {closed} until the wait clears")
        else:
            assert answer["ok"] is True

    # A press changed nothing that waits: the call still waits, in the file and on the thread.
    assert world.stored()[0] == called(1, P50, "open", mine("Riddle this", first["id"], "challenge", waiting=True))
    assert world.statuses() == {first["id"]: "waiting", second["id"]: "waiting"}
    world.sent()

    [late], [other] = agent.answers(first["id"]), agent.answers(second["id"])

    # The answer is in the thought of its request, which is open whatever the owner pressed. The other is as it was.
    assert (late["thought"], other["thought"]) == (1, 2)
    assert world.stored() == [
        called(1, P50, "open", mine("Riddle this", first["id"], "challenge"), said("riddle 1: challenge", first["id"])),
        thought(2, BINARY.quote, "10", "open", mine("On any list?", second["id"], "ask"), said("riddle 2: ask", second["id"])),
    ]
    assert world.heard()[-1] == owner.now()
    assert set(world.statuses().values()) == {"done"}



def test_an_answer_lands_on_its_thought_after_a_paragraph_went_in_above_it(world):
    owner, agent = world.owner, world.agent
    asked = owner.call("challenge", "Riddle this", P50)
    owner.turn(asked)
    rev = owner.now()["rev"]
    world.sent()
    above = NOTE.replace("\nThe new search", "\nA paragraph above it.\n\nThe new search")

    world.edits(above)

    # The page is sent the new text with the thought where its words stand now, two lines further down. The
    # thoughts file is not written for that: it keeps the lines the call was filed with.
    waits = called(1, P50, "open", mine("Riddle this", asked["id"], "challenge", waiting=True))
    [(name, event)] = world.sent()
    assert name == "doc" and "A paragraph above it." in event["html"]
    moved = [{**waits, "lines": "10", "here": True, "waiting": True}]
    assert (event["layout"], event["thoughts"], event["thoughtsRev"]) == ("riddle", moved, rev)
    assert world.stored() == [waits]

    [answer] = agent.works()

    answered = called(1, P50, "open", mine("Riddle this", asked["id"], "challenge"), said("riddle 1: challenge", asked["id"]))
    assert world.stored() == [answered]
    assert answer["thoughts"] == [{**answered, "lines": "10", "here": True, "waiting": False}]
    assert world.heard() == [owner.now()] == [{"thoughts": answer["thoughts"], "rev": answer["rev"]}]
    # A thought riddle says now is stored on the lines its words have now, and the note is as the owner saved it.
    assert agent.speaks(BINARY.quote)["thought"] == 2
    assert world.stored()[1] == thought(2, BINARY.quote, "12", "open", said("riddle 2: on its own"))
    assert world.note.read_bytes() == above.encode()



def test_an_answer_lands_on_its_thought_after_its_words_left_the_note(world):
    owner, agent = world.owner, world.agent
    asked = owner.call("challenge", "Riddle this", P50)
    owner.turn(asked)
    world.sent()

    world.edits(NOTE.replace("**faster**", "quicker"))

    [(name, event)] = world.sent()
    assert (name, [(one["here"], one["lines"]) for one in event["thoughts"]]) == ("doc", [(False, "8")])

    [answer] = agent.works()

    # The request names the thought, so the answer needs no words to stand under. It joins the thought, which
    # says its words are gone and keeps the lines they were on.
    answered = called(1, P50, "open", mine("Riddle this", asked["id"], "challenge"), said("riddle 1: challenge", asked["id"]))
    assert world.stored() == [answered]
    assert answer["thoughts"] == [{**answered, "here": False, "waiting": False}]
    assert world.heard() == [owner.now()]
    assert world.statuses() == {asked["id"]: "done"}
    # A thought of riddle's own under those words is refused: they are not in the note.
    before = world.snap()
    assert agent.speaks(P50.quote) == refusal(NOT_THERE)
    assert world.unchanged(before)
    # A call the page drafted on them before it saw the change is filed all the same, with the quote and
    # lines it came with: the turn is not lost over it. The passage's thought is still open, so the
    # comment joins it instead of opening a second card on the same words.
    stale = owner.call("ask", "Faster how?", P50)
    assert owner.turn(stale)["thoughts"] == [{
        **called(1, P50, "open", mine("Riddle this", asked["id"], "challenge"),
                 said("riddle 1: challenge", asked["id"]),
                 mine("Faster how?", stale["id"], "ask", waiting=True)), "here": False, "waiting": True,
    }]  # fmt: skip
    # With the words back, the thought stands on them again.
    world.edits(NOTE)
    assert [one["here"] for one in world.sent()[-1][1]["thoughts"]] == [True]



def test_a_note_that_is_no_riddle_note_takes_no_thought(worlds, tmp_path):
    plain = worlds("plain.md", "# Search rewrite\n\nThe new search is faster because p50 latency dropped.\n")
    owner, agent = plain.owner, plain.agent

    assert owner.turn(owner.call("challenge", "Riddle this", P50)) == refusal(f"plain.md {NO_KEY}")
    assert agent.speaks(P50.quote) == agent.speaks(None) == refusal(f"plain.md {NO_KEY}")
    assert agent.send("none", request="0" * 24) == refusal(f"plain.md {NO_KEY}")

    # Nothing is written beside the note, nothing is filed, and neither the session nor the page hears of it.
    assert [found.name for found in tmp_path.glob("*.riddle.json")] == []
    assert (plain.journal(), plain.deliveries, plain.sent()) == (b"", [], [])
    assert owner.reads() == {
        "ok": True, "layout": "plain", "thoughts": [], "rev": "", "setup": None,
        "noteRev": hashlib.sha256(plain.note.read_bytes()).hexdigest(),
    }



def test_a_note_that_loses_its_key_refuses_the_answer_and_takes_it_once_the_key_is_back(world):
    owner, agent = world.owner, world.agent
    asked = owner.call("challenge", "Riddle this", P50)
    owner.turn(asked)
    agent.reads()
    before = world.snap()
    world.sent()

    world.edits(NOTE.replace("riddle:", "notes:"))

    # The page is sent the text as a plain doc's, with no thoughts.
    [(name, event)] = world.sent()
    assert (name, sorted(event)) == ("doc", ["html", "layout"]) and event["layout"] == "plain"
    # The agent's answer is refused with its kind and its sentence, and so is a new turn of the owner's.
    assert agent.answers(asked["id"]) == [refusal(f"launch.md {NO_KEY}")]
    assert owner.turn(owner.call("chat", "Anything else?")) == refusal(f"launch.md {NO_KEY}")
    assert world.unchanged(before)
    assert world.statuses() == {asked["id"]: "waiting"} and list(agent.due) == [asked["id"]]
    assert len(world.deliveries) == 1
    # The thoughts it has are still shown, with the call that waits.
    waits = called(1, P50, "open", mine("Riddle this", asked["id"], "challenge", waiting=True))
    assert owner.reads() == {
        "ok": True, "layout": "plain", "thoughts": shows(waits), "rev": owner.now()["rev"], "setup": None,
        "noteRev": hashlib.sha256(world.note.read_bytes()).hexdigest(),
    }

    world.edits(NOTE)
    [(name, event)] = world.sent()
    assert (name, event["layout"], event["thoughts"]) == ("doc", "riddle", shows(waits))
    [answer] = agent.works()

    assert answer["thought"] == 1
    assert world.stored()[0]["messages"][1] == said("riddle 2: challenge", asked["id"])
    assert world.statuses() == {asked["id"]: "done"} and world.heard() == [owner.now()]



def test_every_thoughts_event_is_what_the_page_reads_then_and_another_notes_page_hears_nothing(world, worlds):
    owner, agent = world.owner, world.agent
    other = worlds("other.md")
    asked, chat = owner.call("challenge", "Riddle this", P50), owner.call("chat", "Anything else?")
    # Each write of the conversation, and whether the pages are told of it: a refusal and a second answer tell nobody.
    writes = [
        (lambda: owner.turn(asked, chat), True),
        (lambda: owner.retry(), True),
        (lambda: agent.works([asked["id"]]), True),
        (lambda: agent.answers(chat["id"], "none"), True),
        (lambda: agent.send("say", request=asked["id"], answer={"text": "Once more."}), False),
        (lambda: agent.speaks(BINARY.quote), True),
        (lambda: agent.speaks("words the note never had"), False),
        (lambda: owner.press(3, "dismiss"), True),
        (lambda: owner.press(9, "dismiss"), False),
        (lambda: owner.turn(owner.call("reply", "Why?", 3)), True),
        (lambda: agent.works(), True),
        (lambda: agent.send("resolve", thought=1), True),
        (lambda: agent.send("resolve", thought=9), False),
    ]

    for at, (write, told) in enumerate(writes):
        write()
        # One event a write that worked, which holds the thoughts as the page would read them right after it.
        assert world.heard() == ([owner.now()] if told else []), at

    assert [one["state"] for one in owner.now()["thoughts"]] == ["resolved", "dismissed", "open"]
    # The other note's page was open all along: it was sent no event, and nothing of its note changed.
    assert (other.sent(), other.kept(), other.journal(), other.deliveries) == ([], b"", b"", [])

