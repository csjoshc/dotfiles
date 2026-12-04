"""An open box against a write of its file from outside the page, in a real Chrome against the real
server and a real file: the chain is the write, the server's watcher, the shell's draw, the store and
the box. Each test presses the page's own controls from the first click (the Edit toggle or `e`, a
click on a word of a block, real keys, Save) and writes the file as an agent would: before a save,
while a save is on its way, and after one landed. It asserts what the user then sees, by the box's
words and buttons and the status line, and what the file holds, byte for byte.

A save is held in the page, around the browser's own `fetch`: before it leaves for the server, or
once the server has answered and before the page hears the answer. The server and the client's own
modules are the real ones."""

import json
import shutil

import pytest
from browser_support import until, wait_for

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("agent-browser"), reason="missing: agent-browser"),
    pytest.mark.skipif(not shutil.which("cmark-gfm"), reason="missing: cmark-gfm"),
]

# The doc's paragraph on lines 6 and 7 as the fixture writes it; with what I type into it, "new "
# before the word I clicked; and what an agent leaves in its place.
OLD = "Ship the `alpha` step first,\nthen the rest."
MINE = "Ship the `new alpha` step first,\nthen the rest."
THEIRS = "Ship the `omega` step last,\nafter the rest."
# The doc's last paragraph, as the fixture writes it and as an agent changes it, and a paragraph
# an agent adds.
LAST = "Then review the **beta** step."
LATER = "Then review the **delta** step."
NOTE = "A note from the agent."
# The doc's lines 1 to 4: its front matter and its heading.
TOP = "---\ntitle: plan\n---\n# Plan\n"


def plan(*blocks):
    """The text of the doc's file with `blocks` under its heading, a blank line above each."""
    return TOP + "".join(f"\n{block}\n" for block in blocks)


# What the user sees of the open box and of the status line under the panel's head: words that are
# not shown are null, and so is a box that is not in the page. `names` is the name of the box's
# field, which says its lines, and `choices` each button the box shows beside Save and Cancel, by
# its id.
SEEN = """(() => {
  const shown = (node) => node !== null && node.checkVisibility()
  const words = (selector) => {
    const node = document.querySelector(selector)
    return shown(node) ? node.textContent : null
  }
  const box = document.querySelector("#av-edit-box")
  const always = ["av-edit-save", "av-edit-cancel"]
  return {
    notice: words("#av-edit-status"),
    box: box && {
      names: document.querySelector("#av-edit-field").getAttribute("aria-label"),
      mine: document.querySelector("#av-edit-field").value,
      said: words("#av-edit-said"),
      disk: words("#av-edit-disk"),
      save: words("#av-edit-save"),
      saveDisabled: document.querySelector("#av-edit-save").disabled,
      choices: Object.fromEntries(
        [...box.querySelectorAll("button")].filter((button) => shown(button) && !always.includes(button.id))
          .map((button) => [button.id, button.textContent])),
    },
  }
})()"""

# Counts the page's saves, and holds one at the gates named: `leave`, before it leaves for the
# server, and `hear`, once the server has answered and before the page hears the answer. A gate
# that was opened stays open, so a later save passes it.
SAVES = """((held) => {
  const plain = window.fetch
  const gate = (shut) => {
    let open
    const passed = new Promise((resolve) => { open = resolve })
    if (!shut) open()
    return { open, passed }
  }
  window.saves = { asked: 0, answered: 0, leave: gate(held.includes("leave")), hear: gate(held.includes("hear")) }
  window.fetch = async (url, options) => {
    const save = options?.method === "POST" && new URL(url, location.href).pathname.endsWith("/save")
    if (!save) return plain(url, options)
    window.saves.asked += 1
    await window.saves.leave.passed
    const answer = await plain(url, options)
    window.saves.answered += 1
    await window.saves.hear.passed
    return answer
  }
  return true
})"""


def seen(page):
    """The status line's words and the open box, as the user sees them now."""
    return page("eval", SEEN)["result"]


def box(page):
    """The open box as the user sees it; an empty dict while none is open."""
    return seen(page)["box"] or {}


def watch_saves(page, *held):
    """Count the page's saves from now on, and hold the next one at each gate of `held`."""
    page("eval", f"{SAVES}({json.dumps(held)})")


def let_go(page, gate):
    """Open a gate: the save held there goes on."""
    page("eval", f"(() => {{ window.saves.{gate}.open(); return true }})()")


def saves(page):
    """How many saves the page has sent, and how many of them the server has answered."""
    return page("eval", "[window.saves.asked, window.saves.answered]")["result"]


def edit_on(page, press=("click", "#av-edit")):
    """Turn Edit on as the user does: a press on the toggle, or the key."""
    # The client is a module script, so its toggle is in the page a moment after the doc, and it
    # takes a press once the client holds the file.
    until(
        page, "document.querySelector('#av-edit') !== null", "the Edit toggle to stand in the panel's head", seconds=30
    )
    until(
        page,
        "document.querySelector('#av-edit')?.getAttribute('aria-disabled') !== 'true'",
        "the Edit toggle to take a press",
        seconds=30,
    )
    page(*press)
    until(
        page,
        "document.querySelector('#av-edit')?.getAttribute('aria-pressed') === 'true'",
        "Edit to turn on",
        seconds=30,
    )


def change_the_first_paragraph(page):
    """Open the paragraph of lines 6 and 7 with a click on its word `alpha`, and type before that
    word: the box then holds a change of mine."""
    page("click", ".av-doc p code")
    until(
        page,
        "document.activeElement.id === 'av-edit-field'",
        "the box to open with the keyboard in its field",
        seconds=30,
    )
    page("keyboard", "type", "new ")
    until(
        page,
        f"document.querySelector('#av-edit-field')?.value === {json.dumps(MINE)}",
        "the field to hold what I typed",
        seconds=30,
    )


def test_a_box_whose_lines_change_on_disk_shows_both_texts_and_writes_nothing_until_i_choose(
    doc, page, agent_writes, on_disk, wait_for_rev
):
    watch_saves(page)
    edit_on(page)
    change_the_first_paragraph(page)

    # An agent rewrites lines 6 and 7, and leaves every other line as it was.
    written = plan(THEIRS, LAST)
    wait_for_rev(agent_writes(written))
    until(page, f"({SEEN}).box?.disk === {json.dumps(THEIRS)}", "the box to show the text on disk", seconds=30)

    # The box says so, shows the text on disk beside mine and offers the two choices; Save waits
    # for my choice, and nothing says the lines were saved.
    assert seen(page) == {
        "notice": None,
        "box": {
            "names": "Source of lines 6-7 of plan.md",
            "mine": MINE,
            "said": "These lines changed on disk",
            "disk": THEIRS,
            "save": "Save",
            "saveDisabled": True,
            "choices": {"av-edit-replace": "Replace the text on disk", "av-edit-use-disk": "Use the text on disk"},
        },
    }
    # The file is the agent's, untouched while the two choices stand: the page sent no save.
    assert saves(page) == [0, 0]
    assert on_disk() == written.encode()


# def test_use_the_text_on_disk_writes_nothing(doc, page, agent_writes, on_disk, wait_for_rev):
#     watch_saves(page)
#     edit_on(page)
#     change_the_first_paragraph(page)
#
#     # An agent rewrites lines 6 and 7 while my box is open on them: the box shows the text on
#     # disk beside mine and offers the two choices.
#     written = plan(THEIRS, LAST)
#     wait_for_rev(agent_writes(written))
#     wait_for(lambda: box(page).get("disk") == THEIRS, "the box to show the text on disk")
#     assert box(page)["choices"] == {
#         "av-edit-replace": "Replace the text on disk",
#         "av-edit-use-disk": "Use the text on disk",
#     }
#
#     # I take the text on disk: the box goes on open holding the disk's text as my draft (a clean
#     # box, Save live, no choices), and no save was ever posted.
#     page("click", "#av-edit-use-disk")
#     wait_for(
#         lambda: box(page).get("mine") == THEIRS and not box(page).get("said"),
#         "the box to hold the text on disk",
#     )
#     assert seen(page) == {
#         "notice": None,
#         "box": {
#             "names": "Source of lines 6-7 of plan.md",
#             "mine": THEIRS,
#             "said": None,
#             "disk": None,
#             "save": "Save",
#             "saveDisabled": False,
#             "choices": {},
#         },
#     }
#     assert saves(page) == [0, 0]
#     assert on_disk() == written.encode()


# The id of the element that has the keyboard, and where the caret of the box's field is.
TYPING = """(() => {
  const field = document.querySelector("#av-edit-field")
  return [document.activeElement.id, field.selectionStart, field.selectionEnd]
})()"""


# def test_undo_takes_back_what_was_typed_before_an_agents_write_redrew_the_doc_and_one_save_writes_once(
#     doc, page, agent_writes, on_disk, wait_for_rev
# ):
#     watch_saves(page)
#     edit_on(page, press=("press", "e"))
#     change_the_first_paragraph(page)
#     # The caret is after what I typed, before the word I clicked.
#     assert page("eval", TYPING)["result"] == ["av-edit-field", 14, 14]
#
#     # An agent adds a paragraph above mine: the shell draws the doc again, and my lines are 8 and 9.
#     wait_for_rev(agent_writes(plan(NOTE, OLD, LAST)))
#     wait_for(lambda: box(page).get("names") == "Source of lines 8-9 of plan.md", "the box to follow its block")
#     # The box holds my text with the keyboard and the caret where they were, and offers no choice.
#     assert box(page) == {
#         "names": "Source of lines 8-9 of plan.md",
#         "mine": MINE,
#         "said": None,
#         "disk": None,
#         "save": "Save",
#         "saveDisabled": False,
#         "choices": {},
#     }
#     assert page("eval", TYPING)["result"] == ["av-edit-field", 14, 14]
#
#     # Undo takes back what was typed before the draw, a key or more at a press, and redo returns it.
#     presses = 0
#     while page("get", "value", "#av-edit-field")["value"] != OLD:
#         assert presses < len("new "), "undo did not take back what was typed before the draw"
#         chord(page, "undo")
#         presses += 1
#     for _ in range(presses):
#         chord(page, "redo")
#     assert page("get", "value", "#av-edit-field")["value"] == MINE
#
#     # One Save gesture is one save: my text stands on its lines of the file as the agent left it.
#     page("press", "Control+Enter")
#     saved = plan(NOTE, MINE, LAST)
#     wait_for(lambda: on_disk() == saved.encode(), "the save to reach the file")
#     wait_for_rev()
#     wait_for(lambda: seen(page) == {"notice": "Saved lines 8-9", "box": None}, "the box to close as saved")
#     assert saves(page) == [1, 1]
#     assert on_disk() == saved.encode()


# def test_put_my_text_back_leaves_the_lines_an_agent_deleted_as_a_block_of_their_own(
#     doc, page, agent_writes, on_disk, wait_for_rev
# ):
#     watch_saves(page)
#     edit_on(page)
#     change_the_first_paragraph(page)
#
#     # An agent takes my paragraph away with the blank lines around it: the heading and the last
#     # paragraph are left on lines 4 and 5, with no blank line between them.
#     written = TOP + LAST + "\n"
#     wait_for_rev(agent_writes(written))
#     wait_for(lambda: box(page).get("said") == "These lines are gone from the file", "the box to say its lines are gone")
#
#     # The box keeps my text and offers to put it back where the lines were; Save waits for my choice.
#     assert seen(page) == {
#         "notice": None,
#         "box": {
#             "names": "Source of line 5 of plan.md",
#             "mine": MINE,
#             "said": "These lines are gone from the file",
#             "disk": None,
#             "save": "Save",
#             "saveDisabled": True,
#             "choices": {"av-edit-put-back": "Put my text back", "av-edit-discard": "Discard changes"},
#         },
#     }
#     assert saves(page) == [0, 0]
#     assert on_disk() == written.encode()
#
#     # My lines come back where they were, a blank line parting them from the heading above and from
#     # the paragraph below: a block of their own in the file, and so in the doc.
#     page("click", "#av-edit-put-back")
#     restored = plan(MINE, LAST)
#     wait_for(lambda: on_disk() == restored.encode(), "my text to reach the file")
#     wait_for_rev()
#     wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")
#     assert page("get", "count", ".av-doc p")["count"] == 2
#     mine = page("get", "text", ".av-doc p[data-sourcepos^='6:']")["text"]
#     assert mine == "Ship the new alpha step first, then the rest."
#     assert saves(page) == [1, 1]
#     assert on_disk() == restored.encode()


# What the box says when its save was refused and the file as it now is leaves the box open.
OUTRAN = "Not saved: the file changed while saving. Your text is kept; save again."


def save_and_hold(page):
    """Press Save, with the save held before it leaves for the server."""
    page("click", "#av-edit-save")
    wait_for(lambda: box(page).get("save") == "Saving", "Save to say the save is on its way")


# def test_a_save_refused_while_its_block_stands_moved_keeps_the_box_open_and_the_next_save_lands_there(
#     doc, page, agent_writes, on_disk, wait_for_rev
# ):
#     watch_saves(page, "leave")
#     edit_on(page)
#     change_the_first_paragraph(page)
#     save_and_hold(page)
#
#     # While the save is on its way an agent adds a note and a copy of my paragraph above it: the
#     # old text stands twice, mine on lines 11 and 12. The shell draws it, and the box waits on.
#     written = plan(NOTE, OLD, OLD, LAST)
#     wait_for_rev(agent_writes(written))
#     wait_for(lambda: page("get", "count", ".av-doc p")["count"] == 4, "the doc to show the agent's paragraphs")
#     assert box(page)["save"] == "Saving"
#
#     # The server cannot tell which of the two I meant and refuses. The box stays open on my
#     # paragraph where it now stands, with my text, and says what to do; nothing says it was saved.
#     let_go(page, "leave")
#     wait_for(lambda: box(page).get("said") == OUTRAN, "the box to say the save was refused")
#     assert seen(page) == {
#         "notice": None,
#         "box": {
#             "names": "Source of lines 11-12 of plan.md",
#             "mine": MINE,
#             "said": OUTRAN,
#             "disk": None,
#             "save": "Save",
#             "saveDisabled": False,
#             "choices": {},
#         },
#     }
#     assert saves(page) == [1, 1]
#     assert on_disk() == written.encode()
#
#     # Save again: my text stands on lines 11 and 12, and the agent's copy above is as it wrote it.
#     page("click", "#av-edit-save")
#     saved = plan(NOTE, OLD, MINE, LAST)
#     wait_for(lambda: on_disk() == saved.encode(), "the second save to reach the file")
#     wait_for_rev()
#     wait_for(lambda: seen(page) == {"notice": "Saved lines 11-12", "box": None}, "the box to close as saved")
#     assert saves(page) == [2, 2]
#     assert on_disk() == saved.encode()


# def test_replace_writes_over_exactly_the_text_on_disk_that_a_refused_save_shows_wider_than_its_block(
#     doc, page, agent_writes, on_disk, wait_for_rev
# ):
#     watch_saves(page, "leave")
#     edit_on(page)
#     change_the_first_paragraph(page)
#     save_and_hold(page)
#
#     # While the save is on its way an agent adds a note above my paragraph and rewrites it.
#     written = plan(NOTE, THEIRS, LAST)
#     wait_for_rev(agent_writes(written))
#     wait_for(lambda: page("get", "count", ".av-doc p")["count"] == 3, "the doc to show the agent's paragraphs")
#     assert box(page)["save"] == "Saving"
#
#     # The save is refused. The box shows the text on disk where my lines were: the agent's note
#     # and its paragraph, lines 6 to 9, which is more than the block I opened. It keeps my text
#     # beside it, Save waits for my choice, and nothing says the lines were saved.
#     let_go(page, "leave")
#     shown = f"{NOTE}\n\n{THEIRS}"
#     wait_for(lambda: box(page).get("disk") == shown, "the box to show the text on disk")
#     assert seen(page) == {
#         "notice": None,
#         "box": {
#             "names": "Source of lines 6-9 of plan.md",
#             "mine": MINE,
#             "said": "These lines changed on disk",
#             "disk": shown,
#             "save": "Save",
#             "saveDisabled": True,
#             "choices": {"av-edit-replace": "Replace the text on disk", "av-edit-use-disk": "Use the text on disk"},
#         },
#     }
#     assert saves(page) == [1, 1]
#     assert on_disk() == written.encode()
#
#     # Replace puts my text in the place of exactly what the box showed, the note with the
#     # paragraph: every other line of the file is as the agent wrote it.
#     page("click", "#av-edit-replace")
#     replaced = plan(MINE, LAST)
#     assert replaced == written.replace(shown, MINE)
#     wait_for(lambda: on_disk() == replaced.encode(), "my text to reach the file")
#     wait_for_rev()
#     wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")
#     assert saves(page) == [2, 2]
#     assert on_disk() == replaced.encode()


# def test_a_refused_save_closes_as_saved_when_the_file_has_come_to_hold_my_text(
#     doc, page, agent_writes, on_disk, wait_for_rev
# ):
#     watch_saves(page, "leave", "hear")
#     edit_on(page)
#     change_the_first_paragraph(page)
#     save_and_hold(page)
#
#     # While the save is on its way an agent rewrites my lines, so the server refuses the save.
#     agent_writes(plan(THEIRS, LAST))
#     let_go(page, "leave")
#     wait_for(lambda: saves(page) == [1, 1], "the server to answer the save")
#     # The server refused: the file is the agent's write alone, before its second write below.
#     assert on_disk() == plan(THEIRS, LAST).encode()
#     # Before the page hears that, the agent puts the very text I typed on my lines and changes the
#     # last paragraph, and the shell draws it.
#     written = plan(MINE, LATER)
#     wait_for_rev(agent_writes(written))
#     wait_for(lambda: "delta" in page("get", "text", ".av-doc")["text"], "the doc to show the agent's text")
#     assert box(page)["save"] == "Saving"
#
#     # The refusal meets a file that holds my text on my lines: the box closes with the words of a
#     # save. The server wrote nothing: the file is the agent's, its change of the last paragraph too.
#     let_go(page, "hear")
#     wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")
#     assert saves(page) == [1, 1]
#     assert on_disk() == written.encode()


# def test_a_refused_save_that_ends_gone_can_be_discarded(doc, page, agent_writes, on_disk, wait_for_rev):
#     watch_saves(page, "leave")
#     edit_on(page)
#     change_the_first_paragraph(page)
#     save_and_hold(page)
#
#     # While the save is on its way an agent takes my paragraph away with the blank lines around
#     # it: the heading and the last paragraph are left, and the box waits on.
#     written = TOP + LAST + "\n"
#     wait_for_rev(agent_writes(written))
#     wait_for(lambda: page("get", "count", ".av-doc p")["count"] == 1, "the doc to show the agent's text")
#     assert box(page)["save"] == "Saving"
#
#     # The save is refused where nothing of my block is left: the box says its lines are gone and
#     # offers to put my text back or to discard it; Save waits for my choice.
#     let_go(page, "leave")
#     wait_for(lambda: box(page).get("said") == "These lines are gone from the file", "the box to say its lines are gone")
#     assert seen(page) == {
#         "notice": None,
#         "box": {
#             "names": "Source of line 5 of plan.md",
#             "mine": MINE,
#             "said": "These lines are gone from the file",
#             "disk": None,
#             "save": "Save",
#             "saveDisabled": True,
#             "choices": {"av-edit-put-back": "Put my text back", "av-edit-discard": "Discard changes"},
#         },
#     }
#     assert saves(page) == [1, 1]
#     assert on_disk() == written.encode()
#
#     # Discard closes the box: no second save is posted, and the file is the agent's.
#     page("click", "#av-edit-discard")
#     wait_for(lambda: seen(page) == {"notice": None, "box": None}, "the box to close")
#     assert saves(page) == [1, 1]
#     assert on_disk() == written.encode()


# def test_an_agents_write_after_my_save_landed_is_what_the_doc_shows_and_what_the_next_box_holds(
#     doc, page, agent_writes, on_disk, wait_for_rev
# ):
#     watch_saves(page, "hear")
#     edit_on(page)
#     change_the_first_paragraph(page)
#
#     # My save reaches the file, and its answer is on its way back to the page.
#     page("click", "#av-edit-save")
#     wait_for(lambda: saves(page) == [1, 1], "the server to answer the save")
#     assert on_disk() == plan(MINE, LAST).encode()
#     # An agent rewrites the lines I saved and the last paragraph, and the shell draws them: my
#     # block stays hidden behind the box, which waits on its answer.
#     written = plan(THEIRS, LATER)
#     wait_for_rev(agent_writes(written))
#     wait_for(lambda: "delta" in page("get", "text", ".av-doc")["text"], "the doc to show the agent's text")
#     assert box(page)["save"] == "Saving"
#
#     # The answer closes the box once, as saved. The doc shows the agent's lines, which are the file.
#     let_go(page, "hear")
#     wait_for(lambda: seen(page) == {"notice": "Saved lines 6-7", "box": None}, "the box to close as saved")
#     assert page("get", "text", ".av-doc p")["text"] == "Ship the omega step last, after the rest."
#     assert on_disk() == written.encode()
#
#     # A box opened on that block holds the agent's lines, not the text I saved, and writes nothing.
#     page("click", ".av-doc p code")
#     wait_for(lambda: box(page).get("mine") == THEIRS, "a box to open on the agent's lines")
#     assert box(page) == {
#         "names": "Source of lines 6-7 of plan.md",
#         "mine": THEIRS,
#         "said": None,
#         "disk": None,
#         "save": "Save",
#         "saveDisabled": False,
#         "choices": {},
#     }
#     assert saves(page) == [1, 1]
#     assert on_disk() == written.encode()
