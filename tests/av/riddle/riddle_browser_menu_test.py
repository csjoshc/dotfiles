"""The riddle page's menu in a real Chrome: a selection in the note, or a block the keys are at, opens the
three calls by it, and a call points the bar at the passage or makes a draft of it. The other views are not
there, so what a call did is read from the page's store."""

import json

import pytest
from riddle_browser_support import AGENT_BROWSER, drag

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

WORDS = "p50 latency dropped"
THIRD = "The new search is faster because p50 latency dropped from 180 ms to 120 ms in the beta."  # after the setup and the title
BUTTONS = '[...document.querySelectorAll("#rd-menu [role=toolbar] button")].map((button) => button.textContent)'
MENU_OPEN = '!!document.querySelector("#rd-menu [role=toolbar]")'
STORE = "riddlePage.store.get()"
# The note's blocks, as blocks.js reads them.
BLOCKS = '[...document.querySelectorAll(".av-doc [data-sourcepos]")].filter((el) => !el.querySelector("[data-sourcepos]"))'
FOCUSED = "document.activeElement.textContent"
REGION_LABEL = "The note. Arrow keys move between passages; Enter opens the calls for one."


def box(riddle, element):
    """Where an element of the page is in the window, as [left, top, right, bottom]."""
    return riddle.js(f"(() => {{ const r = ({element}).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom] }})()")


def ends_of(riddle, words):
    """The two points of the window a drag over `words` of the note starts and ends at."""
    script = f"""(() => {{
      const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT)
      for (let node = walk.nextNode(); node; node = walk.nextNode()) {{
        const at = node.data.indexOf({json.dumps(words)})
        if (at < 0) continue
        const range = document.createRange()
        range.setStart(node, at)
        range.setEnd(node, at + {len(words)})
        const r = range.getBoundingClientRect()
        return [[r.left, r.top + r.height / 2], [r.right, r.top + r.height / 2]]
      }}
    }})()"""
    return riddle.js(script)


def select(riddle, words):
    """Select `words` of the note and release the mouse on them, as a drag over them ends."""
    script = f"""(() => {{
      const walk = document.createTreeWalker(document.querySelector(".av-doc"), NodeFilter.SHOW_TEXT)
      for (let node = walk.nextNode(); node; node = walk.nextNode()) {{
        const at = node.data.indexOf({json.dumps(words)})
        if (at < 0) continue
        const range = document.createRange()
        range.setStart(node, at)
        range.setEnd(node, at + {len(words)})
        getSelection().removeAllRanges()
        getSelection().addRange(range)
        node.parentElement.dispatchEvent(new MouseEvent("mouseup", {{ bubbles: true }}))
        return true
      }}
      return false
    }})()"""
    assert riddle.js(script)
    riddle.wait(MENU_OPEN, "the menu to open")


def press(riddle, name):
    """Click the menu's button of one name."""
    at = riddle.js(BUTTONS).index(name) + 1
    riddle.page("click", f"#rd-menu [role=toolbar] button:nth-of-type({at})")


def add_field(riddle, text=""):
    """Puts `text` in the bar's one field, as typing does, and counts the input events it hears after."""
    riddle.js(f"""(() => {{
      const field = document.querySelector("#rd-field")
      field.value = {json.dumps(text)}
      field.dispatchEvent(new Event("input", {{ bubbles: true }}))
      window.inputs = 0
      field.addEventListener("input", () => {{ window.inputs += 1 }})
    }})()""")


def watch_keys(riddle):
    """Lists in `window.reached` each key that reaches the document, where the shell and the page listen."""
    riddle.js('(() => { window.reached = []; document.addEventListener("keydown", (e) => window.reached.push(e.key)) })()')


def focus_note(riddle):
    riddle.js('document.querySelector(".av-doc").focus()')
    assert riddle.js('document.activeElement === document.querySelector(".av-doc")')


# The number of the block the outline is drawn around, or null when there is none.
PLACE = f"""(() => {{
  const outline = document.querySelector("#rd-menu .rd-place")
  if (!outline) return null
  const top = outline.getBoundingClientRect().top
  return {BLOCKS}.findIndex((block) => Math.abs(block.getBoundingClientRect().top - top) < 8)
}})()"""


def test_a_selection_made_with_the_mouse_opens_the_three_calls_inside_the_window(riddle):
    riddle.open()
    assert riddle.js(MENU_OPEN) is False
    start, end = ends_of(riddle, WORDS)
    drag(riddle.page, start, end)
    riddle.wait(MENU_OPEN, "the menu to open")
    assert riddle.js(BUTTONS) == ["Riddle this", "Ask", "Draw"]
    assert riddle.js('[...document.querySelectorAll("#rd-menu button")].every((b) => b.matches("button.av-button[type=button]"))')
    left, top, right, bottom = box(riddle, 'document.querySelector("#rd-menu [role=toolbar]")')
    assert 0 <= left and right <= riddle.js("document.documentElement.clientWidth")
    assert end[1] < top and bottom <= riddle.js("innerHeight")  # under the words, and in view
    # A press elsewhere in the note drops the selection, and the menu with it.
    riddle.page("mouse", "move", str(round(start[0])), str(round(start[1] + 80)))
    riddle.page("mouse", "down")
    riddle.page("mouse", "up")
    riddle.wait(f"!({MENU_OPEN})", "the menu to close")


# def test_a_selection_in_the_last_line_above_the_bar_opens_the_menu_above_it(riddle):
#     riddle.open()
#     menu, bar, chosen = 'document.querySelector("#rd-menu [role=toolbar]")', 'document.querySelector("#rd-bar")', "getSelection().getRangeAt(0)"
#     select(riddle, WORDS)
#     _, top, _, bottom = box(riddle, chosen)
#     assert bottom < box(riddle, menu)[1]  # the window is tall: the menu stands under the words
#     # The window is made so short that the bar's top edge is right under the line of the words.
#     _, bar_top, _, bar_bottom = box(riddle, bar)
#     riddle.page("set", "viewport", "1280", str(round(bottom + 4 + bar_bottom - bar_top)))
#     riddle.wait(f"({menu}).getBoundingClientRect().bottom <= {top}", "the open menu to move above the words")
#     # Selected anew in the short window, the words open it there at once.
#     riddle.js("getSelection().removeAllRanges()")
#     riddle.wait(f"!({MENU_OPEN})", "the menu to close")
#     select(riddle, WORDS)
#     assert box(riddle, chosen)[3] + 6 > box(riddle, bar)[1]  # under the words there is no room for it
#     _, above, _, under = box(riddle, menu)
#     assert 0 <= above and under <= top
#     press(riddle, "Ask")  # nothing covers it there: a press reaches it
#     riddle.wait(f'{STORE}.target.kind === "passage"', "the target to be the passage")
#     assert riddle.js(f"{STORE}.target.quote") == WORDS


# def test_a_selection_made_with_no_mouse_opens_the_menu_once_it_is_still_and_closes_it_when_dropped(riddle):
#     riddle.open()
#     # As a touch selects: the words are selected and no mouse is released.
#     riddle.js(f"getSelection().selectAllChildren({BLOCKS}[3])")
#     riddle.wait(MENU_OPEN, "the menu to open")
#     assert riddle.js(BUTTONS) == ["Riddle this", "Ask", "Draw"]
#     riddle.js("getSelection().removeAllRanges()")
#     riddle.wait(f"!({MENU_OPEN})", "the menu to close")


# def test_ask_points_the_bar_at_the_passage_and_closes_the_menu(riddle):
#     riddle.open()
#     select(riddle, WORDS)
#     press(riddle, "Ask")
#     riddle.wait(f'{STORE}.target.kind === "passage"', "the target to be the passage")
#     target = riddle.js(f"{STORE}.target")
#     paragraph = next(n for n, line in enumerate(NOTE.splitlines(), 1) if WORDS in line)
#     assert target["quote"] == WORDS
#     assert target["lines"] == str(paragraph)
#     assert target["prefix"].endswith("faster because ") and len(target["prefix"]) <= 60
#     assert target["suffix"].startswith(" from 180 ms") and len(target["suffix"]) <= 60
#     assert riddle.js(MENU_OPEN) is False
#     assert riddle.js("getSelection().isCollapsed") is True
#     assert riddle.js(f"{STORE}.drafts") == []
#     # The field's words name the target it is on.
#     assert riddle.js('document.querySelector("#rd-field").placeholder') == "Ask about the passage"


# def test_riddle_this_and_draw_each_make_a_draft_and_draw_takes_what_was_typed(riddle):
#     riddle.open()
#     select(riddle, WORDS)
#     press(riddle, "Riddle this")  # nothing is typed in the field
#     riddle.wait(f"{STORE}.drafts.length === 1", "the first draft")
#     add_field(riddle, "show the index")
#     select(riddle, "inverted index")
#     press(riddle, "Draw")
#     riddle.wait(f"{STORE}.drafts.length === 2", "the second draft")
#     first, second = riddle.js(f"{STORE}.drafts")
#     assert {key: first[key] for key in ("call", "text", "quote")} == {"call": "challenge", "text": "Riddle this", "quote": WORDS}
#     assert {key: second[key] for key in ("call", "text", "quote")} == {
#         "call": "draw", "text": "show the index", "quote": "inverted index",
#     }
#     assert first["id"] != second["id"] and all(len(draft["id"]) == 24 for draft in (first, second))
#     assert riddle.js('document.querySelector("#rd-field").value') == ""
#     assert riddle.js("window.inputs") == 1  # the bar is told its field was emptied
#     assert riddle.js(MENU_OPEN) is False
#     assert riddle.js(f'{STORE}.target.kind') == "note"


# def test_a_reply_being_typed_stays_in_the_field_when_a_call_is_made_on_other_words(riddle):
#     made = riddle.say({"text": "By how much at p99?", "quote": WORDS})["thought"]
#     riddle.open()
#     riddle.wait('!!document.querySelector("#rd-margin .rd-card")', "the thought's card")
#     riddle.js('[...document.querySelectorAll("#rd-margin button")].find((button) => button.textContent === "Reply").click()')
#     riddle.wait(f'{STORE}.target.kind === "thought"', "the bar to be on the thought")
#     add_field(riddle, "No: the cache is warm by then.")
#     select(riddle, "inverted index")
#     press(riddle, "Riddle this")
#     riddle.wait(f"{STORE}.drafts.length === 1", "the draft")
#     draft = riddle.js(f"{STORE}.drafts[0]")
#     # The call goes with its own words: what is typed is the reply's.
#     assert {key: draft[key] for key in ("call", "text", "quote")} == {"call": "challenge", "text": "Riddle this", "quote": "inverted index"}
#     assert riddle.js('document.querySelector("#rd-field").value') == "No: the cache is warm by then."
#     assert riddle.js("window.inputs") == 0
#     assert riddle.js(f"{STORE}.target") == {"kind": "thought", "id": made}


# def test_a_passage_over_the_cap_opens_no_menu_and_says_to_select_less(riddle):
#     riddle.note.write_text(NOTE + "\n" + "word " * 700 + "\n")
#     riddle.open()
#     script = f"""(() => {{
#       const long = {BLOCKS}.at(-1)
#       getSelection().selectAllChildren(long)
#       long.dispatchEvent(new MouseEvent("mouseup", {{ bubbles: true }}))
#       return long.textContent.length
#     }})()"""
#     assert riddle.js(script) > 3000
#     riddle.wait(f'{STORE}.status === "This passage is over 3,000 characters. Select less."', "the status to say so")
#     assert riddle.js(MENU_OPEN) is False
#     # Less of it opens the menu, and the sentence about the longer passage goes.
#     select(riddle, WORDS)
#     assert riddle.js(f"{STORE}.status") == ""


# def test_the_keys_alone_open_the_menu_for_a_block_and_press_ask(riddle):
#     riddle.open()
#     add_field(riddle)
#     focus_note(riddle)
#     riddle.page("press", "ArrowDown")
#     riddle.page("press", "ArrowDown")
#     riddle.wait(f"{PLACE} === 2", "the place to be the third block")
#     # A screen reader is told the first 80 characters of the block the place moved to, in a region that is out of sight.
#     said = 'document.querySelector("#rd-menu [aria-live=polite]")'
#     riddle.wait(f"({said}).textContent === {json.dumps(THIRD[:80] + '…')}", "the place's block to be said")
#     left, top, right, bottom = box(riddle, said)
#     assert right - left <= 1 and bottom - top <= 1
#     riddle.page("press", "Enter")
#     riddle.wait(MENU_OPEN, "the menu to open")
#     riddle.wait(f'{FOCUSED} === "Riddle this"', "focus on the first button")
#     assert riddle.js(PLACE) == 2
#     assert riddle.js(f"{BLOCKS}[2].textContent") == THIRD
#     menu, block = box(riddle, 'document.querySelector("#rd-menu [role=toolbar]")'), box(riddle, f"{BLOCKS}[2]")
#     assert block[3] <= menu[1] <= block[3] + 16  # just under the block
#     watch_keys(riddle)
#     riddle.page("press", "ArrowRight")
#     riddle.wait(f'{FOCUSED} === "Ask"', "focus on Ask")
#     riddle.page("press", "Enter")
#     riddle.wait(f'{STORE}.target.kind === "passage"', "the target to be the block")
#     assert riddle.js(f"{STORE}.target.quote") == THIRD
#     assert riddle.js(MENU_OPEN) is False
#     assert riddle.js("document.activeElement.id") == "rd-field"
#     assert riddle.js("window.reached") == []  # the toolbar's keys are its own


# def test_esc_closes_the_menu_back_to_the_note_and_c_opens_no_comment_box(riddle):
#     riddle.open()
#     focus_note(riddle)
#     riddle.page("press", "ArrowDown")
#     riddle.page("press", "Space")
#     riddle.wait(f'{FOCUSED} === "Riddle this"', "focus on the first button")
#     watch_keys(riddle)
#     riddle.page("press", "Escape")
#     riddle.wait(f"!({MENU_OPEN})", "the menu to close")
#     assert riddle.js('document.activeElement === document.querySelector(".av-doc")')
#     assert riddle.js("window.reached") == []
#     assert riddle.js(PLACE) == 1  # the place is kept
#     riddle.page("press", "c")
#     assert riddle.js("window.reached") == ["c"]
#     assert riddle.page("is", "visible", "#av-comment")["visible"] is False
#     assert riddle.page("get", "attr", "#av-pick", "aria-pressed")["value"] != "true"
#     assert riddle.js(MENU_OPEN) is False


# def test_after_the_mouse_the_keys_go_on_from_where_it_was(riddle):
#     riddle.open()
#     start, end = ends_of(riddle, WORDS)
#     drag(riddle.page, start, end)
#     riddle.wait(MENU_OPEN, "the menu to open")
#     # Enter goes into the menu the selection opened: the call is on the words selected, not on their block.
#     riddle.page("press", "Enter")
#     riddle.wait(f'{FOCUSED} === "Riddle this"', "focus on the first button")
#     riddle.page("press", "Enter")
#     riddle.wait(f"{STORE}.drafts.length === 1", "the draft")
#     assert riddle.js(f"{STORE}.drafts[0].quote") == WORDS
#     assert riddle.js('document.activeElement === document.querySelector(".av-doc")')
#     # The place is the block the mouse was pressed in, so a key does not take the page back to its top.
#     riddle.page("press", "ArrowDown")
#     riddle.wait(f"{PLACE} === 3", "the place to be the block after the one pressed")


# def test_after_a_click_in_the_note_space_pages_down_and_enter_opens_the_calls_for_the_block_clicked(riddle):
#     riddle.note.write_text(NOTE + "".join(f"\nParagraph {n} of a note longer than its window.\n" for n in range(60)))
#     riddle.open(1280, 600)
#     # The keys were in use in the note just before, so the place is shown and the note has the focus.
#     focus_note(riddle)
#     riddle.page("press", "ArrowDown")
#     riddle.wait(f"{PLACE} === 1", "the place to be the second block")
#     at, _ = ends_of(riddle, WORDS)
#     drag(riddle.page, at, at)
#     riddle.wait(f"{PLACE} === null", "the place to be shown no more")
#     assert riddle.js('document.activeElement === document.querySelector(".av-doc")')
#     # Space pages down as in any document, twice, and opens nothing: two of them made a draft once.
#     for paged in (0, 1):
#         before = riddle.js("scrollY")
#         riddle.page("press", "Space")
#         riddle.wait(f"scrollY > {before}", f"the page to scroll down at Space {paged + 1}")
#     riddle.page("press", "ArrowUp")
#     assert riddle.js(MENU_OPEN) is False and riddle.js(PLACE) is None
#     assert riddle.js(f"{STORE}.drafts") == []
#     # Enter begins the keys' visit, at the block the mouse was pressed in.
#     riddle.page("press", "Enter")
#     riddle.wait(f'{FOCUSED} === "Riddle this"', "focus on the first button")
#     assert riddle.js('document.querySelector("#rd-menu [role=toolbar]").getAttribute("aria-label")').startswith("On: “The new search is faster")
#     assert riddle.js(PLACE) == 2


# def test_a_block_removed_from_the_note_leaves_the_place_on_its_last_block(riddle):
#     riddle.open()
#     riddle.js('(() => { window.thrown = []; addEventListener("error", (e) => window.thrown.push(e.message)) })()')
#     focus_note(riddle)
#     riddle.page("press", "End")
#     count = riddle.js(f"{BLOCKS}.length")
#     riddle.wait(f"{PLACE} === {count - 1}", "the place to be the last block")
#     rest, removed = NOTE.rstrip("\n").rsplit("\n\n", 1)
#     assert "We could cache" in removed
#     # The watch's first look at a new page only records its note, so a change made before that look goes
#     # unseen: the note is written again until the page shows what it holds.
#     shorter = '!document.querySelector(".av-doc").textContent.includes("We could cache")'
#     for _ in range(8):
#         riddle.note.write_text(rest + "\n")
#         if wait_for(lambda: riddle.js(shorter), "the note to be drawn again", seconds=3, fail=False):
#             break
#     else:
#         raise AssertionError("the page never showed the note as it was changed on disk")
#     riddle.wait(f"{STORE}.drawn > 0", "the store to hear of it")
#     assert riddle.js(f"{BLOCKS}.length") == count - 1
#     riddle.wait(f"{PLACE} === {count - 2}", "the place to be the last block there is")
#     riddle.page("press", "Enter")
#     riddle.wait(MENU_OPEN, "the menu to open for the last block there is")
#     assert riddle.js('document.querySelector(".av-doc").getAttribute("tabindex")') == "0"
#     assert riddle.js('document.querySelector(".av-doc").getAttribute("aria-label")') == REGION_LABEL
#     assert riddle.js("window.thrown") == []
#     assert riddle.js('!document.querySelector("#rd-menu [role=alert]")')


# def test_at_375_wide_the_menu_stays_inside_the_window(riddle):
#     riddle.open(375, 800)
#     # The word of the first paragraph that ends furthest right: a menu that began under its end would leave the window.
#     script = f"""(() => {{
#       const text = {BLOCKS}[2].firstChild
#       let best = null
#       for (const found of text.data.matchAll(/\\S+/g)) {{
#         const range = document.createRange()
#         range.setStart(text, found.index)
#         range.setEnd(text, found.index + found[0].length)
#         if (!best || range.getBoundingClientRect().right > best.getBoundingClientRect().right) best = range
#       }}
#       getSelection().removeAllRanges()
#       getSelection().addRange(best)
#       text.parentElement.dispatchEvent(new MouseEvent("mouseup", {{ bubbles: true }}))
#       return best.getBoundingClientRect().right
#     }})()"""
#     end = riddle.js(script)
#     riddle.wait(MENU_OPEN, "the menu to open")
#     left, _, right, _ = box(riddle, 'document.querySelector("#rd-menu [role=toolbar]")')
#     width = riddle.js("document.documentElement.clientWidth")
#     assert end + (right - left) > width  # it would not fit from the selection's end
#     assert 0 <= left and right <= width
#     assert riddle.js("document.documentElement.scrollWidth") <= width  # and the page grew no wider for it
#     assert riddle.js(BUTTONS) == ["Riddle this", "Ask", "Draw"]
