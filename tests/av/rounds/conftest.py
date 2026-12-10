"""The fixtures the rounds tests share: the board over a tracker, pulls and agents in memory (world), the board's
own fixes run on that tracker (fixes), and runs and acp in memory (host). The class World is in rounds_support.py,
which the tests name too; Host is in tests/av/act_support.py."""

from pathlib import Path

import pytest
from avlib import pulls
from avlib.board import inputs, live
from fake_bd import answer_reads, answer_writes
from rounds_support import World


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> World:
    made = World(tmp_path)
    # Looked at through the functions the board itself calls: tracker.read for the tracker, _gh for the pulls.
    answer_reads(monkeypatch, lambda project, *args: made.bd.answer(project, *args))
    monkeypatch.setattr(pulls, "_gh", lambda project: made.listed(project))
    monkeypatch.setattr(pulls, "KEEP", 0.0)  # a walk changes the pulls between two looks
    # A press refreshes the board (act/press.py): that refresh measures from the tracker's time, like every look here.
    refresh = live.refresh
    monkeypatch.setattr(live, "refresh", lambda project, path=None, now=None, **more: refresh(project, path, now or made.bd.now, **more))
    return made


@pytest.fixture()
def fixes(world: World, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The board's own fixes run on the world's tracker; every call that reached it, in order."""
    calls: list[list[str]] = []

    def fix(_project: Path, argv: list[str]) -> bool:
        calls.append(argv)
        return world.bd.run(argv) == 0

    monkeypatch.setattr(inputs, "fix", fix)
    return calls


@pytest.fixture()
def host(world: World, monkeypatch: pytest.MonkeyPatch):
    from act_support import Host

    made = Host(world.bd, world.root)
    made.install(monkeypatch)
    # contract: av/avlib/tracker.py, run(project, argv) -> (exit status, what bd printed).
    answer_writes(monkeypatch, lambda project, argv: (world.bd.run(argv), ""))
    return made
