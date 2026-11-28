"""The box and its lines of status in each view the shell ships, in a real Chrome against the real
server: a block edited and saved, and one whose lines changed on disk, in a window 375 px wide; and the
box's field, its buttons and both lines of status taking their look from the root's tokens, showing the
keyboard's ring and reading at WCAG AA, in both themes at 375 and 1280 px."""

import shutil

import pytest
from browser_support import wait_for
from controls_support import FIELD, PRIMARY, REFUSAL, STATUS, each_view, follows, readable, shows_keyboard_focus
from ui_live_test import LAST, MINE, THEIRS, box, change_the_first_paragraph, edit_on, plan, seen

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# Where each named element lies across the window, and how wide the page is laid out.
ACROSS = """((ids) => ({
  window: innerWidth,
  page: document.documentElement.scrollWidth,
  boxes: Object.fromEntries(ids.map((id) => {
    const r = document.getElementById(id).getBoundingClientRect()
    return [id, [r.left, r.right]]
  })),
}))"""


def fits(page, *ids):
    """Each element of `ids` lies inside the window from side to side, and nothing scrolls sideways."""
    seen_across = page("eval", f"{ACROSS}({list(ids)!r})")["result"]
    assert seen_across["page"] <= seen_across["window"], seen_across
    for name, (left, right) in seen_across["boxes"].items():
        assert 0 <= left and right <= seen_across["window"], f"{name} lies at {left}-{right}: {seen_across}"


def narrow(page, panel=False):
    """A window 375 px wide, where the panel opens folded; `panel` opens it as a user opens it there."""
    page("set", "viewport", "375", "800")
    page("eval", "new Promise((drawn) => requestAnimationFrame(() => requestAnimationFrame(() => drawn(true))))")
    wait_for(lambda: page("get", "attr", "#av-fold", "aria-expanded")["value"] == "false", "the panel to fold")
    page.shot("panel-folded")
    if panel:
        page("click", "#av-fold")


def test_at_375_px_a_block_is_edited_and_saved_and_the_box_fits_the_window(doc, page, on_disk, wait_for_rev):
    # The panel is folded, so its Edit toggle is out of sight: the key turns Edit on.
    narrow(page)
    edit_on(page, press=("press", "e"))
    change_the_first_paragraph(page)
    fits(page, "av-edit-box", "av-edit-field", "av-edit-save", "av-edit-cancel")

    page("click", "#av-edit-save")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "the save to reach the file")
    wait_for_rev()
    wait_for(lambda: box(page) == {}, "the box to close")
    # The status line is in the folded panel; the saved block's tint says it in the doc.
    wait_for(lambda: page("get", "count", ".av-doc .saved[data-sourcepos^='6:']")["count"] == 1, "the saved block's tint")
    page.shot("saved-tint")


def test_at_375_px_a_box_whose_lines_changed_on_disk_shows_both_texts_and_its_choices_in_the_window(
    doc, page, agent_writes, wait_for_rev
):
    narrow(page)
    edit_on(page, press=("press", "e"))
    change_the_first_paragraph(page)
    wait_for_rev(agent_writes(plan(THEIRS, LAST)))
    wait_for(lambda: box(page).get("disk") == THEIRS, "the box to show the text on disk")
    page.shot("both-texts")
    fits(page, "av-edit-box", "av-edit-field", "av-edit-said", "av-edit-disk", "av-edit-replace", "av-edit-use-disk")


@pytest.mark.xfail(
    strict=True,
    reason="with the panel open at 375 px the doc is a narrow column and the box very tall; closing it "
    "shortens the page, the browser's own scroll back up ends the saved notice (read.js endTint) at once",
)
def test_at_375_px_with_the_panel_open_the_status_line_says_the_lines_were_saved(doc, page, on_disk, wait_for_rev):
    narrow(page, panel=True)
    edit_on(page)
    change_the_first_paragraph(page)
    page("click", "#av-edit-save")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "the save to reach the file")
    wait_for_rev()
    wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved", seconds=5)
    page.shot("saved")


def test_the_boxs_field_buttons_and_lines_of_status_follow_the_tokens_show_focus_and_read_in_each_view(
    doc, page, agent_writes, wait_for_rev
):
    edit_on(page)
    change_the_first_paragraph(page)
    for view in each_view(page):
        follows(page, "#av-edit-field", FIELD, view)
        follows(page, "#av-edit-save", PRIMARY, view)
        readable(page, "#av-edit-field", view)
        readable(page, "#av-edit-save", view)
        readable(page, "#av-edit-cancel", view)
        # Tab from the field to Save: each shows the keyboard's ring.
        page("focus", "#av-edit-field")
        shows_keyboard_focus(page, "#av-edit-field", view)
        page("press", "Tab")
        shows_keyboard_focus(page, "#av-edit-save", view)
        page("focus", "#av-edit-field")

    # The box's own line says the lines changed on disk, as a refusal's line does.
    wait_for_rev(agent_writes(plan(THEIRS, LAST)))
    wait_for(lambda: box(page).get("said") == "These lines changed on disk", "the box to say its lines changed")
    page.shot("lines-changed")
    for view in each_view(page):
        follows(page, "#av-edit-said", REFUSAL, view)
        readable(page, "#av-edit-said", view)
        readable(page, "#av-edit-disk", view)

    # Replace saves, and the panel's line of status says so.
    page("click", "#av-edit-replace")
    wait_for(lambda: seen(page)["notice"] == "Saved lines 6-7", "the status line to say the lines were saved")
    page.shot("saved")
    for view in each_view(page):
        follows(page, "#av-edit-status", STATUS, view)
        readable(page, "#av-edit-status", view)
