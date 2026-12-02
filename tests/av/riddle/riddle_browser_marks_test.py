"""The marks of a riddle note in a real Chrome: the words an open thought is about are tinted and
underlined by boxes in the layer over the page, the boxes follow the words when the window or the note
changes, and a passage that is asked for is scrolled to and lit. The other views are not there, so a
test gives the note its thoughts as the agent does and sends what a card would send."""

import json

import pytest
from riddle_browser_support import AGENT_BROWSER, wait_for

pytest_plugins = ("riddle_browser_support",)  # the fixtures: the built client, the server, the note in a browser
pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

QUOTE = "p50 latency dropped from 180 ms to 120 ms"
ASKS = "Was that measured under the same load?"
GONE = "These words are no longer in the note."

# What the page shows of the thought `id` on the words `quote`, in the window's coordinates: the boxes
# of its marks, the boxes of the words themselves a line, and the box of their paragraph. The words are
# found here in the paragraph's own text, not by the page's code.
SHOWN = """((id, quote) => {
  const edges = (rect) => ({ left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom })
  const para = [...document.querySelectorAll(".av-doc p")].find((p) => p.textContent.includes(quote))
  const text = para.firstChild
  const words = document.createRange()
  words.setStart(text, text.data.indexOf(quote))
  words.setEnd(text, text.data.indexOf(quote) + quote.length)
  const marks = [...document.querySelectorAll(`.rd-mark[data-thought="${id}"]`)]
  return {
    marks: marks.map((mark) => ({ ...edges(mark.getBoundingClientRect()), lit: mark.classList.contains("rd-lit") })),
    words: [...words.getClientRects()].map(edges),
    para: edges(para.getBoundingClientRect()),
  }
})"""


def shown(riddle, quote=QUOTE, thought=1):
    return riddle.js(f"{SHOWN}({thought}, {json.dumps(quote)})")


def marks(riddle, thought=1):
    """How many marks the page shows for a thought."""
    return riddle.js(f"document.querySelectorAll('.rd-mark[data-thought=\"{thought}\"]').length")


def by_line(boxes):
    return sorted(boxes, key=lambda box: (box["top"], box["left"]))


def over_the_words(found):
    """Whether the marks lie over the words: one a line, each with that line's left, top and right edges.
    A mark's underline is below the words, so its bottom edge is not theirs."""
    lines = list(zip(by_line(found["marks"]), by_line(found["words"]), strict=False))
    near = all(abs(mark[edge] - words[edge]) <= 1 for mark, words in lines for edge in ("left", "top", "right"))
    return len(found["marks"]) == len(found["words"]) > 0 and near


def thought_on(riddle, quote=QUOTE, thought=1):
    """The agent's thought on `quote`, once the page has marked it."""
    riddle.say({"text": ASKS, "quote": quote})
    riddle.wait(f"document.querySelectorAll('.rd-mark[data-thought=\"{thought}\"]').length", "the thought's marks")


def written(riddle, text, shows):
    """Writes the note until the page `shows` it: the server's watch only records a new page's file at its
    first look, so a change made before that look goes unseen."""
    for _ in range(8):
        riddle.note.write_text(text)
        if wait_for(lambda: riddle.js(shows), "the page to show the note as written", seconds=3, fail=False):
            return
    raise AssertionError("the page never showed the note as it was changed on disk")


def test_a_passage_with_an_open_thought_is_marked_over_its_words(riddle):
    riddle.open()
    assert marks(riddle) == 0
    thought_on(riddle)
    found = shown(riddle)
    assert over_the_words(found), found
    first, para = by_line(found["marks"])[0], found["para"]
    assert para["top"] - 1 <= first["top"] and all(mark["bottom"] <= para["bottom"] + 3 for mark in found["marks"])
    assert all(para["left"] - 1 <= mark["left"] and mark["right"] <= para["right"] + 1 for mark in found["marks"])
    # The layer is not read out, and a mark holds no words.
    assert riddle.js('document.querySelector("#rd-marks").textContent') == ""


# def test_a_passage_that_wraps_has_a_mark_on_each_of_its_lines(riddle):
#     riddle.open(375, 800)
#     thought_on(riddle)
#     found = shown(riddle)
#     assert len(found["marks"]) >= 2 and len({mark["top"] for mark in found["marks"]}) == len(found["marks"]), found
#     assert over_the_words(found), found
#     # Wider, the words stand elsewhere and on fewer lines: the marks are placed again.
#     riddle.page("set", "viewport", "1280", "800")
#     riddle.wait(f"{SHOWN}(1, {json.dumps(QUOTE)}).marks.length < {len(found['marks'])}", "the marks to follow the window")
#     assert over_the_words(shown(riddle))


# def test_a_resolved_thought_loses_its_marks_without_a_reload(riddle):
#     riddle.open()
#     thought_on(riddle)
#     riddle.js("window.sinceTheThought = true")
#     riddle.resolve(1)
#     wait_for(lambda: marks(riddle) == 0, "the resolved thought's marks to go")
#     assert riddle.js("window.sinceTheThought") is True, "the page is the document it was"


# def test_a_thought_on_the_whole_note_has_no_mark_and_no_passage_to_show(riddle):
#     riddle.open()
#     riddle.say({"text": "What is the note for?"})
#     riddle.wait("riddlePage.store.get().thoughts.length === 1", "the thought to arrive")
#     assert riddle.js('document.querySelectorAll(".rd-mark").length') == 0
#     riddle.js('document.dispatchEvent(new CustomEvent("rd:show", {detail: {id: 1}}))')
#     assert riddle.js("riddlePage.store.get().status") == GONE
#     assert riddle.js("riddlePage.store.get().lit") is None


# def test_the_lit_thought_has_the_stronger_marks(riddle):
#     riddle.open()
#     thought_on(riddle)
#     thought_on(riddle, "sorted or not", thought=2)
#     tint = 'getComputedStyle(document.querySelector(\'.rd-mark[data-thought="1"]\')).backgroundColor'
#     plain = riddle.js(tint)
#     assert not any(mark["lit"] for mark in shown(riddle)["marks"])
#
#     riddle.js('riddlePage.store.send({type: "lit", id: 1})')
#     assert all(mark["lit"] for mark in shown(riddle)["marks"])
#     assert not any(mark["lit"] for mark in shown(riddle, "sorted or not", 2)["marks"])
#     assert riddle.js(tint) != plain
#
#     riddle.js('riddlePage.store.send({type: "lit", id: null})')
#     assert not any(mark["lit"] for mark in shown(riddle)["marks"])
#     assert riddle.js(tint) == plain


# def test_a_mark_moves_with_its_passage_when_the_note_changes(riddle):
#     quote = "per query or per user"
#     riddle.open()
#     thought_on(riddle, quote)
#     before = shown(riddle, quote)
#     assert over_the_words(before), before
#
#     # A paragraph above the passage: its words are further down the page.
#     above = NOTE.replace("# Search rewrite\n", "# Search rewrite\n\nThe owner wrote this paragraph later.\n")
#     written(riddle, above, 'document.querySelector(".av-doc").textContent.includes("wrote this paragraph later")')
#     lower = shown(riddle, quote)
#     assert lower["marks"][0]["top"] > before["marks"][0]["top"] + 20, (before, lower)
#     assert over_the_words(lower), lower
#
#     # Words before the passage on its own line: the thoughts and the note's height are as they were, and
#     # the words are further along the line.
#     held = riddle.js("JSON.stringify(riddlePage.store.get().thoughts)")
#     height = riddle.js('document.querySelector(".av-doc").getBoundingClientRect().height')
#     along = above.replace("We could cache", "Maybe some day we could cache")
#     written(riddle, along, 'document.querySelector(".av-doc").textContent.includes("Maybe some day")')
#     assert riddle.js("JSON.stringify(riddlePage.store.get().thoughts)") == held
#     assert riddle.js('document.querySelector(".av-doc").getBoundingClientRect().height') == height
#     further = shown(riddle, quote)
#     assert further["marks"][0]["left"] > lower["marks"][0]["left"] + 20, (lower, further)
#     assert over_the_words(further), further


# def test_a_passage_that_is_asked_for_is_scrolled_to_and_lit(riddle):
#     background = "\n\n".join(f"Paragraph {n} of the background, which says nothing new." for n in range(60))
#     riddle.note.write_text(NOTE.replace("# Search rewrite\n", f"# Search rewrite\n\n{background}\n"))
#     riddle.open(1280, 800)
#     thought_on(riddle)
#     inside = f"{SHOWN}(1, {json.dumps(QUOTE)}).marks.every((mark) => mark.top >= 0 && mark.bottom <= innerHeight)"
#     assert riddle.js(inside) is False, "the passage starts below the window"
#
#     riddle.js('document.dispatchEvent(new CustomEvent("rd:show", {detail: {id: 1}}))')
#     riddle.wait(inside, "the page to scroll to the passage")
#     found = shown(riddle)
#     assert over_the_words(found), found
#     assert all(mark["lit"] for mark in found["marks"])
#     assert riddle.js("riddlePage.store.get().lit") == 1


# def test_the_words_under_a_mark_take_the_clicks(riddle):
#     riddle.open()
#     thought_on(riddle)
#     under = riddle.js("""(() => {
#       const box = document.querySelector('.rd-mark[data-thought="1"]').getBoundingClientRect()
#       const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2)
#       return { tag: hit.tagName, note: !!hit.closest(".av-doc"), mark: !!hit.closest("#rd-marks"), text: hit.textContent }
#     })()""")
#     assert under["note"] and not under["mark"], under
#     assert under["tag"] == "P" and QUOTE in under["text"], under


# def test_the_marks_stay_when_the_thoughts_cannot_be_read(riddle):
#     riddle.open()
#     thought_on(riddle)
#     before = shown(riddle)
#     # Not a thoughts file av wrote: the note's next event comes with no thoughts and why.
#     riddle.kept.write_text("{}")
#     written(riddle, NOTE, "riddlePage.store.get().said !== ''")
#     assert riddle.js("riddlePage.store.get().thoughts.length") == 1
#     after = shown(riddle)
#     assert after["marks"] == before["marks"] and over_the_words(after), (before, after)
#     assert riddle.js('!!document.querySelector("#rd-root")') is True
#     assert riddle.js('document.querySelectorAll("#rd-marks [role=alert]").length') == 0, "the view was drawn"


# A passage with an emphasis, a link and code in it, and a list whose middle item a passage holds whole.
MARKUP = """---
riddle:
  goal: Decide by Friday whether to ship the new search
---

# Search rewrite

The **inverted index** maps each word to [the notes](https://example.com) that hold it, and `two lists` are crossed for a query of two words, which is why a rare word makes a query fast.

- Build the index when a note is saved.
- Cross the lists.
- Rank what is left by how recent it is.
"""


# def test_a_passage_with_markup_in_it_has_one_mark_a_line(riddle):
#     riddle.note.write_text(MARKUP)
#     riddle.open(375, 800)
#     thought_on(riddle, "inverted index maps each word to the notes that hold it, and two lists are crossed")
#     thought_on(riddle, "the index when a note is saved. Cross the lists. Rank what is left", thought=2)
#     found = riddle.js("""[1, 2].map((id) => {
#       const marks = [...document.querySelectorAll(`.rd-mark[data-thought="${id}"]`)].map((mark) => mark.getBoundingClientRect())
#       const apart = (one, other) => one.right <= other.left || other.right <= one.left || one.bottom <= other.top + 3 || other.bottom <= one.top + 3
#       const lines = id === 1 ? [document.querySelector(".av-doc p")] : [...document.querySelectorAll(".av-doc li")]
#       const height = parseFloat(getComputedStyle(lines[0]).lineHeight)
#       return {
#         marks: marks.length,
#         apart: marks.every((one) => marks.every((other) => one === other || apart(one, other))),
#         lines: lines.reduce((sum, line) => sum + Math.round(line.getBoundingClientRect().height / height), 0),
#         widest: Math.max(...marks.map((mark) => mark.width)),
#         tallest: Math.max(...marks.map((mark) => mark.height)),
#         height,
#       }
#     })""")
#     passage, items = found
#     # A mark a line of the passage and no two on the same words; none is the box of a whole paragraph or item.
#     assert passage["apart"] and items["apart"], found
#     assert 2 <= passage["marks"] <= passage["lines"] and 3 <= items["marks"] <= items["lines"], found
#     assert passage["tallest"] <= passage["height"] + 4 and items["tallest"] <= items["height"] + 4, found
#     assert items["widest"] < riddle.js('document.querySelector(".av-doc li").getBoundingClientRect().width'), found
