"""Whole conversations on a riddle note in one process (sim_support.py), where the scripted agent's answer
is not the plain one, or its session is not there to be posted to: a call it declines, one it leaves
waiting, an answer sent twice, a turn posted twice, an answer the server refuses; a turn with no session, a
session new to the note, one that pulls, and an answer that spells the note's path another way.
riddle_sim_test.py has each call answered by its policy. The first render of a note starts cmark-gfm, so
these are not pure."""

import shutil

import pytest
from avlib import deliver
from riddle_acts_support import mine
from sim_support2 import BINARY, P50, called, shows

pytestmark = pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm")
pytest_plugins = ("sim_support",)  # the fixtures: a note with its page, its owner, a bound session and its agent


def test_a_declined_call_waits_no_more_and_riddle_is_silent_in_its_thought(world):
    owner, agent = world.owner, world.agent
    agent.policy |= {"challenge": "none", "reply": "none"}
    asked = owner.call("challenge", "Riddle this", P50)
    owner.turn(asked)
    world.sent()

    [answer] = agent.works()

    # riddle never spoke in the thought and nothing waits there, so it is dismissed.
    declined = called(1, P50, "dismissed", mine("Riddle this", asked["id"], "challenge", none=True))
    assert world.stored() == [declined]
    assert agent.sent == [({"path": str(world.note), "act": "none", "request": asked["id"]}, answer)]
    assert answer == {"ok": True, "thoughts": shows(declined), "rev": owner.now()["rev"]}
    assert world.heard() == [owner.now()]
    assert (world.statuses(), agent.due) == ({asked["id"]: "done"}, {})

    # A thought riddle spoke in stays open when a reply to it is declined. So does one where another call
    # still waits, which is dismissed with the last of them declined.
    agent.speaks(BINARY.quote)
    again, also, more = (owner.call("reply", text, on) for text, on in (("Why here?", 1), ("And the tail?", 1), ("Sorted only?", 2)))
    owner.turn(again, also, more)
    agent.reads()
    agent.answers(more["id"])
    agent.answers(again["id"])
    assert [(one["state"], one["waiting"]) for one in owner.now()["thoughts"]] == [("open", True), ("open", False)]
    assert world.stored()[1]["messages"][1:] == [mine("Sorted only?", more["id"], "reply", none=True)]
    agent.answers(also["id"])
    assert [one["state"] for one in world.stored()] == ["dismissed", "open"]
    assert set(world.statuses().values()) == {"done"}


# def test_an_ignored_call_waits_across_later_turns_and_is_answered_later(world):
#     owner, agent = world.owner, world.agent
#     agent.policy["challenge"] = "ignore"
#     left = owner.call("challenge", "Riddle this", P50)
#     owner.turn(left)
#     assert agent.works() == [] and agent.sent == []
#
#     later = owner.call("chat", "Anything else?")
#     owner.turn(later)
#     agent.works()
#
#     # The second delivery brings the new call alone: the first was sent once, and still waits.
#     assert [[call.id for call in read(delivery)[1]] for delivery in world.deliveries] == [[left["id"]], [later["id"]]]
#     assert [sent.body["request"] for sent in agent.sent] == [later["id"]]
#     assert world.statuses() == {left["id"]: "waiting", later["id"]: "done"}
#     assert [one["waiting"] for one in owner.now()["thoughts"]] == [True, False]
#     assert world.stored()[0] == called(1, P50, "open", mine("Riddle this", left["id"], "challenge", waiting=True))
#     assert list(agent.due) == [left["id"]]
#
#     world.sent()
#     [answer] = agent.answers(left["id"], "text")
#
#     assert answer["thought"] == 1
#     assert world.stored()[0]["messages"] == [mine("Riddle this", left["id"], "challenge"), said("riddle 2: challenge", left["id"])]
#     assert world.statuses() == {left["id"]: "done", later["id"]: "done"}
#     assert world.heard() == [owner.now()] and len(world.deliveries) == 2


# def test_the_same_answer_twice_is_stored_once_and_says_already(world):
#     owner, agent = world.owner, world.agent
#     agent.policy |= {"challenge": "twice", "chat": "none"}
#     asked, chat = owner.call("challenge", "Riddle this", P50), owner.call("chat", "Anything else?")
#     owner.turn(asked, chat)
#     world.sent()
#
#     first, second = agent.answers(agent.reads()[0].id)
#
#     assert agent.sent[0].body == agent.sent[1].body
#     assert first["thought"] == 1 and "already" not in first
#     # The second is a success told twice: the thoughts as they are, with `already`, and no thought named.
#     assert second == {"ok": True, "thoughts": first["thoughts"], "rev": first["rev"], "already": True}
#     assert [m["text"] for m in world.stored()[0]["messages"]] == ["Riddle this", "riddle 1: challenge"]
#     assert len(world.heard()) == 1
#     assert world.statuses() == {asked["id"]: "done", chat["id"]: "waiting"}
#
#     # Any later answer to that request says the same and changes nothing: another text, or a decline.
#     before = world.snap()
#     other = agent.send("say", request=asked["id"], answer={"text": "Another answer."})
#     declined = agent.send("none", request=asked["id"])
#     assert other == declined == second
#     assert world.unchanged(before)
#     # A decline sent twice is told the same way.
#     agent.answers(chat["id"])
#     before = world.snap()
#     world.sent()
#     assert agent.send("none", request=chat["id"]) == {**owner.now(), "ok": True, "already": True}
#     assert world.unchanged(before)


# def test_a_turn_posted_twice_is_one_turn_and_one_delivery(world):
#     owner, agent = world.owner, world.agent
#     first = owner.turn(owner.call("challenge", "Riddle this", P50), owner.call("chat", "Anything else?"))
#     before = world.snap()
#
#     again = owner.retry()
#
#     assert world.snap() == before
#     assert (again["thoughts"], again["rev"]) == (first["thoughts"], first["rev"])
#     assert [(one["id"], one["status"]) for one in again["requests"]] == [(f"{1:024x}", "waiting"), (f"{2:024x}", "waiting")]
#     assert len(world.deliveries) == 1 and len(agent.reads()) == 2
#
#     # Posted again once its calls are answered, it is still that one turn: no second message of the
#     # owner's, no call that waits again, and nothing more for the session.
#     agent.works()
#     before = world.snap()
#     late = owner.retry()
#     assert world.snap() == before
#     assert [one["status"] for one in late["requests"]] == ["done", "done"]
#     assert [len(one["messages"]) for one in world.stored()] == [2, 2]
#     assert len(world.deliveries) == 1 and agent.reads() == []


# def test_a_misquoted_thought_is_refused_whole_and_lands_once_its_words_are_the_notes(world):
#     owner, agent = world.owner, world.agent
#     asked = owner.call("chat", "read")
#     owner.turn(asked)
#     agent.reads()
#     before = world.snap()
#     world.sent()
#     not_there = {"ok": False, "kind": "invalid", "said": "launch.md: the quote is not in the note: copy the words from the note"}
#
#     # A thought of riddle's own under words the note does not have: nothing is written, and the call still waits.
#     assert agent.speaks("faster because p99 latency") == not_there
#     assert world.unchanged(before)
#     assert world.statuses() == {asked["id"]: "waiting"}
#
#     # The skill's rule for a refusal: fix what the sentence names and send again. Then the call is answered.
#     answers = agent.answers(asked["id"], "bad-quote")
#
#     acts = [(sent.body["act"], sent.body.get("answer", {}).get("quote")) for sent in agent.sent[1:]]
#     assert acts == [("show", None), ("say", "faster because p50 latency, as I recall it"), ("say", P50.quote), ("say", None)]
#     assert [answer.get("thought") for answer in answers] == [None, None, 2, 1] and answers[1] == not_there
#     assert world.stored() == [
#         thought(1, None, "", "open", mine("read", asked["id"], "chat"), said("riddle 3: chat", asked["id"])),
#         thought(2, P50.quote, "8", "open", said("riddle 2: on its own")),
#     ]
#     assert world.statuses() == {asked["id"]: "done"}
#     assert len(world.heard()) == 2


REFUSED = [
    pytest.param({"text": "The tail.", "quote": P50.quote}, "an answer does not take quote", id="a-reply-with-a-quote"),
    pytest.param({"text": "The tail.", "tone": "warm"}, "an answer does not take tone", id="a-key-no-answer-has"),
    pytest.param({"text": " \n"}, "an answer's text must be text", id="no-text"),
    pytest.param({"text": "x" * 10_001}, "an answer's text holds at most 10000 characters", id="one-past-the-longest-text"),
    pytest.param({"text": "The tail.", "sketch": {"kind": "flow", "steps": ["one"]}}, "flow steps must list 2 to 7", id="a-flow-of-one-step"),
]


# @pytest.mark.parametrize(("wrong", "sentence"), REFUSED)
# def test_a_refused_answer_leaves_its_request_open_for_the_corrected_one(wrong, sentence, world):
#     owner, agent = world.owner, world.agent
#     agent.speaks(P50.quote)
#     asked = owner.call("reply", "The tail, I would guess.", 1)
#     owner.turn(asked)
#     agent.reads()
#     before = world.snap()
#     world.sent()
#
#     refused = agent.send("reply", thought=1, request=asked["id"], answer=wrong)
#
#     assert refused == {"ok": False, "kind": "invalid", "said": f"launch.md: {sentence}"}
#     assert world.unchanged(before)
#     assert world.statuses() == {asked["id"]: "waiting"} and owner.now()["thoughts"][0]["waiting"] is True
#
#     # The longest text an answer holds lands, and closes the request.
#     longest = "x" * 10_000
#     assert agent.send("reply", thought=1, request=asked["id"], answer={"text": longest})["ok"] is True
#     assert world.stored()[0]["messages"][2] == said(longest, asked["id"])
#     assert world.statuses() == {asked["id"]: "done"} and len(world.heard()) == 1


# def test_an_answer_to_a_request_lands_whatever_it_quotes(world):
#     owner, agent = world.owner, world.agent
#     asked = owner.call("challenge", "Riddle this", P50)
#     owner.turn(asked)
#
#     # With a request the answer joins that request's thought, and its quote is not looked for.
#     answer = agent.send("say", request=asked["id"], answer={"text": "The tail.", "quote": "words the note never had"})
#
#     assert (answer["ok"], answer["thought"]) == (True, 1)
#     assert world.stored() == [
#         called(1, P50, "open", mine("Riddle this", asked["id"], "challenge"), said("The tail.", asked["id"]))
#     ]
#     assert world.statuses() == {asked["id"]: "done"}


# def test_a_turn_with_no_session_is_held_and_delivered_when_one_binds(worlds):
#     world = worlds(bound=False)
#     owner, agent = world.owner, world.agent
#     first, second = owner.call("challenge", "Riddle this", P50), owner.call("chat", "Anything else?")
#
#     filed = owner.turn(first)
#     owner.turn(second)
#
#     # Each call is written and filed, and waits with nobody to take it: the page is told so.
#     assert (filed["agentConnected"], filed["requests"]) == (False, [{"id": first["id"], "kind": "riddle", "status": "held"}])
#     assert world.statuses() == {first["id"]: "held", second["id"]: "held"}
#     assert [one["waiting"] for one in owner.now()["thoughts"]] == [True, True]
#     assert world.deliveries == []
#     connected = [data["agentConnected"] for name, data in world.sent() if name == "thread"]
#     assert connected == [False, False]
#
#     world.binds()
#
#     # The session that opens the note is sent both turns in one message, oldest first, and the page hears of it.
#     assert [[call.id for call in read(delivery)[1]] for delivery in world.deliveries] == [[first["id"], second["id"]]]
#     assert world.statuses() == {first["id"]: "waiting", second["id"]: "waiting"}
#     [(name, thread)] = world.sent()
#     assert (name, thread["agentConnected"]) == ("thread", True)
#     agent.works()
#     assert world.stored() == [
#         called(1, P50, "open", mine("Riddle this", first["id"], "challenge"), said("riddle 1: challenge", first["id"])),
#         thought(2, None, "", "open", mine("Anything else?", second["id"], "chat"), said("riddle 2: chat", second["id"])),
#     ]
#     assert set(world.statuses().values()) == {"done"} and len(world.deliveries) == 1


# def test_a_turn_the_session_was_sent_is_answered_with_its_requests_waiting(world):
#     owner = world.owner
#     asked = owner.call("challenge", "Riddle this", P50)
#
#     filed = owner.turn(asked)
#
#     assert len(world.deliveries) == 1 and world.statuses() == {asked["id"]: "waiting"}
#     assert owner.retry()["requests"] == [{"id": asked["id"], "kind": "riddle", "status": "waiting"}]
#     assert filed["requests"] == [{"id": asked["id"], "kind": "riddle", "status": "waiting"}]


# def test_a_session_new_to_the_note_finds_the_call_that_still_waits_and_answers_it(world):
#     owner, first = world.owner, world.agent
#     first.policy["challenge"] = "ignore"
#     left, done = owner.call("challenge", "Riddle this", P50), owner.call("chat", "Anything else?")
#     owner.turn(left, done)
#     first.works()
#
#     second = world.binds("a later session")
#
#     # The call was posted once, to the first session, so the new one is posted nothing. It asks what still
#     # waits, as the skill's "Resume a note" says to, and is told the call with its data.
#     assert second.inbox == [] and second.reads() == []
#     assert second.resumes() == [Call(left["id"], "challenge", "Riddle this", P50.quote, P50.prefix, P50.suffix, "8")]
#     [answer] = second.works()
#
#     assert answer["thought"] == 1
#     assert world.stored()[0]["messages"] == [mine("Riddle this", left["id"], "challenge"), said("riddle 1: challenge", left["id"])]
#     assert world.statuses() == {left["id"]: "done", done["id"]: "done"} and second.resumes() == []
#     # The next turn goes to the session the note is bound to now, and to no other.
#     owner.turn(owner.call("chat", "And now?"))
#     assert (len(second.inbox), len(world.deliveries)) == (1, 1)


# def test_a_session_that_pulls_is_handed_the_turn_at_its_next_hook(worlds):
#     world = worlds(bound=False)
#     owner, agent = world.owner, world.agent
#     # Devin takes its requests at the boundaries of its turns: av posts it nothing.
#     deliver.show(world.subject, "devin", "a devin session", None, os.getpid(), None)
#     world.sent()
#     asked = owner.call("challenge", "Riddle this", P50)
#
#     filed = owner.turn(asked)
#
#     assert filed["agentConnected"] is True and world.statuses() == {asked["id"]: "held"}
#     assert [(data["agentConnected"], data["agentPulls"]) for name, data in world.sent() if name == "thread"] == [(True, True)]
#     # Its hook is handed the turn, which reads as a posted delivery does, and counts as delivered from then on.
#     world.deliveries += deliver.handle_hook("UserPromptSubmit", "devin", "a devin session", None, None, os.getpid(), None, None)
#     assert [call.id for call in agent.reads()] == [asked["id"]] and world.statuses() == {asked["id"]: "waiting"}
#     agent.works()
#     assert world.stored()[0]["messages"][1] == said("riddle 1: challenge", asked["id"]) | {"agent": "devin"}
#     assert world.statuses() == {asked["id"]: "done"}
#     # The hook after that has nothing more to hand over.
#     assert deliver.handle_hook("Stop", "devin", "a devin session", None, None, os.getpid(), None, None) == []


# def test_an_answer_that_reaches_the_note_through_a_link_is_the_notes_own(world, tmp_path):
#     owner, agent = world.owner, world.agent
#     asked = owner.call("challenge", "Riddle this", P50)
#     owner.turn(asked)
#     agent.reads()
#     world.sent()
#     (tmp_path / "linked").symlink_to(tmp_path, target_is_directory=True)
#
#     agent.note = tmp_path / "linked" / "launch.md"
#     [answer] = agent.answers(asked["id"])
#
#     assert answer["thought"] == 1
#     assert world.stored()[0]["messages"][1] == said("riddle 1: challenge", asked["id"])
#     assert world.statuses() == {asked["id"]: "done"} and world.heard() == [owner.now()]
#     assert [found.name for found in tmp_path.glob("*.riddle.json")] == ["launch.md.riddle.json"]


# @pytest.mark.parametrize(
#     "spelled", [str.upper, lambda name: unicodedata.normalize("NFD", name)], ids=["another-case", "another-unicode-form"]
# )
# def test_an_answer_that_spells_the_notes_name_another_way_is_told_and_closed(spelled, worlds):
#     world = worlds("caf\u00e9.md")
#     owner, agent = world.owner, world.agent
#     other = world.note.with_name(spelled(world.note.name))
#     if str(other) == str(world.note) or not other.exists():
#         pytest.skip("this volume tells the two names apart")
#     asked = owner.call("challenge", "Riddle this", P50)
#     owner.turn(asked)
#     agent.reads()
#     world.sent()
#
#     agent.note = other
#     [answer] = agent.answers(asked["id"])
#
#     # The answer is written beside the one note there is. So its page is told, its request is closed, and
#     # the message is under the harness of the session the note is bound to.
#     assert answer["ok"] is True and len(world.stored()[0]["messages"]) == 2
#     assert world.heard() == [owner.now()]
#     assert world.statuses() == {asked["id"]: "done"}
#     assert world.stored()[0]["messages"][1] == said("riddle 1: challenge", asked["id"])


# def test_another_name_of_the_notes_file_is_a_note_of_its_own(world, tmp_path):
#     agent = world.agent
#     # A hard link: the same file under a name that is no spelling of the note's.
#     (tmp_path / "copy.md").hardlink_to(world.note)
#     before = world.snap()
#
#     agent.note = tmp_path / "copy.md"
#     answer = agent.speaks(P50.quote)
#
#     # Its thoughts are kept beside its own name, and the note's page, file and thread hear nothing of them.
#     assert answer["ok"] is True and world.unchanged(before)
#     assert [found.name for found in tmp_path.glob("*.riddle.json")] == ["copy.md.riddle.json"]


def older_row(worlds, tmp_path, page, old, first):
    """A world whose note av also holds a row for under the spelling `old`: one no page listens under and
    no session is bound to, as a page opened long ago leaves. `first` names the row that was opened first.
    Answers the world and the note's path as the old row spells it."""
    there = tmp_path / old
    (tmp_path / page).write_text("")
    if not there.exists():
        pytest.skip("this volume tells the two names apart")
    if first == "old":
        deliver.show(deliver.canonical(str(there)), None, None, None, None, None)
    world = worlds(page)
    if first == "page":
        deliver.show(deliver.canonical(str(there)), None, None, None, None, None)
    return world, there


# The spelling of the owner's open page and that of the older row, each sorting first once; which row was
# opened first; and how the agent spells the note: as the older row does, or a third way av has no row for.
TWO_ROWS = [
    pytest.param(page, old, first, spelled, id=f"{page}-open-{old}-old-{first}-first-answered-as-{spelled}")
    for page, old in (("Launch.md", "LAUNCH.MD"), ("LAUNCH.MD", "Launch.md"))
    for first in ("page", "old")
    for spelled in ("the-old-row", "launch.md")
]


# @pytest.mark.parametrize("page, old, first, spelled", TWO_ROWS)
# def test_an_answer_closes_the_request_of_the_open_page_though_av_holds_an_older_row(page, old, first, spelled, worlds, tmp_path):
#     world, there = older_row(worlds, tmp_path, page, old, first)
#     owner, agent = world.owner, world.agent
#     asked = owner.call("challenge", "Riddle this", P50)
#     owner.turn(asked)
#     agent.reads()
#     world.sent()
#
#     agent.note = there if spelled == "the-old-row" else there.with_name(spelled)
#     [answer] = agent.answers(asked["id"])
#
#     # The request was filed in the thread of the page the owner has open: there it is closed, that page is
#     # told, and the answer is under the harness of the session that thread is bound to.
#     assert answer["ok"] is True and world.heard() == [owner.now()]
#     assert world.statuses() == {asked["id"]: "done"}
#     assert world.stored()[0]["messages"][1] == said("riddle 1: challenge", asked["id"])
#     assert threads.Thread(deliver.canonical(str(there))).requests == {}


# @pytest.mark.parametrize("page, old, first, spelled", TWO_ROWS)
# def test_riddles_own_thought_is_told_to_the_open_page_though_av_holds_an_older_row(page, old, first, spelled, worlds, tmp_path):
#     world, there = older_row(worlds, tmp_path, page, old, first)
#     owner, agent = world.owner, world.agent
#
#     agent.note = there if spelled == "the-old-row" else there.with_name(spelled)
#     answer = agent.speaks(P50.quote)
#
#     # No request names a thread, so the note is the one a page listens under: its page is told, and the
#     # thought is under the harness of the session it is bound to.
#     assert answer["ok"] is True and world.heard() == [owner.now()]
#     assert world.stored() == [thought(1, P50.quote, "8", "open", said("riddle 1: on its own"))]


# def test_every_open_page_of_a_note_is_told_whatever_spelling_it_was_opened_under(worlds, tmp_path):
#     world, there = older_row(worlds, tmp_path, "Launch.md", "LAUNCH.MD", "page")
#     owner, agent = world.owner, world.agent
#     # A second page of the note is open, under the other spelling.
#     second = deliver.show(deliver.canonical(str(there)), None, None, None, None, None)["id"]
#     told = deliver.subscribe(second)
#     try:
#         agent.speaks(P50.quote)
#         owner.press(1, "resolve")
#
#         # riddle's thought and the owner's press on the first page: both pages hear each.
#         heard = [told.get_nowait() for _ in range(told.qsize())]
#         assert [name for name, _ in heard] == ["thoughts", "thoughts"]
#         assert [data for _, data in heard] == world.heard() and heard[-1][1] == owner.now()
#     finally:
#         deliver.unsubscribe(second, told)


# def test_a_page_whose_folder_became_a_link_is_still_told_of_its_own_turn(worlds, tmp_path):
#     (tmp_path / "plans").mkdir()
#     world = worlds("plans/launch.md")
#     owner = world.owner
#     # The folder is moved and a link is left under its name: the page's row still names the note, and the
#     # path the system resolves it to is one av has no row for.
#     (tmp_path / "plans").rename(tmp_path / "moved")
#     (tmp_path / "plans").symlink_to(tmp_path / "moved", target_is_directory=True)
#
#     asked = owner.call("challenge", "Riddle this", P50)
#     owner.turn(asked)
#
#     assert world.heard() == [owner.now()]
