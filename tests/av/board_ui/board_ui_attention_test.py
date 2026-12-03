"""The header's attention tool and its panel of sweep findings, in a real Chrome driven by
agent-browser: the count over the repos the filter shows, one row a finding with what is wrong,
the fix that runs it and the command to copy when no press can.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
from datetime import timedelta

import board_seed
from avlib import board, views
from avlib.board import joined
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

# The title the seed's stale-claim bead carries (board_seed._stale_claim).
CLAIMED = "Finish the claims audit"
# What the sweep says a claim with no update is, and a tracker whose read fails.
STALE = "Claimed, with no update for"
UNREADABLE = "Its tracker could not be read"


def _count(page) -> str | None:
    """The count the attention tool shows, or None while the tool is not in the page."""
    return _js(page, "document.getElementById('header-attention')?.dataset.count ?? null")


def _panel(page) -> str:
    return _js(page, "document.getElementById('attention-panel')?.textContent ?? ''")


def _row(page, rule: str, read: str):
    """`read` evaluated on the panel's row for `rule`, or None while there is none."""
    return _js(
        page,
        f"((row) => row === null ? null : {read})"
        f"(document.querySelector('#attention-panel [data-rule={json.dumps(rule)}]'))",
    )


def _open_panel(page) -> None:
    page("click", "#header-attention")
    wait_for(
        # In the page is not enough: unanchored the popup mounts hidden at the corner.
        lambda: _js(page, "document.getElementById('attention-panel')?.checkVisibility() === true"),
        "the attention panel to open",
    )
    # The seed's stale claims are more than a fold of decisions starts open with, but each has a fix
    # to press, so their fold starts open: nothing here opens it.


def _view_of(repo, bead: str) -> dict:
    """The task's view of `bead` in `repo`, for the short the board's ids are made of."""
    return next(view for view in _tasks() if view["repo"] == repo.key and view["id"] == bead)


def _expected(repo_keys: set[str] | None = None) -> int:
    """What the tool's count should read, by the snapshot the server answers now: each finding of a
    repo the filter would show, and one for each shown repo whose tracker cannot be read. The seed's
    claimed tasks go stale as real time passes, so the number is the server's, not a constant."""
    repos = views.snapshot(joined.gather())["repos"]
    return sum(
        len(repo["findings"]) + (1 if repo["error"] else 0)
        for repo in repos
        if repo_keys is None or repo["key"] in repo_keys
    )


def _claimed(seed):
    """The first repo and the bead of its seeded stale-claim finding."""
    north = seed.repos[0]
    bead = next(b for b, held in north.tracker.bd.beads.items() if held["title"] == CLAIMED)
    return north, bead


def _old_closed(repo) -> None:
    """A bead closed so long ago the sweep hands its repo an old-closed finding; the board is
    refreshed so the finding is the tracker's own, as a seeded one is."""
    bd = repo.tracker.bd
    bead = bd.create("Archive the ancient work")
    assert bd.run(["bd", "close", bead, "--reason", "landed long ago"]) == 0
    bd.beads[bead]["closed_at"] = (bd.now - timedelta(days=91)).isoformat()
    board.refresh(repo.project)


# The ticket file the two-finding bead names: a long unbroken word is the panel's worst wrap case.
GONE = "tickets/" + "a" * 60 + ".md"


def _quiet(repo) -> str:
    """A claim gone quiet on `repo`, written as board_seed._stale_claim writes the seed's; its bead.
    A `tasks=0` board seeds none, so a test that wants exactly one finding writes its own."""
    board_seed._stale_claim(repo)
    return next(b for b, held in repo.tracker.bd.beads.items() if held["title"] == CLAIMED)


def _two_findings(repo) -> str:
    """A bead the sweep finds twice, as it really can: its claim went quiet (a stale claim) and the
    ticket file it names is gone (a missing ticket). No refresh: one would apply the stale claim's
    own reclaim, and the finding would be gone before the page saw it."""
    bd = repo.tracker.bd
    bead = bd.create("Track the ticket that is gone", spec_id=GONE)
    assert bd.run(["bd", "update", bead, "--claim"]) == 0
    quiet = (bd.now - timedelta(days=3)).isoformat()
    bd.beads[bead].update(
        updated_at=quiet, lease_expires_at=(bd.now - timedelta(hours=1)).isoformat(), heartbeat_at=quiet
    )
    return bead


def _clipboard(page) -> None:
    """What a copy button's click writes, kept on the page where the test can read it."""
    _js(
        page,
        "window.__copied = [];"
        "navigator.clipboard.writeText = (text) => { window.__copied.push(text); return Promise.resolve(); };",
    )


def _copied(page) -> list[str]:
    return _js(page, "window.__copied")


def test_findings_show_in_the_attention_panel(board_at):
    page, seed = board_at()
    north, bead = _claimed(seed)
    view = _view_of(north, bead)
    wait_for(lambda: _in_page(page, f"card-{view['short']}"), "the board to load")
    wait_for(lambda: _count(page) == str(_expected()), "the tool's count of the findings")
    assert _expected() >= 1

    _open_panel(page)
    assert _in_page(page, f"attention-{view['short']}-stale-claim-fix")
    row = _js(page, f"document.getElementById('attention-{view['short']}-stale-claim-task').closest('li').textContent")
    assert bead in row and STALE in row and view["title"] in row
def _rows_holding(page, rule: str, bead: str) -> int:
    """How many of the panel's rows for `rule` name `bead` (by its id's tip: the row shows the short id)."""
    return _js(
        page,
        f"[...document.querySelectorAll('#attention-panel .attention-row[data-rule={json.dumps(rule)}]')]"
        f".filter((row) => row.querySelector('.attention-id')?.title === {json.dumps(bead)}).length",
    )
