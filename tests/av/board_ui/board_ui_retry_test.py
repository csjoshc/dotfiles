"""Retry in the task drawer: a failed task.json read leaves Ticket and History saying so, each with
its own Retry, and Retry loads that section where it sits.

The task the board starts with carries no ticket, so the Ticket section is read on the one task the
seed gives a ticket file. The browser is this directory's conftest's, which marks every file here
`e2e` and skips it without agent-browser.
"""

import pytest
from avlib.routes import shell
from board_ui_support import (
    in_page as _there,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    task_view as _view,
)
from board_ui_support import tasks as _tasks
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def _text(page, element_id):
    return _js(page, f"document.getElementById({element_id!r})?.innerText ?? ''")


def _buttons(page, section):
    return _js(page, f"[...document.querySelectorAll('#{section} button')].map((el) => el.textContent.trim())")


def test_load_failure_offers_retry(board_at):
    page, seed = board_at()
    first = _view(seed, "ready")
    ticketed = next(view for view in _tasks() if view.get("ticket"))
    # A straight swap, not monkeypatch: its undo would also undo the seeded fixtures' own patches.
    answer = shell._BOARD_GETS["task.json"]
    try:
        shell._BOARD_GETS["task.json"] = _reject
        page("click", f"#card-{first['short']}")
        root = f"drawer-{first['short']}"
        wait_for(lambda: _there(page, root), "the drawer to open")
        # Description, Ticket and History come from the one read, so History says it failed.
        wait_for(lambda: "could not" in _text(page, f"{root}-history"), "the failure to show")
        assert "Retry" in _buttons(page, f"{root}-history")
        page("click", f"#card-{ticketed['short']}")
        ticket = f"drawer-{ticketed['short']}-ticket"
        wait_for(lambda: "could not" in _text(page, ticket), "the ticket failure to show")
        assert "Retry" in _buttons(page, ticket)
    finally:
        shell._BOARD_GETS["task.json"] = answer
    page("click", f"#{ticket} .drawer-note button")
    wait_for(
        lambda: "could not" not in _text(page, ticket) and "seeded task" in _text(page, ticket),
        "the retry to load the ticket",
    )


def _reject(handler, _signed, _row, _rest):
    handler._reject(500, "the test holds the detail")
