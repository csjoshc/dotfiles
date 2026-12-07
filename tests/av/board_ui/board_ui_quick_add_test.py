"""Quick-add on the Board view in a real Chrome: creating a task, a refused create keeping its
text, an empty add posting nothing, IME composition, and the double-Enter guard. The seeded board
and the page come from this directory's conftest."""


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
from browser_support import wait_for
from fake_bd import answer_writes


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def test_quick_add_creates_a_task(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    page("fill", "#col-todo-quickadd-input", "Write the report")
    page("press", "Enter")
    card = lambda: _js(
        page,
        "[...document.querySelectorAll('#col-todo .card-title')].some((el) => el.textContent === 'Write the report')",
    )
    wait_for(card, "the new card in To do")
    assert page("get", "value", "#col-todo-quickadd-input")["value"] == ""
    assert _js(page, "document.activeElement?.id") == "col-todo-quickadd-input"


def test_a_refused_quick_add_keeps_the_text(board_at, seeded, monkeypatch):
    seeded()
    answer_writes(monkeypatch, lambda project, argv: (1, "the tracker refuses the create"))
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    page("fill", "#col-todo-quickadd-input", "Never lands")
    page("press", "Enter")
    wait_for(lambda: _in_page(page, "col-todo-quickadd-error"), "the reason to show")
    assert "the tracker refuses the create" in _js(
        page, "document.getElementById('col-todo-quickadd-error').textContent"
    )
    assert page("get", "value", "#col-todo-quickadd-input")["value"] == "Never lands"


def test_an_empty_quick_add_posts_nothing(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    creates = lambda: sum(argv[1] == "create" for _, argv in seed.repos[0].tracker.calls)
    before, titles = creates(), [v["title"] for v in _tasks()]
    page("fill", "#col-todo-quickadd-input", "   ")
    page("press", "Enter")
    assert creates() == before
    assert [v["title"] for v in _tasks()] == titles
    assert not _in_page(page, "board-no-match")


def test_quick_add_waits_for_an_ime(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    creates = lambda: sum(argv[1] == "create" for _, argv in seed.repos[0].tracker.calls)
    page("fill", "#col-todo-quickadd-input", "half composed")
    _js(
        page,
        "document.getElementById('col-todo-quickadd-input').dispatchEvent("
        "new KeyboardEvent('keydown', {key: 'Enter', isComposing: true, bubbles: true})); 'sent'",
    )
    assert creates() == 0
    assert not [v for v in _tasks() if v["title"] == "half composed"]
    assert page("get", "value", "#col-todo-quickadd-input")["value"] == "half composed"


def test_quick_add_says_which_repo_it_adds_to(board_at, seeded):
    seeded()
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    assert "north" in page("get", "attr", "#col-todo-quickadd-input", "placeholder")["value"]
    page, _ = board_at("repo=south")
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add under the repo filter")
    assert "south" in page("get", "attr", "#col-todo-quickadd-input", "placeholder")["value"]
    page("fill", "#col-todo-quickadd-input", "South's new task")
    page("press", "Enter")
    card = lambda: _js(
        page,
        "[...document.querySelectorAll('#col-todo .card-title')].some((el) => el.textContent === 'South\\'s new task')",
    )
    wait_for(card, "the new card in To do")
    [made] = [v for v in _tasks() if v["title"] == "South's new task"]
    assert made["repo"] == "south"


def test_a_double_enter_creates_one_task(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    wait_for(lambda: _in_page(page, "col-todo-quickadd-input"), "quick-add")
    page("fill", "#col-todo-quickadd-input", "Only once")
    _js(
        page,
        "const input = document.getElementById('col-todo-quickadd-input');"
        "input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true}));"
        "input.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})); 'sent'",
    )
    wait_for(lambda: [v for v in _tasks() if v["title"] == "Only once"], "the task")
    assert len([v for v in _tasks() if v["title"] == "Only once"]) == 1
    assert len([argv for _, argv in seed.repos[0].tracker.calls if argv[:2] == ["bd", "create"]]) == 1
