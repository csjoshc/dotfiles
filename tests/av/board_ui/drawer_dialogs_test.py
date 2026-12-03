"""The dialogs the drawer opens, at a desktop's size, in a real Chrome driven by agent-browser: a merge
that went through says so in a few lines with the server's whole answer behind Details, each Confirm
is filled, a path in a dialog holds one line, and the New task dialog dims the drawer too and draws
its selects as the filter bar's. The Cancel and Merge helpers live in board_ui_support; fixtures in conftest.
"""

import json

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
    register_owner as _owner,
)
from board_ui_support import (
    use_passkey as _use_passkey,
)
from board_waits import armed
from browser_support import wait_for

WIDE, HIGH = "1280", "800"


def _style(page, selector: str, name: str) -> str:
    return _js(page, f"getComputedStyle(document.querySelector({json.dumps(selector)}))[{json.dumps(name)}]")


def test_a_merge_that_went_through_says_so_in_a_few_lines(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    bead = seed.task("in_review")
    page, view, _ = _dialog(board_at, bead, "merge")
    page("set", "viewport", WIDE, HIGH)
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    _use_passkey(page)
    wait_for(lambda: _in_page(page, "confirm-merge-summary"), "the merge's answer")
    assert _js(page, "document.querySelector('#confirm-merge [class=confirm-title]').textContent") == f"Merged {bead}"
    facts = _js(page, "Object.fromEntries([...document.querySelectorAll('#confirm-merge-pull dt')]"
                      ".map((dt) => [dt.textContent, dt.nextElementSibling.textContent]))")
    assert facts["State"] == "merged"
    lines = _js(page, "[...document.querySelectorAll('#confirm-merge-summary li')].map((li) => [li.textContent, li.hasAttribute('data-warns')])")
    assert 2 <= len(lines) <= 3, lines
    assert lines[0] == [f"Pull request {facts['Pull request']} merged into main.", False]
    # The seed's project is no checkout git can name: the step after the merge that was left
    # undone is a warning, in words, and git's own "fatal" is not one of them.
    warned = [line for line, warns in lines if warns]
    assert warned and all(line.startswith("Warning: ") for line in warned), lines
    assert all("fatal" not in line for line, _ in lines), lines
    # The server's whole answer is kept, closed, behind Details.
    whole = _js(page, "document.getElementById('confirm-merge-said').textContent")
    assert whole.startswith(f"Merged pull request #{view['pr']['number']}")
    assert _js(page, "document.querySelector('#confirm-merge details').open") is False
    assert _js(page, "document.getElementById('confirm-merge-said').checkVisibility()") is False
    page("click", "#confirm-merge details > summary")
    wait_for(lambda: _js(page, "document.getElementById('confirm-merge-said').checkVisibility()"), "the details to open")
