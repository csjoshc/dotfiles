"""Every state of a task as the assembled board shows it, in a real Chrome driven by agent-browser:
what a person reads for each state, from the board's own rules, on the card, in the summary, in the
drawer and in the action bar — and the moves among states the seeded board already holds: a wait on
a prerequisite, a failure's cause, a draft's missing Merge, Done told from Cancelled, and a hand-off
to a terminal.
The page is driven as a user drives it and read as a user reads it; what the server did is counted
beside it: the posts by route and the agent's session. The agents are the seed's fakes, and the
seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips.
"""

import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from avlib import acp, act, board, views
from avlib.routes import board_events, board_repos, shell
from browser_support import AGENT_BROWSER, wait_for
from fake_acp import FakeAgent

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

# The clipboard, kept from asking the browser's leave: what the page copies is held on the window.
CLIPBOARD = (
    "window.avCopied = null; Object.defineProperty(navigator.clipboard, 'writeText',"
    " { value: (text) => { window.avCopied = text; return Promise.resolve(); } }); 1"
)


class Gap(AssertionError):
    """A check of something the plan names and the board does not do yet. The test that holds one is
    marked as an expected failure for this error alone, so every other check of it still fails it."""


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a press's refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_events.looked])
    acp.listen(board_events.activity)
    yield
    acp.listen(None)


@pytest.fixture()
def posts():
    """Every post the page makes to a route of the board, in order: `made(route)` is that route's
    bodies, `verbs()` the verbs posted to /act, and `routes()` how many posts each route took."""
    seen: list[tuple[str, dict]] = []
    routes = {route: answer for route, answer in shell._POSTS.items() if route != "/theme"}

    def recorded(route):
        def answer(row, body):
            seen.append((route, body))
            return routes[route](row, body)

        return answer

    # A straight swap with its own restore: monkeypatch's undo would undo the seed's patches too.
    shell._POSTS.update({route: recorded(route) for route in routes})
    try:
        yield SimpleNamespace(
            made=lambda route: [body for at, body in seen if at == route],
            verbs=lambda: [body["verb"] for at, body in seen if at == "/act"],
            routes=lambda: dict(Counter(at for at, _ in seen)),
        )
    finally:
        shell._POSTS.update(routes)


# Reading the page.


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _attr(page, element_id: str, name: str):
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.getAttribute({json.dumps(name)}) ?? null")


def _card(page, short: str) -> tuple | None:
    """Where the task's card sits and the state it carries, as (column, state); None while the page
    draws no card for it."""
    found = _js(
        page,
        f"(() => {{ const el = document.getElementById({json.dumps('card-' + short)});"
        " return el ? [el.closest('.col')?.dataset.col ?? '', el.dataset.state] : null; })()",
    )
    return tuple(found) if found else None


def _chip(page, drawer: str) -> str:
    """The label the drawer's head shows for its task."""
    return _js(page, f"document.querySelector('#{drawer}-head .drawer-chip')?.textContent ?? ''")


def _buttons(page, inside: str) -> list[list]:
    """The action buttons inside one part of the drawer, in order: each one's words and whether it
    is the filled one."""
    return _js(
        page,
        f"[...document.querySelectorAll({json.dumps(inside + ' .action-button')})].map((el) =>"
        " [el.querySelector('.action-label').textContent, el.dataset.variant === 'primary'])",
    )


def _offers(page, drawer: str) -> list[str]:
    """The words of the action bar's buttons, in order."""
    return [words for words, _ in _buttons(page, f"#{drawer}-actions")]


def _filled(page, drawer: str) -> list[str]:
    """The words of the action bar's filled buttons."""
    return [words for words, filled in _buttons(page, f"#{drawer}-actions") if filled]


def _summary(page, short: str) -> dict | None:
    """What the card's open summary shows: its label, its activity line, its whole text, and the
    words of its button with the verb the button's id names ("" for both when it has none)."""
    return _js(
        page,
        f"""(() => {{
          const box = document.getElementById({json.dumps("summary-" + short)});
          if (!box) return null;
          const said = (name) => box.querySelector(name)?.textContent ?? "";
          const button = box.querySelector(".summary-action");
          return {{ label: said(".summary-label"), line: said(".summary-line"), text: box.textContent,
                   verb: button ? button.id.split("-action-").pop() : "", words: button?.textContent ?? "" }};
        }})()""",
    )


def _hover(page, short: str) -> dict:
    """Point at the task's card, scrolling the board to it first as a person does when the open
    drawer leaves no room for its column, and answer what its summary shows once it opens."""
    card = f"card-{short}"

    def shown() -> dict | None:
        found = _summary(page, short)
        # Pointed at again only while the pointer is not on the card, which is the driver's miss.
        # A card under the pointer that opens no summary is the board's, and fails here.
        if not found and not _js(page, f"document.getElementById({json.dumps(card)})?.matches(':hover') ?? false"):
            page("hover", f"#{card}")
        return found

    page("scrollintoview", f"#{card}")
    page("hover", f"#{card}")
    return wait_for(shown, f"the summary of {card}, with the pointer on it")


def _leave(page, short: str) -> None:
    """Take the pointer off the card and wait for its summary to close."""
    page("mouse", "move", "1", "1")
    wait_for(lambda: not _in_page(page, f"summary-{short}"), f"the summary of card-{short} to close")


def _waits_on(label: str, needed: dict) -> bool:
    """Whether a label says the task waits on `needed`, named by its id, with its repo's prefix or without."""
    return label in (f"Waiting on {needed['id']}", f"Waiting on {needed['id'].removeprefix(needed['repo'] + '-')}")


def _tip(page, button: str) -> str:
    """The text of a button's tooltip, opened with the pointer."""
    page("hover", f"#{button}")
    said = wait_for(lambda: _text(page, f"{button}-tip"), f"the tip of {button}")
    page.shot("button-tip")
    page("mouse", "move", "1", "1")
    wait_for(lambda: not _in_page(page, f"{button}-tip"), f"the tip of {button} to close")
    return said


# The seed, and what the server holds.


def _view(bead: str) -> dict:
    """The view of `bead` as the board's API answers it now."""
    return next(view for view in views.snapshot(board_repos.gather())["tasks"] if view["id"] == bead)


def _watched(repo) -> None:
    """One round of the board's watch on a repo: a refresh, as a watcher process leaves it, and the
    server's notice that its snapshot moved."""
    board.refresh(repo.project)
    board_events.watched(repo.project)


def _closed_lately(seed, *states: str, repo: int = 1) -> None:
    """Stamp the seed's closed tasks a day back from the real time, inside the week the unfolded
    Done column shows: the seed closes them at its tracker's fixed day."""
    bd = seed.repos[repo].tracker.bd
    for state in states:
        bd.beads[seed.task(state, repo)]["closed_at"] = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    board.refresh(seed.repos[repo].project)


def _scripted(seed, title: str, repo: int = 0, **made) -> tuple[str, FakeAgent]:
    """A new task in the seed's tracker whose agent, once started, is the fake made with `made`
    (its turn scripts, how it answers a start): the bead and the fake."""
    bead = seed.repos[repo].tracker.bd.create(title)
    fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}", **made)
    return bead, fake


def _started(seed, bead: str, status: str, repo: int = 0) -> None:
    """Start the task's agent, as a press of Start does, and wait until the board shows the status
    its agent then holds."""
    project, shows = seed.repos[repo].project, board.state._AGENT_STATES[status]
    assert act.step(project, "start", bead).done
    seed.until(f"{bead} is {status}", lambda: acp.held(project).get(bead, {}).get("status") == status)

    def shown() -> bool:
        tasks = views.snapshot(board_repos.gather())["tasks"]
        return any(view["id"] == bead and view["state"] == shows for view in tasks)

    # The agent's change of status refreshes the board on its own thread: a refresh made here
    # beside it would write the same file.
    wait_for(shown, f"the board to show {bead} as {shows}")


# Driving the page.


def _board(board_at, fragment: str = ""):
    """Open the board in a window wide enough for five columns beside a drawer, and unfold Done:
    a card that reaches Done is then drawn there. Answers the page."""
    page, _ = board_at(fragment)
    page("set", "viewport", "1600", "900")
    fold = wait_for(lambda: _js(page, "document.querySelector('.col-fold')?.id ?? ''"), "the board to load")
    page.shot("board-loaded")
    page("click", f"#{fold}")
    wait_for(lambda: _attr(page, fold, "aria-expanded") == "true", "Done to unfold")
    return page


def _open(page, short: str) -> str:
    """Click the task's card, which opens its drawer: the drawer's id, once its actions are drawn."""
    wait_for(lambda: _in_page(page, f"card-{short}"), f"card-{short}")
    page("scrollintoview", f"#card-{short}")
    page("click", f"#card-{short}")
    drawer = f"drawer-{short}"
    wait_for(lambda: _in_page(page, f"{drawer}-actions"), f"{drawer} to open")
    _leave(page, short)
    page.shot("drawer-open")
    return drawer


# Every state of a task, as it shows.

# What a person reads for each state, from the board's own rules: its column, what its label starts
# with, the words of its hover button, and the words of its action bar's buttons in order.
SHOWS = {
    "starting": ("working", "Starting", "", ["Cancel"]),
    "ready": ("todo", "Ready", "Start", ["Start", "Cancel"]),
    "waiting": ("todo", "Waiting on", "", ["Cancel"]),
    "held": ("todo", "Claimed outside the board", "Release", ["Release"]),
    "working": ("working", "Working", "Reply", ["Reply", "View changes", "Copy attach command", "Stop", "Cancel"]),
    "needs_you, a permission": ("needs_you", "Needs you", "Answer", ["View changes", "Copy attach command", "Stop", "Cancel"]),
    "needs_you, a reply": ("needs_you", "Needs you", "Reply", ["Reply", "View changes", "Copy attach command", "Stop", "Cancel"]),
    "failed": ("needs_you", "Failed", "Try again", ["Try again", "View changes", "Cancel"]),
    "stopped": ("needs_you", "Stopped", "Resume", ["Resume", "Reply", "View changes", "Copy attach command", "Cancel"]),
    "in_review": ("in_review", "In review", "Merge", ["Merge", "View changes", "Request review", "Reply", "Copy attach command", "Cancel"]),
    "done": ("done", "Done", "", []),
    "cancelled": ("done", "Cancelled", "Reopen", ["Reopen"]),
}
# The two answers to a permission request: the permission card draws them, never the bar.
ANSWERS = ("allow", "deny")


def _shows_its_view(page, view: dict, column: str, label: str, hover: str, bar: list[str]) -> None:
    """The card, its summary, its drawer's chip and its action bar show `view`, which reads as the
    board's rules say for its state."""
    short = view["short"]
    assert view["column"] == column and _card(page, short) == (column, view["state"])
    shown = _hover(page, short)
    _leave(page, short)
    assert shown["label"] == view["label"] and shown["label"].startswith(label)
    assert (shown["verb"], shown["words"]) == (view["primary"], hover)
    drawer = _open(page, short)
    chip = f"document.querySelector('#{drawer}-head .drawer-chip')"
    assert _js(page, f"[{chip}.textContent, {chip}.dataset.state]") == [view["label"], view["state"]]
    in_bar = [each for each in view["actions"] if each["verb"] not in ANSWERS]
    assert _offers(page, drawer) == bar == [each["label"] for each in in_bar]
    assert _filled(page, drawer) == [each["label"] for each in in_bar if each["primary"]]
    answers = [words for words, _ in _buttons(page, f"#{drawer}-permission")]
    assert answers == (["Allow once", "Deny"] if view["request"] else [])


def test_each_state_shows_as_its_view_says(board_at, seeded, subtests):
    seed = seeded()
    _closed_lately(seed, "done", "cancelled")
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
    assert _waits_on(shown["label"], needed) and _waits_on(shown["line"], needed)
    assert shown["verb"] == ""
    tagged = "[...document.querySelectorAll('.card-relation')].filter((el) => el.textContent).map((el) => el.id)"
    assert _js(page, tagged) == []

    _open(page, waiting["short"])
    wait_for(lambda: _in_page(page, "selection-bar"), "the selection bar")
    page.shot("selection-bar")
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
    assert (shown["label"], shown["line"]) == (f"Failed: {cause}", cause)
    assert (shown["verb"], shown["words"]) == ("try_again", "Try again")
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
    page.shot("draft-no-merge")
    assert _offers(page, drawer) == ["View changes", "Request review", "Reply", "Copy attach command", "Cancel"]
    assert _filled(page, drawer) == []
    assert _card(page, short) == ("in_review", "in_review") and _chip(page, drawer) == "In review"
    shown = _hover(page, short)
    assert (shown["label"], shown["verb"], shown["words"]) == ("In review", "", "")
    assert not _in_page(page, f"card-{short}-action-merge")


def test_done_and_cancelled_are_told_apart(board_at, seeded):
    seed = seeded()
    _closed_lately(seed, "done", "cancelled")
    done, cancelled = _view(seed.task("done")), _view(seed.task("cancelled"))
    page = _board(board_at)
    wait_for(lambda: _card(page, done["short"]), "the Done card")
    page.shot("done-card")
    assert _card(page, done["short"]) == ("done", "done")
    assert _card(page, cancelled["short"]) == ("done", "cancelled")
    dot = "getComputedStyle(document.querySelector('#card-{} .card-dot')).backgroundColor"
    assert _js(page, dot.format(done["short"])) != _js(page, dot.format(cancelled["short"]))

    shown = _hover(page, cancelled["short"])
    _leave(page, cancelled["short"])
    assert (shown["label"], shown["verb"], shown["words"]) == ("Cancelled", "reopen", "Reopen")
    shown = _hover(page, done["short"])
    _leave(page, done["short"])
    assert (shown["label"], shown["verb"], shown["words"]) == ("Done", "", "")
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
    page.shot("handed-to-terminal")
    assert _card(page, short) == ("working", "stopped")
    shown = _hover(page, short)
    _leave(page, short)
    assert (shown["label"], shown["verb"], shown["words"]) == ("Handed to a terminal", "resume", "Resume")
    assert _offers(page, drawer)[0] == "Resume" and _filled(page, drawer) == ["Resume"]
    run = seed.repos[0].tracker.bd.beads[bead]["metadata"]
    # The hand-off cuts a turn still running; the fake codex row's resume takes no prompt word.
    assert _js(page, "window.avCopied") == f"(cd '{run['av_worktree']}' && codex resume {run['av_session']})"
    assert posts.routes() == {"/act": 1} and posts.verbs() == ["terminal"] and run["av_terminal"] == "cut"
    assert not acp.holds(run["av_session"]) and seed.host.rex == []

    said = _tip(page, f"{drawer}-action-resume")
    if "quit it in the terminal first" not in said:
        raise Gap(f"Resume's tooltip reads {said!r}")
