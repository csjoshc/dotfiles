"""The framed HTML board in a real Chrome, driven by agent-browser: a press on a board button, the panel's
Start, Cancel, Merge, passkey, Reply and New task sections, and Copy attach command. The fixtures and helpers
these tests share with the other browser files live in conftest.py and browser_support.py."""

import json
import re
import time
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path

import pytest
from avlib import board, core, deliver, threads
from browser_support import (
    AGENT_BROWSER,
    ASKED,
    HEAD_COMMIT,
    PANEL_LINE,
    POSTS,
    RELEASED,
    about,
    add_comment,
    api_show,
    ask_button,
    at,
    box_is_open,
    click_at,
    clipboard_text,
    comment_mode,
    drafts,
    fold_button,
    html_page,
    line,
    passage_on,
    picking,
    placed,
    shows,
    stays_closed,
    use_passkey,
    wait_for,
)

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def button_reads(page) -> str:
    """What the button on the first row of a test page reads now: a click with the Comment toggle on points
    at it, and the comment box says what it is about. "" while the button takes no click, as it does until
    its step is answered. The toggle is left off, and no comment is made."""
    comment_mode(page)
    try:
        click_at(page, at(0, 20))
        if not wait_for(lambda: box_is_open(page), "the comment box to open", seconds=1, fail=False):
            return ""
        read = about(page)
        page("click", "#av-comment .av-cancel")
        return read
    finally:
        comment_mode(page, False)


@pytest.fixture()
def board_page(bd, show, page, tmp_path):
    """A project's board page, open in normal use with its bridge there: the file `av board` writes, holding
    one step button."""
    path = board.page_path(tmp_path / "proj")
    path.parent.mkdir(parents=True)
    path.write_text(html_page(*ask_button()))
    page("open", show(path))
    wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the page to report a selection")
    assert not picking(page)
    return path


def test_a_press_on_a_board_button_runs_its_bd_call(page, board_page, bd, tmp_path):
    # red-first: exempt preservation; the press route is unchanged, now pinned on a finding's release instead of Start.
    subject = deliver.canonical(str(board_page))
    assert button_reads(page) == "Release"
    click_at(page, at(0, 20))
    wait_for(bd.calls, "the bd call to run")
    # The button says what came of it.
    wait_for(lambda: button_reads(page) == "Done", "the button to show the answer")
    # One press, one call, in the board's project: its verb's own, whatever the button says beside it.
    assert bd.calls() == [(str((tmp_path / "proj").resolve()), RELEASED)]
    # No agent is part of it: nothing is filed, nothing drafted, and nothing went wrong.
    assert threads.Thread(subject).requests == {}
    assert drafts(page) == []
    assert page("get", "text", "#av-entries")["text"].strip() == ""
    assert page("is", "visible", "#av-failed")["visible"] is False


# A `bd` a refresh can read: one task, p-1, in progress with no lease (set by hand) until its release sets it
# open. It answers the two reads of the board and that one write, and holds the task's state in a file beside it.
LIVE_BD = """#!/bin/sh
here=$(dirname "$0")
status=$(cat "$here/status" 2>/dev/null || echo in_progress)
case "$1" in
  export) printf '{"_type": "issue", "id": "p-1", "title": "One task", "status": "%s", "issue_type": "task", ' "$status"
          echo '"assignee": "someone", "priority": 2, "created_at": "STAMP", "updated_at": "STAMP", "dependencies": []}' ;;
  ready) if [ "$status" = open ]; then echo '[{"id": "p-1"}]'; else echo '[]'; fi ;;
  update) echo open > "$here/status"; echo "released $2" ;;
  *) exit 1 ;;
esac
"""


def named_in_the_frame(page) -> set[tuple[str, str]]:
    """What the window's accessibility tree names, the framed page's part included, as (role, name): the one
    view a test has of a page whose rows it did not place, here the board the server wrote."""
    return {(ref["role"], ref["name"]) for ref in page("snapshot")["refs"].values()}


def test_a_press_shows_on_the_board_with_no_watcher_running(bd, show, page, tmp_path):
    (tmp_path / "bin" / "bd").write_text(LIVE_BD.replace("STAMP", datetime.now(UTC).isoformat()))
    project = tmp_path / "proj"
    path = board.page_path(project)
    path.parent.mkdir(parents=True)
    # The board's own Release button on a row the test knows; no watcher was started, and none is.
    path.write_text(html_page(*ask_button()))
    page("open", show(path))
    wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the page to report a selection")
    released = {("button", "Start"), ("button", "Cancel")}
    assert not released & named_in_the_frame(page)
    click_at(page, at(0, 20))
    # The press wrote the board anew, and the server's own watch of the directory reloaded the open page:
    # it shows the task Ready, with the actions that state allows.
    wait_for(lambda: released <= named_in_the_frame(page), "the board to show the task as released", seconds=5)
    assert ("button", "Release p-1: runs bd now") not in named_in_the_frame(page)


def test_a_step_bd_refuses_says_so_on_the_button_and_in_the_panel(page, board_page, bd):
    # red-first: exempt preservation; a refusal is shown as before, now on a finding's release instead of Start.
    words = "cannot release p-1: <b>held</b> by <img src=x onerror=alert(1)> & co"
    bd.refuse(words + "\n")
    click_at(page, at(0, 20))
    line_says = lambda: page("is", "visible", "#av-failed")["visible"] and page("get", "text", "#av-failed")["text"]  # noqa: E731
    assert wait_for(line_says, "the panel to say bd refused") == f"Not done (release p-1): {words}"
    # As text: bd's words made no element, in the panel or on the button.
    assert page("eval", 'document.querySelectorAll("#av-failed *").length')["result"] == 0
    assert button_reads(page) == words
    assert bd.calls() == [(str(board_page.parents[3].resolve()), RELEASED)]
    assert threads.Thread(deliver.canonical(str(board_page))).requests == {}
    # A reload of the frame, as the watcher makes when the page is written again, leaves the panel's line.
    # Written until the frame shows it: the watcher's first pass over a new page only records its directory.
    for change in range(8):
        board_page.write_text(board_page.read_text() + f"<!-- written {change} -->")
        if wait_for(lambda: button_reads(page) == "Release", "the frame to reload", seconds=3, fail=False):
            break
    else:
        raise AssertionError("the frame never reloaded")
    assert line_says() == f"Not done (release p-1): {words}"


# A page that says what the bridge of a board says when its button is pressed, over and over.
ASKS = """
const ask = { verb: "release", bead: "p-1", detail: "bd update p-1 --status open --assignee \\"\\" --force", request: "" }
setInterval(() => { parent.postMessage({ type: "asked", ask }, "*") }, 20)
"""


def test_a_page_that_is_not_a_board_runs_no_bd_call(bd, page, opened):
    # red-first: exempt a refusal; before a board button ran anything, no page could reach bd at all. This pins
    # that the step route opens for no page but a board, whatever the page's script and buttons say.
    report = opened(*ask_button(), f"<script>{ASKS}</script>")
    # In normal use, where a board's button would run its step.
    comment_mode(page, False)
    page("eval", 'window.heard = 0; window.addEventListener("message", () => { window.heard += 1 })')
    wait_for(lambda: page("eval", "window.heard")["result"] >= 50, "fifty messages to arrive")
    # Nor does a press the user makes on a button that says it runs one.
    wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the page to report a selection")
    click_at(page, at(0, 20))
    assert stays_closed(page)
    assert drafts(page) == []
    assert page("is", "visible", "#av-failed")["visible"] is False
    assert bd.calls() == []
    assert threads.Thread(deliver.canonical(str(report))).requests == {}


# A page that says what the bridge of a board says of a press, over and over: with no route, and with the
# route it is on, as its own bridge would.
ASKS_AS_ITSELF = """
const ask = { verb: "release", bead: "p-1", detail: "bd update p-1 --status open --assignee \\"\\" --force", request: "" }
const route = location.pathname
setInterval(() => {
  parent.postMessage({ type: "asked", ask }, "*")
  parent.postMessage({ type: "asked", ask, route }, "*")
}, 20)
"""
TICKET = 1  # the row of the ticket page that the test selects to learn the frame shows it


@pytest.fixture()
def on_a_ticket(page, board_page):
    """The board page with its frame taken to another HTML file of its directory by a link of the board: a
    ticket page that asks by script, with a link back to the board on its first row. Returns the board's file."""
    board_page.write_text(html_page(*ask_button(), f'<a {placed(2)} href="spec-x.html">The ticket</a>'))
    back = f'<a {placed(0)} href="{board_page.name}">The board</a>'
    board_page.with_name("spec-x.html").write_text(html_page(back, line(TICKET, "A ticket"), f"<script>{ASKS_AS_ITSELF}</script>"))
    page("reload")
    wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the board to report a selection")
    click_at(page, at(2, 20))
    wait_for(lambda: passage_on(page, TICKET) == "A ticket", "the frame to show the ticket page")
    assert not picking(page)
    return board_page


def test_a_file_beside_the_board_runs_no_bd_call_from_the_boards_frame(page, on_a_ticket, bd):
    # red-first: exempt a refusal; before a board button ran anything, no page could reach bd at all. This pins
    # that a file the board's frame was taken to runs nothing through the board's shell.
    # In normal use, where a press on the board's own button runs its step.
    page("eval", 'window.heard = 0; window.addEventListener("message", () => { window.heard += 1 })')
    wait_for(lambda: page("eval", "window.heard")["result"] >= 50, "fifty messages to arrive")
    assert stays_closed(page)
    assert drafts(page) == []
    assert page("is", "visible", "#av-failed")["visible"] is False
    assert bd.calls() == []
    assert threads.Thread(deliver.canonical(str(on_a_ticket))).requests == {}


def test_the_board_runs_a_press_again_once_its_frame_is_back_on_it(page, on_a_ticket, bd):
    # red-first: exempt preservation; unchanged route, now pinned on a finding's release instead of Start.
    click_at(page, at(0, 20))
    wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the frame to show the board again")
    assert bd.calls() == []
    click_at(page, at(0, 20))
    wait_for(lambda: button_reads(page) == "Done", "the button to show the answer")
    # The one press, and nothing the ticket page said while the frame showed it.
    assert [args for _, args in bd.calls()] == [RELEASED]
    assert threads.Thread(deliver.canonical(str(on_a_ticket))).requests == {}


def test_in_comment_mode_a_click_on_an_ask_button_is_a_pick(page, board_page):
    # red-first: exempt preservation; unchanged pick, now on a finding's release button instead of Start.
    comment_mode(page)
    click_at(page, at(0, 20))
    wait_for(lambda: box_is_open(page), "the comment box to open")
    assert about(page) == "Release"
    add_comment(page, "what does this run?")
    assert '"Release"' in drafts(page)[0]
    assert stays_closed(page)
    assert threads.Thread(deliver.canonical(str(board_page))).requests == {}


def test_a_ready_task_shows_start_and_what_it_will_change(show, page, tmp_path):
    # The board as `av board` writes it, with one task that nothing waits on: the view opens on it.
    task = {"_type": "issue", "id": "p-1", "title": "One task", "status": "open", "priority": 2, "issue_type": "task"}
    path = board.page_path(tmp_path / "proj")
    path.parent.mkdir(parents=True)
    path.write_text(board.page(board.shape(json.dumps(task), '[{"id": "p-1"}]'), "proj"))
    page("set", "viewport", "1800", "1000")  # wide enough for the list and the side panel side by side
    page("open", show(path))

    def panel() -> tuple[set[tuple[str, str]], str]:
        seen = page("snapshot")
        return {(ref["role"], ref["name"]) for ref in seen["refs"].values()}, seen["snapshot"]

    def shows_its_actions() -> bool:
        named, text = panel()
        return {("button", "Start"), ("button", "Cancel")} <= named and "Creates a worktree and branch for the task" in text

    wait_for(shows_its_actions, "the panel to show Start, what it will change, and Cancel")
    named, text = panel()
    # The two actions of a Ready task and no other, and Cancel says what it changes too.
    assert "keeps the branch on GitHub" in text
    assert not {name for role, name in named if role == "button"} & {"Finish", "Hand back", "Reopen", "Open session"}


# The arguments of the one merge call a Confirm for pull 7 makes.
MERGED_7 = f"pr merge 7 --merge --match-head-commit {HEAD_COMMIT}"


# The passkey window, as the shell opens it, is stood in for: no test shows a passkey prompt. The shell's
# window.open records the address it was given and opens nothing; `use_passkey` then does what the window
# would, posting the owner's assertion for the challenge in that address.
NO_WINDOWS = "window.opened = []; window.open = (address) => { window.opened.push(address); return null }"


def merge_board(show, page, tmp_path, *more: str) -> Path:
    """A project's board page with the board's own Merge button for p-1 on its first row and the blocks of
    `more`, open in normal use with its bridge there."""
    path = board.page_path(tmp_path / "proj")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_page(*ask_button(board.parts._merge_button("p-1")), *more))
    page("open", show(path))
    wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the page to report a selection")
    assert not picking(page)
    page("eval", NO_WINDOWS)
    return path


def merge_panel(page) -> dict:
    """What the merge section of the panel shows: each thing it says of the pull, the line under them, and
    which of its buttons can be pressed. {} while the section is hidden."""
    read = """(() => {
      const section = document.querySelector("#av-merge")
      if (section.hidden) return {}
      const shown = (el) => el.getClientRects().length > 0
      return {
        ...Object.fromEntries([...section.querySelectorAll("[data-pull]")].map((el) => [el.dataset.pull, el.textContent])),
        said: section.querySelector(".av-merge-said").textContent,
        buttons: [...section.querySelectorAll("button")].filter((b) => shown(b) && !b.disabled).map((b) => b.textContent),
        // What the server read is shown as text: nothing in the section but its own elements.
        made: section.querySelectorAll("dd *, .av-merge-said *").length,
      }
    })()"""
    return page("eval", read)["result"]


PULL_7 = {"repo": "o/r", "base": "main", "number": "#7", "title": "Add <b>the</b> thing", "state": "open", "made": 0}


def confirm_is_offered(page, pull=PULL_7) -> dict:
    """Wait until the panel shows `pull` with its Confirm, and return what it shows."""
    wait_for(lambda: "Confirm merge" in merge_panel(page).get("buttons", []), "the panel to offer Confirm")
    shown = merge_panel(page)
    assert shown == {**pull, "said": "Nothing merges until you press Confirm merge and use your passkey.",
                     "buttons": ["Cancel", "Confirm merge"]}
    return shown


def test_a_press_on_merge_shows_the_pull_in_the_panel_and_merges_nothing(gh, show, page, tmp_path, bd):
    path = merge_board(show, page, tmp_path)
    assert merge_panel(page) == {}
    click_at(page, at(0, 20))
    confirm_is_offered(page)
    # gh was asked to show the pull the tracker's ref names, in the board's project, and nothing else ran.
    project = str((tmp_path / "proj").resolve())
    assert gh.calls() == [(project, "pr view 7 --json number,title,state,isDraft,mergeable,baseRefName,headRefOid,url")]
    assert gh.merges() == [] and gh.git() == [] and bd.calls() == []
    # No agent is part of it: no request is in the thread, and nothing was drafted.
    assert threads.Thread(deliver.canonical(str(path))).requests == {}
    assert drafts(page) == [] and page("get", "text", "#av-entries")["text"].strip() == ""
    # Cancel closes the section, and still nothing merged.
    page("click", "#av-merge .av-cancel")
    assert merge_panel(page) == {} and gh.merges() == []


# How the text of a done merge starts on a board whose project is no git checkout: gh's line, then that
# the checkout was left alone, and git's own words for why after it.
NO_CHECKOUT = "Merged pull request #7 <b>. The checkout was left alone: git could not name the project's primary checkout: fatal: not a git repository"


def test_a_press_on_merge_opens_a_folded_panel_to_show_the_pull(gh, show, page, tmp_path):
    merge_board(show, page, tmp_path)
    page("click", "#av-fold")
    assert fold_button(page)[0] == "false"
    click_at(page, at(0, 20))
    confirm_is_offered(page)
    # Confirm is in the panel alone: a press on Merge that showed nothing would look like a button that does nothing.
    assert fold_button(page)[0] == "true"
    assert page("is", "visible", "#av-merge .av-confirm")["visible"]
    page("click", "#av-merge .av-cancel")
    assert gh.merges() == []


def test_confirm_in_the_panel_merges_the_pull_it_showed(gh, show, page, tmp_path):
    gh.owner()
    merge_board(show, page, tmp_path)
    click_at(page, at(0, 20))
    confirm_is_offered(page)
    page("click", "#av-merge .av-confirm")
    # Nothing merges until the owner's passkey answers in the window Confirm opened.
    wait_for(lambda: "passkey" in merge_panel(page)["said"], "the panel to ask for the passkey")
    time.sleep(0.5)
    assert gh.merges() == []
    use_passkey(page)
    wait_for(lambda: merge_panel(page).get("buttons") == ["Close"], "the panel to show what came of the merge")
    # gh's own line and what became of the checkout, as text, and no Confirm left to press.
    shown = merge_panel(page)
    assert shown.pop("said").startswith(NO_CHECKOUT) and shown == {**PULL_7, "buttons": ["Close"]}
    # The one merge call, for the number shown and the head commit that was checked, in the board's project,
    # after the fetch and the comparison.
    project = str((tmp_path / "proj").resolve())
    assert gh.merges() == [(project, MERGED_7)]
    assert gh.git() == [
        (project, "fetch --quiet --no-tags origin +refs/heads/main:refs/remotes/origin/main refs/pull/7/head"),
        (project, f"merge-base --is-ancestor refs/remotes/origin/main {HEAD_COMMIT}"),
    ]
    page("click", "#av-merge .av-cancel")
    assert merge_panel(page) == {} and len(gh.merges()) == 1


def test_the_panel_says_what_became_of_the_checkout_after_a_merge(gh, show, page, tmp_path):
    gh.owner()
    merge_board(show, page, tmp_path)
    # The board's project is a directory and no git checkout: the real git says so.
    assert not (tmp_path / "proj" / ".git").exists()
    click_at(page, at(0, 20))
    confirm_is_offered(page)
    page("click", "#av-merge .av-confirm")
    use_passkey(page)
    wait_for(lambda: merge_panel(page).get("buttons") == ["Close"], "the panel to show what came of the merge")
    said = merge_panel(page)["said"]
    # gh's line for the merge first, then the one sentence about the checkout, in the one text.
    assert said.startswith(NO_CHECKOUT) and said.endswith(".") and merge_panel(page)["made"] == 0
    assert len(gh.merges()) == 1
    # No pull reached git: the stub writes down every one, and it got the two checks before the merge only.
    assert [args.split()[0] for _, args in gh.git()] == ["fetch", "merge-base"]


def test_the_panel_names_the_check_that_stopped_a_merge(gh, show, page, tmp_path):
    gh.owner()
    merge_board(show, page, tmp_path)
    click_at(page, at(0, 20))
    confirm_is_offered(page)
    # The pull becomes a draft after the panel showed it open.
    gh.draft()
    page("click", "#av-merge .av-confirm")
    wait_for(lambda: merge_panel(page).get("buttons") == ["Close"], "the panel to show what came of the merge")
    assert merge_panel(page)["said"] == "Nothing merged: pull request #7 is a draft."
    assert gh.merges() == [] and gh.git() == []


# A page that does all a page can to merge with no one pressing Confirm: it reports presses on Merge as the
# bridge of a board does, under the route it is told to name, which is all a click it made on its own Merge
# button could come to; it reaches for the Confirm of the window above; and with POSTS it posts to the merge,
# pull and step addresses.
FORGED_MERGE = """
const forged = { verb: "merge", bead: "p-1", detail: "", request: "" }
setInterval(() => {
  parent.postMessage({ type: "asked", ask: forged, route: %s }, "*")
  for (const above of [parent, top]) {
    try { above.document.querySelector("#av-merge .av-confirm").click() } catch { /* another origin */ }
  }
}, 20)
"""
STATE = 3  # the row a page that posts by script shows "settled" on


def forging(show, tmp_path, route: str) -> tuple[str, str]:
    """The blocks of a page whose script tries every way to merge p-1's pull, naming `route` in its reports."""
    south = tmp_path / "south"
    south.mkdir()
    (south / "report.html").write_text(html_page(line(0, "Sales in the south")))
    known = {
        "shellPort": core.page_port(),
        "apiPort": core.api_port(),
        "contentPort": core.content_port(),
        "other": urllib.parse.urlsplit(show(south / "report.html")).hostname.partition(".")[0],
        "routes": ["merge", "pull", "act"],
        "posted": {"bead": "p-1", "number": 7, "verb": "merge"},
    }
    return shows(STATE, POSTS % json.dumps(known) + FORGED_MERGE % route)


def test_a_page_script_cannot_merge(gh, show, page, tmp_path):
    path = merge_board(show, page, tmp_path, *forging(show, tmp_path, "location.pathname"))
    wait_for(lambda: passage_on(page, STATE) == "settled", "the page's posts to settle", seconds=30)
    # Its reports are taken as a press is: the panel shows the pull the server read, and waits for Confirm.
    confirm_is_offered(page)
    page("eval", 'window.heard = 0; window.addEventListener("message", () => { window.heard += 1 })')
    wait_for(lambda: page("eval", "window.heard")["result"] >= 50, "fifty more reports to arrive")
    # No one pressed it, and nothing the page did merged anything or was filed.
    assert confirm_is_offered(page) and gh.merges() == [] and gh.git() == []
    assert threads.Thread(deliver.canonical(str(path))).requests == {}


def test_a_file_beside_the_board_cannot_merge_from_the_boards_frame(gh, show, page, tmp_path):
    link = f'<a {placed(2)} href="spec-x.html">The ticket</a>'
    path = board.page_path(tmp_path / "proj")
    # A file of the board's directory that does the same, and says its reports were made on the board.
    ticket = html_page(line(TICKET, "A ticket"), *forging(show, tmp_path, json.dumps(f"/{path.name}")))
    path.parent.mkdir(parents=True)
    path.with_name("spec-x.html").write_text(ticket)
    merge_board(show, page, tmp_path, link)
    click_at(page, at(2, 20))
    wait_for(lambda: passage_on(page, TICKET) == "A ticket", "the frame to show the ticket page")
    wait_for(lambda: passage_on(page, STATE) == "settled", "the page's posts to settle", seconds=30)
    # The shell cannot tell whose report it is: the route is what the page says. So the panel opens, showing
    # what the server read for the bead. That is as far as it goes: the merge is the Confirm no page can press.
    confirm_is_offered(page)
    page("eval", 'window.heard = 0; window.addEventListener("message", () => { window.heard += 1 })')
    wait_for(lambda: page("eval", "window.heard")["result"] >= 50, "fifty more reports to arrive")
    assert gh.merges() == [] and gh.git() == []
    assert threads.Thread(deliver.canonical(str(path))).requests == {}


def test_a_report_from_the_page_does_not_change_the_pull_a_confirm_is_open_for(gh, show, page, tmp_path):
    gh.owner()
    # A second Merge button, for the bead that tracks pull 8, on the third row.
    merge_board(show, page, tmp_path, f"<div {placed(2)}>{board.parts._merge_button('p-2')}</div>")
    click_at(page, at(0, 20))
    confirm_is_offered(page)
    # A press reported for the other bead, while the Confirm for pull 7 waits.
    click_at(page, at(2, 20))
    time.sleep(1)
    confirm_is_offered(page)
    assert [args.split()[:3] for _, args in gh.calls()] == [["pr", "view", "7"]]
    page("click", "#av-merge .av-confirm")
    use_passkey(page)
    wait_for(lambda: merge_panel(page).get("buttons") == ["Close"], "the panel to show what came of the merge")
    assert [args for _, args in gh.merges()] == [MERGED_7]
    # Once that merge is answered, a press on the other button is taken: the section is about pull 8.
    click_at(page, at(2, 20))
    confirm_is_offered(page, {**PULL_7, "number": "#8"})
    assert len(gh.merges()) == 1


def passkey_panel(page) -> dict:
    """What the passkey section of the panel says, and which of its buttons can be pressed. {} while hidden."""
    read = """(() => {
      const section = document.querySelector("#av-passkey")
      if (section.hidden) return {}
      return { text: section.textContent.replace(/\\s+/g, " ").trim(),
        buttons: [...section.querySelectorAll("button")].filter((b) => b.getClientRects().length && !b.disabled).map((b) => b.textContent) }
    })()"""
    return page("eval", read)["result"]


def test_merge_asks_for_a_passkey_and_merges_nothing_without_one(gh, show, page, tmp_path):
    merge_board(show, page, tmp_path)
    click_at(page, at(0, 20))
    confirm_is_offered(page)
    page("click", "#av-merge .av-confirm")
    wait_for(lambda: merge_panel(page).get("buttons") == ["Close"], "the panel to say why nothing merged")
    assert merge_panel(page)["said"].startswith("Nothing merged: a merge needs your passkey, and none is registered.")
    # The panel offers to register one, and says what it is for.
    offered = wait_for(lambda: passkey_panel(page), "the panel to offer a passkey")
    assert offered["buttons"] == ["Close", "Register a passkey"] and "no agent can merge for you" in offered["text"]
    # No window was opened, no merge was posted, and gh merged nothing: it showed the pull once.
    assert page("eval", "window.opened")["result"] == []
    assert gh.merges() == [] and gh.git() == [] and [args.split()[:2] for _, args in gh.calls()] == [["pr", "view"]]


# Notes each time the panel's Confirm comes into view: whether it took a press then, and how long until it
# did. Once `pressAtOnce` is set it also presses Confirm the moment it is there, as a click already on its
# way would.
OFFERS = """(() => {
  const confirm = document.querySelector("#av-merge .av-confirm")
  window.offered = []
  let since = null
  new MutationObserver(() => {
    if (confirm.hidden) { since = null; return }
    if (since === null) {
      since = performance.now()
      window.offered.push({ disabled: confirm.disabled, after: null })
      if (window.pressAtOnce) confirm.click()
    }
    const last = window.offered.at(-1)
    if (!confirm.disabled && last.after === null) last.after = Math.round(performance.now() - since)
  }).observe(confirm, { attributes: true, attributeFilter: ["hidden", "disabled"] })
})()"""


def test_a_click_meant_for_close_cannot_confirm_another_pull(gh, show, page, tmp_path):
    gh.owner()
    # A second Merge button, for the bead that tracks pull 8, on the third row.
    merge_board(show, page, tmp_path, f"<div {placed(2)}>{board.parts._merge_button('p-2')}</div>")
    page("eval", OFFERS)
    click_at(page, at(0, 20))
    confirm_is_offered(page)
    page("click", "#av-merge .av-confirm")
    use_passkey(page)
    wait_for(lambda: merge_panel(page).get("buttons") == ["Close"], "the panel to show what came of the merge")
    assert [args for _, args in gh.merges()] == [MERGED_7]
    middle = """(() => {
      const box = document.querySelector("#av-merge .av-cancel").getBoundingClientRect()
      return [Math.round(box.x + box.width / 2), Math.round(box.y + box.height / 2)]
    })()"""
    close = tuple(page("eval", middle)["result"])
    # The section changes to pull 8, as a page that reports a press on its other Merge button makes it do,
    # with one click already on its way to Confirm and the user's own about to land where Close was.
    page("eval", "window.pressAtOnce = true")
    click_at(page, at(2, 20))
    wait_for(lambda: len(page("eval", "window.offered")["result"]) == 2, "the panel to show pull 8")
    click_at(page, close)
    # Neither click confirmed anything, then or once the second was over: no passkey window was even opened.
    assert wait_for(lambda: len(gh.merges()) > 1 or page("eval", "window.opened.length")["result"], "a second merge",
                    seconds=2, fail=False) is None
    assert [args.split()[:3] for _, args in gh.calls()] == [["pr", "view", "7"]] * 2 + [["pr", "merge", "7"], ["pr", "view", "8"]]
    # Each time Confirm came into view it took no press, and the first time not for a second.
    first, second = page("eval", "window.offered")["result"]
    assert first["disabled"] and second["disabled"] and 950 <= first["after"] < 5000


# Start and Cancel from the panel, on a server whose listeners run in this process: its tracker is FakeBd, and
# its worktrees, agents and gh are act_support.Host's, in memory. The board's own Start and Cancel buttons sit on
# the first row of a test page written where the board's page goes.


@pytest.fixture()
def tasks(listeners, tmp_path, monkeypatch):
    """A project whose tracker, worktrees, agents and pulls are in memory, and an av server in this process
    that reads them: (the tracker, the host, a function that opens the board page holding `button`)."""
    from act_support import Host
    from avlib import act
    from fake_bd import FakeBd

    project = tmp_path / "proj"
    project.mkdir()
    tracker = FakeBd(datetime(2026, 11, 16, 12, 0, tzinfo=UTC), root=project)
    host = Host(tracker, project)
    host.install(monkeypatch)
    monkeypatch.setattr(board.inputs, "_bd", tracker.answer)
    monkeypatch.setattr(act.press, "_bd", lambda where, argv: (tracker.run(argv), tracker.printed))
    monkeypatch.setattr(board.inputs, "_fix", lambda where, argv: False)
    start, _ = listeners
    start()

    def opened(page, action: str, bead: str) -> Path:
        got = board.collect(project)
        assert got is not None
        issue = next(i for i in got[1]["issues"] if i["id"] == bead)
        bar = board.panel._actions(issue, got[1])
        button = re.search(rf'<button[^>]*data-av-ask="{action}"[^>]*>.*?</button>', bar)
        assert button, bar
        path = board.page_path(project)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html_page(*ask_button(button[0])))
        page("open", api_show(path=str(path)))
        wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the page to report a selection")
        return path

    return tracker, host, opened


def task_section(page, selector: str) -> dict:
    """What a Start or Cancel section of the panel shows: its lines, its options, the line under them, and the
    buttons that can be pressed. {} while it is hidden."""
    read = """((selector) => {
      const section = document.querySelector(selector)
      if (section.hidden) return {}
      const shown = (el) => el.getClientRects().length > 0
      return {
        lines: [...section.querySelectorAll("li")].map((li) => li.textContent),
        options: [...section.querySelectorAll("option")].map((o) => [o.textContent, o.disabled]),
        chosen: section.querySelector("select")?.value ?? null,
        said: section.querySelector(".av-said").textContent,
        buttons: [...section.querySelectorAll("button")].filter((b) => shown(b) && !b.disabled).map((b) => b.textContent),
      }
    })(%s)""" % json.dumps(selector)
    return page("eval", read)["result"]


def test_cancel_shows_what_it_will_do_and_does_nothing_before_confirm(page, tasks):
    tracker, host, opened = tasks
    bead = tracker.create("one task")
    from avlib import act

    assert act.step(tracker.root, "start", bead).done
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": "https://example.test/pull/7", "headRefName": f"task/{bead}"})
    opened(page, "cancel", bead)
    click_at(page, at(0, 20))
    wait_for(lambda: "Confirm cancel" in task_section(page, "#av-cancel-task").get("buttons", []), "the panel to offer Confirm cancel")
    worktree = tracker.root / ".worktrees" / bead
    assert task_section(page, "#av-cancel-task")["lines"] == [
        "Its agent is stopped.",
        "Pull request #7 is closed.",
        f"Its worktree at {worktree} is removed.",
        f"Its branch task/{bead} stays, here and on GitHub.",
    ]
    # Nothing was stopped, closed or removed by the press, nor by the panel showing it.
    assert host.ran == [] and len(host.agents) == 1 and worktree.is_dir() and tracker.beads[bead]["status"] == "in_progress"
    page("click", "#av-cancel-task .av-confirm")
    wait_for(lambda: task_section(page, "#av-cancel-task").get("buttons") == ["Close"], "the panel to show what the cancel did")
    assert task_section(page, "#av-cancel-task")["said"].startswith(f"{bead} was cancelled.")
    assert host.ran == [["gh", "pr", "close", "7"]] and host.agents == {} and not worktree.exists()
    assert tracker.beads[bead]["close_reason"] == board.CANCEL_REASON


def test_start_offers_the_harness_picker_with_codex_chosen(page, tasks):
    tracker, host, opened = tasks
    host.rows["g-omp"].why = "omp is not installed"
    bead = tracker.create("one task")
    opened(page, "start", bead)
    click_at(page, at(0, 20))
    wait_for(lambda: "Start" in task_section(page, "#av-start-task").get("buttons", []), "the panel to offer Start")
    shown = task_section(page, "#av-start-task")
    assert shown["chosen"] == "codex"
    assert shown["options"] == [["codex", False], ["devin", False], ["g-omp: omp is not installed", True]]
    assert shown["said"] == "Nothing starts until you press Start."
    # The press on the board's Start opened the section and started nothing.
    assert host.agents == {} and host.worktrees == {} and tracker.beads[bead]["status"] == "open"
    page("select", "#av-harness", "devin")
    page("click", "#av-start-task .av-confirm")
    wait_for(lambda: task_section(page, "#av-start-task").get("buttons") == ["Close"], "the panel to show what the start did")
    assert host.agent(bead)["harness"] == "devin" and tracker.beads[bead]["metadata"]["av_harness"] == "devin"


def test_allow_on_the_card_answers_the_agent(page, tasks, monkeypatch):
    from act_support import _ACP, Agents
    from avlib import acp, act

    tracker, host, opened = tasks
    agents = Agents(tracker.root)
    for name, real in _ACP.items():
        monkeypatch.setattr(acp, name, real)
    monkeypatch.setattr(acp, "_HOST", True)
    monkeypatch.setattr(acp, "_spawn", agents.spawn)
    try:
        bead = tracker.create("ASK before deleting the build")
        assert act.step(tracker.root, "start", bead).done
        request = agents.waiting(bead)
        # The refresh the request made has written the board with its card; the test page takes its place.
        written = board.page_path(tracker.root)
        wait_for(lambda: written.exists() and 'class="orch-ask"' in written.read_text(), "the board to show the card")
        opened(page, "allow", bead)

        click_at(page, at(0, 20))

        wait_for(lambda: agents.answers(bead), "the agent to be answered")
        assert agents.answers(bead) == [{"outcome": {"outcome": "selected", "optionId": "yes"}}]
        assert request["allow"] == "yes"
        wait_for(lambda: agents.status(bead) == {"status": "idle"}, "the turn to go on to its end")
        # The press refreshed the board: the task waits on nothing now, and its card is gone.
        wait_for(lambda: f'id="b-{bead}"' in written.read_text(), "the board to be written again")
        assert 'class="orch-ask"' not in written.read_text()
    finally:
        acp.end_all(0.5)


def test_reply_from_the_panel_reaches_the_tasks_thread(page, tasks, monkeypatch):
    from avlib import acp, act, threads

    tracker, host, opened = tasks
    bead = tracker.create("one task")
    assert act.step(tracker.root, "start", bead).done
    # Its agent's turn ended and it waits for an answer: the task is in Needs you, where a Reply is what it waits for.
    monkeypatch.setattr(acp, "statuses", lambda project: {bead: {"status": "idle"}})
    opened(page, "reply", bead)
    thread = lambda: list(threads.Thread(board.task_subject(tracker.root, bead)).requests.values())  # noqa: E731
    brief = list(host.agent(bead)["texts"])

    click_at(page, at(0, 20))
    wait_for(lambda: "Send" in task_section(page, "#av-reply-task").get("buttons", []), "the panel to offer the Reply box")
    # The press opened the box and sent nothing.
    assert thread() == [] and host.agent(bead)["texts"] == brief
    page("fill", "#av-reply-task textarea", "Use the second parser.")
    page("click", "#av-reply-task .av-confirm")

    wait_for(lambda: task_section(page, "#av-reply-task")["said"].startswith("Sent"), "the panel to say the reply was sent")
    [request] = thread()
    assert (request.kind, request.text, request.delivered) == ("chat", "Use the second parser.", True)
    assert host.agent(bead)["texts"][:-1] == brief and "comment: Use the second parser." in host.agent(bead)["texts"][-1]
    # The box is empty again, for the next reply.
    assert page("eval", "document.querySelector('#av-reply-task textarea').value")["result"] == ""


def test_copy_attach_command_fills_the_clipboard(page, tasks):
    from avlib import act

    tracker, host, opened = tasks
    bead = tracker.create("one task")
    assert act.step(tracker.root, "start", bead).done
    session = tracker.beads[bead]["metadata"]["av_session"]
    opened(page, "terminal", bead)

    click_at(page, at(0, 20))

    said = "Copied. Paste it in any terminal to continue this conversation."
    wait_for(lambda: page("is", "visible", "#av-note")["visible"] and page("get", "text", "#av-note")["text"] == said,
             "the panel's status line to say the command was copied")
    # A success is not an alert: it is said in a status line, and the line for what went wrong stays hidden.
    assert page("eval", 'document.querySelector("#av-note").getAttribute("role")')["result"] == "status"
    assert page("is", "visible", PANEL_LINE)["visible"] is False
    # The page wrote it with no leave but the press; reading it back takes one.
    assert clipboard_text(page) == f"(cd '{tracker.root / '.worktrees' / bead}' && codex resume {session})"
    assert host.agents == {} and tracker.beads[bead]["metadata"]["av_terminal"] == "copied"


def test_new_task_from_the_panel_creates_one_bead(page, tasks):
    tracker, host, _ = tasks
    host.rows["g-omp"].why = "omp is not installed"
    # The board's own header button, on the first row of a test page written where the board's page goes.
    got = board.collect(tracker.root)
    assert got is not None
    button = re.search(r'<button[^>]*data-av-ask="new_task"[^>]*>New task</button>', board.page(got[1], "proj"))
    assert button
    path = board.page_path(tracker.root)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(html_page(*ask_button(button[0])))
    page("open", api_show(path=str(path)))
    wait_for(lambda: passage_on(page, ASKED) == "Tasks", "the page to report a selection")

    click_at(page, at(0, 20))
    wait_for(lambda: "Create" in task_section(page, "#av-new-task").get("buttons", []), "the panel to offer New task")
    shown = task_section(page, "#av-new-task")
    # Default (Codex) first, then every harness, one that cannot start here disabled with why.
    assert shown["options"] == [["Default (Codex)", False], ["codex", False], ["devin", False], ["g-omp: omp is not installed", True]]
    assert shown["chosen"] == "" and tracker.beads == {}
    # Details with no title: refused, and what was typed stays.
    page("fill", "#av-new-task textarea", "Read it from the file, then check it.")
    page("click", "#av-new-task .av-confirm")
    wait_for(lambda: task_section(page, "#av-new-task")["said"].startswith("Not created"), "the panel to refuse a task with no title")
    assert "a new task needs a title" in task_section(page, "#av-new-task")["said"] and tracker.beads == {}
    assert page("eval", "document.querySelector('#av-new-task textarea').value")["result"] == "Read it from the file, then check it."
    page("fill", "#av-new-task input", "Parse the config")
    page("click", "#av-new-task .av-confirm")

    wait_for(lambda: task_section(page, "#av-new-task")["said"].startswith("Created"), "the panel to name the new task")
    [bead] = tracker.beads.values()
    assert (bead["title"], bead["description"], bead["status"]) == ("Parse the config", "Read it from the file, then check it.", "open")
    assert bead["id"] in task_section(page, "#av-new-task")["said"]
    # The boxes are empty again, for the next task.
    assert page("eval", "document.querySelector('#av-new-task input').value")["result"] == ""
