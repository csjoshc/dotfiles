"""The doc page with an edit box open, in a real Chrome: what a comment quotes and where its mark
is drawn. The box stands in the doc's own tree, so these pin that its words are never taken for
the doc's."""

import shutil

import pytest
from browser_support import add_comment, comment_mode, drag, wait_for
from ui_live_test import change_the_first_paragraph, edit_on

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# The arguments of every draft the shell keeps, as it stores them for a reload.
DRAFTED = """(() => {
  const key = Object.keys(sessionStorage).find((name) => name.startsWith("av-drafts:"))
  return key ? JSON.parse(sessionStorage.getItem(key)).map((draft) => draft.args) : []
})()"""

# Words only the box shows: its head, its link and its buttons.
BOX_WORDS = ("plan.md", "lines 6-7", "Open in VS Code", "Save", "Cancel")


def test_a_comment_beside_an_open_box_quotes_only_the_docs_text(doc, page):
    edit_on(page)
    change_the_first_paragraph(page)
    comment_mode(page)
    strong = page("get", "box", ".av-doc strong")
    across = strong["y"] + strong["height"] / 2
    drag(page, (strong["x"], across), (strong["x"] + strong["width"], across))
    add_comment(page, "who reviews?")
    wait_for(lambda: len(page("eval", DRAFTED)["result"]) == 1, "the comment to be drafted")
    [args] = page("eval", DRAFTED)["result"]
    assert args["selection"] == "beta"
    quoted = args["prefix"] + args["selection"] + args["suffix"]
    leaked = [word for word in BOX_WORDS if word in quoted]
    assert not leaked, f"the comment quotes the box's own words {leaked}: {quoted!r}"
    assert args["prefix"].endswith("Then review the ")


# def test_a_comment_on_an_item_an_open_box_stands_in_names_only_the_items_words(doc, page, agent_writes, wait_for_rev):
#     wait_for_rev(agent_writes(listed(0, 0)))
#     open_box(page, wait_for_rev, "7", ITEM)
#     comment_mode(page)
#     left, top = page("eval", MARKED)["result"]["item"][:2]
#     click_at(page, (left + 30, top + 8))
#     add_comment(page, "about the first item")
#     wait_for(lambda: len(page("eval", DRAFTED)["result"]) == 1, "the comment to be drafted")
#     [args] = page("eval", DRAFTED)["result"]
#     leaked = [word for word in ("plan.md", "Open in VS Code", "Save", "Cancel") if word in args["text"]]
#     assert not leaked, f"the comment names the box's own words {leaked}: {args['text']!r}"
#     assert args["text"].startswith("first item")


# def test_a_block_an_open_box_stands_in_shows_no_second_editor_link(doc, page, agent_writes, wait_for_rev):
#     wait_for_rev(agent_writes(listed(0, 0)))
#     open_box(page, wait_for_rev, "7", ITEM)
#     left, top = page("eval", MARKED)["result"]["item"][:2]
#     # The pointer on the outer item's own words: the box in it has its own link in its head.
#     page("mouse", "move", str(left + 30), str(top + 8))
#     assert page("is", "visible", "#av-edit-box-link")["visible"]
#     assert wait_for(
#         lambda: page("is", "visible", "#av-edit-link")["visible"], "a second link to show", seconds=1, fail=False
#     ) is None, "the item the box stands in shows the margin's VS Code link beside the box's own"


# The fill of each draft's mark that shows, as the browser computes it.
FILLS = """[...document.querySelectorAll(".av-marks .av-draft")].filter((mark) => mark.checkVisibility())
  .map((mark) => getComputedStyle(mark).backgroundColor)"""


# def test_the_mark_of_an_item_an_open_box_stands_in_leaves_the_box_untinted(doc, page, agent_writes, wait_for_rev):
#     wait_for_rev(agent_writes(listed(0, 0)))
#     open_box(page, wait_for_rev, "7", ITEM)
#     comment_mode(page)
#     left, top = page("eval", MARKED)["result"]["item"][:2]
#     click_at(page, (left + 30, top + 8))
#     add_comment(page, "about the first item")
#     comment_mode(page, on=False)
#     wait_for(lambda: len(page("eval", FILLS)["result"]) == 1, "the draft's mark to show")
#     # Outlined and not filled: a tint over the box would sit over Save and Cancel too.
#     assert page("eval", FILLS)["result"] == ["rgba(0, 0, 0, 0)"]


# How the box draws its warning and a Save it holds back, as the browser computes them.
WARNING = """(() => {
  const said = document.querySelector("#av-edit-said"), save = document.querySelector("#av-edit-save")
  const style = getComputedStyle(said), before = getComputedStyle(said, "::before"), held = getComputedStyle(save)
  const ref = document.createElement("div")
  ref.style.background = "var(--error-tint, color-mix(in srgb, var(--err) 8%, var(--bg)))"
  document.body.appendChild(ref)
  const mix = getComputedStyle(ref).backgroundColor
  ref.remove()
  return { tint: style.backgroundColor, mix, icon: before.content, opacity: held.opacity, fill: held.backgroundColor,
    disabled: save.disabled }
})()"""


# def test_the_changed_on_disk_warning_is_tinted_with_an_icon_and_a_held_save_is_muted(doc, page, agent_writes, wait_for_rev):
#     edit_on(page)
#     change_the_first_paragraph(page)
#     wait_for_rev(agent_writes(plan(THEIRS, LAST)))
#     wait_for(lambda: box(page).get("disk") == THEIRS, "the box to show the text on disk")
#     drawn = page("eval", WARNING)["result"]
#     assert drawn["tint"] != "rgba(0, 0, 0, 0)", "the warning has no tint of its own"
#     # The probe computes the warning's own declaration, so the check holds whether or not the
#     # palette lane has named --error-tint yet.
#     assert drawn["tint"] == drawn["mix"], (drawn["tint"], drawn["mix"])
#     assert drawn["icon"] not in ("none", "normal", ""), "the warning has no icon"
#     # A held Save is muted: not a lighter primary, which reads as one that takes a press.
#     assert drawn["disabled"] and drawn["opacity"] == "1" and drawn["fill"] == "rgba(0, 0, 0, 0)"


# def test_a_box_on_the_front_matter_stays_in_sight_through_a_draw(doc, page, agent_writes, wait_for_rev):
#     edit_on(page)
#     # The front matter opened from its fold, and a box opened on it.
#     page("eval", "(() => { document.querySelector('.av-front').open = true; return true })()")
#     page("click", ".av-front code")
#     wait_for(lambda: page("is", "visible", "#av-edit-box")["visible"], "the box to open on the front matter")
#     # An agent changes another block: the draw brings the fold back closed.
#     wait_for_rev(agent_writes(plan(OLD, LATER)))
#     shown = "document.querySelector('#av-edit-box').checkVisibility()"
#     assert page("eval", shown)["result"], "the draw folded the open box away with the front matter"
