"""Copy attach command in a real Chrome: the clipboard fills before the hand-off lands, a refused
clipboard leaves the agent attached, and a handed card carries the command inline."""

import pytest
from avlib.act import hooks
from avlib.routes import board_stream
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from board_ui_support import open_task as _open
from board_ui_support import tasks as _tasks
from board_ui_support import text_of as _text
from board_ui_support import toasts as _toasts
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks, as board_ui_actions_test wires it."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])


CLIPBOARD = "window.avCopied = null; Object.defineProperty(navigator.clipboard, 'writeText', { value: (text) => %s })"


def _attach(repo, bead: str) -> str:
    """The attach command of a codex task, written from its run record."""
    run = repo.tracker.bd.beads[bead]["metadata"]
    return f"(cd '{run['av_worktree']}' && codex resume {run['av_session']})"


def test_copy_attach_command_fills_the_clipboard(board_at, seeded):
    seed = seeded()
    bead, repo = seed.task("working"), seed.repos[0]
    page, view, drawer = _open(board_at, bead)
    copy = f"{drawer}-action-terminal"
    wait_for(lambda: _in_page(page, copy), "Copy attach command")
    _js(page, CLIPBOARD % "{ window.avCopied = text; return Promise.resolve(); }")

    page("click", f"#{copy}")
    wait_for(lambda: _js(page, "window.avCopied"), "the command to reach the clipboard")
    assert _js(page, "window.avCopied") == _attach(repo, bead)
    wait_for(lambda: "Copied" in _text(page, f"{drawer}-actions"), "Copied to show")
    assert not _toasts(page)
    # The handed card carries the command inline, and pressing it copies that text alone: no
    # drawer opens, and the task stays handed (no second hand-off was pressed).
    wait_for(
        lambda: _js(page, "document.querySelector('.card-command')?.textContent") == _attach(repo, bead),
        "the command on the handed card",
    )
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, drawer), "the drawer to close")
    _js(page, "window.avCopied = null")
    page("click", ".card-command")
    wait_for(lambda: _js(page, "window.avCopied"), "the command to be copied again")
    assert _js(page, "window.avCopied") == _attach(repo, bead)
    assert not _in_page(page, f"drawer-{view['short']}")
    assert next(v for v in _tasks() if v["id"] == bead)["handoff"]
    # The button's own keys are its alone: Tab leaves it to the page's order, Space copies again.
    _js(page, "document.querySelector('.card-command').focus()")
    page("press", "Tab")
    assert not _js(page, "document.activeElement?.classList.contains('card-command')")
    _js(page, "document.querySelector('.card-command').focus()")
    _js(page, "window.avCopied = null")
    page("press", "Space")
    wait_for(lambda: _js(page, "window.avCopied"), "Space to copy again")
    assert _js(page, "window.avCopied") == _attach(repo, bead)


def test_a_refused_clipboard_keeps_the_agent_attached(board_at, seeded):
    seed = seeded()
    bead, repo = seed.task("working"), seed.repos[0]
    page, _, drawer = _open(board_at, bead)
    copy = f"{drawer}-action-terminal"
    wait_for(lambda: _in_page(page, copy), "Copy attach command")
    _js(page, CLIPBOARD % "Promise.reject(new DOMException('no', 'NotAllowedError'))")

    page("click", f"#{copy}")
    [said] = wait_for(lambda: _toasts(page), "the toast")
    # No command is shown to paste while the agent still holds the session, and nothing landed:
    # the task is still working with its agent, unhanded.
    assert "still attached" in said and _attach(repo, bead) not in said
    assert "Copied" not in _text(page, f"{drawer}-actions")
    view = next(v for v in _tasks() if v["id"] == bead)
    assert view["state"] == "working" and not view["handoff"]
