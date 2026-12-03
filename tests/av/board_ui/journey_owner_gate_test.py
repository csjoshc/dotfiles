"""The owner's run of pickup's final gate, on stand-ins: the seven steps the owner would take in a
scratch repository, each walked on the assembled board up to its real-world step, with what it leaves
behind read after it. (1) Start a plan's epic and a Ready task and leave both; (2) Request review on an
open pull request; (3) Copy attach command, paste it in a terminal, quit the TUI; (4) merge with the
passkey while two tasks run and one is stopped; (5) `av tb` in a new session takes the stopped task,
and a second take is refused; (6) look back: the hand-off works again, the task left alone was
continued three times at most and then needs you, and the review reached the task's agent once;
(7) merge the plan's pull request: its worktree and branches are gone.
The page is a real Chrome driven by agent-browser. Under it: the seed's fake ACP agents, the seed's gh
and git in memory, a recorded WebAuthn assertion for the passkey, a process list the test writes, and
`av tb`'s own functions (avlib.pickup) called in this process. Not run for real: a merge by the real gh,
a passkey prompt in Chrome, a TUI quit and the take-back within two minutes by the clock, and real
agents being continued. The seeded board and the page come from this directory's conftest;
agent-browser and the runtime's packages or the file skips.
"""

import http.client
import json
import shutil
from pathlib import Path

import pytest
from avlib import acp, act, board, core, passkey, pulls, runs, threads, views
from avlib.board import joined
from avlib.routes import board_stream
from board_ui_support import in_page as _in_page
from board_ui_support import js as _js
from board_ui_support import text_of as _text
from board_waits import armed
from browser_support import make_fixtures, wait_for
from fake_acp import FakeAgent

HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
DAG = ".agent-local/plan/p-x/task-sequence.md"
BRANCH = "csjoshc/p-x"
WINDOWS = (
    "window.opened = []; window.open = (address) => { const win = { address, closed: false,"
    " focus() {}, close() { this.closed = true; } }; window.opened.push(win); return win; }; 1"
)
TUI = ("codex", 4242)  # the terminal's agent, as the process list names it
UPDATE = "Main moved: pull request #"
REVIEWED = "Run pr-fix"


@pytest.fixture(autouse=True)
def _served(monkeypatch):
    """The look listener `server.serve` adds and the one listener of every agent's activity entries."""
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_stream.looked])
    acp.listen(board_stream.activity)
    yield
    acp.listen(None)


@pytest.fixture()
def owner(seeded, monkeypatch):
    """The scratch repository as the owner finds it, on the seed's second repo: gh shows each pull open
    and mergeable at HEAD, the owner's passkey is registered, and git answers what a plan's Start and a
    review's worktree ask, every other call going to the seed's host."""
    seed = seeded()

    def view(project, number):
        [pull] = [pull for pull in seed.host.pulls if pull["number"] == number]
        return json.dumps(pull | {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD})

    monkeypatch.setattr(pulls, "_view", view)
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""
    host = seed.host

    def git(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        if argv[:2] == ["git", "symbolic-ref"]:
            return 0, "origin/main\n"
        if argv == ["git", "remote"]:
            return 0, "origin\n"
        if argv[:3] == ["git", "worktree", "add"]:
            host.ran.append(argv)
            Path(argv[4]).mkdir(parents=True, exist_ok=True)
            return 0, ""
        if argv[:3] == ["git", "worktree", "remove"] and Path(argv[3]).name.startswith("review-"):
            host.ran.append(argv)
            shutil.rmtree(argv[3], ignore_errors=True)
            return 0, ""
        return host.run(cwd, argv, timeout)

    monkeypatch.setattr(act.press, "call", git)
    return seed


# Reading the page and the server.


def _toasts(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('#toasts .toast-said')].map((el) => el.textContent)")


def _view(bead: str) -> dict:
    return next(view for view in views.snapshot(joined.gather())["tasks"] if view["id"] == bead)


def _shown(page, uid: str) -> dict:
    """The task's state and label as the page's store holds them."""
    return _js(
        page,
        f"(() => {{ const t = window.__board.getState().tasks.find((t) => t.uid === {json.dumps(uid)});"
        " return t ? { state: t.state, label: t.label, column: t.column } : {}; })()",
    )


def _held(project: Path, bead: str) -> str:
    return acp.held(project).get(bead, {}).get("status", "")


def _record(seed, repo: int, bead: str) -> dict:
    return seed.repos[repo].tracker.bd.beads[bead].get("metadata", {})


def _filed(project: Path, bead: str) -> list[str]:
    return [request.text for request in threads.Thread(board.task_subject(project, bead)).requests.values()]


def _look(project: Path) -> None:
    """The server's look at the board: what it reads now, told to the look listeners."""
    got = board.collect(project)
    assert got is not None
    act.settle(project, got[1], act.press.show)


def _quiet(fake, process) -> str:
    """A turn the agent ends by itself, with no question and no pull request."""
    fake.update(
        process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Half of it is done."}}
    )
    return "end_turn"


def _started(seed, repo: int, title: str, **made) -> str:
    """A new task of `repo`, started as Start starts it, its agent the fake made with `made`."""
    where = seed.repos[repo]
    bead = where.tracker.bd.create(title)
    if made:
        seed.agents[bead] = FakeAgent(session=f"sess-{bead}", **made)
    assert act.step(where.project, "start", bead).done
    return bead


def _plan(seed, repo: int, monkeypatch) -> tuple[str, Path]:
    """A one-ticket /todo plan filed with its epic in `repo`: the epic, and the feature worktree its DAG
    names, which runs.make_at cuts on the seed's host."""
    where, host = seed.repos[repo], seed.host
    worktree = where.project / ".worktrees" / "p-x"
    dag = where.project / DAG
    dag.parent.mkdir(parents=True, exist_ok=True)
    dag.write_text(
        f"# Task sequence: p-x\n\nFeature-Worktree: {worktree}\nFeature-Branch: {BRANCH}\n\n"
        "| Ticket | Title |\n|---|---|\n| X-1 | one |\n"
    )

    def make_at(project, at, branch):
        if str(at) not in host.worktrees:
            at.mkdir(parents=True, exist_ok=True)
            host.worktrees[str(at)] = branch
            host.branches.add(branch)
        return runs.Run(str(at), branch, "main")

    monkeypatch.setattr(runs, "make_at", make_at)
    # The drive's agent works on until the test is over: its brief begins "Drive the plan".
    seed.agents["p-x"] = FakeAgent(session="sess-p-x", turns={"Drive": lambda fake, process: fake.held()})
    epic = where.tracker.bd.create("the plan", kind="epic", spec_id=DAG)
    where.tracker.bd.create("ticket one", parent=epic)
    board.refresh(where.project)
    return epic, worktree


def _opened_pull(seed, repo: int, bead: str, number: int, branch: str) -> None:
    """The agent pushed `branch` and opened pull `number` on it, put on the bead as the board reads it."""
    where = seed.repos[repo]
    seed.host.origin.add(branch)
    seed.host.pulls.append(
        {
            "number": number,
            "state": "OPEN",
            "isDraft": False,
            "title": "t",
            "headRefName": branch,
            "url": f"https://github.com/{where.name}/app/pull/{number}",
        }
    )
    where.tracker.bd.beads[bead]["external_ref"] = f"gh-{number}"
    board.refresh(where.project)
    board_stream.watched(where.project)


# Driving the page.


def _board(board_at, fragment: str = ""):
    page, _ = board_at(fragment)
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _js(page, "document.querySelector('.card') !== null"), "the board to load")
    return page


def _drawer(page, uid: str) -> str:
    _js(page, f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(uid)} }}); 1")
    short = uid.rpartition("/")[2]
    view = wait_for(
        lambda: _js(page, f"window.__board.getState().tasks.find((t) => t.uid === {json.dumps(uid)})?.short"),
        "the task",
    )
    drawer = f"drawer-{view}"
    wait_for(lambda: _in_page(page, f"{drawer}-head"), f"the drawer of {short}")
    return drawer


def _press(page, uid: str, verb: str) -> None:
    """Press the action `verb` in the task's drawer, once it takes a press."""
    button = f"{_drawer(page, uid)}-action-{verb}"
    wait_for(
        lambda: (
            _in_page(page, button)
            and _js(page, f"document.getElementById('{button}').getAttribute('aria-disabled')") is None
        ),
        f"{button} to take a press",
    )
    page("click", f"#{button}")


def _merge(page, uid: str) -> str:
    """Press Merge, read the dialog, press Confirm merge and give the passkey: what the dialog says after."""
    _js(page, WINDOWS)
    _press(page, uid, "merge")
    wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge")
    armed(page, "confirm-merge-go")
    page("click", "#confirm-merge-go")
    address = wait_for(lambda: (_js(page, "window.opened.map((w) => w.address)") or [""])[-1], "the passkey window")
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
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
    # The dialog's Confirm leaves once the server answered the merge.
    wait_for(
        lambda: not _in_page(page, "confirm-merge-go") and not _in_page(page, "confirm-merge-register"),
        "the merge's answer",
    )
    return _text(page, "confirm-merge-said")


# The seven steps.


def test_the_plan_and_a_task_are_started_then_left_alone(board_at, owner, monkeypatch, subtests):
    seed = owner
    epic, worktree = _plan(seed, 1, monkeypatch)
    south = seed.repos[1]
    ready = south.tracker.bd.create("REPORT the release notes")
    seed.agents[ready] = FakeAgent(session=f"sess-{ready}", turns={"REPORT": lambda fake, process: fake.held()})
    board.refresh(south.project)
    page = _board(board_at)
    with subtests.test("the plan's epic"):
        _press(page, f"south/{epic}", "start")
        working = wait_for(
            lambda: _shown(page, f"south/{epic}").get("state") == "working", "the epic to show Working", fail=False
        )
        assert working, (_shown(page, f"south/{epic}"), _toasts(page))
        drive = seed.agents["p-x"]
        seed.until("the drive's brief", lambda: bool(drive.prompts()))
        assert f"Drive the plan {(south.project / DAG).resolve()}" in drive.prompts()[0]
        assert seed.host.worktrees.get(str(worktree)) == BRANCH
    with subtests.test("the Ready task"):
        _press(page, f"south/{ready}", "start")
        wait_for(lambda: _shown(page, f"south/{ready}").get("state") == "working", "the task to show Working")
        assert len(seed.agents[ready].prompts()) == 1
