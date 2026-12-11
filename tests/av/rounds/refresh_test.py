"""What a board refresh does to the tracker: closing what landed or merged, releasing quiet claims
(only the one that released), and leaving what a fix was refused or something still keeps open."""

import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import passkey, pulls, render
from avlib.act import landing
from avlib.board import inputs
from fake_bd import answer_writes
from lifecycle_support import attention, refreshed, shown, snapshot, task_in, thread
from rounds_support import World

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "webauthn"))
import make_fixtures  # noqa: E402
from avlib.act import press
from avlib.act.landing import step

pytestmark = pytest.mark.pure


def test_a_refresh_closes_a_task_whose_pull_merged(world: World, fixes):
    task = world.bd.create("one task", external_ref="gh-7")
    world.bd.run(f"bd update {task} --claim")
    world.gh[7] = "merged"
    html = refreshed(world)
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert world.bd.beads[task]["status"] == "closed"
    # The page is of the tracker after the fix: the task is done and nothing needs attention.
    assert shown(html, task) == "done" and attention(html) == []
    assert world.state(task) == "done" and world.findings() == []


def test_a_refresh_closes_a_task_whose_branch_pull_merged(world: World, fixes):
    # No ref on the bead: its pull is the one whose head branch its run names.
    task = world.bd.create("one task")
    world.bd.run(f"bd update {task} --claim")
    world.start(task)
    world.heads.update({6: "task/other", 7: f"task/{task}"})
    world.gh.update({6: "merged", 7: "open"})
    html = refreshed(world)
    assert fixes == [] and shown(html, task) == "in_review"
    world.gh[7] = "merged"
    html = refreshed(world)
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert world.bd.beads[task]["status"] == "closed"
    # Closed with the merged reason, not the board's cancel: Done, linked to its pull, and nothing to press.
    assert shown(html, task) == "done" and world.state(task) == "done" and world.findings() == []
    closed = task_in(html, task)
    assert closed["pr"]["number"] == 7 and closed["actions"] == []


def test_a_refresh_closes_a_task_whose_ticket_landed(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    # red-first: exempt preservation; the test imports render itself, which the board package no longer does.
    monkeypatch.setattr(render, "render_markdown", lambda path: "<h1>ticket</h1>")  # the ticket's own page
    ticket = world.root / "tickets" / "a.md"
    ticket.parent.mkdir()
    ticket.write_text('---\nid: A\nStage: "BUILD"\n---\n')
    epic = world.bd.create("the plan", "epic")
    task = world.bd.create("A: one ticket", parent=epic, spec_id="tickets/a.md")
    world.bd.run(f"bd update {task} --claim")
    assert shown(refreshed(world), task) == "held" and fixes == []
    # The drive lands the ticket, and the close its landing makes never reaches the tracker.
    ticket.write_text('---\nid: A\nStage: "COMPLETE"\nLanded: "0a1b2c3 on feat/x"\n---\n')
    html = refreshed(world)
    assert fixes == [["bd", "close", task, "--reason", "landed 0a1b2c3 on feat/x"]]
    assert world.bd.beads[task]["status"] == "closed" and shown(html, task) == "done"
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
    refreshed(world)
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
    html = refreshed(world)
    assert fixes[0] == ["bd", "reclaim", "--id", quiet]
    assert [argv[1] for argv in fixes] == ["reclaim", "note"] and fixes[1][2] == quiet
    assert "board" in world.bd.beads[quiet]["notes"] and "notes" not in world.bd.beads[fresh]
    assert (world.state(quiet), world.state(fresh)) == ("ready", "held")
    assert (shown(html, quiet), shown(html, fresh)) == ("ready", "held") and attention(html) == []


def test_a_refresh_releases_a_stale_claim_another_actor_holds(world: World, fixes):
    # The defect: `bd unclaim` refuses a claim under another actor name; `bd reclaim --id` clears it.
    quiet = world.bd.create("quiet")
    world.bd.run(f"bd update {quiet} --claim")
    world.bd.beads[quiet]["assignee"] = "another-actor"
    world.bd.pass_time(days=3)  # quiet for STALE, and the claim's lease long dead
    html = refreshed(world)
    assert fixes[0] == ["bd", "reclaim", "--id", quiet]
    assert [argv[1] for argv in fixes] == ["reclaim", "note"] and fixes[1][2] == quiet
    # Released whoever holds it: open with no assignee, and the finding is gone.
    bead = world.bd.beads[quiet]
    assert (bead["status"], bead.get("assignee")) == ("open", None)
    assert world.findings() == [] and attention(html) == [] and shown(html, quiet) == "ready"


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

    monkeypatch.setattr(inputs, "fix", accept)
    html = refreshed(world)
    # The claim is still held, so the board says nothing on the bead: a note would move its update
    # time and hide the quiet claim for two more days.
    assert asked == [["bd", "reclaim", "--id", quiet]]
    assert world.bd.beads[quiet]["status"] == "in_progress" and "notes" not in world.bd.beads[quiet]
    assert world.findings() == [(quiet, "stale-claim")] and f"r/{quiet}" in [f["uid"] for f in attention(html)]


def test_a_refresh_releases_a_quiet_task_that_carries_no_lease(world: World, fixes):
    # In progress by hand: `bd update --status in_progress` takes no lease, with or without a name on
    # the task, and bd's reaper leaves such a task alone for good.
    by_hand, named = world.bd.create("by hand"), world.bd.create("named")
    world.bd.run(f"bd update {by_hand} --status in_progress")
    world.bd.run(f"bd update {named} --status in_progress --assignee someone")
    world.bd.pass_time(days=3)
    assert world.bd.run(f"bd reclaim --id {by_hand}") == 0 and world.state(by_hand) == "held"
    html = refreshed(world)
    release = [["bd", "update", bead, "--status", "open", "--assignee", "", "--force"] for bead in (by_hand, named)]
    assert fixes[:2] == release and [argv[1:3] for argv in fixes[2:]] == [["note", by_hand], ["note", named]]
    for bead in (by_hand, named):
        assert (world.bd.beads[bead]["status"], world.bd.beads[bead].get("assignee")) == ("open", None)
        assert "board" in world.bd.beads[bead]["notes"]
    assert world.findings() == [] and attention(html) == [] and shown(html, by_hand) == "ready"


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
    answer_writes(monkeypatch, lambda project, argv: (world.bd.run(argv), ""))
    monkeypatch.setattr(inputs, "fix", lambda project, argv: False)  # the press alone: its refresh applies no fix
    assert step(world.root, offer["ask"], task).done
    assert world.bd.beads == by_hand.beads and world.bd.beads[task]["status"] == "open"


def test_a_refresh_leaves_a_merged_task_that_something_still_keeps_open(world: World, fixes):
    names = thread(world)  # b waits on a and tracks pull 7; the parent tracks pull 8
    world.bd.beads[names["epic"]]["external_ref"] = "gh-8"
    world.gh.update({7: "merged", 8: "merged"})
    before = copy.deepcopy(world.bd.beads)
    html = refreshed(world)
    assert fixes == [] and world.bd.beads == before
    view = attention(html)
    assert {f["uid"] for f in view} == {f"r/{names[held]}" for held in ("epic", "b")} and all(not f["command"] for f in view)


def test_a_fix_the_tracker_refuses_stays_a_finding(world: World, monkeypatch: pytest.MonkeyPatch):
    task = world.bd.create("one task", external_ref="gh-7")
    world.gh[7] = "merged"
    asked: list[list[str]] = []

    def refuse(_project: Path, argv: list[str]) -> bool:
        asked.append(argv)
        return False

    monkeypatch.setattr(inputs, "fix", refuse)
    for _ in range(2):
        view = attention(refreshed(world))
        assert [f["uid"] for f in view] == [f"r/{task}"] and "PR #7 merged" in view[0]["command"]
        assert world.bd.beads[task]["status"] == "open"
    # No memory of the refusal: the same close is asked for on each refresh.
    assert asked == [["bd", "close", task, "--reason", "PR #7 merged"]] * 2


def test_a_task_merged_from_the_board_is_closed_by_the_refresh_the_merge_makes(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    task = world.bd.create("one task", external_ref="gh-7")
    world.bd.run(f"bd update {task} --claim")
    world.gh[7] = "open"
    head = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"

    def view(_project: Path, number: int) -> str:
        [listed] = [pull for pull in json.loads(world.listed(world.root)) if pull["number"] == number]
        seen = {"title": "t", "mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": head, "url": f"https://github.com/o/r/pull/{number}"}
        return json.dumps(listed | seen)

    def run(_project: Path, argv: list[str], _timeout: float) -> tuple[int, str]:
        return 0, ""

    confirmed = head

    def merge(_project: Path, pr: str, base: str, head: str, repo: str) -> object:
        # The shared managed merge is the process boundary (git fetch, gh): it merges, and GitHub says so.
        assert (pr, base, head, repo) == ("7", "main", confirmed, "o/r")
        world.gh[7] = "merged"
        return SimpleNamespace(merged=True, said="Merged pull request #7")

    monkeypatch.setattr(pulls, "_view", view)
    monkeypatch.setattr(press, "call", run)
    monkeypatch.setattr(landing.managed_merge, "merge", merge)
    # The owner's passkey, the fixtures' test key, answers the challenge the panel's read of the pull got.
    registering = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(registering, origin=passkey.origin()), passkey.origin()) == ""
    ticket = passkey.challenge("merge", ("o/r", 7, head))["challenge"]
    passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin()))
    # The board offers the merge of the open pull, by the bead alone.
    assert "merge" in [a["verb"] for a in task_in(refreshed(world), task)["actions"]] and fixes == []
    # Confirmed in the panel: the server's own merge, for the number the panel showed.
    assert landing.merge(world.root, task, 7, ticket).done
    # No git call runs here beyond the fast-forward's question, which this runner answers with nothing:
    # the checkout is left alone, and the refresh in `show` has already closed the task.
    # The merge call leaves the tracker alone; the refresh the merge makes before it answers closes the
    # task, naming the pull, and writes the project's board page.
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert world.bd.beads[task]["status"] == "closed"
    html = snapshot(world.look())
    assert shown(html, task) == "done" and "merge" not in [a["verb"] for a in task_in(html, task)["actions"]]
