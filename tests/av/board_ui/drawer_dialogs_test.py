"""The dialogs the drawer opens, at a desktop's size, in a real Chrome driven by agent-browser: a merge
that went through says so in a few lines with the server's whole answer behind Details, each Confirm
is filled, a path in a dialog holds one line, and the New task dialog dims the drawer too and draws
its selects as the filter bar's. The Cancel and Merge helpers live in board_ui_support; fixtures in conftest.
"""

import json

from board_ui_support import (
    HEAD,
    passkey_windows,
)
from board_ui_support import dirty_working as _dirty
from board_ui_support import in_page as _in_page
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
from board_waits import armed, shown, until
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
    shown(page, "confirm-merge-summary", "the merge's answer")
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
    until(
        page,
        "document.getElementById('confirm-merge-said').checkVisibility()",
        "the details to open",
        seconds=30,
    )


def test_merge_preflight_blocks_unmergeable(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    bead = seed.task("in_review")
    # A pull GitHub cannot merge, with a failed check: the dialog reads both before any passkey.
    gh["mergeable"] = "CONFLICTING"
    gh["statusCheckRollup"] = [
        {"__typename": "CheckRun", "name": "tests", "status": "COMPLETED", "conclusion": "FAILURE"},
    ]
    page, _, _ = _dialog(board_at, bead, "merge")
    page("set", "viewport", WIDE, HIGH)
    until(
        page,
        "document.getElementById('confirm-merge-go')?.getAttribute('aria-disabled') === 'true'",
        "the Merge Confirm to be off",
        seconds=30,
    )
    facts = _js(page, "Object.fromEntries([...document.querySelectorAll('#confirm-merge-pull dt')]"
                      ".map((dt) => [dt.textContent, dt.nextElementSibling.textContent]))")
    assert facts["Mergeability"] == "cannot merge: it conflicts"
    assert facts["Head"] == HEAD
    assert "tests: failed" in facts["Checks"]
    said = _js(page, "document.getElementById('confirm-merge-said').textContent")
    assert "not mergeable" in said
    # The press is off, and no passkey window is opened for it.
    page("click", "#confirm-merge-go")
    assert passkey_windows(page) == []


def test_each_confirm_is_filled_and_held_only_while_the_dialog_is_read(board_at, seeded, posts, gh):
    seed = seeded()
    _owner()
    for verb, bead in (("cancel", seed.task("working")), ("merge", seed.task("in_review"))):
        page, _, _ = _dialog(board_at, bead, verb)
        go = f"#confirm-{verb}-go"
        wait_for(lambda p=page, g=go: _js(p, f"!!document.querySelector({json.dumps(g)})"), f"the {verb} Confirm")
        for theme in ("dark", "light"):
            page("set", "media", theme)
            fill = _style(page, go, "backgroundColor")
            assert fill not in ("rgba(0, 0, 0, 0)", "transparent"), (verb, theme, fill)
            assert _style(page, go, "borderStyle") == "solid", (verb, theme)
        armed(page, f"confirm-{verb}-go")
        assert _js(page, f"document.querySelector({json.dumps(go)}).hasAttribute('data-held')") is False
        assert _js(page, f"document.querySelector({json.dumps(go)}).getAttribute('aria-disabled')") is None
        assert _style(page, go, "opacity") == "1"



def test_a_worktree_path_in_the_cancel_dialog_holds_one_line(board_at, seeded, posts):
    seed = seeded()
    bead, worktree = _dirty(seed)
    page, _, _ = _dialog(board_at, bead, "cancel")
    page("set", "viewport", WIDE, HIGH)
    wait_for(lambda: _in_page(page, "confirm-cancel-effects"), "the effects")
    path = "#confirm-cancel-effects .path-text"
    wait_for(lambda: _js(page, f"!!document.querySelector({json.dumps(path)})"), "the path")
    assert _js(page, f"document.querySelector({json.dumps(path)}).textContent") == worktree
    assert _js(page, f"document.querySelector({json.dumps(path)}).getBoundingClientRect().height") < 30
    effects = _js(page, "document.getElementById('confirm-cancel-effects').getBoundingClientRect().right")
    assert _js(page, f"document.querySelector({json.dumps(path)}).getBoundingClientRect().right") <= effects + 0.5



def test_the_new_task_dialog_dims_the_drawer_and_its_selects_are_the_filters(board_at, seeded):
    seed = seeded()
    page, _ = board_at()
    page("set", "viewport", WIDE, HIGH)
    bead = seed.task("working")
    uid = wait_for(lambda: _js(page, f"window.__board.getState().tasks.find((t) => t.id === {json.dumps(bead)})?.uid"), "the task")
    _js(page, f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(uid)} }}); 1")
    wait_for(lambda: _js(page, "!!document.querySelector('.drawer')"), "the drawer")
    page("click", "#header-new-task")
    wait_for(lambda: _js(page, "document.querySelectorAll('#new-task-agent option').length > 0"), "the dialog's plan")
    # A press at the drawer's middle lands on the dim, not on the drawer.
    hit = _js(page, """(() => { const r = document.querySelector('.drawer').getBoundingClientRect();
      const el = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return [!!el.closest('.drawer'), el.className]; })()""")
    assert hit[0] is False and hit[1] in ("new-task-backdrop", "new-task-viewport"), hit
    # And dims it in Night too, where the ground's colour alone is the board's own.
    assert "brightness" in _style(page, ".new-task-backdrop", "backdropFilter")
    for theme in ("dark", "light"):
        page("set", "media", theme)
        for name in ("backgroundColor", "borderRadius", "fontSize", "borderTopWidth"):
            want = _style(page, "#filter-repo", name)
            assert _style(page, "#new-task-repo", name) == want, (theme, name)
            assert _style(page, "#new-task-agent", name) == want, (theme, name)
        assert _style(page, "#new-task-agent", "appearance") == "none"

