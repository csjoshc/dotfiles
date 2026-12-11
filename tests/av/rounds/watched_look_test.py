"""The live round's look at an attended board whose own watcher runs: the watcher writes the pages, so the
server's refresh leaves the board to it, and the round reads the tracker itself and tells the look listeners,
so a task handed to a terminal is still watched once a round. Pure: the tracker, gh, the agents and the
processes of each worktree are in memory, and the round is called, not waited for."""

import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import pytest
from avlib import registry, server
from avlib.act import refresher, takeback
from avlib.act.landing import step
from avlib.board import live, paths
from rounds_support import World

pytestmark = pytest.mark.pure


@pytest.fixture()
def serving(monkeypatch: pytest.MonkeyPatch) -> None:
    """A _RETIRED of this test's own for the round that reads it. No look listener keeps what a look
    read any more: attendance is derived from what a refresh persists."""
    monkeypatch.setattr(server, "_RETIRED", threading.Event())


@contextmanager
def finished() -> Iterator[None]:
    """Leave once every thread started inside has ended: a take-back and the refresh it asks for run on
    threads of their own."""
    before = set(threading.enumerate())
    yield
    end = time.monotonic() + 5
    while set(threading.enumerate()) - before:
        assert time.monotonic() < end, "not within 5 s: the threads the round started end"
        time.sleep(0.005)


def test_attended_derived_from_persisted_marks(world: World, host, fixes, serving, monkeypatch: pytest.MonkeyPatch):
    """Attendance survives a restart: a fresh process keeps no look, and the bead's mark plus the
    snapshot a refresh wrote still name the board."""
    task = world.bd.create("one task")
    assert step(world.root, "start", task).done
    assert step(world.root, "terminal", task).done
    registry.save_page("b", str(paths.page_path(world.root)))
    # No look of this process is kept: the bead's mark and its run are what attendance is derived from.
    assert not hasattr(refresher, "_SEEN")

    assert refresher.attended() == [world.root]

    # The hand-off is taken back: the marks say a task with a run and neither an agent nor a hand-off.
    # A refresh reads that first: attendance comes from the collect its snapshot names.
    assert world.bd.run(["bd", "update", task, "--unset-metadata", "av_terminal"]) == 0
    live.refresh(world.root)
    assert refresher.attended() == []


def test_a_watched_board_still_has_its_hand_offs_looked_at(world: World, host, fixes, serving, monkeypatch: pytest.MonkeyPatch):
    task = world.bd.create("one task")
    assert step(world.root, "start", task).done
    # Copy attach command hands the task to a terminal: the look that press made found the board attended.
    assert step(world.root, "terminal", task).done
    registry.save_page("b", str(paths.page_path(world.root)))
    assert refresher.attended() == [world.root]
    # `av board` is open: the board's own watcher writes its pages, and the server's refresh leaves it alone.
    monkeypatch.setattr(live, "watch_running", lambda project: True)
    refreshed: list[Path] = []
    refresh = live.refresh

    def counted(project: Path, path: Path | None = None, now: datetime | None = None,
                seen: Callable[[dict], None] | None = None) -> Path | None:
        refreshed.append(project)
        return refresh(project, path, now, seen=seen)

    monkeypatch.setattr(live, "refresh", counted)
    # The command is pasted: a TUI works in the task's worktree.
    host.users[str(world.root / ".worktrees" / task)] = [("codex", 4242)]

    server.live_round()

    # The round saw the terminal, though it wrote no page: it read the tracker itself.
    assert world.bd.beads[task]["metadata"]["av_terminal"] == "attached" and refreshed == []
    # What it read is kept as any look's is, so the board stays attended for the next round.
    assert refresher.attended() == [world.root]


@pytest.mark.slow
@pytest.mark.parametrize("watched", [True, False])
def test_the_round_takes_the_conversation_back_once_the_terminal_ends(world: World, host, fixes, serving,
                                                                      monkeypatch: pytest.MonkeyPatch, watched: bool):
    task = world.bd.create("one task")
    assert step(world.root, "start", task).done
    assert step(world.root, "terminal", task).done
    registry.save_page("b", str(paths.page_path(world.root)))
    # Its own watcher keeps the board's pages, or the server's refresh does: the round looks either way.
    monkeypatch.setattr(live, "watch_running", lambda project: watched)
    worktree = str(world.root / ".worktrees" / task)
    session = world.bd.beads[task]["metadata"]["av_session"]
    # The command is pasted, and one round sees the TUI at work in the worktree.
    host.users[worktree] = [("codex", 4242)]
    server.live_round()
    assert world.bd.beads[task]["metadata"]["av_terminal"] == "attached" and host.agents == {}
    # The TUI quits: the next round finds nothing at work there.
    host.users[worktree] = []

    with finished():
        server.live_round()

    # The server continued the task's own conversation by itself, with the words the code holds.
    agent = host.agent(task)
    assert (agent["session"], agent["texts"]) == (session, [takeback.TERMINAL_ENDED_TEXT]) and agent["resumed"]
    assert "av_terminal" not in world.bd.beads[task]["metadata"]
    # The rounds after it leave the running task alone.
    with finished():
        server.live_round()
    assert host.agent(task)["texts"] == [takeback.TERMINAL_ENDED_TEXT]
