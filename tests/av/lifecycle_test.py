"""A task's life on the board, walked in-process: the board over a tracker in memory (fake_bd.py).

The board reads the tracker and hands over the `bd` call for the next step; these tests run that call
on the tracker and look at the board again, the way a state machine is tested. No `bd`, no `gh`, no
process: the `pure` marker fails a test that starts one. What the fake does is held to a recording of
the real bd (bd_contract_test.py).
"""

import copy
import json
import re
import sys
from datetime import UTC, datetime
from html import escape, unescape
from pathlib import Path

import pytest
from avlib import act, board, pulls

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_bd import FakeBd  # noqa: E402

pytestmark = pytest.mark.pure

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


class World:
    """A tracker, the pull requests gh would list, and the board's view of both at the tracker's time."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.bd = FakeBd(NOW, root=root)
        self.gh: dict[int, str] = {}  # number -> open | draft | merged | closed

    def listed(self, _project: Path) -> str:
        return json.dumps(
            [
                {"number": n, "state": "OPEN" if s == "draft" else s.upper(), "isDraft": s == "draft", "url": f"https://example.test/pull/{n}"}
                for n, s in self.gh.items()
            ]
        )

    def look(self) -> dict:
        got = board.collect(self.root, self.root / "board" / "index.html", self.bd.now)
        assert got is not None
        return got[1]

    def offers(self) -> list[dict]:
        """Every command and ask the page hands over, read from the page as a user would find them:
        {bead, label, command, ask} for a task's next steps and for the findings."""
        data = self.look()
        html = board.page(data, "proj")
        out = []
        steps = {i["id"]: board._next_steps(i, data) for i in data["issues"]}
        for bead, body in re.findall(r'<article class="orch-detail" id="b-([^"]+)"(.*?)</article>', html, re.S):
            # A step is named by what it does; the page hands over its command to copy, and its button when it has one.
            for label, command in steps[bead]:
                copied = f'data-copy="{escape(command)}"'
                assert copied in body, (bead, label)
                asked = re.search(rf'data-av-ask="([^"]+)"[^>]*data-detail="{re.escape(escape(command))}"', body)
                out.append({"bead": bead, "label": label, "command": command, "ask": asked[1] if asked else "", "detail": command if asked else ""})
            if 'data-av-ask="merge"' in body:
                pull = re.search(r"PR #\d+", body)
                assert pull is not None, bead
                out.append({"bead": bead, "label": f"Merge {pull[0]}", "command": "", "ask": "", "detail": ""})
        attention = re.search(r'<div class="orch-view" data-run="attention".*?</section>', html, re.S)
        for row in re.findall(r'<li class="orch-row orch-finding">(.*?)</li>', attention[0], re.S) if attention else []:
            task = re.search(r'data-task="([^"]+)"', row)
            out.append({"bead": task[1] if task else "", "label": "sweep", **_handed(row)})
        return out

    def state(self, bead: str) -> str:
        data = self.look()
        return board.state(next(i for i in data["issues"] if i["id"] == bead), data)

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
    monkeypatch.setattr(board, "_bd", lambda project, *args: made.bd.answer(project, *args))
    monkeypatch.setattr(pulls, "_gh", lambda project: made.listed(project))
    monkeypatch.setattr(pulls, "KEEP", 0.0)  # a walk changes the pulls between two looks
    # A press refreshes the board (act.py): that refresh measures from the tracker's time, like every look here.
    refresh = board.refresh
    monkeypatch.setattr(board, "refresh", lambda project, path=None, now=None: refresh(project, path, now or made.bd.now))
    return made


def _thread(world: World) -> dict[str, str]:
    """One thread of work: a parent, a task, and a task that waits on the first and tracks pull 7."""
    names = world.bd.scaffold()
    world.bd.beads[names["b"]]["external_ref"] = "gh-7"
    world.gh[7] = "open"
    return names


def test_every_command_the_board_hands_over_is_one_bd_takes_in_every_state_the_thread_reaches(world: World):
    _thread(world)
    # The moves the world makes on its own: the pull merges, days pass with a claim held, and a
    # task is set aside with `bd defer` (the board never offers a defer; bd or the agent does it).
    drift = {
        "the pull merges": lambda w: w.gh.update({7: "merged"}),
        "three days pass": lambda w: w.bd.pass_time(days=3),
        "a task is set aside": lambda w: w.bd.run(f"bd defer {next(iter(w.bd.beads))}"),
    }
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


@pytest.mark.parametrize(
    ("before", "label", "after"),
    [
        ((), "Start it", "running"),
        (("Start it",), "Note progress", "running"),
        (("Start it",), "Hand it back", "ready"),
        (("Start it",), "Finish it", "done"),
        (("Start it", "Finish it"), "Reopen it", "ready"),
        (("Start it", "Finish it", "Reopen it"), "Start it", "running"),
    ],
)
def test_each_step_the_board_offers_moves_the_task_where_its_name_says(world: World, before, label, after):
    task = world.bd.create("one task")
    assert world.state(task) == "ready"
    for earlier in before:
        _press(world, task, earlier)
    _press(world, task, label)
    assert world.state(task) == after


def test_a_task_that_waits_on_another_gets_no_step_until_the_other_is_done(world: World):
    names = _thread(world)
    a, b = names["a"], names["b"]
    labels = lambda bead: [o["label"] for o in world.offers() if o["bead"] == bead and o["label"] != "Merge PR #7"]  # noqa: E731
    assert (world.state(b), labels(b)) == ("blocked", [])
    _press(world, a, "Start it")
    _press(world, a, "Finish it")
    assert (world.state(b), labels(b)) == ("ready", ["Start it"])
    # bd lets a waiting task be claimed; held, it can be noted on and handed back, and not finished.
    world.bd.run(f"bd reopen {a}")
    world.bd.run(f"bd update {b} --claim")
    assert (world.state(b), labels(b)) == ("running", ["Note progress", "Hand it back"])


def test_a_deferred_task_is_queued_until_brought_back(world: World):
    # `bd defer` sets a task aside: that is not finished, and only an undefer moves it.
    task = world.bd.create("set aside")
    world.bd.create("still live")
    done = world.bd.create("shipped")
    world.bd.run(f'bd close {done} --reason "done"')
    assert world.bd.run(f"bd defer {task}") == 0
    # Queued, never Done: it leaves the Done view and its mark, and stays in All tasks.
    views = {run: ids for run, _, ids in board.runs(world.look())}
    assert world.state(task) == "queued"
    assert task in views["all"] and task not in views["done"] and done in views["done"]
    # Its one step brings it back: a command to copy, with no button that presses it.
    [offer] = [o for o in world.offers() if o["bead"] == task]
    assert (offer["label"], offer["command"], offer["ask"]) == ("Bring it back", f"bd undefer {task}", "")
    _press(world, task, "Bring it back")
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
    assert "deferred" in shown and "2026-11-20" in shown
    world.bd.run(f"bd undefer {task}")
    assert "deferred" not in facts()


def test_a_failed_attempt_marks_the_task_failed_until_it_is_claimed_again(world: World):
    # `todo.py record`'s trace on the bead: the outcome as its last note, then the release.
    task = world.bd.create("one task")
    _press(world, task, "Start it")
    world.bd.run(f'bd note {task} "FAILED: the verify run stopped it"')
    _press(world, task, "Hand it back")
    assert world.state(task) == "failed"
    assert _shown(board.page(world.look(), "proj"), task) == "failed"
    # Its one step is the retry: an ordinary new claim, which moves it to running, then done.
    assert [o["label"] for o in world.offers() if o["bead"] == task] == ["Start it"]
    _press(world, task, "Start it")
    assert world.state(task) == "running"
    _press(world, task, "Finish it")
    assert world.state(task) == "done"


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
    _press(world, a, "Start it")
    _press(world, a, "Finish it")
    # A finished task stays in its thread's view and is listed under Done.
    assert views()["done"] == {a} and a in views()[epic]
    _press(world, b, "Start it")
    world.gh[7] = "merged"
    assert "attention" in views() and world.findings() == [(b, "merged")]
    _press(world, b, "sweep")
    _press(world, epic, "sweep")
    # Everything is done: the thread's own view goes with its live parent, and no finding is left.
    assert set(views()) == {"all"} and world.findings() == []
    assert {world.state(bead) for bead in (a, b, epic)} == {"done"}


def test_a_press_on_each_step_does_what_the_command_beside_it_does(world: World, monkeypatch: pytest.MonkeyPatch):
    _thread(world)
    monkeypatch.setattr(act, "_bd", lambda project, argv: (world.bd.run(argv), ""))
    # red-first: exempt preservation; a press did what its command does before it also refreshed the board.
    # The press alone is compared with the command: the refresh that follows it applies no fix here.
    monkeypatch.setattr(board, "_fix", lambda project, argv: False)
    drift = {
        "the pull merges": lambda w: w.gh.update({7: "merged"}),
        "three days pass": lambda w: w.bd.pass_time(days=3),
        "a task is set aside": lambda w: w.bd.run(f"bd defer {next(iter(w.bd.beads))}"),
    }
    seen, queue, pressed = {world.key()}, [(world.bd, dict(world.gh), "the scaffold")], set()
    while queue:
        tracker, listed, path = queue.pop(0)
        world.bd, world.gh = tracker, listed
        offers = [o for o in world.offers() if o["command"]]
        for offer in offers:
            if offer["ask"] in ("", "merge"):
                continue
            # Two copies of the tracker: the command beside the button on one, the press on the other.
            by_hand, world.bd = copy.deepcopy(tracker), copy.deepcopy(tracker)
            assert by_hand.run(offer["command"]) == 0
            answer = act.step(world.root, offer["ask"], offer["bead"])
            assert answer.done and world.bd.beads == by_hand.beads, f"{path} -> {offer}"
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
    # Every step button and both fixes of the sweep were pressed somewhere on the way.
    assert pressed == {
        ("Start it", "claim"),
        ("Finish it", "close"),
        ("Hand it back", "unclaim"),
        ("Reopen it", "reopen"),
        ("sweep", "close"),
        ("sweep", "reclaim"),
    }


@pytest.fixture()
def fixes(world: World, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The board's own fixes run on the world's tracker; every call that reached it, in order."""
    calls: list[list[str]] = []

    def fix(_project: Path, argv: list[str]) -> bool:
        calls.append(argv)
        return world.bd.run(argv) == 0

    monkeypatch.setattr(board, "_fix", fix)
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
    return re.findall(r'data-state="([a-z]+)"', detail[0])[0]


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


def test_a_refresh_closes_a_task_whose_ticket_landed(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(board.render, "render_markdown", lambda path: "<h1>ticket</h1>")  # the ticket's own page
    ticket = world.root / "tickets" / "a.md"
    ticket.parent.mkdir()
    ticket.write_text('---\nid: A\nStage: "BUILD"\n---\n')
    epic = world.bd.create("the plan", "epic")
    task = world.bd.create("A: one ticket", parent=epic, spec_id="tickets/a.md")
    world.bd.run(f"bd update {task} --claim")
    assert _shown(_refreshed(world), task) == "running" and fixes == []
    # The drive lands the ticket, and the close its landing makes never reaches the tracker.
    ticket.write_text('---\nid: A\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x"\n---\n')
    html = _refreshed(world)
    assert fixes == [["bd", "close", task, "--reason", "landed 0a1b2c3 on feat/x"]]
    assert world.bd.beads[task]["status"] == "closed" and _shown(html, task) == "done"
    # Its parent is the next finding, and stays one: a finished parent may get more children.
    assert world.findings() == [(epic, "parent-done")]


def test_a_task_that_is_done_and_quiet_is_closed_and_not_released_as_well(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(board.render, "render_markdown", lambda path: "<h1>ticket</h1>")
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
    assert (world.state(quiet), world.state(fresh)) == ("ready", "running")
    assert (_shown(html, quiet), _shown(html, fresh)) == ("ready", "running") and _attention(html) == ""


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

    monkeypatch.setattr(board, "_fix", accept)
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
    assert world.bd.run(f"bd reclaim --id {by_hand}") == 0 and world.state(by_hand) == "running"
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
    monkeypatch.setattr(act, "_bd", lambda project, argv: (world.bd.run(argv), ""))
    monkeypatch.setattr(board, "_fix", lambda project, argv: False)  # the press alone: its refresh applies no fix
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


def _hub_counts(html: str) -> list[str]:
    """The counts the hub's row shows, in the head's order: the states (Done first), then findings."""
    row = re.search(r"<tbody><tr>(.*?)</tr>", html, re.DOTALL)
    assert row
    return re.findall(r"<td[^>]*>(\d+)</td>", row.group(1))


def test_the_sweep_writes_the_hub_while_it_is_among_avs_pages(world: World, fixes):
    """The round that refreshes the boards writes the hub again, so its counts move with them."""
    from avlib import registry, server

    world.bd.create("one task", external_ref="gh-7")
    world.gh[7] = "open"
    assert board.refresh(world.root) == board.page_path(world.root)
    registry.save_page("b", str(board.page_path(world.root)))
    # The hub as `av board --all` left it, with the task still open.
    board.write_hub()
    registry.save_page("h", str(board.hub_path()))
    assert _hub_counts(board.hub_path().read_text())[0] == "0"
    # The pull merges on GitHub: the sweep closes the task and the hub's Done column moves.
    world.gh[7] = "merged"
    assert server.sweep_boards() == [world.root]
    assert _hub_counts(board.hub_path().read_text())[0] == "1"
    # And one not among av's pages is left alone: a stale row of a file that is gone writes nothing.
    board.hub_path().unlink()
    registry.save_page("gone", str(board.hub_path()))
    assert server.sweep_boards() == [world.root]
    assert not board.hub_path().exists()


def test_the_server_sweeps_its_boards_on_a_timer_until_it_retires(monkeypatch: pytest.MonkeyPatch):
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

    monkeypatch.setattr(board, "_fix", refuse)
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

    def ask(argv: list[str], _timeout: float) -> tuple[int, str]:
        ran.append(argv)
        return 0, "Merge\n"  # the owner, asked in the dialog at the machine, answers Merge

    monkeypatch.setattr(pulls, "_view", view)
    monkeypatch.setattr(act, "_run", run)
    monkeypatch.setattr(act, "_ask", ask)
    # The board offers the merge of the open pull, by the bead alone.
    assert 'data-av-ask="merge"' in _refreshed(world) and fixes == []
    # Confirmed in the panel: the server's own merge, for the number the panel showed.
    assert act.merge(world.root, task, 7).done
    assert ran[3] == ["gh", "pr", "merge", "7", "--merge", "--match-head-commit", head]
    assert [argv[0] for argv in ran[:4]] == ["git", "git", "osascript", "gh"]
    # After it, the question of where the primary checkout is; this runner names none, so nothing is pulled.
    assert ran[4:] == [["git", "worktree", "list", "--porcelain"]]
    # The merge call leaves the tracker alone; the refresh the merge makes before it answers closes the
    # task, naming the pull, and writes the project's board page.
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert world.bd.beads[task]["status"] == "closed"
    html = board.page_path(world.root).read_text()
    assert _shown(html, task) == "done" and 'data-av-ask="merge"' not in html
