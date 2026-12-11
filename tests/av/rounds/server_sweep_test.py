"""The server's own sweep: refreshing the boards no one has open, on a timer, and naming a board
that cannot be refreshed without stopping the sweep."""

from datetime import datetime
from pathlib import Path

import pytest
from avlib.board import live, paths
from rounds_support import World

pytestmark = pytest.mark.pure


def test_the_server_refreshes_a_board_no_one_has_open(world: World, fixes, monkeypatch: pytest.MonkeyPatch):
    from avlib import registry, server

    task = world.bd.create("one task", external_ref="gh-7")
    world.gh[7] = "open"
    # `av board`, once: the board's page is among av's pages from then on.
    assert live.refresh(world.root) == paths.page_path(world.root) and fixes == []
    registry.save_page("b", str(paths.page_path(world.root)))
    # The pull merges on GitHub: nothing on this machine hears of it, and no one runs `av board`.
    world.gh[7] = "merged"
    assert server.sweep_boards() == [world.root]
    assert fixes == [["bd", "close", task, "--reason", "PR #7 merged"]]
    assert world.state(task) == "done"
    # A board whose own watcher runs is left to it: that one looks every two seconds.
    world.bd.run(f"bd reopen {task}")
    monkeypatch.setattr(live, "watch_running", lambda top: True)
    assert server.sweep_boards() == [] and world.bd.beads[task]["status"] == "open"


def test_a_board_that_cannot_be_refreshed_does_not_stop_the_servers_sweep(world: World, fixes, monkeypatch: pytest.MonkeyPatch, capsys):
    from avlib import registry, server

    broken = world.root / "broken"
    for project in (broken, world.root):
        paths.page_path(project).parent.mkdir(parents=True)
        paths.page_path(project).write_text("<p>board</p>")
        registry.save_page(project.name, str(paths.page_path(project)))
    task = world.bd.create("one task", external_ref="gh-7")
    world.gh[7] = "merged"
    refresh = live.refresh

    def failing(project: Path, path: Path | None = None, now: datetime | None = None, seen=None) -> Path | None:
        if project == broken:
            raise OSError("its tracker is on a disk that went away")
        return refresh(project, path, now)

    monkeypatch.setattr(live, "refresh", failing)
    assert server.sweep_boards() == [world.root] and world.bd.beads[task]["status"] == "closed"
    said = capsys.readouterr().out
    assert str(broken) in said and "went away" in said
    # A tracker that gives no answer (bd missing, or out of time) is said too.
    monkeypatch.setattr(live, "refresh", lambda project, path=None, now=None, seen=None: None)
    assert server.sweep_boards() == []
    assert capsys.readouterr().out.count("bd gave no answer") == 2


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
    # serve() makes this process the agents' host (supervisor.host); a later test's process is not.
    from avlib.acp import supervisor

    monkeypatch.setattr(supervisor, "_HOST", supervisor._HOST)
    server.serve()
    assert started.wait(2)
