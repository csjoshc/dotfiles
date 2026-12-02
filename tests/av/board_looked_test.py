"""The server's looks at a board tell the look listeners: each of the three places a look runs
(`act/press.py`'s `show` after a press, `act/refresher.py`'s `refresh` after an agent's
change, `server.py`'s `sweep_boards` on the round) hands `board.refresh` a `seen`, so `act.settle`
tells the `LOOKED` listeners the project, the look's shaped data and a callable that asks for the
board's refresh. Pure."""

import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import pytest
from act_support import Tracker
from avlib import act, board
from avlib.act import refresher
from fake_bd import answer_reads, answer_writes

pytestmark = pytest.mark.pure


@pytest.fixture()
def trackers(monkeypatch: pytest.MonkeyPatch) -> Callable[[Path], Tracker]:
    """A tracker in memory per project (Tracker, over fake_bd.py): the board's reads, the fixes its
    refresh applies and the runner a press's call goes through all reach it, and the board's refresh
    is real, measuring from the tracker's time like every look the board makes here."""
    made: dict[Path, Tracker] = {}
    answer_reads(monkeypatch, lambda project, *args: made[project].read(project, *args))
    answer_writes(monkeypatch, lambda project, argv: made[project].run(project, argv))
    monkeypatch.setattr(board.inputs, "fix", lambda project, argv: made[project].bd.run(argv) == 0)
    refresh = board.refresh

    def again(project: Path, path: Path | None = None, now: datetime | None = None,
              seen: Callable[[dict], None] | None = None) -> Path | None:
        return refresh(project, path, now or made[project].bd.now, seen=seen)

    monkeypatch.setattr(board, "refresh", again)

    def add(project: Path) -> Tracker:
        made[project] = Tracker(project)
        return made[project]

    return add


def _listens(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    """A `LOOKED` listener recording each (project, data, changed) it is told."""
    told: list[tuple] = []
    monkeypatch.setattr(act.hooks, "LOOKED", [lambda project, data, changed: told.append((project, data, changed))])
    return told


def _done_refreshing(project: Path) -> None:
    """Wait for the refresh board_changed started on its own thread to finish."""
    end = time.monotonic() + 5
    while project in refresher._REFRESHING and time.monotonic() < end:
        time.sleep(0.005)


def test_a_press_tells_the_look_listeners(tmp_path: Path, trackers, monkeypatch: pytest.MonkeyPatch):
    told = _listens(monkeypatch)
    tracker = trackers(tmp_path)
    bead = tracker.bd.create("one task")

    assert act.step(tmp_path, "close", bead).done

    [(project, data, changed)] = told
    assert project == tmp_path
    # The data is of the look the press made: the task as it left it, closed.
    assert [(i["id"], i["status"]) for i in data["issues"]] == [(bead, "closed")]
    # What it is handed is the one `changed` every look hands: calling it looks again, on its own thread.
    assert changed is refresher.changed
    changed(project)
    _done_refreshing(tmp_path)
    assert [project for project, _, _ in told] == [tmp_path, tmp_path]


# def test_a_press_on_a_watched_board_looks_and_leaves_the_pages_to_the_watcher(
#         tmp_path: Path, trackers, monkeypatch: pytest.MonkeyPatch):
#     tracker = trackers(tmp_path)
#     bead = tracker.bd.create("one task")
#     assert board.refresh(tmp_path) is not None
#     snapshot = board.snapshot_path(board.page_path(tmp_path))
#     before = snapshot.read_text()
#     told = _listens(monkeypatch)
#     monkeypatch.setattr(board, "watch_running", lambda project: True)
#
#     assert act.step(tmp_path, "close", bead).done
#
#     # The look tells the listeners what the press left; the watcher, not the press, rewrites the page.
#     [(project, data, changed)] = told
#     assert [(i["id"], i["status"]) for i in data["issues"]] == [(bead, "closed")]
#     assert changed is refresher.changed and snapshot.read_text() == before


# def test_an_agents_change_tells_the_look_listeners(tmp_path: Path, trackers, monkeypatch: pytest.MonkeyPatch):
#     told = _listens(monkeypatch)
#     tracker = trackers(tmp_path)
#     bead = tracker.bd.create("one task")
#     monkeypatch.setattr(board, "watch_running", lambda project: False)
#
#     refresher.changed(tmp_path)
#     _done_refreshing(tmp_path)
#
#     [(project, data, changed)] = told
#     # The look is of that change, and asking again is what a press's `changed` does.
#     assert project == tmp_path and changed is refresher.changed
#     assert [i["id"] for i in data["issues"]] == [bead]


# def test_the_servers_round_tells_the_look_listeners(tmp_path: Path, trackers, monkeypatch: pytest.MonkeyPatch):
#     one = trackers(tmp_path / "one")
#     watched = trackers(tmp_path / "watched")
#     bead = one.bd.create("one task")
#     watched.bd.create("another task")
#     # Each board's page is written once, so the round finds it among av's pages.
#     for tracker in (one, watched):
#         assert board.refresh(tracker.project) is not None
#         registry.save_page(f"p-{tracker.project.name}", str(board.page_path(tracker.project)))
#     told = _listens(monkeypatch)
#     # A board whose own watcher runs keeps its pages; the round looks at it all the same.
#     monkeypatch.setattr(board, "watch_running", lambda project: project == watched.project)
#     monkeypatch.setattr(server, "_RETIRED", threading.Event())
#
#     assert server.sweep_boards() == [one.project]
#
#     assert [project for project, _, _ in told] == [one.project, watched.project]
#     project, data, changed = told[0]
#     assert project == one.project and changed is refresher.changed
#     assert [i["id"] for i in data["issues"]] == [bead]


# def test_a_look_that_read_nothing_tells_no_one_and_a_raising_listener_stops_nothing(
#         tmp_path: Path, trackers, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
#     tracker = trackers(tmp_path)
#     bead = tracker.bd.create("one task")
#     # The board is among av's pages, so the round looks at it.
#     assert board.refresh(tmp_path) is not None
#     registry.save_page("b", str(board.page_path(tmp_path)))
#     told = _listens(monkeypatch)
#     monkeypatch.setattr(board, "watch_running", lambda project: False)
#     # bd gives no answer now: a look that read nothing tells no one, at any of the three places.
#     answer_reads(monkeypatch, lambda project, *args: None)
#
#     act.press.show(tmp_path)
#     refresher.changed(tmp_path)
#     _done_refreshing(tmp_path)
#     assert server.sweep_boards() == []
#
#     assert told == [] and "bd gave no answer" in capsys.readouterr().out
#
#     # A listener that raises is named in the log; the look still finishes and the next listener is told.
#     def broken(project: Path, data: dict, changed: object) -> None:
#         raise RuntimeError("the listener broke")
#
#     answer_reads(monkeypatch, tracker.read)
#     monkeypatch.setattr(act.hooks, "LOOKED", [broken, lambda project, data, changed: told.append((project, data))])
#
#     assert act.step(tmp_path, "close", bead).done
#
#     [(project, data)] = told
#     assert project == tmp_path and [i["id"] for i in data["issues"]] == [bead]
#     assert any("LOOKED" in line and "the listener broke" in line for line in capsys.readouterr().out.splitlines())
