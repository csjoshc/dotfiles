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
from types import SimpleNamespace

import pytest
from avlib import act
from avlib.routes import board_stream, shell
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a create's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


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
