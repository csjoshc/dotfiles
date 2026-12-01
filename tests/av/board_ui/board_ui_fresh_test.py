"""Every board browser test starts from a server that has kept no board: the tests of a run share one
pytest process, and a board opened after another draws its own tasks alone. Each test draws the board
before its own itself, so the check holds alone, under -n, -k or a rerun of one id.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
from datetime import UTC, datetime, timedelta

import board_seed
import pytest
from avlib import board, views
from avlib.routes import board_events, board_repos
from browser_support import AGENT_BROWSER, wait_for

# The refresh before any seed wraps it: a seed wraps the one it finds, and a second seed in a test would
# wrap the first one's wrapper (board_seed._route).
REFRESH = board.refresh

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


WEEK = timedelta(days=7)


def _recent(view: dict) -> bool:
    """Whether a done task's close is inside the week the unfolded Done column shows."""
    return bool(view.get("closed")) and datetime.fromisoformat(view["closed"]) >= datetime.now(UTC) - WEEK


def _loaded(page, tasks: list[dict]) -> None:
    """Wait for a card for every task that draws one: Done starts folded — open each folded
    column head — and a column longer than the virtualising count draws only the cards in view,
    so its first card is enough for it."""
    counts: dict[str, int] = {}
    for view in tasks:
        counts[view["column"]] = counts.get(view["column"], 0) + 1
    want = sorted(
        f"card-{v['short']}"
        for v in tasks
        if counts[v["column"]] <= 100 and (v["column"] != "done" or _recent(v))
    )
    firsts: dict[str, str] = {}
    for view in tasks:
        if counts[view["column"]] > 100:
            firsts.setdefault(view["column"], f"card-{view['short']}")

    def ready() -> bool:
        for fold in _js(
            page,
            "[...document.querySelectorAll('.col-fold[aria-expanded=\"false\"]')].map((el) => el.id)",
        ):
            _js(page, f"document.getElementById({json.dumps(fold)}).click()")
        shown = set(_shown(page, tasks))
        return all(card in shown for card in [*want, *firsts.values()])

    wait_for(ready, "a card for every task")


def _cards_drawn(page) -> list[str]:
    """Every card element the page draws, whatever task it is of."""
    return _js(
        page,
        '[...document.querySelectorAll(\'[id^="card-"]\')].filter((el) => el.checkVisibility()).map((el) => el.id)',
    )


def _next_board(page, tmp_path, monkeypatch, **seed) -> list[str]:
    """The next test's board, on the repo key of the board the page drew, opened in the page: the uids
    of the tasks its stream's snapshot sent, once that snapshot, the last word, is in the page."""
    snapshots = []
    real = board_events.snapshot

    def taken():
        got = real()
        snapshots.append(got)
        return got

    monkeypatch.setattr(board_events, "snapshot", taken)
    # What `seeded` does before each test's board (board_ui/conftest.py:36, and :51 after it), done here
    # by hand: this pins that dropping the kept boards is enough, not that the fixture still drops them.
    board_seed.drop_kept_boards()
    monkeypatch.setattr(board, "refresh", REFRESH)
    board_seed.build(tmp_path / "next", monkeypatch, **seed)
    page("reload")
    wait_for(lambda: snapshots, "the stream to take its snapshot")
    sent = sorted(view["uid"] for view in snapshots[-1]["tasks"])
    held = "window.__board?.getState().tasks.map((view) => view.uid).sort()"
    wait_for(lambda: not _in_page(page, "board-loading") and _js(page, held) == sent, "the snapshot in the page")
    return sent


def test_a_board_after_another_draws_none_of_its_tasks(board_at, tmp_path, monkeypatch):
    """A board drawn and kept by the server, then the next test's board on the same repo key: the
    second draws no card."""
    page, _ = board_at(repos=1)
    _loaded(page, _tasks())
    sent = _next_board(page, tmp_path, monkeypatch, repos=1, tasks=0)  # a first-time user's board
    assert (sent, _cards_drawn(page)) == ([], [])


def test_a_large_board_after_another_is_its_own(board_at, tmp_path, monkeypatch):
    page, _ = board_at(repos=1)
    _loaded(page, _tasks())
    sent = _next_board(page, tmp_path, monkeypatch, repos=1, tasks=1000)
    tasks = _tasks()
    assert len(tasks) == len(sent) == 1000
    _loaded(page, tasks)
