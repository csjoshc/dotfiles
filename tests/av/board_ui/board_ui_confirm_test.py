"""The Cancel and Merge dialogs in a real Chrome driven by agent-browser: each lists what the server
says it will do, nothing runs before its one Confirm, and a merge waits for the owner's passkey,
answered here with the recorded WebAuthn fixtures and merged by the seed's gh in memory.
A dialog is opened through the drawer's own action button, a frame id.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json

import pytest
from avlib import act
from avlib.routes import board_stream
from board_ui_support import (
    attr_of as _attr,
)
from board_ui_support import (
    dirty_working as _dirty,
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
    tasks as _tasks,
)
from board_ui_support import (
    text_of as _text,
)
from board_waits import settled
from browser_support import wait_for


@pytest.fixture(autouse=True)
def _looked(monkeypatch):
    """The look listener `serve` appends to act's LOOKED hooks. The listeners this file runs under
    never call `serve`, so a press's refresh would settle to LOOKED with no one publishing it."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])


def _focused(page) -> str:
    """Where the focus rests two frames on: the library hands it on from the guards at a dialog's ends."""
    return _js(
        page,
        "new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(() =>"
        " done(document.activeElement?.id || document.activeElement?.tagName || 'none'))))",
    )


def _state(page, uid: str):
    """The state the page's store holds for the task `uid`."""
    return _js(
        page,
        f"window.__board.getState().tasks.find((each) => each.uid === {json.dumps(uid)})?.state ?? null",
    )


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in _tasks() if view["id"] == bead)


def _merges(seed) -> list[list[str]]:
    """The merge calls that reached the seed's gh."""
    return [argv for argv in seed.host.ran if argv[:3] == ["gh", "pr", "merge"]]


# Cancel.


def test_cancel_lists_its_effects_before_confirm(board_at, seeded, posts):
    seed = seeded()
    bead, worktree = _dirty(seed)
    page, view, opener = _dialog(board_at, bead, "cancel")
    wait_for(lambda: _in_page(page, "confirm-cancel-go"), "the effects to show")
    shown = _text(page, "confirm-cancel")
    assert view["agent"]["label"] in shown and "Its agent is stopped." in shown
    assert f"Its worktree at {worktree} is kept: it holds files that are not committed: notes.txt." in shown
    assert f"Its branch task/{bead} stays" in shown
    # One line for each effect, and the server's own list of them.
    effects = _js(page, "[...document.querySelectorAll('#confirm-cancel-effects li')].map((li) => li.textContent)")
    assert len(effects) == 4 and effects[1] == "It has no open pull request."
    # A dialog of the library, over the board: a point on the button that opened it is the dialog's now.
    assert _attr(page, "confirm-cancel", "role") == "dialog"
    covered = _js(
        page,
        f"(() => {{ const box = document.getElementById('{opener}').getBoundingClientRect();"
        " const at = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);"
        " return Boolean(at.closest('[data-base-ui-portal]')); })()",
    )
    assert covered, "the board behind the dialog still takes a press"
    # Reading is all that happened: nothing was posted that changes anything, and the task works on.
    settled(page)
    assert [body["bead"] for body in posts.made("/cancel-plan")] == [bead]
    assert posts.made("/act") == [] and _state(page, view["uid"]) == "working"
    assert seed.repos[0].tracker.bd.beads[bead]["status"] == "in_progress"
CUT_WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false, opener: window,"
    " refused: 0, focus() {}, close() { if (this.opener === null) this.refused += 1; else this.closed = true; } };"
    " window.opened.push(win); return win; }; 1"
)
CONFIRM_TEXTS = (
    ".confirm-title, .confirm-task, .confirm-effects li, .confirm-facts dt, .confirm-facts dd,"
    " .confirm-note, .confirm-said, .confirm button"
)
