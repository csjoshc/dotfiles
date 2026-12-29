"""Whole journeys of a riddle note's owner in a real Chrome against a real server, each from the owner's
first move to the last thing they see: a first message, each of the three calls, a conversation, a turn of
several drafts, a thought riddle says unasked, a bound agent session, and the note edited under a
conversation. Each asserts the page, the thoughts file and the note's thread or what the session was sent."""

import journey_support as owner
import pytest
from browser_support import wait_for
from journey_support import BINARY, INDEX, LONG_NOTE, NO_THOUGHTS, ON_A_PASSAGE, P50, WAITING, WORDS_GONE, held
from riddle_browser_support import AGENT_BROWSER, NOTE

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

CHART = {
    "kind": "chart", "type": "bar", "unit": "ms", "title": "p50 latency",
    "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}],
}
STEPS = ("Each word has a list of notes.", "The two lists are read side by side.", "A note on both lists is an answer.")
MARGIN_TEXT = 'document.querySelector("#rd-margin").innerText'


# The smoke set: one first journey here, the stream drop that follows a restart, and one narrow window.
@pytest.mark.riddle_smoke
def test_a_first_message_on_a_new_note_waits_as_a_card_and_is_answered_there(riddle):
    first, answer = "Is this ready to send to the team?", "Not yet: the second paragraph is wrong."
    owner.start(riddle)
    # A new note: the margin's one line says so, the setup's values stand on top, and no thoughts file is there.
    assert riddle.js('document.querySelector("#rd-margin .rd-head").innerText.trim()') == NO_THOUGHTS
    values = '[...document.querySelectorAll("#rd-setup .rd-setup-value")].map((value) => [...value.children].map((part) => part.textContent))'
    assert riddle.js(values) == [["Goal", "Decide by Friday whether to ship the new search"], ["Persona", "engineer"], ["Speaks up", "when it matters"]]
    assert owner.answers(riddle) == "Answers: no agent has this note open"
    assert owner.about(riddle) == "On: the whole note" and owner.cards(riddle) == [] and not riddle.kept.exists()

    owner.write(riddle, first)
    owner.send(riddle, 1)
    [waiting] = owner.cards(riddle)
    assert (waiting["about"], waiting["states"], waiting["lines"]) == ("About the whole note", [WAITING], [f"You: {first}"])
    assert waiting["buttons"] == ["Reply", "Resolve", "Dismiss"], "a thought on the whole note has no passage to show"
    assert NO_THOUGHTS not in riddle.js(MARGIN_TEXT)
    assert owner.bar_status(riddle) == held(1) and owner.typed(riddle) == ""
    assert owner.said(riddle) == [(None, "you", first, "chat", True)]
    assert owner.thread(riddle) == [(first, "chat", "held")]

    answered = riddle.say({"text": answer}, owner.request_of(riddle, first))
    shown = owner.card_says(riddle, answered["thought"], f"riddle: {answer}")
    # A cell shows its last message: the whole conversation is in the pane it opens.
    assert (shown["lines"], shown["states"]) == ([f"riddle: {answer}"], [])
    assert riddle.js("window.neverReloaded") is True
    assert owner.said(riddle) == [(None, "you", first, "chat", False), (None, "riddle", answer, None, False)]
    assert owner.thread(riddle) == [(first, "chat", "done")]


def test_riddle_this_on_a_passage_goes_with_no_word_typed_and_is_answered_in_words(riddle):
    answer = "Faster at the middle says nothing of the slowest queries."
    owner.start(riddle)
    owner.drag_over(riddle, P50)
    owner.call(riddle, "Riddle this")
    assert owner.drafts(riddle) == [f"Riddle this On: “{P50}”"]
    assert riddle.js('!document.querySelector("#rd-menu [role=toolbar]") && getSelection().isCollapsed') is True
    assert owner.cards(riddle) == [] and not riddle.kept.exists(), "a draft is not filed before Send"

    owner.send(riddle, 1)
    [waiting] = owner.cards(riddle)
    assert (waiting["about"], waiting["states"], waiting["lines"]) == (f"About “{P50}”", [WAITING], ["You: Riddle this"])
    assert waiting["buttons"] == ON_A_PASSAGE and owner.drafts(riddle) == []
    assert owner.said(riddle) == [(P50, "you", "Riddle this", "challenge", True)]
    assert riddle.stored()["thoughts"][0]["lines"] == "10"
    assert owner.thread(riddle) == [("Riddle this", "challenge", "held")]

    riddle.say({"text": answer}, owner.request_of(riddle, "Riddle this"))
    shown = owner.card_says(riddle, waiting["id"], f"riddle: {answer}")
    assert (shown["lines"], shown["states"]) == ([f"riddle: {answer}"], [])
    assert owner.marked(riddle, waiting["id"], P50)
    assert owner.said(riddle) == [(P50, "you", "Riddle this", "challenge", False), (P50, "riddle", answer, None, False)]
    assert owner.thread(riddle) == [("Riddle this", "challenge", "done")]



def test_a_question_asked_on_a_passage_is_answered_with_words_and_a_chart(riddle):
    question, answer = "Was that measured under production load?", "No, on the beta's traffic."
    owner.start(riddle)
    owner.drag_over(riddle, P50)
    owner.call(riddle, "Ask")
    assert owner.about(riddle) == f"On: “{P50}”" and owner.drafts(riddle) == []
    riddle.page("keyboard", "type", question)
    owner.send(riddle, 1)
    [waiting] = owner.cards(riddle)
    assert (waiting["about"], waiting["states"], waiting["lines"]) == (f"About “{P50}”", [WAITING], [f"You: {question}"])
    assert owner.about(riddle) == "On: the whole note" and owner.typed(riddle) == ""
    assert owner.said(riddle) == [(P50, "you", question, "ask", True)]

    riddle.say({"text": answer, "sketch": CHART}, owner.request_of(riddle, question))
    shown = owner.card_says(riddle, waiting["id"], f"riddle: {answer}")
    assert (shown["lines"], shown["states"]) == ([f"riddle: {answer}"], [])
    owner.open_thread(riddle, waiting["id"])
    # The chart is a picture named by its title, and every label and amount of it is on the page as text.
    chart = riddle.js(
        '(() => { const sketch = document.querySelector("#rd-thread-pane .rd-sketch"); return ['
        'sketch.querySelector("figcaption").textContent, sketch.querySelector("svg[role=img]").getAttribute("aria-label"), '
        '[...sketch.querySelectorAll("table tr")].map((row) => [...row.cells].map((cell) => cell.textContent))] })()'
    )
    assert chart == ["p50 latency", "Bar chart: p50 latency", [["before", "180 ms"], ["after", "120 ms"]]]
    assert riddle.stored()["thoughts"][0]["messages"][1]["sketch"] == CHART
    assert owner.thread(riddle) == [(question, "ask", "done")]



def test_a_drawing_asked_for_in_words_is_walked_with_next_and_back_to_both_ends(riddle):
    wish = "Show the two lists side by side."
    riddle.page("set", "media", "light")
    owner.start(riddle)
    # The owner says what to draw, then points at the words: Draw takes what the field holds.
    owner.write(riddle, wish)
    owner.drag_over(riddle, INDEX)
    owner.call(riddle, "Draw")
    assert owner.drafts(riddle) == [f"Draw {wish}"] and owner.typed(riddle) == ""
    owner.send(riddle, 1)
    assert owner.said(riddle) == [(INDEX, "you", wish, "draw", True)]

    sketch = {"kind": "drawing", "svg": owner.drawing(*STEPS)}
    one = riddle.say({"text": "In three steps.", "sketch": sketch}, owner.request_of(riddle, wish))["thought"]
    owner.card_says(riddle, one, "riddle: In three steps.")
    owner.open_thread(riddle, one)
    walked = (
        '(() => { const pane = document.querySelector("#rd-thread-pane"); return [pane.querySelector(".rd-step").textContent, '
        'pane.querySelector("figcaption").textContent, pane.querySelector("img").alt, '
        '...[...pane.querySelectorAll(".rd-steps button")].map((button) => button.disabled)] })()'
    )
    seen = []
    for label, step in [(None, 1), ("Next", 2), ("Next", 3), ("Back", 2), ("Back", 1)]:
        if label:
            owner.press(riddle, label)
        owner.image_shown(riddle, one, f"{step}.light.svg")
        seen.append(riddle.js(walked))
    ends = {1: [True, False], 2: [False, False], 3: [False, True]}  # Back and Next, each disabled at its end
    assert seen == [[f"Step {step} of 3", STEPS[step - 1], STEPS[step - 1], *ends[step]] for step in (1, 2, 3, 2, 1)]
    # The drawing reached the page as images: nothing of riddle's SVG is in the card, and the file keeps it.
    assert riddle.js('document.querySelectorAll("#rd-thread-pane svg, #rd-thread-pane script").length') == 0
    kept = riddle.stored()["thoughts"][0]["messages"][1]["sketch"]
    assert kept["kind"] == "drawing" and all(f'data-caption="{caption}"' in kept["svg"] for caption in STEPS)
    assert owner.thread(riddle) == [(wish, "draw", "done")]



def test_a_conversation_in_one_thought_keeps_its_order_and_a_new_reply_opens_it_after_resolve(riddle):
    asked, told, again, more, last = "On any list?", "Only on a sorted one.", "And if I sort first?", "Then it works.", "At what cost?"
    owner.start(riddle)
    owner.ask(riddle, BINARY, asked)
    owner.send(riddle, 1)
    one = riddle.say({"text": told}, owner.request_of(riddle, asked))["thought"]
    owner.card_says(riddle, one, f"riddle: {told}")

    # Reply composes in the thread pane on that thought, and what is sent joins it.
    owner.press(riddle, "Reply")
    riddle.wait('document.activeElement.id === "rd-pane-field"', "the keyboard in the pane's field")
    assert riddle.js('document.querySelector("#rd-thread-pane").dataset.thought') == str(one)
    owner.reply_in_pane(riddle, again)
    shown = owner.card_says(riddle, one, f"You: {again}")
    assert (shown["lines"], shown["states"]) == ([f"You: {again}"], [WAITING])
    riddle.reply(one, {"text": more}, owner.request_of(riddle, again))
    shown = owner.card_says(riddle, one, f"riddle: {more}")
    assert shown["lines"] == [f"riddle: {more}"]
    assert shown["states"] == [] and len(owner.cards(riddle)) == 1, "one conversation is one card"
    spoken = [(BINARY, "you", asked, "ask", False), (BINARY, "riddle", told, None, False), (BINARY, "you", again, "reply", False), (BINARY, "riddle", more, None, False)]
    assert owner.said(riddle) == spoken
    assert owner.thread(riddle) == [(asked, "ask", "done"), (again, "reply", "done")]

    # Resolve keeps the cell, says so, and takes the mark off its passage. The pane is open, so its
    # own Resolve is pressed (the cell stands behind it).
    owner.press(riddle, "Resolve", within="#rd-thread-pane")
    wait_for(lambda: "Resolved" in owner.card(riddle, one)["states"], "the card to say it is resolved")
    folded = owner.card(riddle, one)
    assert (folded["states"], folded["buttons"]) == (["Resolved"], ["show", "Reply", "Reopen", "Dismiss"])
    assert owner.state(riddle, one) == "resolved" and not owner.marked(riddle, one, BINARY)

    # A new reply reopens it: the pane's composer is still there, and Send adds to it.
    riddle.page("click", "#rd-pane-field")
    owner.reply_in_pane(riddle, last)
    shown = owner.card_says(riddle, one, f"You: {last}")
    assert (shown["states"], shown["buttons"], len(shown["lines"])) == ([WAITING], ON_A_PASSAGE, 1)
    assert owner.state(riddle, one) == "open" and owner.marked(riddle, one, BINARY)
    assert owner.said(riddle) == [*spoken, (BINARY, "you", last, "reply", True)]
    assert riddle.js("window.neverReloaded") is True



def test_three_drafts_go_as_one_turn_and_wait_in_the_order_of_their_passages_until_each_is_answered(riddle):
    chat, answer = "Is the title right?", "The middle says nothing of the slowest queries."
    owner.start(riddle)
    # Drafted against the note's order: the later passage first, then the earlier one, then a message on the note.
    owner.drag_over(riddle, INDEX)
    owner.call(riddle, "Draw")
    owner.drag_over(riddle, P50)
    owner.call(riddle, "Riddle this")
    owner.write(riddle, chat)
    owner.add(riddle)
    assert owner.drafts(riddle) == [f"Draw On: “{INDEX}”", f"Riddle this On: “{P50}”", f"Chat {chat}"]
    assert owner.cards(riddle) == [] and not riddle.kept.exists()

    owner.send(riddle, 3)
    # The message on the whole note stands at the top of the margin, then the passages in the note's order.
    in_order = ["About the whole note", f"About “{P50}”", f"About “{INDEX}”"]
    wait_for(lambda: [one["about"] for one in owner.cards(riddle)] == in_order, "the cards in the order of their passages")
    waiting = owner.cards(riddle)
    assert [one["states"] for one in waiting] == [[WAITING]] * 3
    assert [one["lines"] for one in waiting] == [[f"You: {chat}"], ["You: Riddle this"], ["You: Draw"]]
    assert waiting[0]["top"] < waiting[1]["top"] < waiting[2]["top"]
    assert owner.drafts(riddle) == [] and owner.bar_status(riddle) == held(3)
    # The file and the thread keep the order the drafts were made in.
    assert owner.said(riddle) == [(INDEX, "you", "Draw", "draw", True), (P50, "you", "Riddle this", "challenge", True), (None, "you", chat, "chat", True)]
    assert owner.thread(riddle) == [("Draw", "draw", "held"), ("Riddle this", "challenge", "held"), (chat, "chat", "held")]

    # riddle answers the earlier passage, has nothing to add on the later one, and leaves the message.
    on_note, on_p50, _ = (one["id"] for one in waiting)
    riddle.say({"text": answer}, owner.request_of(riddle, "Riddle this"))
    assert riddle.act("none", request=owner.request_of(riddle, "Draw"))["ok"] is True
    shown = owner.card_says(riddle, on_p50, f"riddle: {answer}")
    assert (shown["lines"], shown["states"]) == ([f"riddle: {answer}"], [])
    riddle.wait(f'document.querySelectorAll("#rd-margin .rd-states").length === 1 && {MARGIN_TEXT}.includes("{WAITING}")', "one card left waiting")
    left = owner.card(riddle, on_note)
    assert (left["states"], left["lines"]) == ([WAITING], [f"You: {chat}"])
    filed = [(INDEX, "you", "Draw", "draw", False), (P50, "you", "Riddle this", "challenge", False), (P50, "riddle", answer, None, False), (None, "you", chat, "chat", True)]
    assert owner.said(riddle) == filed and riddle.stored()["thoughts"][0]["messages"][0]["none"] is True
    assert owner.thread(riddle) == [("Draw", "draw", "done"), ("Riddle this", "challenge", "done"), (chat, "chat", "held")]
    assert riddle.js("window.neverReloaded") is True
    # At the next load the declined call's card is gone, and the other two are as they were.
    riddle.page("reload")
    owner.settle(riddle)
    riddle.wait('document.querySelectorAll("#rd-margin .rd-card").length === 2', "the two cards that are left")
    assert [(one["id"], one["states"]) for one in owner.cards(riddle)] == [(on_note, [WAITING]), (on_p50, [])]



def test_a_call_riddle_declines_says_so_on_its_card_until_the_next_load(riddle):
    owner.start(riddle)
    owner.drag_over(riddle, INDEX)
    owner.call(riddle, "Draw")
    owner.send(riddle, 1)
    assert [one["states"] for one in owner.cards(riddle)] == [[WAITING]]
    assert riddle.act("none", request=owner.request_of(riddle, "Draw"))["ok"] is True
    riddle.wait(f'!{MARGIN_TEXT}.includes("{WAITING}")', "the page to hear that the call was declined")
    declined = owner.cards(riddle)
    assert [one["states"] for one in declined] == [[]], "the card is still there, and waits no more"
    assert declined[0]["lines"] == ["riddle: Nothing to add."]
    riddle.page("reload")
    owner.settle(riddle)
    assert owner.cards(riddle) == []



@pytest.mark.riddle_smoke
def test_a_thought_riddle_says_unasked_shows_with_no_reload_and_show_passage_scrolls_a_long_note_to_it(riddle):
    spoke = "Two lists are crossed, one a word."
    riddle.note.write_text(LONG_NOTE)
    owner.start(riddle, 800, 700)
    assert riddle.js("scrollY") == 0 and owner.cards(riddle) == []
    one = riddle.say({"text": spoke, "quote": INDEX})["thought"]
    shown = owner.card_says(riddle, one, f"riddle: {spoke}")
    assert (shown["about"], shown["states"], shown["lines"], shown["buttons"]) == (f"About “{INDEX}”", [], [f"riddle: {spoke}"], ON_A_PASSAGE)
    assert riddle.js("window.neverReloaded && scrollY === 0") is True, "nothing reloaded, and the owner's place in the note is kept"
    assert owner.marked(riddle, one, INDEX)
    assert owner.said(riddle) == [(INDEX, "riddle", spoke, None, False)] and owner.thread(riddle) == []
    # In a window this narrow the card follows the note, a long way under its passage.
    riddle.page("scrollintoview", "#rd-margin .rd-card")
    riddle.wait('document.querySelector("#rd-margin .rd-card").getBoundingClientRect().top < innerHeight', "the card in the window")
    assert not owner.in_view(riddle, INDEX)
    owner.press(riddle, "show")
    wait_for(lambda: owner.in_view(riddle, INDEX), "the page to scroll to the passage")
    riddle.wait(f'document.querySelectorAll(".rd-mark.rd-lit[data-thought=\\"{one}\\"]").length > 0', "the passage's marks to light")
    assert owner.marked(riddle, one, INDEX)



def test_a_thought_that_arrives_outside_the_window_is_told_at_the_bar_and_a_press_scrolls_to_it(riddle):
    riddle.note.write_text(LONG_NOTE)
    owner.start(riddle)
    one = riddle.say({"text": "Two lists are crossed, one a word.", "quote": INDEX})["thought"]
    riddle.wait('!!document.querySelector("#rd-margin .rd-card")', "the card beside its passage")
    assert owner.card(riddle, one)["top"] > riddle.js("innerHeight"), "the card stands below the window"
    wait_for(lambda: "1 new thought" in riddle.js('document.querySelector("#rd-bar").innerText'), "the bar to tell of the thought", seconds=2)
    riddle.page("find", "text", "1 new thought", "click")
    riddle.wait('document.querySelector("#rd-margin .rd-card").getBoundingClientRect().top < innerHeight', "the card in the window")



def test_a_bound_session_is_sent_both_calls_of_a_turn_as_data_and_answers_each_with_av_thought(riddle, inbox):
    session, received = inbox
    question, answers = "How does it answer two words at once?", ["By how much at the slowest?", "It crosses the two words' lists."]
    owner.start(riddle, session=session)
    assert owner.answers(riddle) == "Answers: at the agent's next turn"
    owner.drag_over(riddle, P50)
    owner.call(riddle, "Riddle this")
    owner.ask(riddle, INDEX, question)
    owner.send(riddle, 2)
    assert owner.bar_status(riddle) == "Sent 2. riddle answers at its next turn."

    # One delivery for the turn. Each request's id, call and passage are data; the owner's words follow `comment:`.
    [delivery] = wait_for(received, "the turn to reach the session")
    assert "This is a riddle note: answer with the riddle skill, through av thought." in delivery.splitlines()
    asked = owner.calls_in(delivery)
    assert [(one["call"], one["passage"], one["comment"]) for one in asked] == [("challenge", P50, "Riddle this"), ("ask", INDEX, question)]
    requests = [one["request"] for one in asked]
    assert requests == [owner.request_of(riddle, "Riddle this"), owner.request_of(riddle, question)]
    assert owner.pending(riddle) == requests and owner.thread(riddle) == [("Riddle this", "challenge", "waiting"), (question, "ask", "waiting")]

    # The stand-in agent answers each request with one command that names it.
    for thought, (request, answer) in enumerate(zip(requests, answers, strict=True), 1):
        assert owner.answer_by_command(riddle, request, {"text": answer}) == f"stored in thought {thought}"
        shown = owner.card_says(riddle, thought, f"riddle: {answer}")
        assert shown["states"] == [] and len(shown["lines"]) == 1
    assert owner.said(riddle) == [
        (P50, "you", "Riddle this", "challenge", False), (P50, "riddle", answers[0], None, False),
        (INDEX, "you", question, "ask", False), (INDEX, "riddle", answers[1], None, False),
    ]
    assert [m["agent"] for t in riddle.stored()["thoughts"] for m in t["messages"] if m["by"] == "riddle"] == ["claude", "claude"]
    # Both requests are done: neither is pending, and the session is sent nothing more.
    assert owner.pending(riddle) == [] and [status for _, _, status in owner.thread(riddle)] == ["done", "done"]
    assert received() == [] and riddle.js("window.neverReloaded") is True



def test_a_note_edited_on_disk_moves_a_conversations_card_then_says_its_words_are_gone_and_still_takes_a_reply(riddle):
    asked, told, again, more = "On any list?", "Only on a sorted one.", "So the sentence is wrong?", "Yes: say sorted."
    shows = 'document.querySelector(".av-doc").innerText.includes(%r)'
    owner.start(riddle)
    owner.ask(riddle, BINARY, asked)
    owner.send(riddle, 1)
    one = riddle.say({"text": told}, owner.request_of(riddle, asked))["thought"]
    top = owner.card_says(riddle, one, f"riddle: {told}")["top"]

    # A paragraph is added above: the card moves down with its passage, and the mark with it.
    added = "A paragraph that was not here before."
    owner.on_disk(riddle, NOTE.replace("The new search", f"{added}\n\nThe new search"), shows % added)
    riddle.wait(f'document.querySelector("#rd-margin .rd-card").getBoundingClientRect().top > {top + 20}', "the card to move down")
    moved = owner.card(riddle, one)
    assert abs(moved["top"] - owner.lines_of(riddle, BINARY)[0][1]) <= 12 and moved["states"] == []
    assert owner.marked(riddle, one, BINARY)

    # The quoted words are changed: the card keeps its quote and its lines, and says the words are gone.
    owner.on_disk(riddle, NOTE.replace(BINARY, "Binary search needs a sorted list"), shows % "needs a sorted list")
    riddle.wait(f'{MARGIN_TEXT}.includes("{WORDS_GONE}")', "the card to say its words are gone")
    gone = owner.card(riddle, one)
    assert (gone["about"], gone["states"], gone["buttons"]) == (f"About “{BINARY}”", [WORDS_GONE], ["Reply", "Resolve", "Dismiss"])
    assert gone["lines"] == [f"riddle: {told}"] and riddle.js('document.querySelectorAll(".rd-mark").length') == 0

    # The conversation goes on all the same.
    owner.press(riddle, "Reply")
    riddle.wait('document.activeElement.id === "rd-pane-field"', "the keyboard in the pane's field")
    owner.reply_in_pane(riddle, again)
    assert owner.card_says(riddle, one, f"You: {again}")["states"] == [WAITING, WORDS_GONE]
    riddle.reply(one, {"text": more}, owner.request_of(riddle, again))
    shown = owner.card_says(riddle, one, f"riddle: {more}")
    assert (len(shown["lines"]), shown["states"]) == (1, [WORDS_GONE])
    assert owner.said(riddle) == [(BINARY, "you", asked, "ask", False), (BINARY, "riddle", told, None, False), (BINARY, "you", again, "reply", False), (BINARY, "riddle", more, None, False)]

    # The words come back: the card stands by them again, marked, with its passage to show.
    owner.on_disk(riddle, NOTE, shows % BINARY)
    riddle.wait(f'!{MARGIN_TEXT}.includes("{WORDS_GONE}")', "the card to find its words again")
    back = owner.card(riddle, one)
    assert (back["states"], back["buttons"]) == ([], ON_A_PASSAGE) and owner.marked(riddle, one, BINARY)
    assert riddle.js("window.neverReloaded") is True


def test_opening_a_note_prunes_drafts_of_notes_av_no_longer_keeps(riddle):
    # browser reason: a reload of a riddle page against the caps' note registry
    owner.start(riddle)
    owner.write(riddle, "keep this draft")
    riddle.wait('JSON.parse(localStorage.getItem(riddlePage.key) ?? "{}").text === "keep this draft"', "the draft to be kept")
    riddle.js('localStorage.setItem("av-riddle:note:/gone.md", JSON.stringify({ drafts: [], text: "orphan" }))')
    riddle.page("reload")
    owner.settle(riddle)
    assert riddle.js('localStorage.getItem("av-riddle:note:/gone.md")') is None
    assert owner.typed(riddle) == "keep this draft"

