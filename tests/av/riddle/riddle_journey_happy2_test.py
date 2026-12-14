"""More whole journeys of a riddle note's owner in a real Chrome against a real server: a dismissed thought
brought back, an export, the keyboard alone, two browsers on one note, a reload in the middle, a switch of
theme, a narrow window, a turn held for the next agent session, the note leaving the riddle layout and
coming back, riddle's sixth thought, and a note in other scripts. Each asserts the page and the thoughts
file, and the thread or the delivery where there is one."""

import journey_support as owner
import pytest
from browser_support import api_show, wait_for
from journey_support import BINARY, CACHE, INDEX, LONG_NOTE, ON_A_PASSAGE, P50, SEND, WAITING, held
from riddle_browser_support import AGENT_BROWSER, NOTE

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

CARDS = 'document.querySelectorAll("#rd-margin .rd-card").length'
# Where the keyboard is: the note, the bar's field, or the control of that name.
FOCUSED = '(() => { const at = document.activeElement; return at.matches(".av-doc") ? "the note" : at.id === "rd-field" ? "the field" : at.textContent })()'
# What the page keeps in the browser for a reload, as text. The storage's name for it is the page's own.
KEPT = 'JSON.parse(localStorage.getItem(riddlePage["key"]) ?? "{}")'
# From the moment its turn has left, the page takes nothing in: the turn's answer is lost on it, as it is
# on a page that is going away.
LOSE_THE_ANSWER = """(() => {
  const turn = riddlePage.api.turn
  riddlePage.api.turn = (calls) => { const asked = turn(calls); riddlePage.store.send = () => {}; return asked }
  return true
})()"""


def keys_until(riddle, name, at, most=12):
    """Presses one key until the keyboard is at the control of that name, and answers each place it was at."""
    passed = []
    for _ in range(most):
        riddle.page("press", name)
        passed.append(riddle.js(FOCUSED))
        if passed[-1] == at:
            return passed
    raise AssertionError(f"{most} presses of {name} never reached {at}: the keyboard went {passed}")


def test_a_dismissed_thought_comes_back_by_undo_and_after_a_reload_by_restore_from_the_dismissed_list(riddle):
    spoke = "Only on a sorted list."
    one = riddle.say({"text": spoke, "quote": BINARY})["thought"]
    other = riddle.say({"text": "By how much at p99?", "quote": P50})["thought"]
    status = 'document.querySelector("#rd-margin [role=status]").innerText.replace(/\\s+/g, " ").trim()'
    listed = '(document.querySelector("#rd-margin details summary")?.textContent ?? null)'
    owner.start(riddle)
    riddle.wait(f"{CARDS} === 2", "the two cards")

    owner.press(riddle, "Dismiss", owner.card_at(one))
    riddle.wait(f"{CARDS} === 1", "the card to go")
    assert [riddle.js(status), riddle.js(listed)] == ["Dismissed. Undo", "1 dismissed"]
    assert owner.state(riddle, one) == "dismissed" and not owner.marked(riddle, one, BINARY) and owner.marked(riddle, other, P50)
    owner.press(riddle, "Undo")
    riddle.wait(f"{CARDS} === 2", "the card to come back")
    assert [riddle.js(status), riddle.js(listed)] == ["", None]
    assert owner.state(riddle, one) == "open" and owner.marked(riddle, one, BINARY)

    # Dismissed again, and the page loaded again: no Undo is left, and the list of what was dismissed has it.
    owner.press(riddle, "Dismiss", owner.card_at(one))
    riddle.wait(f"{CARDS} === 1", "the card to go")
    riddle.page("reload")
    owner.settle(riddle)
    riddle.wait(f"{CARDS} === 1 && {listed} === '1 dismissed'", "the page as it was left")
    assert riddle.js(status) == "" and [shown["id"] for shown in owner.cards(riddle)] == [other]
    riddle.page("click", "#rd-margin details summary")
    riddle.wait('document.querySelector("#rd-margin details").open', "the list to open")
    assert riddle.js('[...document.querySelectorAll("#rd-margin details li span")].map((item) => item.textContent)') == [f"About “{BINARY}”"]
    owner.press(riddle, "Restore")
    riddle.wait(f"{CARDS} === 2", "the card to come back")
    back = owner.card(riddle, one)
    assert (back["lines"], back["states"], back["buttons"]) == ([f"riddle: {spoke}"], [], ON_A_PASSAGE)
    assert riddle.js(listed) is None and owner.state(riddle, one) == "open" and owner.marked(riddle, one, BINARY)
    assert [shown["id"] for shown in owner.cards(riddle)] == [other, one], "in the order of their passages"


# Keeps the text of each write to the clipboard in `window.copied`, and writes it as before.
KEEP_COPY = """(() => {
  const clipboard = navigator.clipboard
  const write = clipboard.write.bind(clipboard), writeText = clipboard.writeText.bind(clipboard)
  clipboard.write = async (items) => {
    window.copied = await (await items[0].getType("text/plain")).text()
    return write(items)
  }
  clipboard.writeText = async (text) => { window.copied = text; return writeText(text) }
  return true
})()"""


def test_an_export_after_a_conversation_holds_the_note_the_quote_and_each_line_by_who_spoke_as_plain_text(riddle):
    asked, told = "Is <b>p50</b> the *right* number?", "Use [p99](http://x.test) & see <img src=x onerror=alert(1)>"
    owner.start(riddle)
    owner.ask(riddle, P50, asked)
    owner.send(riddle, 1)
    one = riddle.say({"text": told}, owner.request_of(riddle, asked))["thought"]
    assert owner.card_says(riddle, one, f"riddle: {told}")["lines"] == [f"riddle: {told}"]

    riddle.page("find", "role", "button", "click", "--name", "Export", "--exact")
    riddle.wait('document.querySelectorAll("[role=menu] [role=menuitem]").length === 4', "the export menu")
    download = riddle.js('[...document.querySelectorAll("[role=menu] a[download]")].map((link) => link.href).find((href) => href.endsWith("thoughts=1"))')
    # A browser with no window takes a write to its clipboard and refuses a read of it, so what the page
    # writes there is read on its way in.
    riddle.js(KEEP_COPY)
    riddle.page("find", "role", "menuitem", "click", "--name", "Copy as Markdown, with thoughts", "--exact")
    riddle.wait('document.querySelector("#rd-bar [role=status]").textContent === "Copied."', "the bar to say it was copied")
    copied = riddle.js("window.copied")
    # The note as it is on disk, a rule, then the quote and each line by who spoke. A mark in a message's
    # text is written out as the character it is, so nothing of it is markup where the export is pasted.
    note, rule, thoughts = copied.partition("\n\n---\n\n> ")
    assert note + "\n" == NOTE and rule
    assert [line for line in thoughts.splitlines() if line] == [
        P50,
        "**You:** Is \\<b>p50\\</b> the \\*right\\* number?",
        "**riddle:** Use \\[p99\\](http\\://x.test) \\& see \\<img src=x onerror=alert(1)>",
    ]
    # The download's address answers the same text, as a file named as the note is.
    saved = riddle.js(f"fetch({download!r}).then(async (answer) => [answer.headers.get('content-disposition'), await answer.text()])")
    assert saved == ["attachment; filename*=UTF-8''search.md", copied]



def test_the_keyboard_alone_asks_on_a_passage_sends_and_resolves_the_new_card(riddle):
    question = "Under what load?"
    paragraph = "The new search is faster because p50 latency dropped from 180 ms to 120 ms in the beta."
    outlined = "(range, within) => { const place = document.querySelector('#rd-menu .rd-place')?.getBoundingClientRect(); const box = within.getBoundingClientRect(); return !!place && Math.abs(place.top - box.top) < 8 && Math.abs(place.bottom - box.bottom) < 8 }"
    owner.start(riddle)
    # The header: the setup bar's Export, then the cluster's theme and help (icons, no words) and text size.
    walked = [stop.strip() for stop in keys_until(riddle, "Tab", "the note")]
    assert walked == ["Export", "", "", "A−", "100%", "A+", "the note"], "the header, then the note"
    riddle.page("press", "ArrowDown")
    wait_for(lambda: owner.passage(riddle, P50, outlined), "the outline around the paragraph the arrows reached")
    riddle.page("press", "Enter")
    riddle.wait(f'{FOCUSED} === "Riddle this"', "the menu's first call")
    riddle.page("press", "ArrowRight")
    riddle.wait(f'{FOCUSED} === "Ask"', "Ask")
    riddle.page("press", "Enter")
    riddle.wait(f'{FOCUSED} === "the field"', "the keyboard in the bar's field")
    assert owner.about(riddle) == f"On: “{paragraph[:80]}…”"
    riddle.page("keyboard", "type", question)
    riddle.page("press", "Control+Enter")
    riddle.wait(f"{CARDS} === 1", "the card of the question")
    [waiting] = owner.cards(riddle)
    assert (waiting["about"], waiting["states"], waiting["lines"]) == (f"About “{paragraph[:80]}…”", [WAITING], [f"You: {question}"])
    # The file keeps the block's words from their first letter to their last, so without its full stop.
    assert owner.said(riddle) == [(paragraph.rstrip("."), "you", question, "ask", True)] and owner.bar_status(riddle) == held(1)

    # The agent's answer clears the wait: a card that still waits cannot be resolved, so the
    # keys below resolve the answered card.
    riddle.say({"text": "At the beta load it holds."}, owner.request_of(riddle, question))
    assert owner.card_says(riddle, waiting["id"], "riddle: At the beta load it holds.")["states"] == []

    # Back from the field by Shift+Tab: the margin's filter field (no words of its own) comes
    # first, then the card's buttons, which stand just before the bar.
    assert keys_until(riddle, "Shift+Tab", "Resolve") == ["i", "", "Dismiss", "Resolve"]
    assert riddle.js(f"document.querySelector({owner.card_at(waiting['id'])!r}).contains(document.activeElement)") is True
    riddle.page("press", "Enter")
    wait_for(lambda: "Resolved" in owner.card(riddle, waiting["id"])["states"], "the card to say it is resolved")
    folded = owner.card(riddle, waiting["id"])
    assert (folded["states"], folded["buttons"]) == (["Resolved"], ["show", "Reply", "Reopen", "Dismiss"])
    assert owner.state(riddle, waiting["id"]) == "resolved"
    riddle.wait(f'{FOCUSED} === "Reopen"', "the keyboard still on the button it pressed")



def test_two_browsers_on_one_note_each_show_what_the_other_sends_hears_and_presses(riddle, short_dir):
    answer = "Faster at the middle says nothing of the slowest queries."
    owner.start(riddle)
    with owner.second_browser(riddle, short_dir) as other:
        # A turn sent in the first waits in the second, which made no draft of it.
        owner.drag_over(riddle, P50)
        owner.call(riddle, "Riddle this")
        assert owner.drafts(other) == []
        owner.send(riddle, 1)
        other.wait(f"{CARDS} === 1", "the card in the second browser")
        [mine], [theirs] = owner.cards(riddle), owner.cards(other)
        one = mine["id"]
        assert (theirs["id"], theirs["about"], theirs["states"], theirs["lines"]) == (one, f"About “{P50}”", [WAITING], ["You: Riddle this"])
        # The answer shows in both, with no reload of either.
        riddle.say({"text": answer}, owner.request_of(riddle, "Riddle this"))
        for each in (riddle, other):
            shown = owner.card_says(each, one, f"riddle: {answer}")
            assert (shown["lines"], shown["states"]) == ([f"riddle: {answer}"], [])
            assert owner.marked(each, one, P50) and each.js("window.neverReloaded") is True
        # A press in the second shows in the first, and a press in the first in the second.
        owner.press(other, "Resolve")
        for each in (other, riddle):
            each.wait(f'document.querySelector(\'#rd-margin .rd-card[data-thought="{one}"] .rd-states\')?.textContent.includes("Resolved")', "the card to say it is resolved")
            assert owner.card(each, one)["states"] == ["Resolved"] and not owner.marked(each, one, P50)
        assert owner.state(riddle, one) == "resolved"
        owner.press(riddle, "Reopen")
        for each in (riddle, other):
            assert owner.card_says(each, one, f"riddle: {answer}")["states"] == []
        assert owner.state(riddle, one) == "open" and len(riddle.stored()["thoughts"]) == 1



def test_a_reload_brings_back_drafts_and_typed_text_and_a_turn_whose_answer_was_lost_is_filed_once(riddle):
    chat, typing = "Is the title right?", "Who decides on Friday?"
    rows = [f"Riddle this On: “{P50}”", f"Chat {chat}"]
    riddle.note.write_text(LONG_NOTE)
    owner.start(riddle)
    owner.drag_over(riddle, P50)
    owner.call(riddle, "Riddle this")
    owner.write(riddle, chat)
    owner.add(riddle)
    owner.write(riddle, typing)
    riddle.page("scroll", "down", "600")
    riddle.wait("scrollY === 600", "the note scrolled down")
    riddle.page("reload")
    owner.settle(riddle)
    assert owner.drafts(riddle) == rows and owner.typed(riddle) == typing
    riddle.wait("scrollY === 600", "the owner's place in the note")
    assert owner.cards(riddle) == [] and not riddle.kept.exists(), "nothing was filed by drafting or by the reload"

    # Send, and the page is loaded again before the turn's answer reaches it: the server has filed the turn,
    # and the browser still keeps its drafts.
    riddle.js(LOSE_THE_ANSWER)
    riddle.page("click", SEND)
    filed = [(P50, "you", "Riddle this", "challenge", True), (None, "you", chat, "chat", True), (None, "you", typing, "chat", True)]
    wait_for(lambda: owner.said(riddle) == filed, "the server to file the turn")
    assert riddle.js(f"{KEPT}.drafts.map((draft) => draft.text)") == ["Riddle this", chat, typing]
    assert riddle.js(f"document.querySelector({SEND!r}).textContent") == "Sending…", "the page that sent never heard"
    riddle.page("reload")
    owner.settle(riddle)
    riddle.wait(f"{CARDS} === 3", "the three cards that wait")
    # No draft is listed again, so nothing can be sent twice; each message is in the file and the thread once.
    assert owner.drafts(riddle) == [] and owner.typed(riddle) == ""
    assert riddle.js(f"document.querySelector({SEND!r}).textContent") == "Send"
    assert sorted(shown["lines"][0] for shown in owner.cards(riddle)) == sorted(["You: Riddle this", f"You: {chat}", f"You: {typing}"])
    assert [shown["states"] for shown in owner.cards(riddle)] == [[WAITING]] * 3
    assert owner.said(riddle) == filed
    assert owner.thread(riddle) == [("Riddle this", "challenge", "held"), (chat, "chat", "held"), (typing, "chat", "held")]
    riddle.wait(f"{KEPT}.drafts === undefined", "the browser to keep no draft")



def test_a_question_typed_on_a_passage_is_still_on_that_passage_after_a_reload(riddle):
    question = "Under what load?"
    owner.start(riddle)
    owner.ask(riddle, P50, question)
    assert owner.about(riddle) == f"On: “{P50}”"
    riddle.page("reload")
    owner.settle(riddle)
    assert owner.typed(riddle) == question
    assert owner.about(riddle) == f"On: “{P50}”"
    owner.send(riddle, 1)
    assert owner.said(riddle) == [(P50, "you", question, "ask", True)]



def test_esc_in_the_bar_gives_the_keyboard_back_to_where_slash_took_it_from_and_keeps_what_was_typed(riddle):
    owner.start(riddle)
    keys_until(riddle, "Tab", "the note")
    riddle.page("press", "/")
    riddle.wait(f'{FOCUSED} === "the field"', "the keyboard in the bar's field")
    riddle.page("keyboard", "type", "Kept for later")
    riddle.page("press", "Escape")
    assert owner.typed(riddle) == "Kept for later"
    wait_for(lambda: riddle.js(FOCUSED) == "the note", "the keyboard to be back in the note", seconds=2)



def test_a_switch_of_theme_swaps_a_drawings_image_for_the_other_themes_and_it_still_loads(riddle):
    steps = ("Each word has a list of notes.", "Two lists are crossed for two words.")
    riddle.page("set", "media", "light")
    one = riddle.say({"text": "Two steps.", "quote": INDEX, "sketch": {"kind": "drawing", "svg": owner.drawing(*steps)}})["thought"]
    before = riddle.kept.read_bytes()
    owner.start(riddle)
    owner.open_thread(riddle, one)
    owner.image_shown(riddle, one, "1.light.svg")
    owner.press(riddle, "Next")
    light = owner.image_shown(riddle, one, "2.light.svg")

    riddle.page("click", "#av-theme")
    dark = owner.image_shown(riddle, one, "2.dark.svg")
    assert riddle.js('document.documentElement.getAttribute("data-av-theme")') == "dark"
    assert riddle.js('document.querySelector("#rd-thread-pane").innerText').count(steps[1]) == 1, "the step shown is kept"
    # Each address answers an image of its own theme's inks, the same drawing in other colours.
    images = riddle.js(f"Promise.all([{light!r}, {dark!r}].map((address) => fetch(address).then(async (answer) => [answer.status, answer.headers.get('content-type'), await answer.text()])))")
    assert [image[:2] for image in images] == [[200, "image/svg+xml"]] * 2
    assert images[0][2] != images[1][2] and all(image[2].startswith("<svg") for image in images)
    # The way back: the first image again, and the thoughts file never changed.
    riddle.page("click", "#av-theme")
    assert owner.image_shown(riddle, one, "2.light.svg") == light
    assert riddle.kept.read_bytes() == before and riddle.js("window.neverReloaded") is True



def test_in_a_narrow_window_a_question_goes_from_a_selection_to_its_answer_under_the_note(riddle):
    question, answer = "How are two words answered at once?", "Each word's list is read, and the notes on both are kept."
    fits = "document.documentElement.scrollWidth <= innerWidth"
    owner.start(riddle, 375, 800)
    owner.drag_over(riddle, INDEX)
    assert len(owner.lines_of(riddle, INDEX)) == 2, "the passage wraps in a window this narrow"
    menu = riddle.js('(() => { const box = document.querySelector("#rd-menu [role=toolbar]").getBoundingClientRect(); return [box.left, box.right] })()')
    assert 0 <= menu[0] and menu[1] <= 375
    owner.call(riddle, "Ask")
    assert owner.about(riddle) == f"On: “{INDEX}”"
    riddle.page("keyboard", "type", question)
    owner.send(riddle, 1)
    [waiting] = owner.cards(riddle)
    assert (waiting["about"], waiting["states"], waiting["lines"]) == (f"About “{INDEX}”", [WAITING], [f"You: {question}"])
    assert owner.said(riddle) == [(INDEX, "you", question, "ask", True)] and riddle.js(fits) is True

    riddle.say({"text": answer}, owner.request_of(riddle, question))
    shown = owner.card_says(riddle, waiting["id"], f"riddle: {answer}")
    assert (shown["lines"], shown["states"]) == ([f"riddle: {answer}"], [])
    # The card follows the note, as wide as the window lets it, and each line of the passage has its mark.
    under = riddle.js('(() => { const card = document.querySelector("#rd-margin .rd-card").getBoundingClientRect(); return [card.top >= [...document.querySelectorAll(".av-doc [data-sourcepos]")].at(-1).getBoundingClientRect().bottom, card.left >= 0 && card.right <= innerWidth] })()')
    assert under == [True, True] and riddle.js(fits) is True
    assert owner.marked(riddle, waiting["id"], INDEX) and riddle.js('document.querySelectorAll(".rd-mark").length') == 2
    assert owner.said(riddle) == [(INDEX, "you", question, "ask", False), (INDEX, "riddle", answer, None, False)]



def test_a_turn_sent_with_no_agent_is_held_and_goes_to_the_session_that_opens_the_note_next(riddle, inbox):
    session, received = inbox
    first, answer = "Is the title right?", "It promises more than the note decides."
    owner.start(riddle)
    owner.write(riddle, first)
    owner.send(riddle, 1)
    assert owner.bar_status(riddle) == held(1) and owner.answers(riddle) == "Answers: no agent has this note open"
    assert owner.thread(riddle) == [(first, "chat", "held")] and received() == []

    # An agent session opens the note, as its `av doc` does: it is sent what was held, and the page names it.
    api_show(path=str(riddle.note), **session)
    [delivery] = wait_for(received, "the held turn to reach the session")
    [asked] = owner.calls_in(delivery)
    assert (asked["call"], asked["passage"], asked["comment"]) == ("chat", None, first)
    assert asked["request"] == owner.request_of(riddle, first) and owner.pending(riddle) == [asked["request"]]
    riddle.wait('document.querySelector("#rd-setup [role=status]").textContent === "Answers: at the agent\'s next turn"', "the setup bar to name the agent")
    assert owner.thread(riddle) == [(first, "chat", "waiting")]

    assert owner.answer_by_command(riddle, asked["request"], {"text": answer}) == "stored in thought 1"
    shown = owner.card_says(riddle, 1, f"riddle: {answer}")
    assert (shown["lines"], shown["states"]) == ([f"riddle: {answer}"], [])
    assert owner.pending(riddle) == [] and owner.thread(riddle) == [(first, "chat", "done")]
    assert received() == [] and riddle.js("window.neverReloaded") is True



def test_the_riddle_key_taken_out_of_the_note_and_put_back_changes_the_layout_and_keeps_the_thoughts(riddle):
    spoke = "By how much at p99?"
    one = riddle.say({"text": spoke, "quote": P50})["thought"]
    owner.start(riddle)
    owner.card_says(riddle, one, f"riddle: {spoke}")
    before = riddle.kept.read_bytes()

    # Without the key the note is a plain doc: the page loads itself again with the side panel and no margin.
    owner.on_disk(riddle, NOTE.replace("riddle:\n", "review:\n"), '!document.body?.classList.contains("av-riddle") && !!document.querySelector("#av-panel")')
    assert riddle.js('[!!document.querySelector("#rd-root"), getComputedStyle(document.querySelector("#av-panel")).display !== "none"]') == [False, True]
    assert P50 in riddle.js('document.querySelector(".av-doc").innerText') and riddle.kept.read_bytes() == before

    # With the key back the riddle layout returns, and the thought stands by its passage as it did.
    owner.on_disk(riddle, NOTE, 'document.body?.classList.contains("av-riddle") && !!document.querySelector("#rd-root")')
    owner.settle(riddle)
    back = owner.card_says(riddle, one, f"riddle: {spoke}")
    assert (back["about"], back["states"], back["buttons"]) == (f"About “{P50}”", [], ON_A_PASSAGE)
    assert owner.marked(riddle, one, P50) and riddle.kept.read_bytes() == before



def test_a_sixth_thought_of_riddles_folds_the_oldest_one_nobody_answered(riddle):
    quotes = [P50, BINARY, INDEX, CACHE, "sorted or not", "The new search is faster"]
    owner.start(riddle)
    ids = [riddle.say({"text": f"Thought {number}.", "quote": quote})["thought"] for number, quote in enumerate(quotes[:5], 1)]
    riddle.wait(f"{CARDS} === 5", "five cards")
    assert all(shown["states"] == [] for shown in owner.cards(riddle))
    ids.append(riddle.say({"text": "Thought 6.", "quote": quotes[5]})["thought"])
    riddle.wait(f"{CARDS} === 6 && document.querySelectorAll('#rd-margin .rd-states').length === 1", "the sixth card, and one folded")
    folded = owner.card(riddle, ids[0])
    assert (folded["states"], folded["lines"], folded["buttons"]) == (["Resolved"], ["riddle: Thought 1."], ["show", "Reply", "Reopen", "Dismiss"])
    assert [owner.state(riddle, each) for each in ids] == ["resolved", "open", "open", "open", "open", "open"]
    assert not owner.marked(riddle, ids[0], P50) and owner.marked(riddle, ids[5], quotes[5]) and riddle.js("window.neverReloaded") is True



def test_a_note_in_other_scripts_takes_calls_on_its_words_and_a_conversation_with_emoji_and_right_to_left_text(riddle):
    japanese, arabic = "検索は速くなった", "البحث الجديد أسرع"
    asked, told = "なぜ速い? 🚀", "لأن الفهرس أصغر 👍 <b>50%</b>"
    riddle.note.write_text(f"---\nriddle:\n  goal: 金曜日までに決める\n---\n\n# 検索\n\n新しい{japanese}と思う。\n\nنعتقد أن {arabic} من القديم.\n")
    owner.start(riddle)
    assert riddle.js('document.querySelector("#rd-setup dd").textContent') == "金曜日までに決める"
    # The later passage, right to left, is called on first; then a question in emoji on the earlier one.
    owner.drag_over(riddle, arabic)
    owner.call(riddle, "Riddle this")
    owner.ask(riddle, japanese, asked)
    assert owner.about(riddle) == f"On: “{japanese}”" and owner.drafts(riddle) == [f"Riddle this On: “{arabic}”"]
    owner.send(riddle, 2)
    wait_for(lambda: [shown["about"] for shown in owner.cards(riddle)] == [f"About “{japanese}”", f"About “{arabic}”"], "the cards in the note's order")
    assert owner.said(riddle) == [(arabic, "you", "Riddle this", "challenge", True), (japanese, "you", asked, "ask", True)]

    one = riddle.say({"text": told}, owner.request_of(riddle, asked))["thought"]
    shown = owner.card_says(riddle, one, f"riddle: {told}")
    assert (shown["lines"], shown["states"]) == ([f"riddle: {told}"], [])
    assert riddle.js(f"document.querySelectorAll({owner.card_at(one) + ' b'!r}).length") == 0, "riddle's words are text, never markup"
    other = next(each["id"] for each in owner.cards(riddle) if each["id"] != one)
    assert owner.marked(riddle, one, japanese) and owner.marked(riddle, other, arabic)
    assert owner.said(riddle) == [(arabic, "you", "Riddle this", "challenge", True), (japanese, "you", asked, "ask", False), (japanese, "riddle", told, None, False)]
    assert owner.thread(riddle) == [("Riddle this", "challenge", "held"), (asked, "ask", "done")]

