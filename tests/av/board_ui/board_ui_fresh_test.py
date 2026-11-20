"""Every board browser test starts from a server that has kept no board: the tests of this file run
in one pytest process, and a board opened after another draws its own tasks alone. The first test
draws the board the two after it must not see — in the same process, as the tests of a run are.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import time

import pytest
from avlib import views
from avlib.routes import board_events, board_repos
from browser_support import AGENT_BROWSER, wait_for

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _tasks() -> list[dict]:
    """Every task's view in board order, as the board's API answers it now."""
    return views.snapshot(board_repos.gather())["tasks"]


def _shown(page, tasks: list[dict]) -> list[str]:
    """The ids of the card elements the page draws for `tasks`, sorted."""
    known = {f"card-{view['short']}" for view in tasks}
    drawn = _js(
        page,
        '[...document.querySelectorAll(\'[id^="card-"]\')].filter((el) => el.checkVisibility()).map((el) => el.id)',
    )
    return sorted(found for found in drawn if found in known)


def _loaded(page, tasks: list[dict]) -> None:
    want = sorted(f"card-{view['short']}" for view in tasks)
    wait_for(lambda: _shown(page, tasks) == want, "a card for every task")


def _cards_drawn(page) -> list[str]:
    """Every card element the page draws, whatever task it is of."""
    return _js(
        page,
        '[...document.querySelectorAll(\'[id^="card-"]\')].filter((el) => el.checkVisibility()).map((el) => el.id)',
    )


def test_a_board_draws_its_seeded_tasks(board_at):
    """The board the tests after this one must not see: drawn here, in this same process."""
    page, _ = board_at()
    _loaded(page, _tasks())


def test_a_board_test_does_not_see_the_board_before_it(board_at, monkeypatch):
    snapshots = []
    real = board_events.snapshot

    def taken():
        got = real()
        snapshots.append(got)
        return got

    monkeypatch.setattr(board_events, "snapshot", taken)

    page, _ = board_at(repos=1, tasks=0)  # a first-time user's board: one repo and no task
    wait_for(lambda: snapshots, "the stream to take its snapshot")
    wait_for(lambda: not _in_page(page, "board-loading"), "board.json to be answered")
    # The stream's snapshot is the last word: give its dispatch the time it takes, then look.
    time.sleep(1)
    assert _cards_drawn(page) == []


def test_a_large_board_after_another_is_its_own(board_at):
    page, _ = board_at(repos=1, tasks=1000)
    tasks = _tasks()
    assert len(tasks) == 1000
    _loaded(page, tasks)
