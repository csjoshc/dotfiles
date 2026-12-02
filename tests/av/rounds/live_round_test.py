"""The server's live round: a board its last look found attended is refreshed every minute, beside
the five-minute round every board keeps. Pure: the tracker, gh and the agents are in memory, the
refreshes are threads of this process, and the two intervals and the pulls cache's clock are
replaced, so nothing sleeps a minute."""

import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from avlib import act, board, pulls, registry, server
from avlib.act import refresher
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
    refresh = board.refresh
    monkeypatch.setattr(board, "refresh",
                        lambda project, path=None, now=None, **more: refresh(project, path, now or made.bd.now, **more))
    return made


@pytest.fixture()
def kept(monkeypatch: pytest.MonkeyPatch) -> None:
    """The server's look listener keeping what each look read, over a fresh table, and a _RETIRED
    of this test's own for the loops that read it."""
    monkeypatch.setattr(refresher, "_SEEN", {})
    monkeypatch.setattr(act.hooks, "LOOKED", [refresher.looked])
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
    got = board.collect(project)
    assert got is not None
    [issue] = [i for i in got[1]["issues"] if i["id"] == bead]
    return board.task_state(issue, got[1])


def _registered(*projects: Path) -> None:
    """Give each project a written board page among av's pages, as `av board` leaves it."""
    for project in projects:
        assert board.refresh(project) == board.page_path(project)
        registry.save_page(f"b-{project.name}", str(board.page_path(project)))


def _counted_refresh(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Replace the board's refresh with one that records each project it is asked for, then runs."""
    calls: list[Path] = []
    refresh = board.refresh

    def counted(project: Path, path: Path | None = None, now: datetime | None = None,
                seen: Callable[[dict], None] | None = None) -> Path | None:
        calls.append(project)
        return refresh(project, path, now, seen=seen)

    monkeypatch.setattr(board, "refresh", counted)
    return calls


def test_a_board_is_attended_while_a_task_has_an_agent_or_a_terminal():
    run = {"branch": "task/t"}
    handed_off = {"id": "t-1", "metadata": {"av_branch": "task/t-1", "av_terminal": "wezterm"}}
    held = {"id": "t-2", "metadata": {"av_branch": "task/t-2"}}
    quiet = {"id": "t-3", "metadata": {"av_branch": "task/t-3"}}
    # A task with a run is attended while its conversation is handed to a terminal, with no agent
    # at all, or while this server holds its agent; a run with neither attends nothing.
    data = {"issues": [handed_off], "runs": {"t-1": run}, "agents": {}}
    assert board.attended(data) is True
    data = {"issues": [held], "runs": {"t-2": run}, "agents": {"t-2": {"status": "working"}}}
    assert board.attended(data) is True
    data = {"issues": [quiet], "runs": {"t-3": run}, "agents": {}}
    assert board.attended(data) is False


# def test_the_live_round_refreshes_only_attended_boards(
#         world: World, fixes, kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     other = tmp_path / "other"
#     task = world.bd.create("one task")
#     world.start(task)
#     # The server holds an agent on this board's task and none on the other's.
#     monkeypatch.setattr(acp, "statuses", lambda project: {task: {"status": "working"}} if project == world.root else {})
#     _registered(world.root, other)
#     # The first full round looks at every board and keeps what each look read.
#     assert server.sweep_boards() == [world.root, other]
#     calls = _counted_refresh(monkeypatch)
#
#     server.live_round()
#     _done_refreshing()
#
#     assert calls == [world.root]


# def test_the_round_forgets_what_it_read_of_a_board_no_longer_registered(
#         world: World, fixes, kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     gone = tmp_path / "gone"
#     task = world.bd.create("one task")
#     world.start(task)
#     monkeypatch.setattr(acp, "statuses", lambda project: {task: {"status": "working"}})
#     _registered(world.root, gone)
#     assert server.sweep_boards() == [world.root, gone]
#     assert set(refresher._SEEN) == {world.root, gone}
#     # The other's page leaves av's registry: no round looks at the board again, and what a look
#     # read of it goes with the page.
#     registry.reap(set(), set(), {"b-gone"})
#     calls = _counted_refresh(monkeypatch)
#
#     server.live_round()
#     _done_refreshing()
#
#     assert calls == [world.root]
#     assert set(refresher._SEEN) == {world.root}


# def test_a_pull_opened_during_a_turn_shows_at_the_next_live_round(
#         world: World, fixes, kept, monkeypatch: pytest.MonkeyPatch):
#     task = world.bd.create("one task")
#     world.start(task)
#     monkeypatch.setattr(acp, "statuses", lambda project: {task: {"status": "working"}})
#     _registered(world.root)
#     assert server.sweep_boards() == [world.root]
#
#     # The pull opens on the task's branch between two rounds. The answer the last look wrote is a
#     # round old almost — it was written inside it — so this round's read asks gh again, not the
#     # cache it wrote LIVE_EVERY ago.
#     world.heads[7] = f"task/{task}"
#     world.gh[7] = "open"
#     cache = board.page_path(world.root).with_name(pulls.CACHE)
#     aged = cache.stat().st_mtime - (server.LIVE_EVERY - 2)
#     os.utime(cache, (aged, aged))
#     asked: list[Path] = []
#     listed = pulls._gh
#
#     def listing(project: Path) -> str | None:
#         asked.append(project)
#         return listed(project)
#
#     monkeypatch.setattr(pulls, "_gh", listing)
#
#     server.live_round()
#     _done_refreshing()
#
#     assert asked == [world.root]
#     assert _shown(world.root, task) == "in_review"


# def test_quiet_boards_keep_the_five_minute_round(
#         world: World, fixes, kept, monkeypatch: pytest.MonkeyPatch):
#     world.bd.create("one task")
#     _registered(world.root)
#     changed: list[Path] = []
#     swept: list[int] = []
#     calls = _counted_refresh(monkeypatch)
#     monkeypatch.setattr(server, "LIVE_EVERY", 0.005)
#     monkeypatch.setattr(server, "BOARDS_EVERY", 0.02)
#     monkeypatch.setattr(refresher, "changed", changed.append)
#     sweep = server.sweep_boards
#
#     def swept_once() -> list[Path]:
#         done = sweep()
#         swept.append(len(swept))
#         if len(swept) == 3:
#             server._RETIRED.set()
#         return done
#
#     monkeypatch.setattr(server, "sweep_boards", swept_once)
#
#     server.board_loop()
#
#     assert swept == [0, 1, 2]
#     assert calls == [world.root, world.root, world.root]
#     # No board is attended: the rounds between two sweeps refresh nothing.
#     assert changed == []


# def test_the_live_round_leaves_a_watched_board_to_its_watcher(
#         world: World, fixes, kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
#     other = tmp_path / "other"
#     task = world.bd.create("one task")
#     world.start(task)
#     monkeypatch.setattr(acp, "statuses", lambda project: {task: {"status": "working"}})
#     _registered(world.root, other)
#     assert server.sweep_boards() == [world.root, other]
#     # The other's own watcher holds it now: the live round leaves it to the watcher.
#     monkeypatch.setattr(board, "watch_running", lambda project: project == other)
#     calls = _counted_refresh(monkeypatch)
#
#     server.live_round()
#     _done_refreshing()
#
#     assert calls == [world.root]


# def test_a_live_round_goes_on_past_a_board_it_cannot_refresh(
#         world: World, fixes, kept, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
#     broken = tmp_path / "broken"
#     task = world.bd.create("one task")
#     world.start(task)
#     monkeypatch.setattr(acp, "statuses", lambda project: {task: {"status": "working"}})
#     _registered(world.root, broken)
#     assert server.sweep_boards() == [world.root, broken]
#     # bd stops answering for one board; the other is still looked at, and this one is tried again.
#     answer_reads(monkeypatch, lambda project, *args: None if project == broken else world.bd.answer(project, *args))
#     calls = _counted_refresh(monkeypatch)
#
#     server.live_round()
#     _done_refreshing()
#
#     assert sorted(calls) == sorted([world.root, broken])
#     out = capsys.readouterr().out
#     assert str(broken) in out and "was not refreshed" in out
#     server.live_round()
#     _done_refreshing()
#     assert calls.count(broken) == 2


# def test_the_round_walks_a_copy_of_what_looks_kept(kept, monkeypatch: pytest.MonkeyPatch):
#     """A look on another thread adds a board's first entry while `attended_boards` walks what the
#     looks kept. The walk is of a copy: it finishes instead of ending the board loop on a
#     "dictionary changed size during iteration"."""
#     seen = refresher._SEEN
#     seen[Path("/one")] = seen[Path("/two")] = {}
#     first_look, added = threading.Event(), threading.Event()
#
#     class Slow(dict):
#         """The registered boards: each membership question waits for the other thread's add."""
#
#         def __contains__(self, project: object) -> bool:
#             first_look.set()
#             assert added.wait(2)
#             return True
#
#     monkeypatch.setattr(board, "registered", lambda: Slow())
#
#     def look_elsewhere() -> None:
#         if first_look.wait(2):
#             seen[Path("/three")] = {}  # a look's first entry for its board, as `looked` writes it
#             added.set()
#
#     thread = threading.Thread(target=look_elsewhere, daemon=True)
#     thread.start()
#     try:
#         assert refresher.attended() == []
#     finally:
#         thread.join(2)


# def test_a_watched_board_is_looked_at_after_a_restart(world: World, host, fixes, monkeypatch: pytest.MonkeyPatch):
#     # The look listeners as a serving process has them: the package's own, then the server's.
#     monkeypatch.setattr(refresher, "_SEEN", {})
#     monkeypatch.setattr(act.hooks, "LOOKED", [*act.hooks.LOOKED, refresher.looked])
#     monkeypatch.setattr(server, "_RETIRED", threading.Event())
#     task = world.bd.create("one task")
#     assert act.step(world.root, "start", task).done
#     assert act.step(world.root, "terminal", task).done
#     registry.save_page("b", str(board.page_path(world.root)))
#     worktree = str(world.root / ".worktrees" / task)
#
#     def marker() -> str | None:
#         return world.bd.beads[task]["metadata"].get("av_terminal")
#
#     # `av board` is open, so the board's own watcher writes its pages. The command is pasted, and a round
#     # sees the TUI at work in the worktree.
#     monkeypatch.setattr(board, "watch_running", lambda project: True)
#     host.users[worktree] = [("codex", 4242)]
#     server.live_round()
#     assert marker() == "attached"
#     # The server restarts: what its looks read is gone, so no minute round comes to this board. The TUI quits.
#     refresher._SEEN.clear()
#     host.users[worktree] = []
#     server.live_round()
#     assert refresher.attended() == [] and marker() == "attached" and host.agents == {}
#
#     refreshed = server.sweep_boards()
#
#     # The slow sweep left the pages to the watcher and looked all the same: the conversation is taken back.
#     _until("the take-back continues the task's session", lambda: len(host.agents) == 1)
#     assert refreshed == [] and host.agent(task)["texts"] == [act.takeback.TERMINAL_ENDED_TEXT]
#     assert marker() is None
#     # What it read is kept as any look's is: the minute round comes to the board again.
#     assert refresher.attended() == [world.root]
#     _until("the threads of the take-back end", lambda: not act.takeback._TAKING)
#     _done_refreshing()
