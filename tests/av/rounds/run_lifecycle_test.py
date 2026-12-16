"""A task started, stopped, resumed, cancelled and reopened from the board, through act's actions,
with its agents and worktrees in memory (act_support.Host)."""

from pathlib import Path

import pytest
from avlib import runs
from avlib.act import lifecycle
from avlib.act.landing import step
from avlib.board import inputs, paths, state
from lifecycle_support import refreshed
from rounds_support import World

pytestmark = pytest.mark.pure


def _now_shows(world: World, bead: str) -> tuple[str, tuple[str, ...]]:
    """The state and the actions of a task as the board reads them now, its agents included."""
    got = inputs.collect(world.root, world.root / "board" / "index.html", world.bd.now)
    assert got is not None
    issue = next(i for i in got[1]["issues"] if i["id"] == bead)
    return state.task_state(issue, got[1]), state.actions(issue, got[1])


def test_start_puts_an_agent_to_work_in_its_own_worktree(world: World, host):
    task = world.bd.create("Add the thing", description="Make the thing.", spec_id="tickets/thing.md")
    assert _now_shows(world, task) == ("ready", ("start", "cancel"))
    assert step(world.root, "start", task).done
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

    subject = paths.task_subject(world.root, task)
    assert Path(subject).read_text() == brief and registry.bound(subject) == agent["session"]
    assert _now_shows(world, task)[0] == "working"


def test_stop_then_resume_continues_the_same_session(world: World, host):
    task = world.bd.create("one task")
    assert step(world.root, "start", task, harness="devin").done
    session = host.agent(task)["session"]
    assert step(world.root, "stop", task).done
    assert host.agents == {} and _now_shows(world, task) == ("stopped", ("resume", "reply", "diff", "open", "terminal", "cancel"))
    answer = step(world.root, "resume", task)
    assert answer.done and "continues its own conversation" in answer.said
    agent = host.agent(task)
    assert (agent["session"], agent["worktree"], agent["harness"]) == (session, str(world.root / ".worktrees" / task), "devin")
    assert agent["texts"] == [lifecycle.RESUME_TEXT] and world.bd.beads[task]["metadata"]["av_session"] == session
    assert _now_shows(world, task)[0] == "working"


def test_resume_restores_a_worktree_removed_by_hand(world: World, host):
    task = world.bd.create("one task")
    assert step(world.root, "start", task).done
    session = host.agent(task)["session"]
    assert step(world.root, "stop", task).done
    worktree = world.root / ".worktrees" / task
    worktree.rmdir()  # git tidy, or a hand, removed it; the branch stays
    del host.worktrees[str(worktree)]
    answer = step(world.root, "resume", task)
    assert answer.done and f"Its worktree was brought back on task/{task}." in answer.said
    assert host.worktrees == {str(worktree): f"task/{task}"} and host.agent(task)["session"] == session
    assert host.agent(task)["worktree"] == str(worktree)


def test_a_task_whose_agent_ended_shows_stopped_with_resume(world: World, host):
    task = world.bd.create("one task")
    assert step(world.root, "start", task).done
    assert _now_shows(world, task)[0] == "working"
    host.end_all()  # the server restarts: every agent it held ends
    assert _now_shows(world, task) == ("stopped", ("resume", "reply", "diff", "open", "terminal", "cancel"))


def test_a_running_agent_keeps_its_task_from_the_stale_claim_sweep(world: World, host, fixes, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(lifecycle, "_now", lambda: world.bd.now)
    task = world.bd.create("one task")
    assert step(world.root, "start", task).done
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
    refreshed(world)
    assert fixes == [] and world.findings() == [] and world.bd.beads[task]["status"] == "in_progress"
    # The one key the heartbeat writes; the run is as it was.
    assert set(world.bd.beads[task]["metadata"]) == {*runs.RUN_KEYS, "av_touched"}


def test_reopen_brings_a_cancelled_task_back_to_where_it_was(world: World, host):
    started, never = world.bd.create("started"), world.bd.create("never started")
    assert step(world.root, "start", started).done
    assert step(world.root, "cancel", started).done and step(world.root, "cancel", never).done
    assert [_now_shows(world, bead) for bead in (started, never)] == [("cancelled", ("reopen",))] * 2
    assert host.worktrees == {}
    answer = step(world.root, "reopen", started)
    assert answer.done and f"brought back on task/{started}" in answer.said
    assert host.worktrees == {str(world.root / ".worktrees" / started): f"task/{started}"}
    assert _now_shows(world, started)[0] == "stopped"
    assert step(world.root, "reopen", never).done and _now_shows(world, never) == ("ready", ("start", "cancel"))
