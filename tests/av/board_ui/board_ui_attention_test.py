"""The header's attention tool and its panel of sweep findings, in a real Chrome driven by
agent-browser: the count over the repos the filter shows, one row a finding with what is wrong,
the fix that runs it and the command to copy when no press can.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""


from avlib import views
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


def _count(page) -> str | None:
    """The count the attention tool shows, or None while the tool is not in the page."""
    return _js(page, "document.getElementById('header-attention')?.dataset.count ?? null")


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
