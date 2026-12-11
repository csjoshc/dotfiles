"""The whole board on one journey, in a real Chrome driven by agent-browser: a task started, handed
to a terminal, taken back, sent to Request review and merged, while a second task's plan runs
beside it — what neither half's tests prove alone: two agents' turns and presses interleaved on one
board, each landing on its own card, feed and drawer.
The page is driven as a user drives it and read as a user reads it; what the server did is counted
beside it: the posts by route, the agents' answers and the seed's gh.
The seeded board and the page come from this directory's conftest; agent-browser and the runtime's
packages or the file skips."""

import http.client
import json
import shutil
import threading
import time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import core, passkey, pulls, views
from avlib.acp import supervisor
from avlib.act import hooks, press
from avlib.act.landing import step
from avlib.board import joined, live
from avlib.board import state as board_state
from avlib.routes import board_stream, shell
from board_ui_support import js as _js
from board_waits import armed, gone, shown, until
from browser_support import make_fixtures, wait_for
from fake_acp import FakeAgent

HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
COLUMNS = ("todo", "working", "needs_you", "in_review", "done")
WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false,"
    " focus() {}, close() { this.closed = true; } }; window.opened.push(win); return win; }; 1"
)
CLIPBOARD = (
    "window.avCopied = null; Object.defineProperty(navigator, 'clipboard',"
    " { value: { writeText: (text) => { window.avCopied = text; return Promise.resolve(); } } }); 1"
)


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """What `server.serve` wires and the listeners these tests run under leave out: the look listener
    that publishes a press's refresh, and the one listener of every agent's activity entries."""
    monkeypatch.setattr(hooks, "LOOKED", [*hooks.LOOKED, board_stream.looked])
    supervisor.listen(board_stream.activity)
    yield
    supervisor.listen(None)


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


def _card_location(short: str) -> str:
    return (
        f"(() => {{ const el = document.getElementById({json.dumps("card-" + short)});"
        " return el ? [el.closest('.col')?.dataset.col ?? '', el.dataset.state] : null; })()"
    )


def _card(page, short: str) -> tuple | None:
    found = _js(page, _card_location(short))
    return tuple(found) if found else None


def _moves(page, short: str, column: str, state: str) -> None:
    until(
        page,
        f"(card => card?.[0] === {json.dumps(column)} && card[1] === {json.dumps(state)})({_card_location(short)})",
        f"card-{short} to show {state} in {column}",
        seconds=30,
    )


def _counts(page) -> dict[str, int]:
    count = "(el) => [el.dataset.col, Number(el.querySelector('.col-count').textContent)]"
    return _js(page, f"Object.fromEntries([...document.querySelectorAll('.col-head')].map({count}))")


def _chip_is(drawer: str, chip: str) -> str:
    """The expression that reads whether the drawer's chip says `chip`."""
    return f"document.querySelector('#{drawer}-head .drawer-chip')?.textContent === {json.dumps(chip)}"


def _bar_starts(drawer: str, first: str, filled: list[str]) -> str:
    """The expression that reads whether the drawer's action bar leads with `first` and fills exactly
    `filled`, from one read of the buttons."""
    buttons = f"document.querySelectorAll('#{drawer}-actions .action-button')"
    return f"""(() => {{
        const all = [...{buttons}].map((el) => [el.querySelector('.action-label').textContent,
                                               el.dataset.variant === 'primary']);
        return all[0]?.[0] === {json.dumps(first)}
            && JSON.stringify(all.filter(([, on]) => on).map(([words]) => words)) === JSON.stringify({json.dumps(filled)});
    }})()"""


def _summary_contents(short: str) -> str:
    return f"""(() => {{
          const box = document.getElementById({json.dumps("summary-" + short)});
          if (!box) return null;
          const button = box.querySelector(".summary-action");
          return {{ line: box.querySelector(".summary-line")?.textContent ?? "",
                   verb: button ? button.id.split("-action-").pop() : "", words: button?.textContent ?? "" }};
        }})()"""


def _hover(page, short: str) -> dict:
    card = f"card-{short}"
    hovered = f"document.getElementById({json.dumps(card)})?.matches(':hover')"
    ready = f"({_summary_contents(short)}) ?? (({hovered}) ? null : 'retry')"
    what = f"the summary of {card}, with the pointer on it"

    page("scrollintoview", f"#{card}")
    page("hover", f"#{card}")
    deadline = time.monotonic() + 30

    def shown() -> dict | None:
        # A missed hover needs a real pointer move. A card under the pointer must open on its own.
        found = until(page, ready, what, seconds=max(0, deadline - time.monotonic()))
        if found == "retry":
            page("hover", f"#{card}")
            return None
        return found

    return wait_for(shown, what)


def _leave(page, short: str) -> None:
    page("mouse", "move", "1", "1")
    gone(page, "summary-" + short, f"the summary of card-{short} to close")


def _feed_lines(drawer: str, kind: str) -> str:
    lines = f'#{drawer}-activity .feed-line[data-kind="{kind}"]'
    return f"[...document.querySelectorAll({json.dumps(lines)})].map((el) => el.textContent)"


def _lines(page, drawer: str, kind: str) -> list[str]:
    return _js(page, _feed_lines(drawer, kind))


def _in_feed(page, drawer: str, kind: str, text: str) -> None:
    until(
        page,
        f"{_feed_lines(drawer, kind)}.some((line) => line.includes({json.dumps(text)}))",
        f"the feed to show {text!r}",
        seconds=30,
    )


# The seed, and what the server holds.


def _view(bead: str) -> dict:
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _watched(repo) -> None:
    live.refresh(repo.project)
    board_stream.watched(repo.project)


def _gh_shows(seed, monkeypatch) -> None:
    def view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        return json.dumps(pull | {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD})

    monkeypatch.setattr(pulls, "_view", view)


def _owner() -> None:
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""


def _merges(seed) -> list[list[str]]:
    return [argv for argv in seed.host.ran if argv[:3] == ["gh", "pr", "merge"]]


def _use_passkey(page) -> None:
    address = until(page, "window.opened.at(-1)?.address", "the dialog to open the passkey window", seconds=30)
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
    assert len(ticket) == 43, address
    body = json.dumps(make_fixtures.assertion(ticket, origin=f"http://{host}")).encode()
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    headers = {
        "Host": host,
        "Content-Type": "application/json",
        "Origin": f"http://{host}",
        "Sec-Fetch-Site": "same-origin",
    }
    conn.request("POST", f"/passkey/{ticket}", body, headers)
    assert conn.getresponse().status == 200
    conn.close()
    _js(page, "window.opened.at(-1).close(); 1")


def _close_dialog(page, name: str, said: str) -> None:
    dialog = "confirm-" + name
    until(
        page,
        f"document.getElementById({json.dumps(dialog + '-said')})?.textContent?.includes({json.dumps(said)})",
        f"the {name} dialog to say {said!r}",
        seconds=30,
    )
    page("click", f"#confirm-{name}-keep")
    gone(page, dialog, f"the {name} dialog to close")


def _board(board_at):
    page, _ = board_at()
    page("set", "viewport", "1600", "900")
    until(page, "document.querySelector('.col-head') !== null", "the board to load", seconds=30)
    return page


def _unfold_done(page) -> None:
    """Press Done's fold once it is drawn — it exists only while a card is hidden there, and
    the open drawer can sit over it, so the press goes through the page."""
    fold = until(page, "document.querySelector('.col-fold')?.id", "a card hidden in Done", seconds=30)
    _js(page, f"document.getElementById({json.dumps(fold)}).click()")
    until(
        page,
        f"document.getElementById({json.dumps(fold)})?.getAttribute('aria-expanded') === 'true'",
        "Done to unfold",
        seconds=30,
    )


def _open(page, short: str) -> str:
    card = f"card-{short}"
    shown(page, card, card)
    page("scrollintoview", f"#{card}")
    page("click", f"#{card}")
    drawer = f"drawer-{short}"
    shown(page, drawer + "-actions", f"{drawer} to open")
    _leave(page, short)
    return drawer


def _started(seed, bead: str, status: str, repo) -> None:
    project = repo.project
    shows = board_state._AGENT_STATES[status]
    assert step(project, "start", bead).done
    seed.until(f"{bead} is {status}", lambda: supervisor.held(project).get(bead, {}).get("status") == status)

    def shown() -> bool:
        tasks = views.snapshot(joined.gather())["tasks"]
        return any(view["id"] == bead and view["state"] == shows for view in tasks)

    wait_for(shown, f"the board to show {bead} as {shows}")


def _waits(fake, process, gate: threading.Event) -> bool:
    since = len(fake.seen)
    while not gate.wait(0.01):
        if process.ended.is_set() or "session/cancel" in [method for method, _ in fake.seen[since:]]:
            return False
    return True


def _git(host, calls: list[list[str]]):
    """act.press.call for the journey: the worktree a review makes and removes is a real directory;
    every other call is answered as the seed's host answers it (as review_test.py's `_git`)."""

    def ran(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        calls.append(argv)
        if argv[:3] == ["git", "worktree", "add"]:
            Path(argv[4]).mkdir(parents=True, exist_ok=True)
            return 0, ""
        if argv[:3] == ["git", "worktree", "remove"]:
            shutil.rmtree(argv[3], ignore_errors=True)
            return 0, ""
        return host.run(cwd, argv, timeout)

    return ran


# The journey's two tasks: one through the whole board's verbs, one holding a plan beside it.

TITLE_A = "SHIP the whole board together"
TITLE_B = "PLAN the rollout beside it"
COMMAND = "pytest tests/board -q"
PULL = {
    "number": 41,
    "state": "OPEN",
    "isDraft": False,
    "title": "The whole board together",
    "url": "https://github.com/north/app/pull/41",
}


def _works_then_opens(gates: dict, host, bead: str):
    """The journey task's turns: first it runs a command and works until let open its pull request."""

    def turn(fake, process) -> str:
        call = {"toolCallId": "c1", "kind": "execute", "title": COMMAND}
        fake.update(process, {"sessionUpdate": "tool_call", "status": "in_progress", **call})
        if not _waits(fake, process, gates["opens a pull request"]):
            return "cancelled"
        host.origin.add(f"task/{bead}")
        host.pulls.append(PULL | {"headRefName": f"task/{bead}"})
        fake.update(process, {"sessionUpdate": "tool_call_update", "toolCallId": "c1", "status": "completed"})
        done = {"toolCallId": "c2", "kind": "execute", "title": "gh pr create --base main"}
        fake.update(process, {"sessionUpdate": "tool_call", "status": "completed", **done})
        return "end_turn"

    return turn


def _plans(gate: threading.Event):
    """The second task's one turn: it works, held, until the test lets it end."""

    def turn(fake, process) -> str:
        fake.update(
            process,
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Planning the rollout."}},
        )
        if not _waits(fake, process, gate):
            return "cancelled"
        fake.update(
            process,
            {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "The plan is written."}},
        )
        return "end_turn"

    return turn


def test_two_tasks_cross_the_board_together(board_at, seeded, posts, page, monkeypatch, subtests):
    seed = seeded(repos=1, tasks=0)
    repo = seed.repos[0]
    _owner()
    _gh_shows(seed, monkeypatch)

    gates = {name: threading.Event() for name in ("opens a pull request", "plan ends")}
    bead_a = repo.tracker.bd.create(TITLE_A)
    seed.agents[bead_a] = FakeAgent(
        session=f"sess-{bead_a}", turns={"SHIP": _works_then_opens(gates, seed.host, bead_a)}
    )
    bead_b = repo.tracker.bd.create(TITLE_B)
    seed.agents[bead_b] = FakeAgent(session=f"sess-{bead_b}", turns={"PLAN": _plans(gates["plan ends"])})
    live.refresh(repo.project)
    view_a, view_b = _view(bead_a), _view(bead_b)

    page = _board(board_at)
    _js(page, WINDOWS + "; " + CLIPBOARD)
    drawer_a = _open(page, view_a["short"])
    posts_seen = posts

    with subtests.test("both start"):
        page("click", f"#{drawer_a}-action-start")
        _moves(page, view_a["short"], "working", "working")
        # The second task starts from its card's summary button, as a second thing the owner does
        # mid-flow — a press there opens no drawer, so the first task's stays.
        summary = _hover(page, view_b["short"])
        assert (summary["verb"], summary["words"]) == ("start", "Start")
        page("click", f"#card-{view_b['short']}-action-start")
        _leave(page, view_b["short"])
        _moves(page, view_b["short"], "working", "working")
        assert posts_seen.verbs() == ["start", "start"]

    with subtests.test("one is handed to a terminal while the other plans"):
        shown(page, drawer_a + "-action-terminal", "Copy attach command to be offered")
        page("click", f"#{drawer_a}-action-terminal")
        until(page, _chip_is(drawer_a, "Handed to a terminal"), "the hand-off to show", seconds=30)
        _moves(page, view_a["short"], "working", "stopped")
        assert _card(page, view_b["short"]) == ("working", "working")  # the plan is undisturbed
        run = repo.tracker.bd.beads[bead_a]["metadata"]
        assert _js(page, "window.avCopied") == f"(cd '{run['av_worktree']}' && codex resume {run['av_session']})"

    with subtests.test("taken back"):
        shown(page, drawer_a + "-action-resume", "Resume to be offered")
        page("click", f"#{drawer_a}-action-resume")
        # The resumed conversation is a new session, idle until its next message: the board reads
        # that as Needs you.
        _moves(page, view_a["short"], "needs_you", "needs_you")
        until(page, _chip_is(drawer_a, "Needs you"), "the chip to read Needs you", seconds=30)
        assert _card(page, view_b["short"]) == ("working", "working")
        assert posts_seen.verbs()[-1] == "resume"

    with subtests.test("its pull request opens while the plan runs"):
        # The owner's next message is the SHIP turn: it works, then opens its pull request once let.
        assert supervisor.send(f"sess-{bead_a}", "SHIP the branch and open its pull request") is None
        _moves(page, view_a["short"], "working", "working")
        gates["opens a pull request"].set()
        _moves(page, view_a["short"], "in_review", "in_review")
        link = f"document.querySelector('#{drawer_a}-fields a')"
        until(page, f"{link}?.href === {json.dumps(PULL['url'])}", "the drawer to link the pull request", seconds=30)
        until(page, _bar_starts(drawer_a, "Merge", ["Merge"]), "the bar to offer Merge filled", seconds=30)
        assert _card(page, view_b["short"]) == ("working", "working")

    with subtests.test("a review is asked for"):
        # Request review makes the reviewer a worktree and a fake of its own (`review-<bead>`). Its
        # turn holds until released, so the board's "reviewing" can be read while it runs.
        calls: list[list[str]] = []
        monkeypatch.setattr(press, "call", _git(seed.host, calls))
        reviewer = FakeAgent(session=f"sess-review-{bead_a}", turns={"Review": lambda fake, process: fake.held()})
        seed.agents[f"review-{bead_a}"] = reviewer
        shown(page, drawer_a + "-action-review", "Request review to be offered")
        page("click", f"#{drawer_a}-action-review")
        wait_for(lambda: posts_seen.verbs()[-1] == "review", "the review press to post")
        wait_for(lambda: calls, "the press to reach git for the review's worktree", 30)
        wait_for(
            lambda: supervisor.held(repo.project).get(f"{bead_a}:review", {}).get("status") == "working",
            "the reviewer to be on it",
            30,
        )
        _watched(repo)
        until(
            page,
            f"(document.querySelector('#{drawer_a}-head .drawer-chip')?.textContent ?? '').toLowerCase().includes('reviewing')",
            "the chip to say reviewing",
            seconds=30,
        )
        # The turn ends: the reviewer is ended and the task's agent is told to fix its findings.
        reviewer.release()
        wait_for(
            lambda: f"{bead_a}:review" not in supervisor.held(repo.project),
            "the finished reviewer to leave the board's agents",
            30,
        )
        until(page, _chip_is(drawer_a, "In review"), "the chip back to In review", seconds=30)

    with subtests.test("it is merged"):
        shown(page, drawer_a + "-action-merge", "Merge to be offered")
        page("click", f"#{drawer_a}-action-merge")
        armed(page, "confirm-merge-go")
        page("click", "#confirm-merge-go")
        _use_passkey(page)
        _close_dialog(page, "merge", f"Merged pull request #{PULL['number']}")
        _unfold_done(page)
        _moves(page, view_a["short"], "done", "done")
        assert _merges(seed) == [["gh", "pr", "merge", str(PULL["number"]), "--merge", "--match-head-commit", HEAD]]
        assert repo.tracker.bd.beads[bead_a]["status"] == "closed"
        assert _card(page, view_b["short"]) == ("working", "working")  # the plan still runs

    with subtests.test("the plan ends beside the merge"):
        gates["plan ends"].set()
        drawer_b = _open(page, view_b["short"])
        _in_feed(page, drawer_b, "agent", "The plan is written.")
        assert _card(page, view_a["short"]) == ("done", "done")
        # The feed of one task holds no line of the other's.
        assert not any(TITLE_A in line for line in _lines(page, drawer_b, "agent"))
