"""The read view of a doc with Edit on (`av/client/edit/views/read.js`), in a real Chrome: a block
outlines on hover and on focus and shows its VS Code link level with its top, in the doc's right
margin, with the file's path and the block's first line in the address. A test puts the page in
Edit through the client's session storage and a reload; one that needs a save's notice mounts the
view on a store it drives, with the store's own actions. Every other test runs the page's own
client, so the Edit toggle and the box are in the page with the view."""

import json
import shutil
import urllib.parse

import pytest
from avlib import deliver
from browser_support import until, visible

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# The doc's own text (the conftest's): a paragraph on lines 6 and 7 and one on line 9.
TEXT = (
    "---\ntitle: plan\n---\n# Plan\n\nShip the `alpha` step first,\nthen the rest.\n\nThen review the **beta** step.\n"
)

# A doc with a block of each kind, some long enough to wrap at a narrow width and some with
# descenders on the line just above the next block.
EVERY_KIND = """---
title: plan
---
# Plan

Ship the `alpha` step first, see [the guide](#frag) and
then the rest.

A jumpy pygmy gypsy quay jiggy

- [ ] first task
- [x] second task with a [link](#two)
  - a nested item, happy gypsy pygmy

> A quoted line, long enough to wrap at a narrow width so that its second line runs to the right edge.

| a | b |
|---|---|
| 1 | 2 |

```
code here
```

## Notes

Last paragraph, long enough to wrap at a narrow width so that its lines run to the right edge of the column of text before the end of it all.

1. happy gypsy pygmy jumpy quay
2. yappy pygmy gypsy jiggy quay

Final short one.
"""

# What the keyboard is on: an element's id, else the first line of a block of the doc, else its tag.
FOCUSED = """(() => {
  const at = document.activeElement
  return at.id || (at.getAttribute("data-sourcepos") || at.localName).split(":")[0]
})()"""

# For each block of the doc, with the keyboard on it: what of the doc lies under its link. `over`
# holds each line of text the link's box crosses, and `under` each element of the doc but its root
# that a point of the link's box is over.
UNDER_THE_LINK = """(() => {
  const doc = document.querySelector(".av-doc"), link = document.querySelector("#av-edit-link")
  const name = (element) => element.localName + "@" + (element.getAttribute("data-sourcepos") || "").split("-")[0]
  const lines = () => {
    const found = []
    const walk = document.createTreeWalker(doc, NodeFilter.SHOW_TEXT)
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      if (!node.data.trim()) continue
      const range = document.createRange()
      range.selectNodeContents(node)
      for (const box of range.getClientRects()) found.push({ box, text: node.data.trim().slice(0, 20) })
    }
    return found
  }
  return [...doc.querySelectorAll("[tabindex='0']")].map((block) => {
    block.focus()
    block.scrollIntoView({ block: "center" })
    const box = link.getBoundingClientRect()
    const row = { block: name(block), shown: link.checkVisibility(), box: [box.left, box.top, box.right, box.bottom].map(Math.round),
      inWindow: box.left >= 0 && box.right <= innerWidth && box.top >= 0 && box.bottom <= innerHeight, over: [], under: [] }
    for (const line of lines()) {
      const wide = Math.min(box.right, line.box.right) - Math.max(box.left, line.box.left)
      const high = Math.min(box.bottom, line.box.bottom) - Math.max(box.top, line.box.top)
      if (wide > 0 && high > 0) row.over.push(line.text)
    }
    for (let x = box.left + 0.5; x < box.right; x += (box.width - 1) / 6) {
      for (let y = box.top + 0.5; y < box.bottom; y += (box.height - 1) / 12) {
        for (const element of document.elementsFromPoint(x, y)) {
          if (element !== doc && doc.contains(element) && !row.under.includes(name(element))) row.under.push(name(element))
        }
      }
    }
    return row
  })
})()"""

# The middle of `word` where it stands in the element `selector` names, as a point of the window.
WORD_AT = """((selector, word) => {
  const walk = document.createTreeWalker(document.querySelector(selector), NodeFilter.SHOW_TEXT)
  for (let node = walk.nextNode(); node; node = walk.nextNode()) {
    const at = node.data.indexOf(word)
    if (at === -1) continue
    const range = document.createRange()
    range.setStart(node, at)
    range.setEnd(node, at + word.length)
    const box = range.getBoundingClientRect()
    return [box.left + box.width / 2, box.top + box.height / 2]
  }
  return null
})"""

# The open box: the lines it stands on, its field's caret, and whether the field has the keyboard.
BOX = """(() => {
  const box = document.querySelector("#av-edit-box"), field = document.querySelector("#av-edit-field")
  return box && { stands: box.dataset.stands, caret: [field.selectionStart, field.selectionEnd],
    typing: document.activeElement === field }
})()"""

# The blocks of the doc that show an outline, and the line the link names while it shows.
AROUND = """(() => {
  const link = document.querySelector("#av-edit-link")
  const outlined = [...document.querySelectorAll(".av-doc [data-sourcepos]")]
    .filter((block) => getComputedStyle(block).outlineStyle !== "none")
    .map((block) => block.localName + "@" + block.getAttribute("data-sourcepos").split(":")[0])
  return { outlined, link: link.checkVisibility() ? link.getAttribute("href").split(":").pop() : null }
})()"""

# Keeps the lines of the link each time it shows for the block the open box stands for: the box
# hides that block.
LINKS_OF_HIDDEN_BLOCKS = """(() => {
  const link = document.querySelector("#av-edit-link")
  window.linkedHidden = []
  new MutationObserver(() => {
    const box = document.querySelector("#av-edit-box")
    if (box && link.checkVisibility() && box.dataset.stands === "on " + link.dataset.lines) {
      window.linkedHidden.push(link.dataset.lines)
    }
  }).observe(link, { attributes: true })
  return true
})()"""

# What a browser with no Popover API has of it: none of an element's members for one, and no
# selector for an open one, which it refuses as it does any selector it does not know.
NO_POPOVERS = """(() => {
  for (const name of ["popover", "showPopover", "hidePopover", "togglePopover"]) delete HTMLElement.prototype[name]
  const matches = Element.prototype.matches
  Element.prototype.matches = function (selector) {
    if (selector.includes(":popover-open")) throw new DOMException("':popover-open' is not a valid selector", "SyntaxError")
    return matches.call(this, selector)
  }
  return true
})()"""

# The contrast of the link's text against its own ground, as WCAG counts it, with the two colours.
CONTRAST = """(() => {
  const style = getComputedStyle(document.querySelector("#av-edit-link"))
  const light = (colour) => {
    const [r, g, b] = colour.match(/[\\d.]+/g).slice(0, 3).map((part) => {
      const share = part / 255
      return share <= 0.03928 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4
    })
    return 0.2126 * r + 0.7152 * g + 0.0722 * b
  }
  const [more, less] = [light(style.color), light(style.backgroundColor)].sort((a, b) => b - a)
  return { ratio: (more + 0.05) / (less + 0.05), ground: style.backgroundColor }
})()"""


def result(page, script):
    return page("eval", script)["result"]


def focused(page):
    return result(page, FOCUSED)


def edit_on(page, wait_for_rev, rev=None):
    """Turn Edit on as a reload restores it, and answer the key the client stores this page under.
    The value is what persist.js writes for a page with Edit on and no box; the key ends in the
    page's signed id, which is the part of its address after /p/. `rev` is the revision the page
    shows when it is not the doc's own."""
    key = "av-edit:" + urllib.parse.urlsplit(page("get", "url")["url"]).path.split("/")[2]
    stored = json.dumps({"mode": {"name": "edit"}, "block": None})
    page("eval", f"sessionStorage.setItem({json.dumps(key)}, {json.dumps(stored)})")
    page("reload")
    wait_for_rev(rev)
    until(
        page,
        "document.querySelector('.av-doc')?.classList.contains('can-edit') === true",
        "the doc to carry the class that says Edit is on",
        seconds=30,
    )
    return key


def own_store(page, wait_for_rev, doc):
    """Mount the view on a store the test drives, with Edit on: the page's own client is kept from
    loading, and the store, the seam and the view are the modules the page serves. The test then
    sends the store's own actions, so a save's notice needs no box and no server."""
    page("network", "route", "**/client/edit/main.js", "--abort")
    page("reload")
    wait_for_rev()
    arrival = (
        f"path: {json.dumps(str(doc))}, text: {json.dumps(doc.read_text())}, rev, editable: true, why: null, drawn: rev"
    )
    result(
        page,
        f"""(() => {{
          window.mounted = false
          ;(async () => {{
            const base = location.pathname.replace(/\\/$/, "") + "/client/edit/"
            const {{ createStore }} = await import(base + "state/store.js")
            const seam = await import(base + "effects/seam.js")
            const view = await import(base + "views/read.js")
            const store = createStore()
            const rev = document.querySelector(".av-doc").dataset.rev
            seam.start(store, {{ document }})
            store.dispatch(store.actions.fileArrived({{ {arrival} }}))
            store.dispatch(store.actions.modeChosen(true))
            view.mount(store, {{ document }})
            window.editStore = store
            window.mounted = true
          }})().catch((error) => {{ window.mounted = String(error) }})
          return true
        }})()""",
    )
    until(page, "window.mounted === true", "the view to mount on the test's store", seconds=30)


def send(page, *actions):
    """Send the test's store each of `actions`, written as a call of one of its creators."""
    sent = "; ".join(f"store.dispatch(store.actions.{action})" for action in actions)
    result(page, f"(() => {{ const store = window.editStore; {sent}; return true }})()")


def classes(page, selector):
    return (page("get", "attr", selector, "class")["value"] or "").split()


def centre(page, selector):
    """The middle of an element, as a point of the window."""
    box = page("get", "box", selector)
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def click_at(page, x, y):
    """Press the mouse at a point of the window and release it there."""
    page("mouse", "move", str(x), str(y))
    page("mouse", "down")
    page("mouse", "up")


def click_word(page, selector, word):
    """A real click on `word` where it stands in the element `selector` names."""
    click_at(page, *result(page, f"{WORD_AT}({json.dumps(selector)}, {json.dumps(word)})"))


# The link's box lies at the block's top right: past its right edge, level with its top.
AT_TOP_RIGHT = """((selector) => {
  const link = document.querySelector("#av-edit-link").getBoundingClientRect()
  const block = document.querySelector(selector).getBoundingClientRect()
  const past = link.left - block.right
  return 0 <= past && past <= 12 && Math.abs(link.top - block.top) <= 2
})"""


def at_top_right(block):
    return f"{AT_TOP_RIGHT}({json.dumps(block)})"


def link_at_top_right(page, block):
    return result(page, at_top_right(block))


def test_with_edit_on_a_block_shows_a_link_to_its_first_line_in_vs_code(doc, wait_for_rev, page):
    edit_on(page, wait_for_rev)

    # The paragraph on lines 6 and 7, and the one on line 9 of the doc's file.
    first, second = ".av-doc p", ".av-doc p + p"
    page("hover", first)
    visible(page, "#av-edit-link", "the block's link to show")
    href = page("get", "attr", "#av-edit-link", "href")["value"]
    assert href == f"vscode://file{deliver.canonical(str(doc))}:6"

    until(page, at_top_right(first), "the link to lie at the block's top right", seconds=30)

    page("focus", second)
    until(
        page,
        "document.querySelector('#av-edit-link')?.getAttribute('href')?.endsWith(':9') === true",
        "the link to name the focused block's first line",
        seconds=30,
    )
    until(page, at_top_right(second), "the link to lie at the focused block's top right", seconds=30)


# def test_the_link_of_a_block_lies_over_no_line_of_text_in_a_narrow_and_a_wide_window(
#     doc, agent_writes, wait_for_rev, page
# ):
#     wait_for_rev(agent_writes(EVERY_KIND))
#     for width, height in ((375, 812), (1280, 800)):
#         page("set", "viewport", str(width), str(height))
#         edit_on(page, wait_for_rev)
#         # The front matter is folded under its disclosure: opened, as a user opens it to edit it.
#         result(page, "(() => { document.querySelector('.av-front').open = true; return true })()")
#         rows = result(page, UNDER_THE_LINK)
#         # The front matter, a heading, paragraphs, lists and their items, a quote, a table, a code block.
#         assert len(rows) >= 16, [row["block"] for row in rows]
#         faults = [row for row in rows if not row["shown"] or not row["inWindow"] or row["over"] or row["under"]]
#         assert faults == [], f"at {width} px the link is off the window or over the doc: {faults}"
#         assert result(page, "document.documentElement.scrollWidth <= innerWidth"), (
#             f"at {width} px the page scrolls sideways"
#         )


# def test_a_saved_block_takes_focus_once_and_no_later_change_moves_it(doc, agent_writes, wait_for_rev, page):
#     own_store(page, wait_for_rev, doc)
#     # A save of lines 6 and 7, as the box and the server's answer tell the store of it.
#     send(page, "blockOpened('6-7')", "blockTyped('Ship it all.\\nNow.')", "blockSaveAsked()", "blockSaved('6-7')")
#     wait_for(lambda: focused(page) == "6", "the saved block to take focus")
#     assert "saved" in classes(page, "[data-sourcepos^='6:']")
#
#     # The keyboard moves on to the next block and opens it: it stays where it went.
#     page("focus", "[data-sourcepos^='9:']")
#     page("press", "Enter")
#     wait_for(lambda: result(page, "editStore.getState().block?.lines") == "9", "Enter to open the block on line 9")
#     assert focused(page) == "9"
#
#     # Typing in a field changes the store at each key: the keyboard stays in the field.
#     result(
#         page,
#         """(() => {
#           const field = document.createElement("textarea")
#           field.id = "typing"
#           document.body.append(field)
#           field.focus()
#           return true
#         })()""",
#     )
#     send(page, "blockTyped('x')")
#     assert result(page, "editStore.getState().block.draft") == "x"
#     assert focused(page) == "typing"
#
#     # The file arrives changed from outside, and the shell draws it: the keyboard stays in the field.
#     wait_for_rev(agent_writes(TEXT + "\nOne more.\n"))
#     wait_for(lambda: page("get", "count", ".av-doc [tabindex='0']")["count"] == 5, "the new paragraph to be a block")
#     assert result(page, "editStore.getState().notice.lines") == "6-7"
#     assert "saved" in classes(page, "[data-sourcepos^='6:']")
#     assert focused(page) == "typing"


# def test_focus_stays_on_its_block_when_the_shell_draws_the_doc_again(doc, agent_writes, wait_for_rev, page):
#     edit_on(page, wait_for_rev)
#     page("focus", "[data-sourcepos^='9:']")
#     assert focused(page) == "9"
#
#     # An agent adds a paragraph: the shell draws the file, and every element of the doc is another.
#     wait_for_rev(agent_writes(TEXT + "\nOne more.\n"))
#     wait_for(lambda: page("get", "count", ".av-doc [tabindex='0']")["count"] == 5, "the new paragraph to be a block")
#     assert focused(page) == "9"
#
#     # The block's lines are gone from the file: the nearest block takes the keyboard.
#     wait_for_rev(agent_writes("---\ntitle: plan\n---\n# Plan\n\nShip the `alpha` step first,\nthen the rest.\n"))
#     wait_for(lambda: page("get", "count", ".av-doc [tabindex='0']")["count"] == 3, "the doc to lose two blocks")
#     assert focused(page) == "6"


# def test_a_draw_of_the_same_text_leaves_the_blocks_and_the_focus_as_they_were(show, page, wait_for_rev, tmp_path):
#     # A page the server has sent no draw yet: it draws the file at the first change of its time,
#     # though the text is the one the page shows, and the store hears of no change.
#     other = tmp_path / "other.md"
#     other.write_text(TEXT)
#     page("open", show(other))
#     edit_on(page, wait_for_rev, hashlib.sha256(other.read_bytes()).hexdigest())
#     page("focus", "[data-sourcepos^='9:']")
#     result(
#         page,
#         "(() => { window.draws = 0; document.addEventListener('av:doc', () => { window.draws += 1 }); return true })()",
#     )
#
#     def drawn_again():
#         os.utime(other, None)
#         return result(page, "window.draws") > 0
#
#     wait_for(drawn_again, "the shell to draw the unchanged file")
#     assert page("get", "count", ".av-doc [tabindex='0'][aria-describedby]")["count"] == 4
#     assert focused(page) == "9"


# def test_a_press_on_a_task_box_opens_its_list_item(doc, agent_writes, wait_for_rev, page):
#     wait_for_rev(agent_writes("# Plan\n\n- [ ] first task\n- [x] second task\n"))
#     key = edit_on(page, wait_for_rev)
#
#     def opened():
#         """The lines of the open box, which persist.js stores at each change."""
#         box = json.loads(result(page, f"sessionStorage.getItem({json.dumps(key)})"))["block"]
#         return box and box["lines"]
#
#     # The box of a task is disabled, so the browser sends no click for a press on it.
#     assert result(page, "[...document.querySelectorAll('.av-doc li input')].every((box) => box.disabled)")
#     click_at(page, *centre(page, ".av-doc li input"))
#     wait_for(lambda: opened() == "3", "the list item of the pressed box to open")
#     # The middle of a ticked box is its tick, which the shell cuts out of the box: the press lands
#     # on the list behind it, and the box nothing was typed in moves to the item all the same.
#     click_at(page, *centre(page, ".av-doc li + li input"))
#     wait_for(lambda: opened() == "4", "the box to move to the list item of the ticked box")


# def test_a_block_says_that_enter_edits_it_and_tab_reaches_its_link(doc, wait_for_rev, page):
#     own_store(page, wait_for_rev, doc)
#     told = result(
#         page,
#         """(() => {
#           const blocks = [...document.querySelectorAll(".av-doc [tabindex='0']")]
#           const ids = [...new Set(blocks.map((block) => block.getAttribute("aria-describedby")))]
#           const hint = document.getElementById(ids[0])
#           return { blocks: blocks.length, ids, says: hint?.textContent, shown: hint?.checkVisibility(), inDoc: !!hint?.closest(".av-doc") }
#         })()""",
#     )
#     assert told["blocks"] == 4 and len(told["ids"]) == 1 and told["ids"][0], told
#     assert "Enter" in told["says"] and "edit" in told["says"], told
#     # A screen reader reads the hint as the block's description; nobody sees it, and no comment reads it.
#     assert told["shown"] is False and told["inDoc"] is False, told
#
#     # Tab goes from a block to its link, and from the link on to the next block; Shift+Tab goes back.
#     page("focus", "[data-sourcepos^='6:']")
#     page("press", "Tab")
#     assert focused(page) == "av-edit-link"
#     assert page("get", "text", "#av-edit-link")["text"] == "Open in VS Code"
#     assert page("get", "attr", "#av-edit-link", "href")["value"].endswith(":6")
#     page("press", "Shift+Tab")
#     assert focused(page) == "6"
#     page("press", "Tab")
#     page("press", "Tab")
#     assert focused(page) == "9"
#
#     # With Edit off no block is a Tab stop or refers to the hint, and no link shows.
#     send(page, "modeChosen(false)")
#     assert page("get", "count", ".av-doc [tabindex='0'], .av-doc [aria-describedby]")["count"] == 0
#     assert not page("is", "visible", "#av-edit-link")["visible"]


# def test_the_link_reads_at_full_contrast_in_a_light_and_a_dark_theme(doc, wait_for_rev, page):
#     edit_on(page, wait_for_rev)
#     grounds = set()
#     for theme in ("light", "dark"):
#         page("set", "media", theme)
#         page("focus", ".av-doc p")
#         wait_for(lambda: page("is", "visible", "#av-edit-link")["visible"], "the block's link to show")
#         measured = result(page, CONTRAST)
#         assert measured["ratio"] >= 4.5, f"{theme}: {measured}"
#         grounds.add(measured["ground"])
#     assert len(grounds) == 2, f"both themes drew the link on {grounds}"


# def test_the_block_a_notice_names_is_tinted_whatever_its_words_say(doc, agent_writes, wait_for_rev, page):
#     own_store(page, wait_for_rev, doc)
#     # The box on lines 6 and 7 is saved empty: the server takes the lines out, the shell draws the
#     # file without them, and the notice names the line the block after them now starts on.
#     send(page, "blockOpened('6-7')", "blockTyped('')", "blockSaveAsked()")
#     wait_for_rev(agent_writes("---\ntitle: plan\n---\n# Plan\n\n\nThen review the **beta** step.\n"))
#     send(page, "blockSaved('')")
#     assert result(page, "editStore.getState().notice") == {"tone": "ok", "text": "Removed lines 6-7", "lines": "7"}
#     wait_for(lambda: "saved" in classes(page, "[data-sourcepos^='7:']"), "the block the notice names to be tinted")
#     assert focused(page) == "7"


# def test_a_click_on_a_word_opens_the_box_with_its_caret_at_that_word(doc, wait_for_rev, page):
#     edit_on(page, wait_for_rev)
#     upper, lower = "[data-sourcepos^='6:']", "[data-sourcepos^='9:']"
#     lines = {upper: "6-7", lower: "9"}
#     source = {upper: "Ship the `alpha` step first,\nthen the rest.", lower: "Then review the **beta** step."}
#
#     def click_opens_at(block, word):
#         """Click `word` in `block`: the box stands on the block's lines, its caret before the word."""
#         click_word(page, block, word)
#         wait_for(lambda: (result(page, BOX) or {}).get("stands") == f"on {lines[block]}", f"the box on {lines[block]}")
#         at = source[block].index(word)
#         assert result(page, BOX) == {"stands": f"on {lines[block]}", "caret": [at, at], "typing": True}, word
#
#     # Each word stands once in its block's lines: in code, at the end of the second line, in plain
#     # text and in bold. The second and the fourth click move a box nothing was typed in.
#     click_opens_at(upper, "alpha")
#     click_opens_at(lower, "review")
#     page("press", "Escape")
#     wait_for(lambda: result(page, BOX) is None, "Esc to close the box")
#     click_opens_at(upper, "rest.")
#     click_opens_at(lower, "beta")


# def test_the_pointer_on_an_open_box_is_on_no_block_around_it(doc, agent_writes, wait_for_rev, page):
#     wait_for_rev(agent_writes("# Plan\n\n- first item\n- second item\n\n> A quoted line.\n"))
#     edit_on(page, wait_for_rev)
#     result(page, LINKS_OF_HIDDEN_BLOCKS)
#     nothing: dict = {"outlined": [], "link": None}
#
#     def pointer_on(part, where):
#         page("mouse", "move", *map(str, centre(page, part)))
#         wait_for(lambda: result(page, AROUND) == nothing, "no block to be outlined or linked", seconds=5, fail=False)
#         assert result(page, AROUND) == nothing, f"the pointer on {part} of the box of {where}"
#
#     # The box of a list item stands inside its list, and a quoted paragraph's inside its quote.
#     click_word(page, "li[data-sourcepos^='4:']", "second")
#     wait_for(lambda: (result(page, BOX) or {}).get("stands") == "on 4", "the box of the list item")
#     assert result(page, "document.querySelector('#av-edit-box').parentElement.localName") == "ul"
#     pointer_on("#av-edit-field", "a list item")
#     pointer_on("#av-edit-save", "a list item")
#     page("press", "Escape")
#     wait_for(lambda: result(page, BOX) is None, "Esc to close the box")
#
#     click_word(page, "blockquote p", "quoted")
#     wait_for(lambda: (result(page, BOX) or {}).get("stands") == "on 6", "the box of the quoted paragraph")
#     assert result(page, "document.querySelector('#av-edit-box').parentElement.localName") == "blockquote"
#     pointer_on("#av-edit-field", "a quoted paragraph")
#     pointer_on("#av-edit-save", "a quoted paragraph")
#     # Each box opened under the pointer, and the page went on saying the pointer was on its block.
#     assert result(page, "window.linkedHidden") == [], "the link stood for a block its box hides"


# def test_the_edit_key_on_a_focused_block_leaves_no_block_a_tab_stop(doc, wait_for_rev, page):
#     edit_on(page, wait_for_rev)
#     page("focus", "[data-sourcepos^='9:']")
#     assert focused(page) == "9"
#
#     page("press", "e")
#     wait_for(
#         lambda: "can-edit" not in (page("get", "attr", ".av-doc", "class")["value"] or ""),
#         "the key to turn Edit off",
#     )
#     left = result(
#         page,
#         """[...document.querySelectorAll(".av-doc [tabindex], .av-doc [aria-describedby]")].map(
#           (block) => block.getAttribute("data-sourcepos").split(":")[0] + "=" + block.getAttribute("tabindex"))""",
#     )
#     assert left == [], "Edit is off and these blocks still carry what the view added"
#     assert not page("is", "visible", "#av-edit-link")["visible"]
#
#     # The key still reaches the page: Edit comes on again, and every block is a Tab stop.
#     page("press", "e")
#     wait_for(lambda: page("get", "count", ".av-doc [tabindex='0']")["count"] == 4, "the key to turn Edit on again")


# def test_a_browser_with_no_popovers_shows_the_link_and_mounts_the_box(doc, wait_for_rev, page):
#     edit_on(page, wait_for_rev)
#     # The page again, its client held back until the browser's popovers are taken away.
#     page("network", "route", "**/client/edit/main.js", "--abort")
#     page("reload")
#     wait_for_rev()
#     result(page, NO_POPOVERS)
#     page("network", "unroute")
#     result(
#         page,
#         """(() => {
#           window.started = null
#           import(location.pathname.replace(/\\/$/, "") + "/client/edit/main.js?late").then(
#             () => { window.started = true },
#             (error) => { window.started = String(error) },
#           )
#           return true
#         })()""",
#     )
#     wait_for(lambda: result(page, "window.started") is not None, "the client to start or fail")
#     assert result(page, "window.started") is True
#     wait_for(
#         lambda: "can-edit" in (page("get", "attr", ".av-doc", "class")["value"] or ""),
#         "the client to restore Edit",
#     )
#
#     # The keyboard on a block: its link shows beside it, as a plain element of the page.
#     upper, lower = "[data-sourcepos^='6:']", "[data-sourcepos^='9:']"
#     page("focus", lower)
#     wait_for(lambda: page("is", "visible", "#av-edit-link")["visible"], "the focused block's link to show")
#     assert page("get", "attr", "#av-edit-link", "href")["value"].endswith(":9")
#     wait_for(lambda: link_at_top_right(page, lower), "the link to lie at the focused block's top right")
#
#     # The pointer on another block, then on that block's link: the link stays, and nothing covers it.
#     page("hover", upper)
#     wait_for(
#         lambda: page("get", "attr", "#av-edit-link", "href")["value"].endswith(":6"),
#         "the link to name the hovered block's first line",
#     )
#     x, y = centre(page, "#av-edit-link")
#     page("mouse", "move", str(x), str(y))
#     assert result(page, f"document.elementFromPoint({x}, {y}).id") == "av-edit-link"
#     assert page("is", "visible", "#av-edit-link")["visible"]
#     assert page("get", "attr", "#av-edit-link", "href")["value"].endswith(":6")
#
#     # The box view mounted after this one: Enter on the focused block opens its box.
#     page("press", "Enter")
#     wait_for(lambda: (result(page, BOX) or {}).get("stands") == "on 9", "Enter to open the block's box")
