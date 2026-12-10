"""The loose "+ Add task" button and the New task dialog it opens on the Board view in a real Chrome:
creating a task, a refused create keeping its text, an empty title posting nothing, IME composition,
the repo the dialog seeds, and the double-Enter guard. The seeded board and the page come from this
directory's conftest."""


import json

import pytest
from avlib import act
from avlib.routes import board_stream
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    tasks as _tasks,
)
from board_waits import settled
from browser_support import wait_for
from fake_bd import answer_writes


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def _field(page, element_id: str) -> str:
    """The text a field of the dialog holds."""
    return page("get", "value", f"#{element_id}")["value"]


def _note(page, element_id: str) -> str:
    """What a status line of the dialog says, or "" while it is not drawn."""
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _open_dialog(page) -> None:
    """Open New task from the loose Add task button and wait for its title field."""
    wait_for(
        lambda: _js(page, "window.__board ? window.__board.getState().repos.length > 0 : false"),
        "the board's repos",
    )
    wait_for(lambda: _in_page(page, "col-todo-add"), "the Add task button")
    page("click", "#col-todo-add")
    wait_for(lambda: _in_page(page, "new-task-title"), "the dialog's title")


def _create(page, title: str) -> str:
    """Fill the title, create, and answer the landed word once it shows."""
    page("fill", "#new-task-title", title)
    page("click", "#new-task-create")
    wait_for(lambda: _in_page(page, "new-task-landed"), "the landed word")
    return _note(page, "new-task-landed")


def _done(page) -> None:
    """Close the dialog on its landed word."""
    page("click", "#new-task-done")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")


def _landed_names(page, made: dict) -> None:
    """The landed word names the bead made and its repo."""
    said = _note(page, "new-task-landed")
    assert made["id"] in said or made["short"] in said, said
    assert made["repo"] in said, said


def test_quick_add_creates_a_task(board_at):
    page, seed = board_at()
    _open_dialog(page)
    _create(page, "Write the report")
    made = wait_for(
        lambda: next((v for v in _tasks() if v["title"] == "Write the report"), None),
        "the task on the board",
    )
    assert made["repo"] == "north" and made["column"] == "todo"
    _landed_names(page, made)
    _done(page)
    card = lambda: _js(
        page,
        "[...document.querySelectorAll('#col-todo .card-title')].some((el) => el.textContent === 'Write the report')",
    )
    wait_for(card, "the new card in To do")


def test_a_refused_quick_add_keeps_the_text(board_at, seeded, monkeypatch):
    seeded()
    answer_writes(monkeypatch, lambda project, argv: (1, "the tracker refuses the create"))
    page, _ = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "Never lands")
    page("fill", "#new-task-details", "Kept text.")
    page("click", "#new-task-create")
    wait_for(lambda: "the tracker refuses the create" in _note(page, "new-task-said"), "the refusal to show")
    assert _in_page(page, "new-task-dialog")
    assert not _in_page(page, "new-task-landed")
    assert _field(page, "new-task-title") == "Never lands"
    assert _field(page, "new-task-details") == "Kept text."


def test_an_empty_quick_add_posts_nothing(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _open_dialog(page)
    creates = lambda: sum(argv[1] == "create" for _, argv in seed.repos[0].tracker.calls)
    before, titles = creates(), [v["title"] for v in _tasks()]
    page("fill", "#new-task-title", "   ")
    page("click", "#new-task-create")
    wait_for(lambda: "title" in _note(page, "new-task-title-note").lower(), "the note a title is needed")
    settled(page)
    assert creates() == before
    assert [v["title"] for v in _tasks()] == titles
    assert _in_page(page, "new-task-dialog")
    assert not _in_page(page, "new-task-landed")


def test_quick_add_waits_for_an_ime(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _open_dialog(page)
    creates = lambda: sum(argv[1] == "create" for _, argv in seed.repos[0].tracker.calls)
    page("fill", "#new-task-title", "half composed")
    _js(
        page,
        "document.getElementById('new-task-title').dispatchEvent("
        "new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true})); 'sent'",
    )
    settled(page)
    assert creates() == 0
    assert not [v for v in _tasks() if v["title"] == "half composed"]
    assert _field(page, "new-task-title") == "half composed"
    assert _in_page(page, "new-task-dialog")


def test_quick_add_says_which_repo_it_adds_to(board_at, seeded):
    seeded()
    page, _ = board_at()
    _open_dialog(page)
    assert _field(page, "new-task-repo") == "north"
    page("click", "#new-task-cancel")
    wait_for(lambda: not _in_page(page, "new-task-dialog"), "the dialog to close")
    page, _ = board_at("repo=south")
    _open_dialog(page)
    assert _field(page, "new-task-repo") == "south"
    _create(page, "South's new task")
    made = wait_for(
        lambda: next((v for v in _tasks() if v["title"] == "South's new task"), None),
        "the task on the board",
    )
    assert made["repo"] == "south"
    _landed_names(page, made)
    _done(page)
    card = lambda: _js(
        page,
        "[...document.querySelectorAll('#col-todo .card-title')].some((el) => el.textContent === 'South\\'s new task')",
    )
    wait_for(card, "the new card in To do")


def test_a_double_enter_creates_one_task(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    _open_dialog(page)
    page("fill", "#new-task-title", "Only once")
    _js(
        page,
        "const input = document.getElementById('new-task-title');"
        "input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));"
        "input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); 'sent'",
    )
    wait_for(lambda: _in_page(page, "new-task-landed"), "the landed word")
    wait_for(lambda: [v for v in _tasks() if v["title"] == "Only once"], "the task")
    assert len([v for v in _tasks() if v["title"] == "Only once"]) == 1
    assert len([argv for _, argv in seed.repos[0].tracker.calls if argv[:2] == ["bd", "create"]]) == 1
    _done(page)
