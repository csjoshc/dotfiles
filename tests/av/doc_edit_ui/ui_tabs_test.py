"""One doc edited from more than one tab, in a real Chrome against the real server and a real file. A
tab keeps its box in its own storage: a tab closed with a box open takes the draft with it, and the
same doc opened again starts with Edit off and writes nothing. Two tabs open on one doc each save
their own lines, and a tab whose lines the other saved over shows that text beside its own."""

import shutil

import pytest
from browser_support import wait_for
from ui_live_test import LAST, LATER, MINE, OLD, box, change_the_first_paragraph, edit_on, plan, seen

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# What another tab writes over the paragraph of lines 6 and 7.
OTHER = "Ship the `other` step first,\nthen the rest."


def tabs(page):
    """The ids of the session's tabs, in their order."""
    return [tab["tabId"] for tab in page("tab", "list")["tabs"]]


def second_tab(page):
    """Open the doc in a second tab, which then has the commands, and answer the first tab's id."""
    url = page("get", "url")["url"]
    [first] = tabs(page)
    page("tab", "new", url)
    wait_for(lambda: page("get", "count", "#av-edit")["count"] == 1, "the doc to open in the second tab")
    page.shot("second-tab")
    return first


def test_a_tab_closed_with_a_box_open_leaves_the_file_as_it_was_and_the_doc_opens_again_without_it(
    doc, page, on_disk, wait_for_rev
):
    edit_on(page)
    change_the_first_paragraph(page)
    written = on_disk()

    first = second_tab(page)
    page("tab", "close", first)
    assert len(tabs(page)) == 1
    wait_for_rev()
    # The draft went with its tab: here Edit is off, no box stands, and nothing reached the file.
    wait_for(lambda: page("get", "attr", "#av-edit", "aria-disabled")["value"] != "true", "Edit to take a press")
    assert page("get", "attr", "#av-edit", "aria-pressed")["value"] == "false"
    assert seen(page) == {"notice": None, "box": None}
    assert on_disk() == written

    # The doc is edited from the new tab as from any.
    edit_on(page)
    change_the_first_paragraph(page)
    page("press", "Control+Enter")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "the save to reach the file")


def test_two_tabs_each_save_their_own_lines_of_one_doc(doc, page, on_disk, wait_for_rev):
    edit_on(page)
    change_the_first_paragraph(page)
    first = second_tab(page)

    # The second tab opens its box on the last paragraph and saves it.
    edit_on(page)
    page("click", ".av-doc strong")
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 1, "the box to open in the second tab")
    page.shot("second-tab-box")
    page("fill", "#av-edit-field", LATER)
    page("press", "Control+Enter")
    wait_for(lambda: on_disk() == plan(OLD, LATER).encode(), "the second tab's save to reach the file")
    wait_for(lambda: seen(page) == {"notice": "Saved line 9", "box": None}, "the second tab's box to close")

    # The first tab drew the file again: its box holds my text where it was, and it saves.
    page("tab", first)
    wait_for_rev()
    assert box(page)["names"] == "Source of lines 6-7 of plan.md"
    assert box(page)["mine"] == MINE
    assert box(page)["said"] is None
    page("click", "#av-edit-save")
    wait_for(lambda: on_disk() == plan(MINE, LATER).encode(), "the first tab's save to reach the file")
    wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the first tab's box to close")


def test_a_tab_whose_lines_another_tab_saved_over_shows_that_text_and_writes_nothing_until_i_choose(
    doc, page, on_disk, wait_for_rev
):
    edit_on(page)
    change_the_first_paragraph(page)
    first = second_tab(page)

    edit_on(page)
    page("click", ".av-doc p code")
    wait_for(lambda: page("get", "count", "#av-edit-box")["count"] == 1, "the box to open in the second tab")
    page.shot("second-tab-box")
    page("fill", "#av-edit-field", OTHER)
    page("press", "Control+Enter")
    written = plan(OTHER, LAST).encode()
    wait_for(lambda: on_disk() == written, "the second tab's save to reach the file")

    page("tab", first)
    wait_for_rev()
    wait_for(lambda: box(page).get("disk") == OTHER, "the first tab's box to show the other tab's text")
    page.shot("other-tab-text")
    assert box(page)["mine"] == MINE
    assert box(page)["said"] == "These lines changed on disk"
    assert box(page)["saveDisabled"] is True
    assert on_disk() == written

    page("click", "#av-edit-replace")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "my text to reach the file")
    wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")
    page.shot("saved")
