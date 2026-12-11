"""What the lifecycle tests share: the board as its client gets it (`snapshot`), a refresh of it at the
tracker's time (`refreshed`), and the findings and state a snapshot shows. No test lives here."""

from avlib import views
from avlib.board import live
from rounds_support import World


def snapshot(data: dict) -> dict:
    """The board as its client gets it (`views.snapshot`), of one repo keyed `r`."""
    return views.snapshot([("r", "proj", data)])


def refreshed(world: World) -> dict:
    """The board a refresh at the tracker's time leaves: of the tracker as its fixes left it."""
    seen: list[dict] = []
    path = live.refresh(world.root, world.root / "board" / "index.html", world.bd.now, seen=seen.append)
    assert path is not None
    return snapshot(seen[0])


def attention(snap: dict) -> list[dict]:
    """The findings the board's attention panel lists."""
    return snap["repos"][0]["findings"]


def task_in(snap: dict, bead: str) -> dict:
    [task] = [t for t in snap["tasks"] if t["id"] == bead]
    return task


def shown(snap: dict, bead: str) -> str:
    """The state the board gives a task."""
    return task_in(snap, bead)["state"]


def thread(world: World) -> dict[str, str]:
    """One thread of work: a parent, a task, and a task that waits on the first and tracks pull 7."""
    names = world.bd.scaffold()
    world.bd.beads[names["b"]]["external_ref"] = "gh-7"
    world.gh[7] = "open"
    return names
