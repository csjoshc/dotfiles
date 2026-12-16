"""Every state of a task as the assembled board shows it, in a real Chrome driven by agent-browser:
what a person reads for each state, from the board's own rules, on the card, in the summary, in the
drawer and in the action bar.
The page is driven as a user drives it and read as a user reads it; the agents are the seed's fakes,
and the seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json

import pytest
from avlib import views
from avlib.acp import supervisor
from avlib.act import hooks
from avlib.act.landing import step
from avlib.board import joined, state
from avlib.routes import board_stream
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from board_ui_support import read
from board_ui_support import text_of as _text
from board_waits import until
from browser_support import wait_for
from fake_acp import FakeAgent
from journey_board_together_test import CLIPBOARD
from journey_first_visit_test import _tip
from journey_live_while_busy_test import Gap
from journey_task_life_test import _buttons, _card, _chip, _filled, _offers, _waits_on, _watched


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a press's refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])
    supervisor.listen(board_stream.activity)
    yield
    supervisor.listen(None)


# Reading the page. An agent-browser call is a process of its own, so a check reads what it needs in
# one call and waits inside the page rather than polling from here.


def _shown(page, short: str) -> dict:
    """The card's place and state, and its summary, read in one round trip: the summary is None until
    the pointer opens it."""
    return read(
        page,
        card=f"(() => {{ const el = document.getElementById({json.dumps('card-' + short)});"
        " return el ? [el.closest('.col')?.dataset.col ?? '', el.dataset.state] : null; })()",
        summary=f"(() => {{ const box = document.getElementById({json.dumps('summary-' + short)});"
        " if (!box) return null;"
        " const said = (name) => box.querySelector(name)?.textContent ?? '';"
        " const button = box.querySelector('.summary-action');"
        " return { label: said('.summary-label'), line: said('.summary-line'), text: box.textContent,"
        " verb: button ? button.id.split('-action-').pop() : '', words: button?.textContent ?? '' }; })()",
    )


def _opens(page, short: str, what: str, fail: bool = True):
    """Wait inside the page for the card's summary to be drawn, one call for the whole wait."""
    return until(page, f"!!document.getElementById({json.dumps('summary-' + short)})", what, fail=fail)


def _hover(page, short: str) -> dict:
    """Point at the task's card, scrolling the board to it first as a person does when the open
    drawer leaves no room for its column, and answer what its card and open summary show. Pointed at
    again only while the pointer is not on the card, which is the driver's miss: a card under the
    pointer that opens no summary is the board's, and fails here."""
    card = f"card-{short}"
    page("scrollintoview", f"#{card}")
    page("hover", f"#{card}")
    what = f"the summary of {card}, with the pointer on it"
    if _opens(page, short, what, fail=False) is None:
        if not read(page, on_it=f"document.getElementById({json.dumps(card)})?.matches(':hover') ?? false")["on_it"]:
            page("hover", f"#{card}")
        _opens(page, short, what)
    return _shown(page, short)


def _leave(page, short: str) -> None:
    """Take the pointer off the card and wait for its summary to close."""
    page("mouse", "move", "1", "1")
    until(page, f"!document.getElementById({json.dumps('summary-' + short)})", f"the summary of card-{short} to close")


def _bar(page, drawer: str) -> dict:
    """The drawer's chip and the buttons of its action bar and permission card, read in one round
    trip: each button's words and whether it is the filled one."""
    return read(
        page,
        chip=f"(() => {{ const chip = document.querySelector({json.dumps('#' + drawer + '-head .drawer-chip')});"
        " return chip ? [chip.textContent, chip.dataset.state] : ['', '']; })()",
        buttons=f"[...document.querySelectorAll({json.dumps(f'#{drawer}-actions .action-button')})].map((el) =>"
        " [el.querySelector('.action-label').textContent, el.dataset.variant === 'primary'])",
        answers=f"[...document.querySelectorAll({json.dumps(f'#{drawer}-permission .action-button')})].map((el) =>"
        " [el.querySelector('.action-label').textContent, el.dataset.variant === 'primary'])",
    )


# The seed, and what the server holds.


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _scripted(seed, title: str, repo: int = 0, **made) -> tuple[str, FakeAgent]:
    """A new task in the seed's tracker whose agent, once started, is the fake made with `made`
    (its turn scripts, how it answers a start): the bead and the fake."""
    bead = seed.repos[repo].tracker.bd.create(title)
    fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}", **made)
    return bead, fake


def _started(seed, bead: str, status: str, repo: int = 0) -> None:
    """Start the task's agent, as a press of Start does, and wait until the board shows the status
    its agent then holds."""
    project, shows = seed.repos[repo].project, state._AGENT_STATES[status]
    assert step(project, "start", bead).done
    seed.until(f"{bead} is {status}", lambda: supervisor.held(project).get(bead, {}).get("status") == status)

    def shown() -> bool:
        tasks = views.snapshot(joined.gather())["tasks"]
        return any(view["id"] == bead and view["state"] == shows for view in tasks)

    # The agent's change of status refreshes the board on its own thread: a refresh made here
    # beside it would write the same file.
    wait_for(shown, f"the board to show {bead} as {shows}")


# Driving the page.


def _board(board_at):
    """Open the board in the window `board_at` gives it, and unfold Done: a card that reaches Done is
    then drawn there. Answers the page."""
    page, _ = board_at()
    fold = until(page, "document.querySelector('.col-fold')?.id ?? ''", "the board to load")
    page("click", f"#{fold}")
    until(
        page,
        f"document.getElementById({json.dumps(fold)}).getAttribute('aria-expanded') === 'true'",
        "Done to unfold",
    )
    return page


def _open(page, short: str) -> str:
    """Click the task's card, which opens its drawer: the drawer's id, once its actions are drawn."""
    card = f"card-{short}"
    until(page, f"!!document.getElementById({json.dumps(card)})", card)
    page("scrollintoview", f"#{card}")
    page("click", f"#{card}")
    drawer = f"drawer-{short}"
    until(page, f"!!document.getElementById({json.dumps(drawer + '-actions')})", f"{drawer} to open")
    _leave(page, short)
    return drawer


# Every state of a task, as it shows.

# What a person reads for each state, from the board's own rules: its column, what its label starts
# with, the words of its hover button, and the words of its action bar's buttons in order.
SHOWS = {
    "starting": ("working", "Starting", "", ["Cancel"]),
    "ready": ("todo", "Ready", "Start", ["Start", "Cancel"]),
    "waiting": ("todo", "Waiting on", "", ["Cancel"]),
    "held": ("todo", "Claimed outside the board", "Release", ["Release"]),
    "working": ("working", "Working", "Reply", ["Reply", "View changes", "Open", "Copy attach command", "Stop", "Cancel"]),
    "needs_you, a permission": ("needs_you", "Needs you", "Answer", ["View changes", "Open", "Copy attach command", "Stop", "Cancel"]),
    "needs_you, a reply": ("needs_you", "Needs you", "Reply", ["Reply", "View changes", "Open", "Copy attach command", "Stop", "Cancel"]),
    "failed": ("needs_you", "Failed", "Try again", ["Try again", "View changes", "Cancel"]),
    "stopped": ("needs_you", "Stopped", "Resume", ["Resume", "Reply", "View changes", "Open", "Copy attach command", "Cancel"]),
    "in_review": ("in_review", "In review", "Merge", ["Merge", "View changes", "Request review", "Reply", "Open", "Copy attach command", "Cancel"]),
    "done": ("done", "Done", "Reopen", ["Reopen"]),
    "cancelled": ("done", "Cancelled", "Reopen", ["Reopen"]),
}
# The two answers to a permission request: the permission card draws them, never the bar.
ANSWERS = ("allow", "deny")


def _shows_its_view(page, view: dict, column: str, label: str, hover: str, bar: list[str]) -> None:
    """The card, its summary, its drawer's chip and its action bar show `view`, which reads as the
    board's rules say for its state."""
    short = view["short"]
    assert view["column"] == column
    shown = _hover(page, short)
    _leave(page, short)
    assert shown["card"] == [column, view["state"]]
    summary = shown["summary"]
    assert summary is not None, f"card-{short} opened no summary"
    assert summary["label"] == view["label"] and summary["label"].startswith(label)
    assert (summary["verb"], summary["words"]) == (view["primary"], hover)
    drawn = _bar(page, _open(page, short))
    assert drawn["chip"] == [view["label"], view["state"]]
    in_bar = [each for each in view["actions"] if each["verb"] not in ANSWERS]
    assert [words for words, _ in drawn["buttons"]] == bar == [each["label"] for each in in_bar]
    assert [words for words, filled in drawn["buttons"] if filled] == [each["label"] for each in in_bar if each["primary"]]
    assert [words for words, _ in drawn["answers"]] == (["Allow once", "Deny"] if view["request"] else [])


def test_each_state_shows_as_its_view_says(board_at, seeded, subtests):
    seed = seeded()
    # Needs you in its two forms, each held for as long as the test runs: an agent that asks a
    # permission and keeps its turn, and one whose turn ended and that waits for a reply.
    asking, _ = _scripted(seed, "ABANDON the archive prune")
    _started(seed, asking, "waiting")
    idle, _ = _scripted(seed, "Plan the release notes")
    _started(seed, idle, "idle")
    beads = {"needs_you, a permission": asking, "needs_you, a reply": idle}
    page = _board(board_at)
    for name, reads in SHOWS.items():
        with subtests.test(name):
            view = _view(beads.get(name) or seed.task(name))
            assert view["state"] == name.partition(",")[0]
            _shows_its_view(page, view, *reads)


def test_waiting_names_what_it_waits_on(board_at, seeded):
    seed = seeded()
    waiting, needed = _view(seed.task("waiting")), _view(seed.task("ready"))
    page = _board(board_at)
    shown = _hover(page, waiting["short"])
    _leave(page, waiting["short"])
    # Said once: the label names it, the summary lists it by id and title, and no line repeats it.
    assert _waits_on(shown["summary"]["label"], needed) and shown["summary"]["line"] == ""
    assert needed["title"] in shown["summary"]["text"]
    assert shown["summary"]["verb"] == ""
    tagged = "[...document.querySelectorAll('.card-relation')].filter((el) => el.textContent).map((el) => el.id)"
    assert _js(page, tagged) == []

    _open(page, waiting["short"])
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection bar")
    assert _js(page, tagged) == [f"card-{needed['short']}-relation"]
    assert _text(page, f"card-{needed['short']}-relation") == "needs"
    said = _text(page, "selection-bar")
    assert waiting["id"] in said and "1 prerequisite" in said and "0 dependents" in said



def test_a_failure_says_its_cause(board_at, seeded):
    seed = seeded()
    failed = _view(seed.task("failed"))
    cause = "the model is overloaded"
    page = _board(board_at)
    shown = _hover(page, failed["short"])
    _leave(page, failed["short"])
    assert (shown["summary"]["label"], shown["summary"]["line"]) == (f"Failed: {cause}", cause)
    assert (shown["summary"]["verb"], shown["summary"]["words"]) == ("try_again", "Try again")
    drawer = _open(page, failed["short"])
    assert _chip(page, drawer) == f"Failed: {cause}"
    assert _js(page, f"document.querySelector('#{drawer}-head .drawer-chip').dataset.state") == "failed"



def test_a_draft_offers_no_merge(board_at, seeded):
    seed = seeded()
    review = _view(seed.task("in_review"))
    short = review["short"]
    page = _board(board_at)
    drawer = _open(page, short)
    # While its pull request is open, Merge is what the task offers first.
    assert _offers(page, drawer)[0] == "Merge"

    # The pull request is turned into a draft on GitHub, and the board's watch sees it.
    [pull] = seed.host.pulls
    pull["isDraft"] = True
    _watched(seed.repos[1])
    wait_for(lambda: "Merge" not in _offers(page, drawer), "Merge to leave the drawer")
    assert _offers(page, drawer) == ["View changes", "Request review", "Reply", "Open", "Copy attach command", "Cancel"]
    assert _filled(page, drawer) == []
    assert _card(page, short) == ("in_review", "in_review") and _chip(page, drawer) == "In review"
    shown = _hover(page, short)
    assert (shown["summary"]["label"], shown["summary"]["verb"], shown["summary"]["words"]) == ("In review", "", "")
    assert not _in_page(page, f"card-{short}-action-merge")



def test_done_and_cancelled_are_told_apart(board_at, seeded):
    seed = seeded()
    done, cancelled = _view(seed.task("done")), _view(seed.task("cancelled"))
    page = _board(board_at)
    wait_for(lambda: _card(page, done["short"]), "the Done card")
    assert _card(page, done["short"]) == ("done", "done")
    assert _card(page, cancelled["short"]) == ("done", "cancelled")
    dot = "getComputedStyle(document.querySelector('#card-{} .card-dot')).backgroundColor"
    assert _js(page, dot.format(done["short"])) != _js(page, dot.format(cancelled["short"]))

    shown = _hover(page, cancelled["short"])
    _leave(page, cancelled["short"])
    assert (shown["summary"]["label"], shown["summary"]["verb"], shown["summary"]["words"]) == ("Cancelled", "reopen", "Reopen")
    shown = _hover(page, done["short"])
    _leave(page, done["short"])
    assert (shown["summary"]["label"], shown["summary"]["verb"], shown["summary"]["words"]) == ("Done", "", "")
    drawer = _open(page, cancelled["short"])
    assert _chip(page, drawer) == "Cancelled" and _offers(page, drawer) == ["Reopen"]
    drawer = _open(page, done["short"])
    assert _chip(page, drawer) == "Done" and _buttons(page, f"#{drawer}") == []



def test_a_handed_off_task_stays_in_working(board_at, seeded, posts):
    seed = seeded()
    bead = seed.task("working")
    short = _view(bead)["short"]
    page = _board(board_at)
    drawer = _open(page, short)
    _js(page, CLIPBOARD)
    assert _card(page, short) == ("working", "working")

    # A hand-off is a press of Copy attach command: the board lets go of the conversation.
    page("click", f"#{drawer}-action-terminal")
    wait_for(lambda: _chip(page, drawer) == "Handed to a terminal", "the label to say it was handed to a terminal")
    assert _card(page, short) == ("working", "stopped")
    shown = _hover(page, short)
    _leave(page, short)
    assert (shown["summary"]["label"], shown["summary"]["verb"], shown["summary"]["words"]) == ("Handed to a terminal", "resume", "Resume")
    assert _offers(page, drawer)[0] == "Resume" and _filled(page, drawer) == ["Resume"]
    run = seed.repos[0].tracker.bd.beads[bead]["metadata"]
    # The hand-off cuts a turn still running; the fake codex row's resume takes no prompt word.
    assert _js(page, "window.avCopied") == f"(cd '{run['av_worktree']}' && codex resume {run['av_session']})"
    assert [body["verb"] for body in posts.made("/act")] == ["terminal"] and run["av_terminal"] == "cut"
    assert not supervisor.holds(run["av_session"])

    said = _tip(page, f"{drawer}-action-resume")
    if "quit it in the terminal first" not in said:
        raise Gap(f"Resume's tooltip reads {said!r}")

