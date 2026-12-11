"""The server's live round: a board its last look found attended is refreshed every minute, beside
the five-minute round every board keeps. Pure: the tracker, gh and the agents are in memory, the
refreshes are threads of this process, and the two intervals and the pulls cache's clock are
replaced, so nothing sleeps a minute."""

import os
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from avlib import pulls, registry, server
from avlib.acp import supervisor
from avlib.act import refresher, takeback
from avlib.act.landing import step
from avlib.board import inputs, live, paths, state
from fake_bd import answer_reads
from rounds_support import World

pytestmark = pytest.mark.pure


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    """The rounds' world, but `pulls.KEEP` keeps its own value: the interval it bounds is this
    file's subject, so a pulls answer must be able to go stale between two looks."""
    made = World(tmp_path)
    answer_reads(monkeypatch, lambda project, *args: made.bd.answer(project, *args))
    monkeypatch.setattr(pulls, "_gh", lambda project: made.listed(project))
    refresh = live.refresh
    monkeypatch.setattr(live, "refresh",
                        lambda project, path=None, now=None, **more: refresh(project, path, now or made.bd.now, **more))
    return made


@pytest.fixture()
def kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """A _RETIRED of this test's own for the loops that read it. Nothing keeps a look in memory: the
    live round's boards come from what a refresh persists."""
    monkeypatch.setattr(server, "_RETIRED", threading.Event())


def _done_refreshing() -> None:
    """Wait for the refreshes `board_changed` started on their own threads to finish."""
    end = time.monotonic() + 5
    while refresher._REFRESHING and time.monotonic() < end:
        time.sleep(0.005)


def _until(what: str, held: Callable[[], bool]) -> None:
    end = time.monotonic() + 5
    while not held():
        assert time.monotonic() < end, f"not within 5 s: {what}"
        time.sleep(0.005)


def _shown(project: Path, bead: str) -> str:
    """The state the board gives a task, read with the pull cache the last refresh left."""
    got = inputs.collect(project)
    assert got is not None
    [issue] = [i for i in got[1]["issues"] if i["id"] == bead]
    return state.task_state(issue, got[1])


def _registered(*projects: Path) -> None:
    """Give each project a written board page among av's pages, as `av board` leaves it."""
    for project in projects:
        assert live.refresh(project) == paths.page_path(project)
        registry.save_page(f"b-{project.name}", str(paths.page_path(project)))


def _counted_refresh(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Replace the board's refresh with one that records each project it is asked for, then runs."""
    calls: list[Path] = []
    refresh = live.refresh

    def counted(project: Path, path: Path | None = None, now: datetime | None = None,
                seen: Callable[[dict], None] | None = None) -> Path | None:
        calls.append(project)
        return refresh(project, path, now, seen=seen)

    monkeypatch.setattr(live, "refresh", counted)
    return calls


def test_a_board_is_attended_while_a_task_has_an_agent_or_a_terminal():
    run = {"branch": "task/t"}
    handed_off = {"id": "t-1", "metadata": {"av_branch": "task/t-1", "av_terminal": "wezterm"}}
    held = {"id": "t-2", "metadata": {"av_branch": "task/t-2"}}
    quiet = {"id": "t-3", "metadata": {"av_branch": "task/t-3"}}
    # A task with a run is attended while its conversation is handed to a terminal, with no agent
    # at all, or while this server holds its agent; a run with neither attends nothing.
    data = {"issues": [handed_off], "runs": {"t-1": run}, "agents": {}}
    assert live.attended(data) is True
    data = {"issues": [held], "runs": {"t-2": run}, "agents": {"t-2": {"status": "working"}}}
    assert live.attended(data) is True
    data = {"issues": [quiet], "runs": {"t-3": run}, "agents": {}}
    assert live.attended(data) is False


def test_the_live_round_refreshes_only_attended_boards(
        world: World, fixes, kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    other = tmp_path / "other"
    task = world.bd.create("one task")
    world.start(task)
    # The server holds an agent on this board's task and none on the other's.
    monkeypatch.setattr(supervisor, "statuses", lambda project: {task: {"status": "working"}} if project == world.root else {})
    _registered(world.root, other)
    # The first full round looks at every board and keeps what each look read.
    assert server.sweep_boards() == [world.root, other]
    calls = _counted_refresh(monkeypatch)

    server.live_round()
    _done_refreshing()

    assert calls == [world.root]



def test_the_round_stops_looking_at_a_board_no_longer_registered(
        world: World, fixes, kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    gone = tmp_path / "gone"
    task = world.bd.create("one task")
    world.start(task)
    monkeypatch.setattr(supervisor, "statuses", lambda project: {task: {"status": "working"}})
    _registered(world.root, gone)
    assert server.sweep_boards() == [world.root, gone]
    assert refresher.attended() == [world.root, gone]
    # The other's page leaves av's registry: no round looks at the board again, and its attendance
    # is not derived any more.
    registry.reap(set(), set(), {"b-gone"})
    calls = _counted_refresh(monkeypatch)

    server.live_round()
    _done_refreshing()

    assert calls == [world.root]
    assert refresher.attended() == [world.root]



def test_a_pull_opened_during_a_turn_shows_at_the_next_live_round(
        world: World, fixes, kept, monkeypatch: pytest.MonkeyPatch):
    task = world.bd.create("one task")
    world.start(task)
    monkeypatch.setattr(supervisor, "statuses", lambda project: {task: {"status": "working"}})
    _registered(world.root)
    assert server.sweep_boards() == [world.root]

    # The pull opens on the task's branch between two rounds. The answer the last look wrote is a
    # round old almost — it was written inside it — so this round's read asks gh again, not the
    # cache it wrote LIVE_EVERY ago.
    world.heads[7] = f"task/{task}"
    world.gh[7] = "open"
    cache = paths.page_path(world.root).with_name(pulls.CACHE)
    aged = cache.stat().st_mtime - (server.LIVE_EVERY - 2)
    os.utime(cache, (aged, aged))
    asked: list[Path] = []
    listed = pulls._gh

    def listing(project: Path) -> str | None:
        asked.append(project)
        return listed(project)

    monkeypatch.setattr(pulls, "_gh", listing)

    server.live_round()
    _done_refreshing()

    assert asked == [world.root]
    assert _shown(world.root, task) == "in_review"



def test_quiet_boards_keep_the_five_minute_round(
        world: World, fixes, kept, monkeypatch: pytest.MonkeyPatch):
    world.bd.create("one task")
    _registered(world.root)
    changed: list[Path] = []
    swept: list[int] = []
    calls = _counted_refresh(monkeypatch)
    monkeypatch.setattr(server, "LIVE_EVERY", 0.005)
    monkeypatch.setattr(server, "BOARDS_EVERY", 0.02)
    monkeypatch.setattr(refresher, "changed", changed.append)
    sweep = server.sweep_boards

    def swept_once() -> list[Path]:
        done = sweep()
        swept.append(len(swept))
        if len(swept) == 3:
            server._RETIRED.set()
        return done

    monkeypatch.setattr(server, "sweep_boards", swept_once)

    server.board_loop()

    assert swept == [0, 1, 2]
    assert calls == [world.root, world.root, world.root]
    # No board is attended: the rounds between two sweeps refresh nothing.
    assert changed == []



def test_the_live_round_leaves_a_watched_board_to_its_watcher(
        world: World, fixes, kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    other = tmp_path / "other"
    task = world.bd.create("one task")
    world.start(task)
    monkeypatch.setattr(supervisor, "statuses", lambda project: {task: {"status": "working"}})
    _registered(world.root, other)
    assert server.sweep_boards() == [world.root, other]
    # The other's own watcher holds it now: the live round leaves it to the watcher.
    monkeypatch.setattr(live, "watch_running", lambda project: project == other)
    calls = _counted_refresh(monkeypatch)

    server.live_round()
    _done_refreshing()

    assert calls == [world.root]



def test_a_live_round_goes_on_past_a_board_it_cannot_refresh(
        world: World, fixes, kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    broken = tmp_path / "broken"
    task = world.bd.create("one task")
    world.start(task)
    monkeypatch.setattr(supervisor, "statuses", lambda project: {task: {"status": "working"}})
    _registered(world.root, broken)
    assert server.sweep_boards() == [world.root, broken]
    # One board cannot be refreshed; the other is still looked at, and this one is tried again.
    calls: list[Path] = []
    refresh = refresher.refresh

    def failing(project: Path, *, seen: bool = False) -> bool:
        calls.append(project)
        if project == broken:
            print(f"av: the board of {project} was not refreshed: OSError('bd gave no answer')", flush=True)
            return False
        return refresh(project, seen=seen)

    monkeypatch.setattr(refresher, "refresh", failing)

    server.live_round()
    _done_refreshing()

    assert sorted(calls) == sorted([world.root, broken])
    out = capsys.readouterr().out
    assert str(broken) in out and "was not refreshed" in out
    server.live_round()
    _done_refreshing()
    assert calls.count(broken) == 2



def test_attendance_is_derived_from_the_persisted_collect(
        world: World, fixes, kept, monkeypatch: pytest.MonkeyPatch):
    """A board's attendance is read from the collect its snapshot names, not from any look this
    process kept: a fresh process names the same board, and a taken-back hand-off names none once
    a refresh has read it (a refresh is what moves the snapshot a kept collect is kept against)."""
    task = world.bd.create("one task")
    world.start(task)
    assert world.bd.run(["bd", "update", task, "--set-metadata", "av_terminal=attached"]) == 0
    _registered(world.root)

    assert refresher.attended() == [world.root]

    assert world.bd.run(["bd", "update", task, "--unset-metadata", "av_terminal"]) == 0
    _registered(world.root)
    assert refresher.attended() == []



def test_attended_reads_the_kept_collect_and_says_when_the_tracker_gives_no_answer(
        world: World, fixes, kept, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture):
    """Attendance comes from the collect the snapshot file names, kept while the file says the same
    text: a round on an unmoved repo costs no tracker read. When the tracker gives no answer the
    board is skipped this round and is said in the log, as `_look` says one it could not read."""
    task = world.bd.create("one task")
    world.start(task)
    assert world.bd.run(["bd", "update", task, "--set-metadata", "av_terminal=attached"]) == 0
    _registered(world.root)
    assert refresher.attended() == [world.root]

    collects: list[Path] = []
    real_collect = inputs.collect

    def counted(project: Path, *args, **more):
        collects.append(project)
        return real_collect(project, *args, **more)

    monkeypatch.setattr(inputs, "collect", counted)
    assert refresher.attended() == [world.root]
    assert collects == []

    monkeypatch.setattr(inputs, "collect", lambda project, *args, **more: None)
    paths.snapshot_path(paths.page_path(world.root)).write_text("moved\n")
    capsys.readouterr()
    assert refresher.attended() == []
    assert "was not looked at" in capsys.readouterr().out



def test_a_watched_board_is_looked_at_after_a_restart(world: World, host, fixes, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(server, "_RETIRED", threading.Event())
    task = world.bd.create("one task")
    assert step(world.root, "start", task).done
    assert step(world.root, "terminal", task).done
    registry.save_page("b", str(paths.page_path(world.root)))
    worktree = str(world.root / ".worktrees" / task)

    def marker() -> str | None:
        return world.bd.beads[task]["metadata"].get("av_terminal")

    # `av board` is open, so the board's own watcher writes its pages. The command is pasted, and a round
    # sees the TUI at work in the worktree.
    monkeypatch.setattr(live, "watch_running", lambda project: True)
    host.users[worktree] = [("codex", 4242)]
    server.live_round()
    assert marker() == "attached"
    # The server restarts: nothing of its looks is kept, and the bead's mark still says attended, so
    # the minute round comes to this board. The TUI quits.
    host.users[worktree] = []
    assert refresher.attended() == [world.root]
    server.live_round()
    assert marker() == "attached" and host.agents == {}

    # The look reads the worktree, finds no TUI, and takes the conversation back.
    _until("the take-back continues the task's session", lambda: len(host.agents) == 1)
    assert host.agent(task)["texts"] == [takeback.TERMINAL_ENDED_TEXT]
    # The take-back forgets the hand-off after it continues the session, on its own thread.
    _until("the take-back forgets the bead's hand-off", lambda: marker() is None)
    # What it read is kept as any look's is: the minute round still comes to the board.
    assert refresher.attended() == [world.root]
    _until("the threads of the take-back end", lambda: not takeback._TAKING)
    _done_refreshing()

