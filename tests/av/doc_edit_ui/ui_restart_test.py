"""An open box across the page server going away and coming back, in a real Chrome against the real
server and a real file. The shell reloads the page when its stream returns, and the box is read back
from the tab's storage against the file as it then is: the draft is kept, a change made to its lines
while the server was down is shown beside it, and a save that met no server is tried again. Each test
presses the page's own controls and asserts what the box and the status line say, and the file's bytes."""

import json
import shutil

import pytest
from browser_support import until, visible, wait_for
from ui_live_test import LAST, MINE, SEEN, THEIRS, box, change_the_first_paragraph, edit_on, plan, seen

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# What a box says of a save that met no server, and what it says of lines changed on disk.
NO_ANSWER = "Not saved: the page server did not answer. Your text is kept."
CHANGED = "These lines changed on disk"


def reloaded(page, act):
    """Do `act`, and wait until the page has loaded anew: a mark left in the window is gone."""
    page("eval", "(() => { window.beforeTheReload = true; return true })()")
    act()

    def fresh():
        # The page may be between two documents as it is asked, and then answers nothing.
        try:
            return page("eval", "window.beforeTheReload === undefined")["result"]
        except AssertionError:
            return False

    wait_for(fresh, "the page to load again", seconds=40)


def box_back(page):
    """Wait for the box to stand in the page again, after a load of the page."""
    until(page, "document.querySelector('#av-edit-box') !== null", "the box to come back", seconds=30)
    visible(page, "#av-edit-box", "the box to show")


def test_a_server_restart_brings_back_the_box_with_my_text_and_a_save_after_it_lands(
    doc, page, av_server, on_disk, wait_for_rev
):
    edit_on(page)
    change_the_first_paragraph(page)
    written = on_disk()

    reloaded(page, av_server.restart)
    wait_for_rev()
    box_back(page)
    assert page("get", "attr", "#av-edit", "aria-pressed")["value"] == "true"
    assert box(page)["names"] == "Source of lines 6-7 of plan.md"
    assert box(page)["mine"] == MINE
    assert on_disk() == written

    page("click", "#av-edit-save")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "the save to reach the file")
    until(
        page, f"({SEEN}).notice === 'Saved lines 6-7' && ({SEEN}).box === null", "the box to close as saved", seconds=30
    )


def test_lines_an_agent_changed_while_the_server_was_down_are_shown_beside_my_text_when_it_returns(
    doc, page, av_server, agent_writes, on_disk, wait_for_rev
):
    edit_on(page)
    change_the_first_paragraph(page)

    # The server goes away, an agent rewrites my lines meanwhile, and the server comes back.
    av_server.stop()
    written = plan(THEIRS, LAST)
    agent_writes(written)
    reloaded(page, av_server.start)
    wait_for_rev()
    box_back(page)

    # The box holds my text, shows the agent's beside it and waits for my choice; nothing was written.
    wait_for(lambda: box(page).get("disk") == THEIRS, "the box to show the text on disk")
    assert seen(page) == {
        "notice": None,
        "box": {
            "names": "Source of lines 6-7 of plan.md",
            "mine": MINE,
            "said": CHANGED,
            "disk": THEIRS,
            "save": "Save",
            "saveDisabled": True,
            "choices": {"av-edit-replace": "Replace the text on disk", "av-edit-use-disk": "Use the text on disk"},
        },
    }
    assert on_disk() == written.encode()

    # Replace puts my text where the agent's was.
    page("click", "#av-edit-replace")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "my text to reach the file")
    wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")



def test_a_save_that_met_no_server_keeps_my_text_and_lands_when_tried_again_after_it_returns(
    doc, page, av_server, on_disk, wait_for_rev
):
    edit_on(page)
    change_the_first_paragraph(page)
    written = on_disk()

    av_server.stop()
    page("click", "#av-edit-save")
    wait_for(lambda: box(page).get("said") == NO_ANSWER, "the box to say the server did not answer")
    assert box(page)["mine"] == MINE
    assert box(page)["choices"] == {"av-edit-retry": "Try again"}
    assert on_disk() == written

    # The server returns and the page loads again: the box is back with my text and its failure.
    reloaded(page, av_server.start)
    wait_for_rev()
    box_back(page)
    assert box(page)["mine"] == MINE
    assert box(page)["said"] == NO_ANSWER
    assert box(page)["choices"] == {"av-edit-retry": "Try again"}

    page("click", "#av-edit-retry")
    wait_for(lambda: on_disk() == plan(MINE, LAST).encode(), "the save to reach the file")
    wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")



# Drops the answer of the next save once the server has given it: the page hears no answer, as when
# the connection breaks on the way back.
DROP = """(() => {
  const plain = window.fetch
  window.posts = []
  window.dropNext = true
  window.fetch = async (url, options) => {
    const save = options?.method === "POST" && new URL(url, location.href).pathname.endsWith("/save")
    if (!save) return plain(url, options)
    window.posts.push(options.body)
    const answer = await plain(url, options)
    if (window.dropNext) {
      window.dropNext = false
      throw new TypeError("Failed to fetch")
    }
    return answer
  }
  return true
})()"""


def test_a_save_whose_answer_was_lost_is_tried_again_as_the_same_save_and_writes_the_file_once(
    doc, page, on_disk, wait_for_rev
):
    # The page hears no draw of the doc, so only the save's answer can close the box.
    page("network", "route", "**/events", "--abort")
    page("reload")
    wait_for_rev()
    edit_on(page)
    change_the_first_paragraph(page)
    page("eval", DROP)

    page("click", "#av-edit-save")
    wait_for(lambda: box(page).get("said") == NO_ANSWER, "the box to say the server did not answer")
    saved = plan(MINE, LAST).encode()
    assert on_disk() == saved
    landed = doc.stat().st_mtime_ns

    # Try again sends the same save, the server knows it landed, and nothing is written again.
    page("click", "#av-edit-retry")
    wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")
    first, second = page("eval", "window.posts")["result"]
    assert json.loads(first) == json.loads(second)
    assert on_disk() == saved
    assert doc.stat().st_mtime_ns == landed


def test_a_stopped_server_is_brought_back_by_ensure(
    doc, page, av_server, wait_for_rev
):
    # ensure() is the shim's guard for the next test: a server an earlier test left stopped
    # must answer again, not merely restart when a test asks it to.
    av_server.stop()
    av_server.ensure()
    page("reload")
    wait_for_rev()

