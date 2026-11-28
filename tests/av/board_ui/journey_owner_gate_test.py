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
import time
from pathlib import Path

import pytest
from avlib import acp, act, board, core, passkey, pickup, pulls, runs, threads, views
from avlib.routes import board_events, board_repos
from browser_support import AGENT_BROWSER, make_fixtures, wait_for
from fake_acp import FakeAgent

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(not AGENT_BROWSER, reason="missing: agent-browser")]

GUARD = 0.6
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
    monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, board_events.looked])
    acp.listen(board_events.activity)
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

    monkeypatch.setattr(act.press, "_run", git)
    return seed


# Reading the page and the server.


def _js(page, script: str):
    return page("eval", script)["result"]


def _in_page(page, element_id: str) -> bool:
    return _js(page, f"document.getElementById({json.dumps(element_id)}) !== null")


def _text(page, element_id: str) -> str:
    return _js(page, f"document.getElementById({json.dumps(element_id)})?.textContent ?? ''")


def _toasts(page) -> list[str]:
    return _js(page, "[...document.querySelectorAll('#toasts .toast-said')].map((el) => el.textContent)")


def _view(bead: str) -> dict:
    return next(view for view in views.snapshot(board_repos.gather())["tasks"] if view["id"] == bead)


def _shown(page, uid: str) -> dict:
    """The task's state and label as the page's store holds them."""
    return _js(page, f"(() => {{ const t = window.__board.getState().tasks.find((t) => t.uid === {json.dumps(uid)});"
                     " return t ? { state: t.state, label: t.label, column: t.column } : {}; })()")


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
    fake.update(process, {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Half of it is done."}})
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
    dag.write_text(f"# Task sequence: p-x\n\nFeature-Worktree: {worktree}\nFeature-Branch: {BRANCH}\n\n"
                   "| Ticket | Title |\n|---|---|\n| X-1 | one |\n")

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
    seed.host.pulls.append({"number": number, "state": "OPEN", "isDraft": False, "title": "t", "headRefName": branch,
                            "url": f"https://github.com/{where.name}/app/pull/{number}"})
    where.tracker.bd.beads[bead]["external_ref"] = f"gh-{number}"
    board.refresh(where.project)
    board_events.watched(where.project)


# Driving the page.


def _board(board_at, fragment: str = ""):
    page, _ = board_at(fragment)
    page("set", "viewport", "1600", "900")
    wait_for(lambda: _js(page, "document.querySelector('.card') !== null"), "the board to load")
    page.shot("board-loaded")
    return page


def _drawer(page, uid: str) -> str:
    _js(page, f"window.__board.dispatch({{ type: 'openDrawer', uid: {json.dumps(uid)} }}); 1")
    short = uid.rpartition("/")[2]
    view = wait_for(lambda: _js(page, f"window.__board.getState().tasks.find((t) => t.uid === {json.dumps(uid)})?.short"), "the task")
    drawer = f"drawer-{view}"
    wait_for(lambda: _in_page(page, f"{drawer}-head"), f"the drawer of {short}")
    page.shot("drawer-open")
    return drawer


def _press(page, uid: str, verb: str) -> None:
    """Press the action `verb` in the task's drawer, once it takes a press."""
    button = f"{_drawer(page, uid)}-action-{verb}"
    wait_for(lambda: _in_page(page, button) and _js(page, f"document.getElementById('{button}').getAttribute('aria-disabled')") is None,
             f"{button} to take a press")
    page("click", f"#{button}")


def _merge(page, uid: str) -> str:
    """Press Merge, read the dialog, press Confirm merge and give the passkey: what the dialog says after."""
    _js(page, WINDOWS)
    _press(page, uid, "merge")
    wait_for(lambda: _in_page(page, "confirm-merge-go"), "Confirm merge")
    page.shot("confirm-merge")
    time.sleep(GUARD + 0.2)
    page("click", "#confirm-merge-go")
    address = wait_for(lambda: (_js(page, "window.opened.map((w) => w.address)") or [""])[-1], "the passkey window")
    host = f"localhost:{core.page_port()}"
    ticket = address.removeprefix(f"http://{host}/passkey/")
    body = json.dumps(make_fixtures.assertion(ticket, origin=f"http://{host}")).encode()
    conn = http.client.HTTPConnection(core.HOST, core.page_port(), timeout=5)
    headers = {"Host": host, "Content-Type": "application/json", "Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin"}
    conn.request("POST", f"/passkey/{ticket}", body, headers)
    assert conn.getresponse().status == 200
    conn.close()
    _js(page, "window.opened.at(-1).close(); 1")
    # The dialog's Confirm leaves once the server answered the merge.
    wait_for(lambda: not _in_page(page, "confirm-merge-go") and not _in_page(page, "confirm-merge-register"), "the merge's answer")
    page.shot("merge-answered")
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
        working = wait_for(lambda: _shown(page, f"south/{epic}").get("state") == "working", "the epic to show Working", fail=False)
        assert working, (_shown(page, f"south/{epic}"), _toasts(page))
        drive = seed.agents["p-x"]
        seed.until("the drive's brief", lambda: bool(drive.prompts()))
        assert f"Drive the plan {(south.project / DAG).resolve()}" in drive.prompts()[0]
        assert seed.host.worktrees.get(str(worktree)) == BRANCH
    with subtests.test("the Ready task"):
        _press(page, f"south/{ready}", "start")
        wait_for(lambda: _shown(page, f"south/{ready}").get("state") == "working", "the task to show Working")
        page.shot("task-working")
        assert len(seed.agents[ready].prompts()) == 1


def test_request_review_reaches_the_tasks_agent_once(board_at, owner, subtests):
    seed = owner
    south = seed.repos[1]
    bead = seed.task("in_review", 1)
    head = dict(seed.host.pulls[0])
    reviewer = seed.agents[f"review-{bead}"] = FakeAgent(session=f"sess-review-{bead}",
                                                       turns={"REVIEW": lambda fake, process: fake.held()})
    page = _board(board_at)
    with subtests.test("the review runs"):
        _press(page, f"south/{bead}", "review")
        seed.until("the reviewer's brief", lambda: bool(reviewer.prompts()))
        assert "pull request #31" in reviewer.prompts()[0]
    with subtests.test("the review ends and its task's agent is told once"):
        reviewer.release()
        task_agent = seed.agents[bead]
        seed.until("the task's agent is told", lambda: any(REVIEWED in p for p in task_agent.prompts()))
        assert [p for p in task_agent.prompts() if REVIEWED in p][0].count(REVIEWED) == 1
        assert len([text for text in _filed(south.project, bead) if REVIEWED in text]) == 1
        wait_for(lambda: _shown(page, f"south/{bead}").get("column") == "in_review", "the task still In review")
        page.shot("still-in-review")
    with subtests.test("the pull request's head is as it was"):
        assert seed.host.pulls[0] == head


def test_a_terminal_hand_off_is_taken_back_when_the_tui_quits(board_at, owner, subtests):
    seed = owner
    south = seed.repos[1]
    bead = _started(seed, 1, "Tidy the changelog")
    seed.until(f"{bead} idles", lambda: _held(south.project, bead) == "idle")
    page = _board(board_at)
    _js(page, "Object.defineProperty(navigator.clipboard, 'writeText', { value: () => Promise.resolve() }); 1")
    worktree = str(south.project / ".worktrees" / bead)
    with subtests.test("Copy attach command hands it off"):
        _press(page, f"south/{bead}", "terminal")
        wait_for(lambda: _shown(page, f"south/{bead}").get("label") == "Handed to a terminal", "the hand-off")
        page.shot("handed-to-terminal")
    with subtests.test("the TUI starts in the worktree, then quits"):
        seed.host.users[worktree] = [TUI]
        _look(south.project)
        assert _record(seed, 1, bead).get("av_terminal") == "attached"
        seed.host.users[worktree] = []
        _look(south.project)
    with subtests.test("the board takes the conversation back"):
        fake = seed.agents[bead]
        seed.until("the session is continued", lambda: act.takeback.TERMINAL_ENDED_TEXT in fake.prompts()[-1])
        wait_for(lambda: _shown(page, f"south/{bead}").get("label") != "Handed to a terminal", "the board to take it back")
        page.shot("taken-back")
        assert "av_terminal" not in _record(seed, 1, bead)


def test_a_merge_tells_the_running_tasks_and_marks_the_stopped_one(board_at, owner, monkeypatch, subtests):
    seed = owner
    south = seed.repos[1]
    epic, _ = _plan(seed, 1, monkeypatch)
    assert act.step(south.project, "start", epic).done
    running = _started(seed, 1, "WAIT on the docs build")
    seed.until("the task works", lambda: _held(south.project, running) == "working")
    stopped, merged = seed.task("stopped", 1), seed.task("in_review", 1)
    page = _board(board_at)
    said = _merge(page, f"south/{merged}")
    with subtests.test("the merge says what it told"):
        assert "Told 2 running tasks to update their branch" in said, said
    with subtests.test("each running task is told once"):
        for bead in (running, epic):
            assert len([text for text in _filed(south.project, bead) if text.startswith(UPDATE)]) == 1, bead
    with subtests.test("the stopped task shows Behind main"):
        wait_for(lambda: _shown(page, f"south/{stopped}").get("label") == "Stopped, behind main", "Behind main")
        page.shot("behind-main")
        assert _filed(south.project, stopped) == []
    with subtests.test("the merged task is Done"):
        wait_for(lambda: _shown(page, f"south/{merged}").get("state") == "done", "the merged task Done")
        page.shot("merged-done")


def test_av_tb_takes_the_stopped_task_and_refuses_a_second_take(board_at, owner, monkeypatch, subtests):
    seed = owner
    south = seed.repos[1]
    bead = seed.task("stopped", 1)
    run = core.run

    def answered(argv, timeout, cwd=None):
        # `av tb` asks the system which processes are its own, the caller's tree being this one, and
        # writes its note through bd, which reaches the repo's tracker.
        if argv[:2] == ["ps", "-Ao"]:
            return 0, "    1      0\n  100      1\n  200      1\n"
        if argv[:1] == ["bd"]:
            return south.tracker.bd.run(argv), ""
        return run(argv, timeout, cwd)

    monkeypatch.setattr(core, "run", answered)
    page = _board(board_at)
    with subtests.test("av tb lists it"):
        listed = pickup.tasks(south.project)
        assert listed["ok"] and bead in [row["id"] for row in listed["tasks"]]
    with subtests.test("the first take binds it"):
        answer = pickup.take(south.project, bead, "codex", "s-new", 100)
        assert answer["ok"], answer
        board.refresh(south.project)
        board_events.watched(south.project)
        wait_for(lambda: _shown(page, f"south/{bead}").get("label") == "Handed to a terminal", "the board to show it taken")
        page.shot("taken-by-tb")
    with subtests.test("a second take is refused"):
        # The first session's agent works in the worktree; a second session, another tree, asks.
        worktree = _record(seed, 1, bead)["av_worktree"]
        seed.host.users[worktree] = [("codex", 100)]
        again = pickup.take(south.project, bead, "codex", "s-other", 200)
        assert again["ok"] is False and "codex" in again["error"], again
        assert _record(seed, 1, bead)["av_session"] == "s-new"


def test_a_task_left_alone_is_continued_three_times_then_needs_you(board_at, owner, monkeypatch):
    seed = owner
    south = seed.repos[1]
    monkeypatch.setattr(act.autocontinue, "AUTO_CONTINUES", 3)
    page = _board(board_at)
    bead = south.tracker.bd.create("REPORT the release notes")
    fake = seed.agents[bead] = FakeAgent(session=f"sess-{bead}", turns={"REPORT": _quiet})
    board.refresh(south.project)
    board_events.watched(south.project)
    _press(page, f"south/{bead}", "start")
    # Between two turns the task needs no one yet: the brief and three continues are its prompts.
    wait_for(lambda: len(fake.prompts()) == 4, "three continues", seconds=30)
    seed.until("the third continue's turn ends", lambda: _held(south.project, bead) == "idle")
    wait_for(lambda: _shown(page, f"south/{bead}").get("state") == "needs_you", "the task to need you")
    page.shot("needs-you")
    # A fourth continue the cap failed to stop would have come by the time the board showed Needs you.
    assert len(fake.prompts()) == 4
    assert all(act.autocontinue.AUTO_CONTINUE_TEXT in prompt for prompt in fake.prompts()[1:])


def test_a_merged_plan_leaves_nothing_behind(board_at, owner, monkeypatch, subtests):
    seed = owner
    south = seed.repos[1]
    epic, worktree = _plan(seed, 1, monkeypatch)
    assert act.step(south.project, "start", epic).done
    # The drive landed its one ticket and opened the plan's pull request.
    [ticket] = [b for b, held in south.tracker.bd.beads.items() if held["title"] == "ticket one"]
    assert south.tracker.bd.run(["bd", "close", ticket, "--reason", "landed on the feature branch"]) == 0
    _opened_pull(seed, 1, epic, 7, BRANCH)
    page = _board(board_at)
    wait_for(lambda: _shown(page, f"south/{epic}").get("column") == "in_review", "the plan In review")
    page.shot("plan-in-review")
    said = _merge(page, f"south/{epic}")
    with subtests.test("the merge says what it removed"):
        assert f"The worktree at {worktree} was removed and its branch {BRANCH} deleted." in said, said
        assert f"The branch {BRANCH} was deleted on origin." in said, said
    with subtests.test("nothing of the plan is left"):
        assert str(worktree) not in seed.host.worktrees
        assert BRANCH not in seed.host.branches and BRANCH not in seed.host.origin
        assert _held(south.project, epic) == ""
    with subtests.test("the board shows it Done"):
        done = wait_for(lambda: _shown(page, f"south/{epic}").get("state") == "done", "the plan Done", fail=False)
        assert done, (_shown(page, f"south/{epic}"), seed.repos[1].tracker.bd.beads[epic]["status"])
