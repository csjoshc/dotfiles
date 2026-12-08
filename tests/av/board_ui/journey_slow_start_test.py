"""A slow Start and a slow Merge in a real Chrome driven by agent-browser: a press whose server side
outlasts the page's own wait reports no failure, the board follows the job by revision events, a
second Merge press explains that one runs instead of reading a stale state, and a fast refusal stays
a refusal. The delay is the harness's and the merge's, not the page's: the fake agent opens its
session slowly, and the seed's managed merge is held.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import time

import pytest
from avlib import act
from avlib.act import landing
from avlib.routes import board_stream
from board_ui_support import (
    attr_of as _attr,
)
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import (
    open_confirm_dialog as _dialog,
)
from board_ui_support import (
    open_task as _open,
)
from board_ui_support import passkey_windows as _windows
from board_ui_support import register_owner as _owner
from board_ui_support import (
    store_task as _task,
)
from board_ui_support import (
    text_of as _text,
)
from board_ui_support import (
    toasts as _toasts,
)
from board_ui_support import use_passkey as _use_passkey
from board_waits import armed
from browser_support import Gate, delayed, wait_for
from fake_acp import FakeAgent

# How long the fake harness takes to open a session, past the page's wait for a post.
SLOW = 25

# Every test here drives a real Chrome and holds a gate, so the whole module is the slow tier.
pytestmark = pytest.mark.slow


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


@pytest.mark.slow
def test_slow_start_no_false_failure(board_at, seeded):
    seed = seeded()
    _owner()
    bead, repo = seed.task("ready"), seed.repos[0]
    page, view, drawer = _open(board_at, bead)
    # Its harness opens the session slowly, as a real one can. The fake is asked for by bead, so it
    # is set after the drawer opened and before the press.
    seed.agents[bead] = FakeAgent(
        session=f"sess-{bead}", answers={"session/new": delayed(SLOW, lambda *_args: False)}
    )
    _js(page, "window.avKept = 'kept'")
    pressed = time.monotonic()
    page("click", f"#{drawer}-action-start")
    wait_for(lambda: _pending(page) > 0, "the press to be pending", seconds=5)
    # The press answers well inside the page's own wait: nothing is drawn as failed.
    wait_for(lambda: _pending(page) == 0, "the press to answer", seconds=12)
    # Past the page's wait for a post: a Start still running then must not have been reported failed.
    left = 16 - (time.monotonic() - pressed)
    if left > 0:
        time.sleep(left)
    assert _toasts(page) == [], "a Start that was still running was reported as a failure"
    assert _pending(page) == 0
    # The start finishes on the server, and the board hears of it by a revision event, not a reload.
    wait_for(lambda: "av_session" in repo.tracker.bd.beads[bead].get("metadata", {}), "the session to be recorded", seconds=40)
    assert _js(page, "window.avKept") == "kept", "the page reloaded instead of taking a revision event"
    assert _task(page, view["uid"], "task.state") != "ready"


def _pending(page) -> int:
    """How many presses the page has out."""
    return int(_js(page, "Object.keys(window.__board.getState().pending).length"))


def test_slow_merge_repress_explains_state(board_at, seeded, gh, monkeypatch):
    seed = seeded()
    _owner()
    gate = Gate()
    monkeypatch.setattr(landing.managed_merge, "merge", gate.hold(landing.managed_merge.merge))
    bead = seed.task("in_review")
    page, view, _ = _dialog(board_at, bead, "merge")
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    wait_for(lambda: _windows(page), "the passkey window")
    _use_passkey(page)
    assert gate.entered.wait(20), "the merge never reached the step that is held"
    # Its answer is still out: the dialog is closed, and the merge runs on the server.
    page("click", "#confirm-merge-keep")
    wait_for(lambda: not _in_page(page, "confirm-merge"), "the dialog to close")
    # Pressed again while it runs, the board explains the run, not a state the merge moved under it.
    page, view, _ = _dialog(board_at, bead, "merge")
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    wait_for(lambda: _windows(page), "the passkey window")
    _use_passkey(page)
    wait_for(lambda: "still running" in _text(page, "confirm-merge-said"), "the second press to explain the run", seconds=20)
    assert "Nothing merged" not in _text(page, "confirm-merge-said")
    # Opened, the merge finishes and the board shows it by revision events.
    gate.open()
    wait_for(lambda: _task(page, view["uid"], "task.state") == "done", "the merge to reach the board", seconds=60)


@pytest.mark.slow
def test_a_held_merge_past_the_page_timeout_is_not_a_failure(board_at, seeded, gh, monkeypatch):
    seed = seeded()
    _owner()
    gate = Gate()
    monkeypatch.setattr(landing.managed_merge, "merge", gate.hold(landing.managed_merge.merge))
    bead = seed.task("in_review")
    page, view, _ = _dialog(board_at, bead, "merge")
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    wait_for(lambda: _windows(page), "the passkey window")
    _use_passkey(page)
    assert gate.entered.wait(20), "the merge never reached the step that is held"
    # Past the 15 s a post is waited for by default: the merge is still out, not reported failed.
    time.sleep(16)
    assert _attr(page, "confirm-merge-go", "aria-busy") == "true", "the page gave up on a merge that was still running"
    assert "did not answer" not in _text(page, "confirm-merge-said")
    assert _toasts(page) == []
    # Opened, its answer comes: the merge is shown done, never as a failure.
    gate.open()
    wait_for(lambda: _text(page, "confirm-merge-said").startswith("Merged pull request"), "the merge's answer", seconds=30)
    assert _task(page, view["uid"], "task.state") == "done"


def test_fast_refusal_stays_a_refusal(board_at, seeded):
    seed = seeded()
    _owner()
    bead = seed.task("ready")
    page, _, drawer = _open(board_at, bead)
    # The harness refuses at once: a start that cannot run answers so, not as still starting.
    seed.agents[bead] = FakeAgent(needs_login=True)
    page("click", f"#{drawer}-action-start")
    [said] = wait_for(lambda: _toasts(page), "the refusal's toast")
    assert said.startswith("codex did not start:")
    assert "running" not in said and "starting" not in said
