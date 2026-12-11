"""Walks over every state a thread of work reaches: the commands the board hands over in each, the
sweep fixes settling the thread, and a press doing what the command beside it does."""

import copy
import json
from collections import deque
from collections.abc import Callable

import pytest
from avlib import passkey, pulls
from avlib.acp import supervisor
from avlib.act.landing import step
from avlib.board import inputs
from fake_bd import answer_writes
from lifecycle_support import thread
from rounds_support import World

pytestmark = pytest.mark.pure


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


def test_every_command_the_board_hands_over_is_one_bd_takes_in_every_state_the_thread_reaches(
    world: World, monkeypatch: pytest.MonkeyPatch,
):
    # Each branch has its own pull state; trust and passkeys are fixed for this walk.
    monkeypatch.setattr(pulls, "read", lambda project, _cache: pulls.now(project) or {})
    monkeypatch.setattr(supervisor, "offers", lambda _project: {})
    monkeypatch.setattr(passkey, "available", lambda: "")
    drift = _drift(thread(world))
    seen, queue, refused = {world.key()}, deque([(world.bd, dict(world.gh), "the scaffold")]), []
    while queue:
        tracker, listed, path = queue.popleft()
        world.bd, world.gh = tracker, listed
        moves = [
            (f"{o['label']} on {o['bead'] or 'the tracker'}", o["command"], o["label"] != "sweep")
            for o in world.offers()
            if o["command"]
        ]
        for what, command, offered_move in [*moves, *((name, None, False) for name in drift)]:
            world.bd, world.gh = copy.deepcopy(tracker), dict(listed)
            if command is None:
                drift[what](world)
            elif world.bd.run(command) != 0:
                refused.append(f"{path} -> {what}: bd refuses `{command}`")
                continue
            elif offered_move:
                # A step that changes nothing is no step: every one the board offers moves the bead.
                assert world.bd.beads != tracker.beads, f"{path} -> {what}: `{command}` changed nothing"
            if path.count("->") < 6 and (key := world.key()) not in seen:
                seen.add(key)
                queue.append((world.bd, dict(world.gh), f"{path} -> {what}"))
    assert len(seen) > 20, "the walk should reach the thread's states, not stop at the first"
    assert refused == [], "\n".join(sorted({r.split(": ", 1)[1] for r in refused})) + f"\nfirst reached by: {refused[0]}"


def _press(world: World, bead: str, label: str) -> None:
    """Run the command the board hands over under that label for that task; the board must offer it."""
    [offer] = [o for o in world.offers() if (o["bead"], o["label"]) == (bead, label)]
    assert world.bd.run(offer["command"]) == 0, offer["command"]


def test_running_every_fix_the_sweep_hands_over_leaves_only_what_needs_a_decision(world: World):
    names = thread(world)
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


def test_a_thread_of_work_from_scaffold_to_done_moves_through_each_step(world: World):
    names = thread(world)
    a, b, epic = names["a"], names["b"], names["epic"]

    assert (world.state(a), world.state(b), world.state(epic)) == ("ready", "in_review", "ready")
    world.bd.run(f"bd update {a} --claim")
    world.bd.run(f'bd close {a} --reason "done"')
    assert world.state(a) == "done" and world.state(b) == "in_review"
    world.bd.run(f"bd update {b} --claim")
    world.gh[7] = "merged"
    assert world.findings() == [(b, "merged")]
    _press(world, b, "sweep")
    _press(world, epic, "sweep")
    # Everything is done and no finding is left.
    assert world.findings() == []
    assert {world.state(bead) for bead in (a, b, epic)} == {"done"}


def test_a_press_on_each_fix_does_what_the_command_beside_it_does(world: World, monkeypatch: pytest.MonkeyPatch):
    drift = _drift(thread(world))
    answer_writes(monkeypatch, lambda project, argv: (world.bd.run(argv), ""))
    # red-first: exempt preservation; a press did what its command does before it also refreshed the board.
    # The press alone is compared with the command: the refresh that follows it applies no fix here.
    monkeypatch.setattr(inputs, "fix", lambda project, argv: False)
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
            answer = step(world.root, offer["ask"], offer["bead"])
            # A press closes with the board's own reason (step.REASON), the command with the finding's.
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
