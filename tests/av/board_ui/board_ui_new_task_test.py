"""The New task modal in a real Chrome driven by agent-browser: each check of the ticket's
acceptance table on the seeded board. The header's New task opens a dialog over the page with a
repo select, a title, the details and the agent; Create posts one /create and the task lands in
Ready through the board's live event, selected and in view. A starting state is reached through the
address or an id of the frame, never through a control another ticket draws. The seeded board and
the page come from this directory's conftest; agent-browser and the runtime's packages or the file
skips.
"""

import json
import threading
import time
from types import SimpleNamespace

import pytest
from avlib import passkey
from avlib import tracker as tracker
from avlib.act import hooks, messages
from avlib.board import joined
from avlib.routes import board_stream, shell
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import store_state as _state
from board_ui_support import tasks as _tasks
from board_waits import settled
from browser_support import make_fixtures, wait_for
from fake_acp import FakeAgent


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a create's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])


@pytest.fixture()
def held_create():
    """The /create route's answer held back until `release()`: `seen` is each body the page posted,
    in order. A create held this way is out while the test drives the dialog."""
    seen: list[dict] = []
    gate = threading.Event()
    route = shell._POSTS["/create"]

    def answer(row, body):
        seen.append(body)
        gate.wait(30)
        return route(row, body)

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS["/create"] = answer
    try:
        yield SimpleNamespace(seen=seen, release=gate.set)
    finally:
        gate.set()
        shell._POSTS["/create"] = route


def _field(page, element_id: str) -> str:
    """The text a field of the dialog holds."""
    return page("get", "value", f"#{element_id}")["value"]


def _focused(page) -> str:
    """The id of the element that holds the focus, or its tag when it has no id."""
    return _js(page, "document.activeElement?.id || document.activeElement?.tagName || 'none'")


def _note(page, element_id: str) -> str:
    """What a status line of the dialog says, or "" while it is not drawn."""
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _open_dialog(page) -> None:
    """Open New task from the header once the board's repos are in — the tool is off until the board's
    first answer, and a press before it opens nothing — and wait for its title field, which focus
    starts in."""
    wait_for(
        lambda: _js(page, "window.__board ? window.__board.getState().repos.length > 0 : false"),
        "the board's repos",
    )
    page("click", "#header-new-task")
    wait_for(lambda: _in_page(page, "new-task-title"), "the dialog's title")


def _plan_landed(page) -> None:
    """Wait for the create plan the dialog asks for: the caps and the agents it carries."""
    wait_for(
        lambda: _js(page, "document.querySelectorAll('#new-task-agent option').length > 0"),
        "the create plan",
    )


def _landed_done(page) -> None:
    """Wait for the created task's landed line, press Done, wait for the dialog to close."""
    wait_for(lambda: _in_page(page, "new-task-landed"), "the landed line")
    page("click", "#new-task-done")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")


def _creates(seed, repo: int = 0) -> list[list[str]]:
    """The `bd create` calls the repo's tracker took: what a post of the dialog's Create runs."""
    return [argv for _, argv in seed.repos[repo].tracker.calls if argv[:2] == ["bd", "create"]]


def _card_of(view: dict) -> str:
    """The element id of the card a task's view draws."""
    return f"card-{view['short']}"


def test_new_task_opens_as_a_modal(board_at):
    page, _seed = board_at()
    wait_for(lambda: _in_page(page, "app-header"), "the board")
    assert _js(page, "document.documentElement.dataset.avPanel") == "folded"
    _open_dialog(page)
    wait_for(lambda: _focused(page) == "new-task-title", "the focus in the title")
    dialog = "document.getElementById('new-task-dialog')"
    assert _js(page, f"{dialog}.getAttribute('role')") == "dialog"
    # A modal: what is outside it takes no presses while it is open.
    wait_for(
        lambda: _js(page, "document.querySelector('[data-base-ui-inert]') !== null"),
        "the page outside the dialog inert",
    )
    assert _js(page, f"!{dialog}.closest('[data-base-ui-inert]')")
    assert _js(page, "document.documentElement.dataset.avPanel") == "folded"


def test_create_lands_in_ready_in_the_chosen_repo(board_at):
    page, _seed = board_at()
    _open_dialog(page)
    page("select", "#new-task-repo", "south")
    page("fill", "#new-task-title", "The modal's first task")
    page("fill", "#new-task-details", "The details the modal filed.")
    page("click", "#new-task-create")
    _landed_done(page)
    view = lambda: next((v for v in _tasks() if v["title"] == "The modal's first task"), None)
    wait_for(lambda: view() is not None, "the task in the second repo's tracker")
    made = view()
    assert made is not None
    assert made["repo"] == "south" and made["column"] == "todo"
    wait_for(lambda: _in_page(page, _card_of(made)), "the card through the live event")
    wait_for(lambda: _state(page, "state.selected") == made["uid"], "the new card selected")
    assert "selected" in _js(page, f"document.getElementById({_card_of(made)!r}).className")
    in_view = (
        f"(() => {{ const r = document.getElementById({_card_of(made)!r}).getBoundingClientRect();"
        " return r.top >= 0 && r.bottom <= innerHeight; })()"
    )
    assert _js(page, in_view), "the card scrolled into view"
    bead = _seed.repos[1].tracker.bd.beads[made["id"]]
    assert bead["description"] == "The details the modal filed."



def test_a_refused_create_keeps_the_dialog(board_at, seeded, monkeypatch):
    seeded()
    before = tracker.run
    monkeypatch.setattr(
        tracker, "run", lambda project, argv: (1, "the tracker refuses the create") if argv[:2] == ["bd", "create"] else before(project, argv)
    )
    page, _ = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "Refused work")
    page("fill", "#new-task-details", "Kept text.")
    page("click", "#new-task-create")
    wait_for(lambda: "the tracker refuses the create" in _note(page, "new-task-said"), "the refusal to show")
    assert _in_page(page, "new-task-dialog")
    assert _field(page, "new-task-title") == "Refused work"
    assert _field(page, "new-task-details") == "Kept text."



def test_the_title_is_capped(board_at):
    page, _seed = board_at()
    _open_dialog(page)
    _plan_landed(page)
    page("fill", "#new-task-title", "x" * (messages.TITLE_CAP + 20))
    assert len(_field(page, "new-task-title")) == messages.TITLE_CAP



def test_enter_during_composition_creates_nothing(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "half composed")
    _js(
        page,
        "document.getElementById('new-task-title').dispatchEvent("
        "new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true})); 'sent'",
    )
    settled(page)
    assert _creates(seed) == []
    assert _field(page, "new-task-title") == "half composed"
    assert _in_page(page, "new-task-dialog")



def test_an_empty_title_creates_nothing(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _open_dialog(page)
    page("click", "#new-task-create")
    wait_for(lambda: "title" in _note(page, "new-task-title-note").lower(), "the note a title is needed")
    settled(page)
    assert _creates(seed) == []
    assert _focused(page) == "new-task-title"
    assert _in_page(page, "new-task-dialog")



def test_a_closed_dialog_keeps_its_draft(board_at):
    page, _seed = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "A draft title")
    page("fill", "#new-task-details", "Draft details here.")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "Esc to close the dialog")
    _open_dialog(page)
    assert _field(page, "new-task-title") == "A draft title"
    assert _field(page, "new-task-details") == "Draft details here."



def test_the_repo_follows_the_filter(board_at):
    page, _seed = board_at("repo=south")
    _open_dialog(page)
    assert _field(page, "new-task-repo") == "south"
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")
    page, _seed = board_at()
    _open_dialog(page)
    assert _field(page, "new-task-repo") == "north"



def test_cmd_enter_creates_from_the_details(board_at):
    page, _seed = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "Made with a chord")
    page("fill", "#new-task-details", "First line.")
    page("focus", "#new-task-details")
    page("press", "Enter")
    assert _field(page, "new-task-details") == "First line.\n"
    wait_for(lambda: _in_page(page, "new-task-dialog"), "the dialog still open")
    page("press", "Control+Enter")
    _landed_done(page)
    wait_for(lambda: [v for v in _tasks() if v["title"] == "Made with a chord"], "the task")



def test_a_double_create_makes_one_task(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "Only once")
    _js(
        page,
        "const button = document.getElementById('new-task-create'); button.click(); button.click(); 'sent'",
    )
    _landed_done(page)
    wait_for(lambda: [v for v in _tasks() if v["title"] == "Only once"], "the task")
    assert len([v for v in _tasks() if v["title"] == "Only once"]) == 1
    assert len(_creates(seed)) == 1



def test_an_agent_that_is_not_installed_cannot_be_picked(board_at, seeded):
    seed = seeded()
    seed.host.rows["devin"].why = "its binary is not on this machine"
    page, _ = board_at()
    _open_dialog(page)
    option = "document.querySelector('#new-task-agent option[value=\"devin\"]')"
    _plan_landed(page)
    found = _js(page, f"({{ disabled: {option}.disabled, text: {option}.textContent, title: {option}.title }})")
    assert found["disabled"], found
    assert "its binary is not on this machine" in found["text"] + found["title"], found
    page("fill", "#new-task-title", "Still created")
    page("click", "#new-task-create")
    _landed_done(page)
    wait_for(lambda: [v for v in _tasks() if v["title"] == "Still created"], "the task")



def test_details_over_the_cap_say_so(board_at):
    page, _seed = board_at()
    _open_dialog(page)
    _plan_landed(page)
    over = "d" * (messages.DETAILS_CAP + 10)
    page("fill", "#new-task-details", over)
    assert _field(page, "new-task-details") == over, "no character dropped"
    wait_for(lambda: "cap" in _note(page, "new-task-details-note").lower(), "the over-cap note")
    assert _js(page, "document.getElementById('new-task-create').disabled")
    page("fill", "#new-task-details", "d" * messages.DETAILS_CAP)
    wait_for(lambda: not _js(page, "document.getElementById('new-task-create').disabled"), "Create enabled")
    assert _field(page, "new-task-details") == "d" * messages.DETAILS_CAP



def test_an_unreachable_server_keeps_the_dialog(board_at):
    page, _seed = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "Unsent work")
    _js(
        page,
        "const real = window.fetch; window.fetch = (url, init) =>"
        " String(url).endsWith('/create') ? Promise.reject(new TypeError('offline')) : real(url, init);"
        " 'patched'",
    )
    page("click", "#new-task-create")
    wait_for(lambda: "server" in _note(page, "new-task-said").lower(), "the unreachable notice")
    assert _in_page(page, "new-task-dialog")
    assert _field(page, "new-task-title") == "Unsent work"



def test_focus_returns_to_new_task(board_at):
    page, _seed = board_at()
    for how in ("escape", "cancel", "create"):
        _open_dialog(page)
        if how == "create":
            page("fill", "#new-task-title", "Focus walks home")
            page("click", "#new-task-create")
            wait_for(lambda: _in_page(page, "new-task-landed"), "the landed line")
            page("click", "#new-task-done")
        elif how == "cancel":
            page("click", "#new-task-cancel")
        else:
            page("press", "Escape")
        wait_for(lambda: not _in_page(page, "new-task-dialog"), f"{how} to close the dialog")
        wait_for(lambda: _focused(page) == "header-new-task", f"focus back on New task after {how}")



def test_a_reopened_dialog_does_not_create_twice(board_at, seeded, held_create):
    seed = seeded()
    page, _ = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "Once, across a closed dialog")
    page("focus", "#new-task-title")
    page("press", "Enter")
    wait_for(lambda: len(held_create.seen) == 1, "the create to reach the server")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "Esc to close the dialog")

    _open_dialog(page)
    button = "document.getElementById('new-task-create')"
    # A create is still out: the reopened dialog reads pending, and its Enter files no second.
    assert _js(page, f"{button}.getAttribute('aria-busy')") == "true"
    assert "Creating" in _js(page, f"{button}.textContent")
    page("focus", "#new-task-title")
    page("press", "Enter")
    settled(page)
    assert len(held_create.seen) == 1

    held_create.release()
    made = lambda: [v for v in _tasks() if v["title"] == "Once, across a closed dialog"]
    wait_for(lambda: made(), "the task in the tracker")
    assert len(made()) == 1 and len(_creates(seed)) == 1
    # The reopened dialog shows the landed line; Done files it, and the next open starts blank.
    _landed_done(page)
    _open_dialog(page)
    assert _field(page, "new-task-title") == ""



def test_an_earlier_create_keeps_a_new_draft(board_at, held_create):
    page, _ = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "First task")
    page("click", "#new-task-create")
    wait_for(lambda: len(held_create.seen) == 1, "the first create to reach the server")
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the first dialog to close")
    _open_dialog(page)
    page("fill", "#new-task-title", "Another draft")
    page("fill", "#new-task-details", "Keep these details")
    held_create.release()

    wait_for(lambda: any(v["title"] == "First task" for v in _tasks()), "the first task to be created")
    # The earlier create lands across the reopen: its line replaces the form, and the new draft
    # typed behind it is held, shown again when Done closes and the dialog reopens.
    wait_for(lambda: _in_page(page, "new-task-landed"), "the earlier create's landed line")
    page("click", "#new-task-done")
    _open_dialog(page)
    assert _field(page, "new-task-title") == "Another draft"
    assert _field(page, "new-task-details") == "Keep these details"



def test_a_composition_key_never_creates(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "a key of a composition")
    # Safari ends a composition with a keydown of the key code 229, whatever isComposing says.
    _js(
        page,
        "document.getElementById('new-task-title').dispatchEvent("
        "new KeyboardEvent('keydown', {key: 'Enter', keyCode: 229, isComposing: false, bubbles: true})); 'sent'",
    )
    settled(page)
    assert _creates(seed) == []
    assert _field(page, "new-task-title") == "a key of a composition"
    assert _in_page(page, "new-task-dialog")



def test_a_cut_title_says_so(board_at):
    page, _seed = board_at()
    _open_dialog(page)
    _plan_landed(page)
    page("fill", "#new-task-title", "x" * (messages.TITLE_CAP + 20))
    assert len(_field(page, "new-task-title")) == messages.TITLE_CAP
    assert _js(page, "document.getElementById('new-task-title').getAttribute('maxlength')") == str(messages.TITLE_CAP)
    note = wait_for(lambda: _note(page, "new-task-title-cap"), "the line under the title naming the limit")
    assert str(messages.TITLE_CAP) in note and "characters" in note



def test_the_helper_waits_for_the_board(board_at, monkeypatch):
    """The board's first answer held six seconds — the read both the stream's snapshot and board.json
    make waits from the first ask — and the helper that opens the dialog still opens it: it waits
    for the repos before it presses New task."""
    collected = joined.collected
    until: list[float] = []

    def held(project):
        if not until:
            until.append(time.monotonic() + 6)
        time.sleep(max(0, until[0] - time.monotonic()))
        return collected(project)

    monkeypatch.setattr(joined, "collected", held)
    page, _seed = board_at()
    _open_dialog(page)
    assert _in_page(page, "new-task-dialog")


def test_create_and_start_runs_the_new_tasks_agent(board_at, seeded):
    """Start it when created: one Create posts the task, then the card's own Start press runs on
    it, and the landed line says so. The fake stands in for the new bead's agent, so the start
    completes in the page's own posts, not through a mock of them."""
    seed = seeded(repos=1, tasks=0)
    repo = seed.repos[0]
    # The owner's passkey, without which the server refuses every start.
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""
    # The fake tracker's next top-level bead id, known before the create posts.
    bead = f"{repo.tracker.bd.prefix}-1"
    fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}")

    page, _seed = board_at()
    _open_dialog(page)
    _plan_landed(page)
    page("fill", "#new-task-title", "Started on landing")
    page("check", "#new-task-start")
    page("click", "#new-task-create")
    wait_for(lambda: _in_page(page, "new-task-landed"), "the landed line")
    said = _js(page, "document.getElementById('new-task-landed').textContent")
    assert "Started with" in said, said
    view = wait_for(lambda: next((v for v in _tasks() if v["title"] == "Started on landing"), None), "the task")
    assert view is not None
    assert fake.prompts(), "the fake agent was started for the new bead"
    page("click", "#new-task-done")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")

