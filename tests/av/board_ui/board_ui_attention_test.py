"""The header's attention tool and its panel of sweep findings, in a real Chrome driven by
agent-browser: the count over the repos the filter shows, one row a finding with what is wrong,
the fix that runs it and the command to copy when no press can.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import json
import threading
from datetime import timedelta
from pathlib import Path

import board_seed
from avlib import tracker as tracker
from avlib import views
from avlib.act.landing import step
from avlib.board import joined, live, paths
from avlib.routes import board_posts, board_stream
from board_ui_support import contrast as _contrast
from board_ui_support import dispatch as _dispatch
from board_ui_support import (
    in_page as _in_page,
)
from board_ui_support import (
    js as _js,
)
from board_ui_support import rgb as _rgb
from board_ui_support import store_state as _state
from board_ui_support import (
    tasks as _tasks,
)
from browser_support import wait_for
from fake_bd import is_read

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
    live.refresh(repo.project)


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


def test_a_fix_runs_its_one_call(board_at):
    page, seed = board_at()
    north, bead = _claimed(seed)
    view = _view_of(north, bead)
    _open_panel(page)

    reclaims = lambda: [call for call in north.tracker.calls if call[1][:2] == ["bd", "reclaim"]]
    before = len(reclaims())
    page("click", f"#attention-{view['short']}-stale-claim-fix")
    wait_for(lambda: north.tracker.bd.beads[bead]["status"] == "open", "the claim to be released")
    # The server's watch sees the snapshot move only once the refresh has written it: keep nudging
    # it, as the real watch ticks, until the finding leaves the panel.
    def nudged() -> bool:
        board_stream.watched(north.project)
        return not _in_page(page, f"attention-{view['short']}-stale-claim-fix")

    wait_for(nudged, "the finding to leave the panel")
    assert len(reclaims()) == before + 1



def test_a_tracker_finding_only_copies(seeded, board_at):
    seed = seeded()
    _old_closed(seed.repos[1])
    page, _ = board_at()
    _clipboard(page)
    wait_for(lambda: _count(page) == str(_expected()), "the findings counted")
    _open_panel(page)

    assert _row(page, "old-closed", "row.querySelector('.attention-fix') === null")
    assert _row(page, "old-closed", "row.querySelector('.attention-copy') !== null")
    assert _row(page, "old-closed", "row.querySelector('.attention-copy').classList.contains('av-button')")
    page("click", "#attention-panel [data-rule='old-closed'] .attention-copy")
    wait_for(lambda: _copied(page), "the command to be copied")
    assert _copied(page)[-1].startswith("bd export ")



def test_no_findings_keeps_the_tool_badged(board_at):
    page, _ = board_at(repos=1, tasks=0)
    wait_for(lambda: _state(page, "state.repos.length") == 1, "the board to load")
    assert _state(page, "state.repos[0].findings.length") == 0
    wait_for(lambda: _count(page) == "0", "the tool's zero count")
    _open_panel(page)
    assert "nothing to fix" in _panel(page).lower()
    # The panel stays open on its empty state until the owner closes it.
    assert _in_page(page, "attention-panel")
    page("click", ".attention-close")
    wait_for(lambda: not _in_page(page, "attention-panel"), "the panel to close")



def test_a_finding_with_no_command_needs_a_decision(seeded, board_at):
    seed = seeded()
    north = seed.repos[0]
    gone = north.tracker.bd.create("Track the ticket that is gone", spec_id="tickets/gone.md")
    live.refresh(north.project)
    page, _ = board_at()
    wait_for(lambda: _count(page) == str(_expected()), "the findings counted")
    _open_panel(page)

    assert _row(page, "missing-ticket", "row.querySelector('.attention-fix') === null")
    assert _row(page, "missing-ticket", "row.querySelector('.attention-copy') === null")
    row = _row(page, "missing-ticket", "row.textContent")
    assert gone in row and "Needs a decision" in row



def test_a_findings_task_opens_its_drawer(board_at):
    page, seed = board_at()
    north, bead = _claimed(seed)
    view = _view_of(north, bead)
    _open_panel(page)

    page("click", f"#attention-{view['short']}-stale-claim-task")
    wait_for(lambda: _state(page, "state.drawer?.uid") == f"north/{bead}", "the finding's task to open")
    assert _in_page(page, f"drawer-{view['short']}")



def test_the_count_follows_the_repo_filter(seeded, board_at):
    seed = seeded()
    _old_closed(seed.repos[1])
    page, _ = board_at("repo=south")
    wait_for(lambda: _count(page) == str(_expected({"south"})), "only the shown repo's findings counted")
    _open_panel(page)

    assert _row(page, "old-closed", "row !== null")
    # South's rows alone: the section heading names it, and nothing of north's remains.
    assert "south" in _panel(page) and "north" not in _panel(page)



def test_a_refused_fix_says_why(board_at):
    page, seed = board_at()
    north, bead = _claimed(seed)
    view = _view_of(north, bead)
    _open_panel(page)

    # The finding as the sweep last made it: a release on a claim a lease has since taken. The
    # server refuses the release and says why; the refresh it follows puts the finding back.
    _dispatch(
        page,
        {
            "type": "repo",
            "payload": {
                "repo": {
                    "key": north.key,
                    "name": north.name,
                    "error": "",
                    "findings": [
                        {
                            "uid": f"north/{bead}",
                            "rule": "stale-claim",
                            "what": f"{STALE} 3 days.",
                            "command": f'bd update {bead} --status open --assignee "" --force',
                            "verb": "release",
                        }
                    ],
                }
            },
        }
    )
    wait_for(lambda: _in_page(page, f"attention-{view['short']}-stale-claim-fix"), "the release's button")
    page("click", f"#attention-{view['short']}-stale-claim-fix")

    wait_for(lambda: "claimed with a lease" in (_row(page, "stale-claim", "row.textContent") or ""), "the refusal")
    assert _row(page, "stale-claim", "row !== null")
    said = _row(page, "stale-claim", "row.querySelector('[role=\"alert\"]')?.textContent ?? ''")
    assert "claimed with a lease" in said  # a refusal is an alert, in the server's words



def test_an_unreadable_repo_is_named(seeded, board_at, monkeypatch):
    seed = seeded()
    south = seed.repos[1].project.resolve()
    reads = tracker.run
    monkeypatch.setattr(
        tracker,
        "run",
        lambda project, argv: (1, "") if is_read(argv) and Path(project).resolve() == south else reads(project, argv),
    )
    page, _ = board_at()
    wait_for(lambda: _count(page) == str(_expected()), "the findings and the unreadable repo counted")
    _open_panel(page)

    panel = _panel(page)
    assert "south" in panel and UNREADABLE in panel



def test_a_fix_shows_its_command_first(board_at):
    page, seed = board_at()
    north, bead = _claimed(seed)
    view = _view_of(north, bead)
    _open_panel(page)

    button = f"attention-{view['short']}-stale-claim-fix"
    page("hover", f"#{button}")
    command = f"bd reclaim --id {bead}"
    wait_for(
        lambda: _js(page, "document.querySelector('.tool-tip')?.textContent ?? ''") == command,
        "the fix's tooltip to show its command",
    )
    assert _js(page, f"document.getElementById({json.dumps(button)}).ariaDescription") == command



def test_the_panel_tabs_both_ways(board_at):
    page, seed = board_at()
    north, bead = _claimed(seed)
    view = _view_of(north, bead)
    _open_panel(page)

    active = "document.activeElement.id"
    task, fix = f"attention-{view['short']}-stale-claim-task", f"attention-{view['short']}-stale-claim-fix"
    page("focus", f"#{task}")
    page("press", "Tab")
    assert _js(page, active) == fix
    page("press", "Shift+Tab")
    assert _js(page, active) == task
    page("press", "Escape")
    wait_for(lambda: not _in_page(page, "attention-panel"), "the panel to close")



def _rows_holding(page, rule: str, bead: str) -> int:
    """How many of the panel's rows for `rule` name `bead` (by its id's tip: the row shows the short id)."""
    return _js(
        page,
        f"[...document.querySelectorAll('#attention-panel .attention-row[data-rule={json.dumps(rule)}]')]"
        f".filter((row) => row.querySelector('.attention-id')?.title === {json.dumps(bead)}).length",
    )


def test_a_task_with_two_findings_loses_only_the_fixed(seeded, board_at):
    seed = seeded()
    north = seed.repos[0]
    bead = _two_findings(north)
    view = _view_of(north, bead)
    page, _ = board_at()
    _open_panel(page)
    wait_for(
        lambda: _rows_holding(page, "stale-claim", bead) == 1 and _rows_holding(page, "missing-ticket", bead) == 1,
        "the task's two findings",
    )

    reclaims = lambda: [call for call in north.tracker.calls if call[1][:2] == ["bd", "reclaim"]]
    before = len(reclaims())
    snapshot = paths.snapshot_path(paths.page_path(north.project))
    text = snapshot.read_text()
    # Its rule's fold lists the seed's other stale claims above it: bring it into the panel's view.
    _js(page, f"document.getElementById('attention-{view['short']}-stale-claim-fix').scrollIntoView({{block: 'center'}}); 1")
    page("click", f"#attention-{view['short']}-stale-claim-fix")
    wait_for(lambda: north.tracker.bd.beads[bead]["status"] == "open", "the claim to be released")
    # The bead's status moves before the press's refresh writes the snapshot the collect keys on:
    # waiting for the file keeps the watch from the kept collect of before the press.
    wait_for(lambda: snapshot.read_text() != text, "the refresh's snapshot")
    board_stream.watched(north.project)  # the server's watch sees the snapshot move
    wait_for(lambda: _rows_holding(page, "stale-claim", bead) == 0, "the fixed finding to leave")
    assert _rows_holding(page, "missing-ticket", bead) == 1
    ids = _js(page, "[...document.querySelectorAll('#attention-panel [id]')].map((el) => el.id)")
    assert len(ids) == len(set(ids)), ids
    # The fixed one's button is gone with its row, so no second post is possible.
    assert _js(page, f"document.getElementById('attention-{view['short']}-stale-claim-fix') === null")
    _js(page, f"document.getElementById('attention-{view['short']}-stale-claim-fix')?.click()")
    assert len(reclaims()) == before + 1



def test_the_panel_stays_open_when_the_last_finding_leaves(seeded, board_at):
    seed = seeded(repos=1, tasks=0)  # an empty board, so its one finding is the one made
    north = seed.repos[0]
    bead = _quiet(north)
    view = _view_of(north, bead)
    page, _ = board_at()
    wait_for(lambda: _count(page) == "1", "the one finding counted")
    assert _state(page, "state.repos[0].findings.length") == 1
    _open_panel(page)
    _js(page, "document.querySelector('.attention-close').focus(); 1")

    snapshot = paths.snapshot_path(paths.page_path(north.project))
    text = snapshot.read_text()
    # A press without focusing the fix, so only the panel's own behaviour can move focus.
    _js(page, f"document.getElementById('attention-{view['short']}-stale-claim-fix').click()")
    wait_for(lambda: north.tracker.bd.beads[bead]["status"] == "open", "the claim to be released")
    # The bead's status moves before the press's refresh writes the snapshot the collect keys on:
    # waiting for the file keeps the watch from the kept collect of before the press.
    wait_for(lambda: snapshot.read_text() != text, "the refresh's snapshot")
    board_stream.watched(north.project)  # the server's watch sees the snapshot move
    wait_for(lambda: _count(page) == "0", "the finding to leave")
    # It stays open on its empty state, and focus stays where it was: no close, no teleport.
    assert _in_page(page, "attention-panel")
    assert "nothing to fix" in _panel(page).lower()
    assert _js(page, "document.activeElement.className.includes('attention-close')")


def test_attention_badged_no_focus_theft(board_at):
    page, _ = board_at()
    wait_for(lambda: _count(page) == str(_expected()), "the findings counted")
    before = int(_count(page) or 0)
    _open_panel(page)
    _js(page, "document.querySelector('.attention-close').focus(); 1")

    extra = {"uid": "north/new-finding", "rule": "missing-ticket", "what": "A new finding.", "command": "", "verb": ""}
    _js(
        page,
        "window.__board.dispatch({type: 'repo', payload: {repo: (() => {"
        "  const repo = window.__board.getState().repos[0];"
        f"  return {{...repo, findings: [...repo.findings, {json.dumps(extra)}]}};"
        "})()}})",
    )
    wait_for(lambda: _count(page) == str(before + 1), "the badge to follow the new finding")
    # A finding arriving moves no focus and closes nothing: the count is read out in words instead.
    assert _js(page, "document.activeElement.className.includes('attention-close')")
    assert _in_page(page, "attention-panel")
    said = _js(page, "document.getElementById('header-attention-status')?.textContent ?? ''")
    assert str(before + 1) in said and "attention" in said


def test_the_more_button_carries_the_attention_badge(board_at):
    page, _ = board_at()
    wait_for(lambda: _count(page) == str(_expected()), "the findings counted")
    for _ in range(5):
        page("click", "#zoom-in")
    wait_for(lambda: _js(page, "document.getElementById('zoom-reset').textContent") == "150%", "the text at 150%")
    wait_for(lambda: _in_page(page, "header-more"), "the secondary tools to fold into More")
    # Folding the attention tool away does not hide its count: More carries the same badge.
    more = _js(
        page,
        "(() => { const m = document.getElementById('header-more');"
        "  return [m.dataset.count, Number(m.querySelector('.tool-count').textContent)]; })()",
    )
    assert more[0] == str(_expected())
    assert more[1] == (_js(page, "Number(document.getElementById('header-more').dataset.urgent)") or int(more[0] or 0))



def test_a_pending_fix_is_busy_and_keeps_focus(board_at, monkeypatch):
    page, seed = board_at()
    north, bead = _claimed(seed)
    view = _view_of(north, bead)
    gate = threading.Event()  # held, the post is out long enough to see it pending
    real = step

    def slow(project, verb, *rest):
        if verb == "reclaim":
            gate.wait(10)
        return real(project, verb, *rest)

    monkeypatch.setattr(board_posts, "step", slow)
    _open_panel(page)
    fix = f"attention-{view['short']}-stale-claim-fix"
    assert _js(page, f"document.getElementById('{fix}').classList.contains('av-button')")
    page("focus", f"#{fix}")
    page("click", f"#{fix}")

    wait_for(
        lambda: _js(page, f"document.getElementById('{fix}').getAttribute('aria-busy')") == "true",
        "the pending fix to show busy",
    )
    assert _js(page, f"document.getElementById('{fix}').textContent") != "Reclaim"  # told in words
    _js(page, f"document.getElementById('{fix}').click()")  # a press while it is out posts nothing
    assert _js(page, "document.activeElement.id") == fix  # and the keyboard's focus stays
    gate.set()
    wait_for(lambda: north.tracker.bd.beads[bead]["status"] == "open", "the claim to be released")
    reclaims = [call for call in north.tracker.calls if call[1][:2] == ["bd", "reclaim"]]
    assert len(reclaims) == 1



def test_a_copy_says_it_copied(seeded, board_at):
    seed = seeded(repos=1, tasks=0)  # an empty board, so its one row is the one made
    _old_closed(seed.repos[0])
    page, _ = board_at()
    wait_for(lambda: _count(page) == "1", "the one finding counted")
    _clipboard(page)
    _open_panel(page)

    page("click", "#attention-panel [data-rule='old-closed'] .attention-copy")
    wait_for(lambda: _copied(page), "the command to be copied")
    said = _row(page, "old-closed", "row.querySelector('[role=\"status\"]')?.textContent ?? ''")
    assert "copied" in said.lower()  # told in words, not an icon alone



def test_the_finding_reads_and_wraps_at_a_phone_width(seeded, board_at):
    seed = seeded()
    north = seed.repos[0]
    bead = _two_findings(north)  # its missing ticket's name is the long unbroken word
    view = _view_of(north, bead)
    page, _ = board_at()
    page("set", "viewport", "375", "800")
    _open_panel(page)

    page("set", "media", "light")
    ink = _rgb(_js(page, "getComputedStyle(document.querySelector('#attention-panel .attention-id')).color"))
    ground = _rgb(
        _js(page, "getComputedStyle(document.querySelector('#attention-panel .attention-id')).backgroundColor")
    )
    assert _contrast(ink, ground) >= 4.5
    panel = "document.getElementById('attention-panel')"
    assert _js(page, f"{panel}.scrollWidth") <= _js(page, f"{panel}.clientWidth")
    assert _js(page, "document.documentElement.scrollWidth") <= 375

    # A long name in a fix's tooltip wraps there too, the page never scrolling sideways.
    _dispatch(
        page,
        {
            "type": "repo",
            "payload": {
                "repo": {
                    "key": north.key,
                    "name": north.name,
                    "error": "",
                    "findings": [
                        {
                            "uid": f"north/{bead}",
                            "rule": "stale-claim",
                            "what": f"{STALE} 3 days.",
                            "command": f"bd reclaim --id {GONE.removesuffix('.md')}",
                            "verb": "reclaim",
                        }
                    ],
                }
            },
        }
    )
    fix = f"attention-{view['short']}-stale-claim-fix"
    wait_for(lambda: _in_page(page, fix), "the finding's fix")
    page("hover", f"#{fix}")
    wait_for(lambda: _js(page, "!!document.querySelector('.tool-tip')"), "the fix's tip")
    assert _js(page, "document.documentElement.scrollWidth") <= 375
    assert _js(page, "document.querySelector('.tool-tip').scrollWidth") <= _js(
        page, "document.querySelector('.tool-tip').clientWidth"
    )



def test_the_tool_tells_open_and_tab_leaves_to_the_next_tool(board_at):
    page, seed = board_at()
    wait_for(lambda: _in_page(page, "header-attention"), "the tool")
    assert _js(page, "document.getElementById('header-attention').getAttribute('aria-expanded')") == "false"
    _open_panel(page)
    assert _js(page, "document.getElementById('header-attention').getAttribute('aria-expanded')") == "true"

    # Tab on the panel's last button leaves to the header's next control, not the invisible guard.
    _js(page, "[...document.querySelectorAll('#attention-panel button')].at(-1).focus()")
    page("press", "Tab")
    assert _js(page, "document.activeElement.id") == "header-new-task"
    wait_for(lambda: not _in_page(page, "attention-panel"), "the panel to close")

