"""A task's life on the board, walked in-process: the board over a tracker in memory (fake_bd.py).

The board reads the tracker, its run records, the pulls and the live agents, and shows each task's state
and the actions it allows; for a finding it hands over the `bd` call that fixes it. These tests change
the tracker, or run that call on it, and look at the board again, the way a state machine is tested. No
`bd`, no `gh`, no process: the `pure` marker fails a test that starts one. What the fake does is held to
a recording of the real bd (bd_contract_test.py).
"""

import copy
import json
import re
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from html import escape, unescape
from pathlib import Path

import pytest
from avlib import act, board, passkey, pulls, render

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_bd import FakeBd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures  # noqa: E402

# A permission request as acp.card draws it: `git push`, answered once only.
ASKING = {"id": 4, "kind": "execute", "title": "git push", "shown": "```\ngit push\n```", "allow": "y", "deny": "n"}

pytestmark = pytest.mark.pure

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


class World:
    """A tracker, the pull requests gh would list, the live agents, and the board's view of them all at the
    tracker's time."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.bd = FakeBd(NOW, root=root)
        self.gh: dict[int, str] = {}  # number -> open | draft | merged | closed
        self.heads: dict[int, str] = {}  # number -> its head branch, for the pulls that name one
        self.agents: dict[str, dict] = {}  # bead -> its live agent, as the server's agent host would say it

    def listed(self, _project: Path) -> str:
        return json.dumps(
            [
                {"number": n, "state": "OPEN" if s == "draft" else s.upper(), "isDraft": s == "draft", "url": f"https://example.test/pull/{n}"}
                | ({"headRefName": self.heads[n]} if n in self.heads else {})
                for n, s in self.gh.items()
            ]
        )

    def look(self) -> dict:
        got = board.collect(self.root, self.root / "board" / "index.html", self.bd.now)
        assert got is not None
        return {**got[1], "agents": dict(self.agents)}

    def offers(self) -> list[dict]:
        """Every action and command the page hands over, read from the page as a user would find them:
        {bead, label, command, ask, detail}. A task's actions are buttons alone, labelled by their action;
        a finding hands over its command, with the button that runs it when it has one."""
        html = board.page(self.look(), "proj")
        out = []
        for bead, body in re.findall(r'<article class="orch-detail" id="b-([^"]+)"(.*?)</article>', html, re.S):
            assert "data-copy=" not in body.replace(f'data-copy="{escape(bead)}"', ""), bead  # the id is the one thing to copy
            for action in re.findall(r'data-av-ask="([a-z_]+)"', body):
                out.append({"bead": bead, "label": action, "command": "", "ask": action, "detail": ""})
        attention = re.search(r'<div class="orch-view" data-run="attention".*?</section>', html, re.S)
        for row in re.findall(r'<li class="orch-row orch-finding">(.*?)</li>', attention[0], re.S) if attention else []:
            task = re.search(r'data-task="([^"]+)"', row)
            out.append({"bead": task[1] if task else "", "label": "sweep", **_handed(row)})
        return out

    def actions(self, bead: str) -> list[str]:
        """The actions the page offers on one task."""
        return [o["label"] for o in self.offers() if o["bead"] == bead and o["label"] != "sweep"]

    def state(self, bead: str) -> str:
        data = self.look()
        return board.task_state(next(i for i in data["issues"] if i["id"] == bead), data)

    def start(self, bead: str) -> None:
        """What a start from the board leaves on the tracker: its run record in the bead's metadata."""
        self.bd.beads[bead]["metadata"] = {"av_worktree": f"/work/{bead}", "av_branch": f"task/{bead}", "av_base": "main"}

    def findings(self) -> list[tuple[str, str]]:
        return [(f["bead"], f["rule"]) for f in self.look()["findings"]]

    def key(self) -> str:
        """What tells one situation from another, for a walk that visits each once."""
        beads = {b: (v["status"], bool(v.get("assignee"))) for b, v in self.bd.beads.items()}
        return json.dumps([beads, self.gh, sorted(self.findings())], sort_keys=True)


def _handed(markup: str) -> dict:
    copied = re.search(r'data-copy="([^"]*)"', markup)
    asked = re.search(r'data-av-ask="([^"]+)"[^>]*data-detail="([^"]*)"', markup)
    return {
        "command": unescape(copied[1]) if copied else "",
        "ask": asked[1] if asked else "",
        "detail": unescape(asked[2]) if asked else "",
    }


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    made = World(tmp_path)
    # Looked at through the functions the board itself calls: _bd for the tracker, _gh for the pulls.
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: made.bd.answer(project, *args))
    monkeypatch.setattr(pulls, "_gh", lambda project: made.listed(project))
    monkeypatch.setattr(pulls, "KEEP", 0.0)  # a walk changes the pulls between two looks
    # A press refreshes the board (act/press.py): that refresh measures from the tracker's time, like every look here.
    refresh = board.refresh
    monkeypatch.setattr(board, "refresh", lambda project, path=None, now=None: refresh(project, path, now or made.bd.now))
    return made


def _thread(world: World) -> dict[str, str]:
    """One thread of work: a parent, a task, and a task that waits on the first and tracks pull 7."""
    names = world.bd.scaffold()
    world.bd.beads[names["b"]]["external_ref"] = "gh-7"
    world.gh[7] = "open"
    return names


def _drift(names: dict[str, str]) -> dict[str, Callable[[World], object]]:
    """The moves the world makes on its own: the pull merges, days pass with a claim held, a task is set
    aside with `bd defer` (the board never offers a defer; bd or the agent does it), and an agent using
    bd claims a task or closes one. bd may refuse one; then nothing moved."""
    drift: dict[str, Callable[[World], object]] = {
        "the pull merges": lambda w: w.gh.update({7: "merged"}),
        "three days pass": lambda w: w.bd.pass_time(days=3),
        "a task is set aside": lambda w: w.bd.run(f"bd defer {next(iter(w.bd.beads))}"),
    }

    def by_hand(command: str) -> Callable[[World], object]:
        return lambda w: w.bd.run(command)

    for name, bead in names.items():
        drift[f"{name} is claimed"] = by_hand(f"bd update {bead} --claim")
        drift[f"{name} is closed"] = by_hand(f'bd close {bead} --reason "done"')
    return drift


def test_every_command_the_board_hands_over_is_one_bd_takes_in_every_state_the_thread_reaches(world: World):
    drift = _drift(_thread(world))
    seen, queue, refused = {world.key()}, [(world.bd, dict(world.gh), "the scaffold")], []
    while queue:
        tracker, listed, path = queue.pop(0)
        world.bd, world.gh = tracker, listed
        moves = [
            (f"{o['label']} on {o['bead'] or 'the tracker'}", o["command"], o["label"] != "sweep")
            for o in world.offers()
            if o["command"]
        ]
        for what, command, step in [*moves, *((name, None, False) for name in drift)]:
            world.bd, world.gh = copy.deepcopy(tracker), dict(listed)
            if command is None:
                drift[what](world)
            elif world.bd.run(command) != 0:
                refused.append(f"{path} -> {what}: bd refuses `{command}`")
                continue
            elif step:
                # A step that changes nothing is no step: every one the board offers moves the bead.
                assert world.bd.beads != tracker.beads, f"{path} -> {what}: `{command}` changed nothing"
            if world.key() not in seen and path.count("->") < 6:
                seen.add(world.key())
                queue.append((world.bd, dict(world.gh), f"{path} -> {what}"))
    assert len(seen) > 20, "the walk should reach the thread's states, not stop at the first"
    assert refused == [], "\n".join(sorted({r.split(": ", 1)[1] for r in refused})) + f"\nfirst reached by: {refused[0]}"


def _press(world: World, bead: str, label: str) -> None:
    """Run the command the board hands over under that label for that task; the board must offer it."""
    [offer] = [o for o in world.offers() if (o["bead"], o["label"]) == (bead, label)]
    assert world.bd.run(offer["command"]) == 0, offer["command"]


def test_a_tasks_state_follows_the_tracker_its_run_and_its_agent_through_its_life(world: World):
    # red-first: exempt preservation; the behaviour is unchanged, its agent's permission request now has the card's shape.
    task = world.bd.create("one task")
    life = [
        ("nothing has happened", lambda: None, "ready", ["start", "cancel"]),
        # An agent using bd, or a /todo drive, takes it: someone else holds it, and the board offers nothing.
        ("a drive claims it", lambda: world.bd.run(f"bd update {task} --claim"), "held", []),
        ("the drive lets it go", lambda: world.bd.run(f"bd unclaim {task}"), "ready", ["start", "cancel"]),
        # Started from the board: the run record is there, and the agent is not yet.
        ("the board starts it", lambda: world.start(task), "stopped", ["resume", "reply", "diff", "terminal", "cancel"]),
        ("its agent starts", lambda: world.agents.update({task: {"status": "starting"}}), "starting", ["cancel"]),
        ("its agent works", lambda: world.agents.update({task: {"status": "working"}}), "working", ["reply", "diff", "terminal", "stop", "cancel"]),
        ("it asks a permission", lambda: world.agents.update({task: {"status": "waiting", "request": ASKING}}), "needs_you",
         ["allow", "deny", "diff", "terminal", "stop", "cancel"]),
        ("its turn fails", lambda: world.agents.update({task: {"status": "failed", "cause": "the login expired"}}), "failed",
         ["try_again", "diff", "cancel"]),
        ("its agent opens a pull", lambda: (world.heads.update({7: f"task/{task}"}), world.gh.update({7: "open"}), world.agents.update({task: {"status": "idle"}})),
         "in_review", ["merge", "diff", "reply", "terminal", "cancel"]),
        ("the agent ends", lambda: world.agents.pop(task), "in_review", ["merge", "diff", "reply", "resume", "cancel"]),
    ]
    for what, change, state, offered in life:
        change()
        assert (world.state(task), world.actions(task)) == (state, offered), what


def test_a_task_that_waits_on_another_offers_start_once_the_other_is_done(world: World):
    names = world.bd.scaffold()
    a, b = names["a"], names["b"]
    assert (world.state(b), world.actions(b)) == ("waiting", ["cancel"])
    world.bd.run(f"bd update {a} --claim")
    world.bd.run(f'bd close {a} --reason "done"')
    assert (world.state(b), world.actions(b)) == ("ready", ["start", "cancel"])
    # The task it waits on is reopened. Taken by a drive, b is held, whatever it waits on.
    world.bd.run(f"bd reopen {a}")
    world.bd.run(f"bd update {b} --claim")
    assert (world.state(b), world.actions(b)) == ("held", [])
    # Started from the board, its run's state wins over the wait: Stop and Reply stay.
    world.start(b)
    world.agents[b] = {"status": "working"}
    assert world.state(b) == "working" and {"stop", "reply"} <= set(world.actions(b))
    # A plan, the parent of live tasks, gets no Start of its own.
    assert world.actions(names["epic"]) == ["cancel"]


def test_a_deferred_task_waits_until_brought_back(world: World):
    # `bd defer` sets a task aside: that is not finished, and only an undefer moves it.
    task = world.bd.create("set aside")
    world.bd.create("still live")
    done = world.bd.create("shipped")
    world.bd.run(f'bd close {done} --reason "done"')
    assert world.bd.run(f"bd defer {task}") == 0
    # Waiting, never Done: it leaves the Done view, and stays in All tasks.
    views = {run: ids for run, _, ids in board.runs(world.look())}
    assert world.state(task) == "waiting"
    assert task in views["all"] and task not in views["done"] and done in views["done"]
    # Nothing on the board brings it back: bd or an agent does, and it is Ready again.
    assert world.actions(task) == ["cancel"]
    world.bd.run(f"bd undefer {task}")
    assert world.state(task) == "ready"


def test_a_deferred_task_s_detail_says_so_with_its_wake_date(world: World):
    task = world.bd.create("set aside")
    world.bd.run(f"bd defer {task} --until 2026-11-20T00:00:00Z")

    def facts() -> str:
        html = board.page(world.look(), "proj")
        detail = re.search(rf'<article class="orch-detail" id="b-{re.escape(task)}".*?</article>', html, re.S)
        assert detail is not None
        facts = re.search(r'<p class="orch-facts">(.*?)</p>', detail[0], re.S)
        assert facts is not None
        return unescape(facts[1])

    shown = facts()
    assert "Waiting, deferred until 2026-11-20" in shown
    world.bd.run(f"bd undefer {task}")
    assert "deferred" not in facts()


def test_a_failed_attempt_leaves_the_task_ready_and_says_why(world: World):
    # `todo.py record`'s trace on the bead: the outcome as its last note, then the release.
    task = world.bd.create("one task")
    world.bd.run(f"bd update {task} --claim")
    world.bd.run(f'bd note {task} "FAILED: the verify run stopped it"')
    world.bd.run(f"bd unclaim {task}")
    assert world.state(task) == "ready" and world.actions(task) == ["start", "cancel"]
    html = board.page(world.look(), "proj")
    assert _shown(html, task) == "ready" and "<dt>Last attempt</dt><dd><code>FAILED: the verify run stopped it</code></dd>" in html


def test_running_every_fix_the_sweep_hands_over_leaves_only_what_needs_a_decision(world: World):
    names = _thread(world)
    a, b, epic = names["a"], names["b"], names["epic"]
    world.bd.beads[a]["spec_id"] = "tickets/gone.md"  # a ticket path that names no file
    world.bd.run(f"bd update {a} --claim")
    world.bd.pass_time(days=3)  # the claim goes stale
    world.gh[7] = "merged"  # b's pull merges while b still waits on a
    old = world.bd.create("shipped long ago")
    world.bd.run(f'bd close {old} --reason "done"')
    world.bd.pass_time(days=100)
    assert sorted(world.findings()) == sorted([(a, "stale-claim"), (a, "missing-ticket"), (b, "merged"), ("", "old-closed")])

    for _ in range(4):
        fixes = [o["command"] for o in world.offers() if o["label"] == "sweep" and o["command"]]
        if not fixes:
            break
        for command in fixes:
            assert world.bd.run(command) == 0, command
    else:
        pytest.fail(f"the sweep never settles: {world.findings()}")
    # The stale claim is released and the old bead pruned. Two findings have no one call that fixes
    # them: the ticket path, and a merged pull on a task that still waits on an open one.
    assert sorted(world.findings()) == sorted([(a, "missing-ticket"), (b, "merged")])
    assert old not in world.bd.beads and world.state(a) == "ready"
    # The bead was exported before it was pruned, and the export still holds it.
    [export] = (world.root / ".agent-local" / "archive" / "beads").iterdir()
    assert old in {json.loads(line)["id"] for line in export.read_text().splitlines()}

    # Once the task in its way is done, the merged one gets its close, and then its parent does.
    world.bd.run(f"bd update {a} --claim")
    world.bd.run(f'bd close {a} --reason "done"')
    [close] = [o["command"] for o in world.offers() if o["label"] == "sweep" and o["bead"] == b]
    assert world.bd.run(close) == 0 and world.findings() == [(epic, "parent-done")]
    [finish] = [o["command"] for o in world.offers() if o["label"] == "sweep"]
    assert world.bd.run(finish) == 0 and world.findings() == []
    assert {world.state(bead) for bead in (a, b, epic)} == {"done"}


def test_a_thread_of_work_from_scaffold_to_done_shows_in_the_right_view_at_each_step(world: World):
    names = _thread(world)
    a, b, epic = names["a"], names["b"], names["epic"]

    def views() -> dict[str, set[str]]:
        return {run: ids for run, _, ids in board.runs(world.look())}

    assert set(views()) == {"all", epic} and views()[epic] == {epic, a, b}
    world.bd.run(f"bd update {a} --claim")
    world.bd.run(f'bd close {a} --reason "done"')
    # A finished task stays in its thread's view and is listed under Done.
    assert views()["done"] == {a} and a in views()[epic]
    world.bd.run(f"bd update {b} --claim")
    world.gh[7] = "merged"
    assert "attention" in views() and world.findings() == [(b, "merged")]
    _press(world, b, "sweep")
    _press(world, epic, "sweep")
    # Everything is done: the thread's own view goes with its live parent, and no finding is left.
    assert set(views()) == {"all"} and world.findings() == []
    assert {world.state(bead) for bead in (a, b, epic)} == {"done"}


def test_a_press_on_each_fix_does_what_the_command_beside_it_does(world: World, monkeypatch: pytest.MonkeyPatch):
    drift = _drift(_thread(world))
    monkeypatch.setattr(act.press, "_bd", lambda project, argv: (world.bd.run(argv), ""))
    # red-first: exempt preservation; a press did what its command does before it also refreshed the board.
    # The press alone is compared with the command: the refresh that follows it applies no fix here.
    monkeypatch.setattr(board.inputs, "_fix", lambda project, argv: False)
    seen, queue, pressed = {world.key()}, [(world.bd, dict(world.gh), "the scaffold")], set()
    while queue:
        tracker, listed, path = queue.pop(0)
        world.bd, world.gh = tracker, listed
        offers = [o for o in world.offers() if o["command"]]
        for offer in offers:
            if not offer["ask"]:
                continue
            # Two copies of the tracker: the command beside the button on one, the press on the other.
            by_hand, world.bd = copy.deepcopy(tracker), copy.deepcopy(tracker)
            assert by_hand.run(offer["command"]) == 0
            answer = act.step(world.root, offer["ask"], offer["bead"])
            # A press closes with the board's own reason (act.REASON), the command with the finding's.
            assert answer.done and _unreasoned(world.bd.beads) == _unreasoned(by_hand.beads), f"{path} -> {offer}"
            pressed.add((offer["label"], offer["ask"]))
        moves = [(f"{o['label']} on {o['bead']}", o["command"]) for o in offers]
        for what, command in [*moves, *((name, None) for name in drift)]:
            world.bd, world.gh = copy.deepcopy(tracker), dict(listed)
            if command is None:
                drift[what](world)
            else:
                world.bd.run(command)
            if world.key() not in seen and path.count("->") < 6:
                seen.add(world.key())
                queue.append((world.bd, dict(world.gh), f"{path} -> {what}"))
    assert len(seen) > 20, "the walk should reach the thread's states, not stop at the first"
    # Both fixes of the sweep a claim reaches were pressed somewhere on the way: a task's actions hand over no command.
    assert pressed == {("sweep", "close"), ("sweep", "reclaim")}


def _unreasoned(beads: dict[str, dict]) -> dict[str, dict]:
    return {bead: {k: v for k, v in row.items() if k != "close_reason"} for bead, row in beads.items()}


@pytest.fixture()
def fixes(world: World, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The board's own fixes run on the world's tracker; every call that reached it, in order."""
    calls: list[list[str]] = []

    def fix(_project: Path, argv: list[str]) -> bool:
        calls.append(argv)
        return world.bd.run(argv) == 0

    monkeypatch.setattr(board.inputs, "_fix", fix)
    return calls


def _refreshed(world: World) -> str:
    """The page a refresh at the tracker's time writes."""
    path = board.refresh(world.root, world.root / "board" / "index.html", world.bd.now)
    assert path is not None
    return path.read_text()


def _attention(html: str) -> str:
    view = re.search(r'<div class="orch-view" data-run="attention".*?</section>', html, re.S)
    return view[0] if view else ""


def _shown(html: str, bead: str) -> str:
    """The state the page's details give a task."""
    detail = re.search(rf'<article class="orch-detail" id="b-{re.escape(bead)}".*?</article>', html, re.S)
    assert detail is not None
    return re.findall(r'data-state="([a-z_]+)"', detail[0])[0]


def test_a_refresh_closes_a_task_whose_pull_merged(world: World, fixes):
    task = world.bd.create("one task", external_ref="gh-7")
    world.bd.run(f"bd update {task} --claim")
    world.gh[7] = "merged"
    html = _refreshed(world)
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert world.bd.beads[task]["status"] == "closed"
    # The page is of the tracker after the fix: the task is done and nothing needs attention.
    assert _shown(html, task) == "done" and _attention(html) == ""
    assert world.state(task) == "done" and world.findings() == []


def test_a_refresh_closes_a_task_whose_branch_pull_merged(world: World, fixes):
    # No ref on the bead: its pull is the one whose head branch its run names.
    task = world.bd.create("one task")
    world.bd.run(f"bd update {task} --claim")
    world.start(task)
    world.heads.update({6: "task/other", 7: f"task/{task}"})
    world.gh.update({6: "merged", 7: "open"})
    html = _refreshed(world)
    assert fixes == [] and _shown(html, task) == "in_review"
    world.gh[7] = "merged"
    html = _refreshed(world)
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert world.bd.beads[task]["status"] == "closed"
    # Closed with the merged reason, not the board's cancel: Done, linked to its pull, and nothing to press.
    assert _shown(html, task) == "done" and world.state(task) == "done" and world.findings() == []
    detail = re.search(rf'<article class="orch-detail" id="b-{re.escape(task)}".*?</article>', html, re.S)
    assert detail and "PR #7" in detail[0] and "data-av-ask" not in detail[0]


def test_a_refresh_closes_a_task_whose_ticket_landed(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    # red-first: exempt preservation; the test imports render itself, which the board package no longer does.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>ticket</h1>")  # the ticket's own page
    ticket = world.root / "tickets" / "a.md"
    ticket.parent.mkdir()
    ticket.write_text('---\nid: A\nStage: "BUILD"\n---\n')
    epic = world.bd.create("the plan", "epic")
    task = world.bd.create("A: one ticket", parent=epic, spec_id="tickets/a.md")
    world.bd.run(f"bd update {task} --claim")
    assert _shown(_refreshed(world), task) == "held" and fixes == []
    # The drive lands the ticket, and the close its landing makes never reaches the tracker.
    ticket.write_text('---\nid: A\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x"\n---\n')
    html = _refreshed(world)
    assert fixes == [["bd", "close", task, "--reason", "landed 0a1b2c3 on feat/x"]]
    assert world.bd.beads[task]["status"] == "closed" and _shown(html, task) == "done"
    # Its parent is the next finding, and stays one: a finished parent may get more children.
    assert world.findings() == [(epic, "parent-done")]


def test_a_task_that_is_done_and_quiet_is_closed_and_not_released_as_well(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    # red-first: exempt preservation; the test imports render itself, which the board package no longer does.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>ticket</h1>")
    (world.root / "a.md").write_text('---\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x"\n---\n')
    landed, merged = world.bd.create("landed", spec_id="a.md"), world.bd.create("merged", external_ref="gh-7")
    world.bd.run(f"bd update {landed} --claim")
    world.bd.run(f"bd update {merged} --status in_progress")  # by hand: it carries no lease
    world.gh[7] = "merged"
    world.bd.pass_time(days=3)
    assert sorted(world.findings()) == sorted([(landed, "landed"), (landed, "stale-claim"), (merged, "merged"), (merged, "stale-claim")])
    _refreshed(world)
    # One close each. A release after the close would be noted on a task no one let go, and the one
    # for a task with no lease sets its status back to open.
    assert fixes == [["bd", "close", landed, "--reason", "landed 0a1b2c3 on feat/x"], ["bd", "close", merged, "--reason", "PR #7 merged"]]
    assert [(world.bd.beads[b]["status"], world.bd.beads[b].get("notes")) for b in (landed, merged)] == [("closed", None)] * 2


def test_a_refresh_releases_a_claim_quiet_for_two_days(world: World, fixes):
    quiet, fresh = world.bd.create("quiet"), world.bd.create("fresh")
    world.bd.run(f"bd update {quiet} --claim")
    world.bd.pass_time(days=1)
    world.bd.run(f"bd update {fresh} --claim")
    world.bd.pass_time(days=1)
    html = _refreshed(world)
    assert fixes[0] == ["bd", "reclaim", "--id", quiet]
    assert [argv[1] for argv in fixes] == ["reclaim", "note"] and fixes[1][2] == quiet
    assert "board" in world.bd.beads[quiet]["notes"] and "notes" not in world.bd.beads[fresh]
    assert (world.state(quiet), world.state(fresh)) == ("ready", "held")
    assert (_shown(html, quiet), _shown(html, fresh)) == ("ready", "held") and _attention(html) == ""


def test_a_refresh_releases_a_stale_claim_another_actor_holds(world: World, fixes):
    # The defect: `bd unclaim` refuses a claim under another actor name; `bd reclaim --id` clears it.
    quiet = world.bd.create("quiet")
    world.bd.run(f"bd update {quiet} --claim")
    world.bd.beads[quiet]["assignee"] = "another-actor"
    world.bd.pass_time(days=3)  # quiet for STALE, and the claim's lease long dead
    html = _refreshed(world)
    assert fixes[0] == ["bd", "reclaim", "--id", quiet]
    assert [argv[1] for argv in fixes] == ["reclaim", "note"] and fixes[1][2] == quiet
    # Released whoever holds it: open with no assignee, and the finding is gone.
    bead = world.bd.beads[quiet]
    assert (bead["status"], bead.get("assignee")) == ("open", None)
    assert world.findings() == [] and _attention(html) == "" and _shown(html, quiet) == "ready"


def test_a_reclaim_that_released_nothing_is_not_noted_as_a_release(world: World, monkeypatch: pytest.MonkeyPatch):
    quiet = world.bd.create("quiet")
    world.bd.run(f"bd update {quiet} --claim")
    world.bd.pass_time(days=3)
    asked: list[list[str]] = []

    def accept(_project: Path, argv: list[str]) -> bool:
        # bd answers 0 to a reclaim that took nothing (a lease another replica granted, one renewed
        # since the tracker was read): the call is accepted and the tracker is as it was.
        asked.append(argv)
        return True

    monkeypatch.setattr(board.inputs, "_fix", accept)
    html = _refreshed(world)
    # The claim is still held, so the board says nothing on the bead: a note would move its update
    # time and hide the quiet claim for two more days.
    assert asked == [["bd", "reclaim", "--id", quiet]]
    assert world.bd.beads[quiet]["status"] == "in_progress" and "notes" not in world.bd.beads[quiet]
    assert world.findings() == [(quiet, "stale-claim")] and f'data-task="{quiet}"' in _attention(html)


def test_a_refresh_releases_a_quiet_task_that_carries_no_lease(world: World, fixes):
    # In progress by hand: `bd update --status in_progress` takes no lease, with or without a name on
    # the task, and bd's reaper leaves such a task alone for good.
    by_hand, named = world.bd.create("by hand"), world.bd.create("named")
    world.bd.run(f"bd update {by_hand} --status in_progress")
    world.bd.run(f"bd update {named} --status in_progress --assignee someone")
    world.bd.pass_time(days=3)
    assert world.bd.run(f"bd reclaim --id {by_hand}") == 0 and world.state(by_hand) == "held"
    html = _refreshed(world)
    release = [["bd", "update", bead, "--status", "open", "--assignee", "", "--force"] for bead in (by_hand, named)]
    assert fixes[:2] == release and [argv[1:3] for argv in fixes[2:]] == [["note", by_hand], ["note", named]]
    for bead in (by_hand, named):
        assert (world.bd.beads[bead]["status"], world.bd.beads[bead].get("assignee")) == ("open", None)
        assert "board" in world.bd.beads[bead]["notes"]
    assert world.findings() == [] and _attention(html) == "" and _shown(html, by_hand) == "ready"


def test_the_release_beside_a_quiet_task_with_no_lease_is_the_call_its_button_runs(world: World, monkeypatch: pytest.MonkeyPatch):
    task = world.bd.create("by hand")
    world.bd.run(f"bd update {task} --status in_progress --assignee someone")
    world.bd.pass_time(days=3)
    [offer] = [o for o in world.offers() if o["label"] == "sweep"]
    assert (offer["bead"], offer["ask"]) == (task, "release")
    assert offer["command"] == offer["detail"] == f'bd update {task} --status open --assignee "" --force'
    # The press runs the verb's own call on the bead, and the tracker ends where the command leaves it.
    by_hand = copy.deepcopy(world.bd)
    assert by_hand.run(offer["command"]) == 0
    monkeypatch.setattr(act.press, "_bd", lambda project, argv: (world.bd.run(argv), ""))
    monkeypatch.setattr(board.inputs, "_fix", lambda project, argv: False)  # the press alone: its refresh applies no fix
    assert act.step(world.root, offer["ask"], task).done
    assert world.bd.beads == by_hand.beads and world.bd.beads[task]["status"] == "open"


def test_the_server_refreshes_a_board_no_one_has_open(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    from avlib import registry, server

    task = world.bd.create("one task", external_ref="gh-7")
    world.gh[7] = "open"
    # `av board`, once: the board's page is among av's pages from then on.
    assert board.refresh(world.root) == board.page_path(world.root) and fixes == []
    registry.save_page("b", str(board.page_path(world.root)))
    # The pull merges on GitHub: nothing on this machine hears of it, and no one runs `av board`.
    world.gh[7] = "merged"
    assert server.sweep_boards() == [world.root]
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert _shown(board.page_path(world.root).read_text(), task) == "done"
    # A board whose own watcher runs is left to it: that one looks every two seconds.
    world.bd.run(f"bd reopen {task}")
    monkeypatch.setattr(board, "watch_running", lambda top: True)
    assert server.sweep_boards() == [] and world.bd.beads[task]["status"] == "open"


def test_a_board_that_cannot_be_refreshed_does_not_stop_the_servers_sweep(world: World, fixes, monkeypatch: pytest.MonkeyPatch, capsys):
    from avlib import registry, server

    broken = world.root / "broken"
    for project in (broken, world.root):
        board.page_path(project).parent.mkdir(parents=True)
        board.page_path(project).write_text("<p>board</p>")
        registry.save_page(project.name, str(board.page_path(project)))
    task = world.bd.create("one task", external_ref="gh-7")
    world.gh[7] = "merged"
    refresh = board.refresh

    def failing(project: Path, path: Path | None = None, now: datetime | None = None) -> Path | None:
        if project == broken:
            raise OSError("its tracker is on a disk that went away")
        return refresh(project, path, now)

    monkeypatch.setattr(board, "refresh", failing)
    assert server.sweep_boards() == [world.root] and world.bd.beads[task]["status"] == "closed"
    said = capsys.readouterr().out
    assert str(broken) in said and "went away" in said
    # A tracker that gives no answer (bd missing, or out of time) is said too.
    monkeypatch.setattr(board, "refresh", lambda project, path=None, now=None: None)
    assert server.sweep_boards() == []
    assert capsys.readouterr().out.count("bd gave no answer") == 2


def _done_count(html: str) -> str:
    """What the hub's row shows under its Done column."""
    row = re.search(r"<tbody><tr>(.*?)</tr>", html, re.DOTALL)
    assert row
    heads = [re.sub(r"<[^>]+>", "", head) for head in re.findall(r'<th scope="col">(.*?)</th>', html, re.DOTALL)]
    return re.findall(r"<td[^>]*>(.*?)</td>", row.group(1), re.DOTALL)[heads.index("Done")]


def test_the_sweep_writes_the_hub_while_it_is_among_avs_pages(world: World, fixes):
    """The round that refreshes the boards writes the hub again, so its counts move with them."""
    # red-first: exempt preservation; the hub's Done count moved with the sweep before, and is now found by its column's name.
    from avlib import registry, server

    world.bd.create("one task", external_ref="gh-7")
    world.gh[7] = "open"
    assert board.refresh(world.root) == board.page_path(world.root)
    registry.save_page("b", str(board.page_path(world.root)))
    # The hub as `av board --all` left it, with the task still open.
    board.write_hub()
    registry.save_page("h", str(board.hub_path()))
    assert _done_count(board.hub_path().read_text()) == "0"
    # The pull merges on GitHub: the sweep closes the task and the hub's Done column moves.
    world.gh[7] = "merged"
    assert server.sweep_boards() == [world.root]
    assert _done_count(board.hub_path().read_text()) == "1"
    # And one not among av's pages is left alone: a stale row of a file that is gone writes nothing.
    board.hub_path().unlink()
    registry.save_page("gone", str(board.hub_path()))
    assert server.sweep_boards() == [world.root]
    assert not board.hub_path().exists()


def test_the_server_sweeps_its_boards_on_a_timer_until_it_retires(monkeypatch: pytest.MonkeyPatch):
    # red-first: exempt preservation; the timer test is unchanged but for restoring acp's host flag, which serve() set for later tests.
    import threading

    from avlib import server

    retired = threading.Event()
    swept: list[int] = []
    monkeypatch.setattr(server, "_RETIRED", retired)
    monkeypatch.setattr(server, "BOARDS_EVERY", 0.001)

    def sweep() -> list[Path]:
        swept.append(len(swept))
        if len(swept) == 3:
            retired.set()  # a restart handed over: the loop ends with the process's other loops
        return []

    monkeypatch.setattr(server, "sweep_boards", sweep)
    server.board_loop()
    assert swept == [0, 1, 2]
    # serve() starts the loop on a thread of its own, beside the watch of the pages.
    started = threading.Event()
    monkeypatch.setattr(server, "board_loop", started.set)
    monkeypatch.setattr(server, "watch_loop", lambda: None)
    monkeypatch.setattr(server, "listen", lambda inherited=(): [])
    monkeypatch.setattr(server, "sweep_interrupted", lambda: 0)
    monkeypatch.setattr(server, "sweep_stale", lambda now: {})
    # serve() makes this process the agents' host (acp.host); a later test's process is not.
    from avlib import acp

    monkeypatch.setattr(acp, "_HOST", acp._HOST)
    server.serve()
    assert started.wait(2)


def test_a_refresh_leaves_a_merged_task_that_something_still_keeps_open(world: World, fixes):
    names = _thread(world)  # b waits on a and tracks pull 7; the parent tracks pull 8
    world.bd.beads[names["epic"]]["external_ref"] = "gh-8"
    world.gh.update({7: "merged", 8: "merged"})
    before = copy.deepcopy(world.bd.beads)
    html = _refreshed(world)
    assert fixes == [] and world.bd.beads == before
    view = _attention(html)
    assert all(f'data-task="{names[held]}"' in view for held in ("epic", "b")) and view.count("Needs a decision") == 2


def test_a_fix_the_tracker_refuses_stays_a_finding(world: World, monkeypatch: pytest.MonkeyPatch):
    task = world.bd.create("one task", external_ref="gh-7")
    world.gh[7] = "merged"
    asked: list[list[str]] = []

    def refuse(_project: Path, argv: list[str]) -> bool:
        asked.append(argv)
        return False

    monkeypatch.setattr(board.inputs, "_fix", refuse)
    for _ in range(2):
        view = _attention(_refreshed(world))
        assert f'data-task="{task}"' in view and "PR #7 merged" in unescape(view)
        assert world.bd.beads[task]["status"] == "open"
    # No memory of the refusal: the same close is asked for on each refresh.
    assert asked == [["bd", "close", task, "--reason", "PR #7 merged"]] * 2


def test_a_task_merged_from_the_board_is_closed_by_the_refresh_the_merge_makes(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    task = world.bd.create("one task", external_ref="gh-7")
    world.bd.run(f"bd update {task} --claim")
    world.gh[7] = "open"
    head = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
    ran: list[list[str]] = []

    def view(_project: Path, number: int) -> str:
        [listed] = [pull for pull in json.loads(world.listed(world.root)) if pull["number"] == number]
        seen = {"title": "t", "mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": head, "url": f"https://github.com/o/r/pull/{number}"}
        return json.dumps(listed | seen)

    def run(_project: Path, argv: list[str], _timeout: float) -> tuple[int, str]:
        ran.append(argv)
        if argv[0] == "gh":
            world.gh[int(argv[3])] = "merged"  # what GitHub does with the merge call
        return 0, ""

    monkeypatch.setattr(pulls, "_view", view)
    monkeypatch.setattr(act.press, "_run", run)
    # The owner's passkey, the fixtures' test key, answers the challenge the panel's read of the pull got.
    registering = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(registering, origin=passkey.origin()), passkey.origin()) == ""
    ticket = passkey.challenge("merge", ("o/r", 7, head))["challenge"]
    passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin()))
    # The board offers the merge of the open pull, by the bead alone.
    assert 'data-av-ask="merge"' in _refreshed(world) and fixes == []
    # Confirmed in the panel: the server's own merge, for the number the panel showed.
    assert act.merge(world.root, task, 7, ticket).done
    assert ran[2] == ["gh", "pr", "merge", "7", "--merge", "--match-head-commit", head]
    assert [argv[0] for argv in ran[:3]] == ["git", "git", "gh"]
    # After it, the question of where the primary checkout is; this runner names none, so nothing is pulled.
    assert ran[3:] == [["git", "worktree", "list", "--porcelain"]]
    # The merge call leaves the tracker alone; the refresh the merge makes before it answers closes the
    # task, naming the pull, and writes the project's board page.
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert world.bd.beads[task]["status"] == "closed"
    html = board.page_path(world.root).read_text()
    assert _shown(html, task) == "done" and 'data-av-ask="merge"' not in html


# A task started, stopped, resumed, cancelled and reopened from the board, through act's actions, with its
# agents and worktrees in memory (act_support.Host).


@pytest.fixture()
def host(world: World, monkeypatch: pytest.MonkeyPatch):
    from act_support import Host

    made = Host(world.bd, world.root)
    made.install(monkeypatch)
    # contract: av/avlib/act/press.py, _bd(project, argv) -> (exit status, what bd printed).
    monkeypatch.setattr(act.press, "_bd", lambda project, argv: (world.bd.run(argv), ""))
    return made


def _now_shows(world: World, bead: str) -> tuple[str, tuple[str, ...]]:
    """The state and the actions of a task as the board reads them now, its agents included."""
    got = board.collect(world.root, world.root / "board" / "index.html", world.bd.now)
    assert got is not None
    issue = next(i for i in got[1]["issues"] if i["id"] == bead)
    return board.task_state(issue, got[1]), board.actions(issue, got[1])


def test_start_puts_an_agent_to_work_in_its_own_worktree(world: World, host):
    task = world.bd.create("Add the thing", description="Make the thing.", spec_id="tickets/thing.md")
    assert _now_shows(world, task) == ("ready", ("start", "cancel"))
    assert act.step(world.root, "start", task).done
    worktree = str(world.root / ".worktrees" / task)
    bead = world.bd.beads[task]
    agent = host.agent(task)
    # The tracker: in progress, its run naming the worktree, the branch, the harness and the session.
    assert bead["status"] == "in_progress" and not bead.get("assignee")
    assert bead["metadata"] == {"av_worktree": worktree, "av_branch": f"task/{task}", "av_base": "main", "av_harness": "codex",
                                "av_session": agent["session"]}
    # One worktree on the task's branch, and one agent in it, briefed from the task.
    assert host.worktrees == {worktree: f"task/{task}"} and len(host.agents) == 1 and agent["worktree"] == worktree
    brief = agent["texts"][0]
    for said in ("Add the thing", "Make the thing.", "tickets/thing.md", worktree, f"task/{task}", "pull request against main"):
        assert said in brief
    # The brief is the task's subject, bound to the session: av requests on the task reach the agent.
    from avlib import registry

    subject = board.task_subject(world.root, task)
    assert Path(subject).read_text() == brief and registry.bound(subject) == agent["session"]
    assert _now_shows(world, task)[0] == "working" and _shown(board.page_path(world.root).read_text(), task) == "working"


def test_stop_then_resume_continues_the_same_session(world: World, host):
    task = world.bd.create("one task")
    assert act.step(world.root, "start", task, harness="devin").done
    session = host.agent(task)["session"]
    assert act.step(world.root, "stop", task).done
    assert host.agents == {} and _now_shows(world, task) == ("stopped", ("resume", "reply", "diff", "terminal", "cancel"))
    answer = act.step(world.root, "resume", task)
    assert answer.done and "continues its own conversation" in answer.said
    agent = host.agent(task)
    assert (agent["session"], agent["worktree"], agent["harness"]) == (session, str(world.root / ".worktrees" / task), "devin")
    assert agent["texts"] == [act.RESUME_TEXT] and world.bd.beads[task]["metadata"]["av_session"] == session
    assert _now_shows(world, task)[0] == "working"


def test_resume_restores_a_worktree_removed_by_hand(world: World, host):
    task = world.bd.create("one task")
    assert act.step(world.root, "start", task).done
    session = host.agent(task)["session"]
    assert act.step(world.root, "stop", task).done
    worktree = world.root / ".worktrees" / task
    worktree.rmdir()  # git tidy, or a hand, removed it; the branch stays
    del host.worktrees[str(worktree)]
    answer = act.step(world.root, "resume", task)
    assert answer.done and f"Its worktree was brought back on task/{task}." in answer.said
    assert host.worktrees == {str(worktree): f"task/{task}"} and host.agent(task)["session"] == session
    assert host.agent(task)["worktree"] == str(worktree)


def test_a_task_whose_agent_ended_shows_stopped_with_resume(world: World, host):
    task = world.bd.create("one task")
    assert act.step(world.root, "start", task).done
    assert _now_shows(world, task)[0] == "working"
    host.end_all()  # the server restarts: every agent it held ends
    assert _now_shows(world, task) == ("stopped", ("resume", "reply", "diff", "terminal", "cancel"))


def test_a_running_agent_keeps_its_task_from_the_stale_claim_sweep(world: World, host, fixes, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(act.lifecycle, "_now", lambda: world.bd.now)
    task = world.bd.create("one task")
    assert act.step(world.root, "start", task).done
    alive = host.agent(task)["alive"]
    started = world.bd.beads[task]["updated_at"]
    world.bd.pass_time(minutes=20)
    alive(task)  # the agent works: within the hour, its task is not touched again
    assert world.bd.beads[task]["updated_at"] == started
    for _ in range(50):  # two days and more of an agent at work, saying something every hour
        world.bd.pass_time(minutes=61)
        before = world.bd.beads[task]["updated_at"]
        alive(task)
        assert world.bd.beads[task]["updated_at"] != before
    _refreshed(world)
    assert fixes == [] and world.findings() == [] and world.bd.beads[task]["status"] == "in_progress"
    # The one key the heartbeat writes; the run is as it was.
    assert set(world.bd.beads[task]["metadata"]) == {*board.RUN_KEYS, "av_touched"}


def test_reopen_brings_a_cancelled_task_back_to_where_it_was(world: World, host):
    started, never = world.bd.create("started"), world.bd.create("never started")
    assert act.step(world.root, "start", started).done
    assert act.step(world.root, "cancel", started).done and act.step(world.root, "cancel", never).done
    assert [_now_shows(world, bead) for bead in (started, never)] == [("cancelled", ("reopen",))] * 2
    assert host.worktrees == {}
    answer = act.step(world.root, "reopen", started)
    assert answer.done and f"brought back on task/{started}" in answer.said
    assert host.worktrees == {str(world.root / ".worktrees" / started): f"task/{started}"}
    assert _now_shows(world, started)[0] == "stopped"
    assert act.step(world.root, "reopen", never).done and _now_shows(world, never) == ("ready", ("start", "cancel"))
