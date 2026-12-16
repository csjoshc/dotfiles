"""A task's state and offered actions as its tracker, run and agent move through their lives, walked
against the in-memory tracker (World)."""

import pytest
from lifecycle_support import shown, snapshot, task_in
from rounds_support import World

pytestmark = pytest.mark.pure

ASKING = {"id": 4, "kind": "execute", "title": "git push", "shown": "```\ngit push\n```", "allow": "y", "deny": "n"}


def test_a_tasks_state_follows_the_tracker_its_run_and_its_agent_through_its_life(world: World):
    # red-first: exempt preservation; the behaviour is unchanged, its agent's permission request now has the card's shape.
    task = world.bd.create("one task")
    life = [
        ("nothing has happened", lambda: None, "ready", ["start", "cancel"]),
        # An agent using bd, or a /todo drive, takes it: someone else holds it, and the board offers nothing.
        ("a drive claims it", lambda: world.bd.run(f"bd update {task} --claim"), "held", ["release"]),
        ("the drive lets it go", lambda: world.bd.run(f"bd unclaim {task}"), "ready", ["start", "cancel"]),
        # Started from the board: the run record is there, and the agent is not yet.
        ("the board starts it", lambda: world.start(task), "stopped", ["resume", "reply", "diff", "open", "terminal", "cancel"]),
        ("its agent starts", lambda: world.agents.update({task: {"status": "starting"}}), "starting", ["cancel"]),
        ("its agent works", lambda: world.agents.update({task: {"status": "working"}}), "working", ["reply", "diff", "open", "terminal", "stop", "cancel"]),
        ("it asks a permission", lambda: world.agents.update({task: {"status": "waiting", "request": ASKING}}), "needs_you",
         ["allow", "deny", "diff", "open", "terminal", "stop", "cancel"]),
        ("its turn fails", lambda: world.agents.update({task: {"status": "failed", "cause": "the login expired"}}), "failed",
         ["try_again", "diff", "cancel"]),
        ("its agent opens a pull", lambda: (world.heads.update({7: f"task/{task}"}), world.gh.update({7: "open"}), world.agents.update({task: {"status": "idle"}})),
         "in_review", ["merge", "diff", "review", "reply", "open", "terminal", "cancel"]),
        ("the agent ends", lambda: world.agents.pop(task), "in_review", ["merge", "diff", "review", "reply", "resume", "cancel"]),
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
    assert (world.state(b), world.actions(b)) == ("held", ["release"])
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
    # Waiting, never Done: it stays live, distinct from closed tasks.
    assert world.state(task) == "waiting" and world.state(done) == "done"
    # Nothing on the board brings it back: bd or an agent does, and it is Ready again.
    assert world.actions(task) == ["cancel"]
    world.bd.run(f"bd undefer {task}")
    assert world.state(task) == "ready"


def test_a_deferred_task_s_detail_says_so_with_its_wake_date(world: World):
    task = world.bd.create("set aside")
    world.bd.run(f"bd defer {task} --until 2026-11-20T00:00:00Z")

    def facts() -> str:
        return task_in(snapshot(world.look()), task)["label"]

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
    assert shown(snapshot(world.look()), task) == "ready"
