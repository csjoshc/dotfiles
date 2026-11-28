"""`av board`: the boards av knows and the hub's file (`board/repos.py`). Pure."""

from pathlib import Path

import pytest
from avlib import board

pytestmark = pytest.mark.pure


def test_the_hub_keeps_the_one_page_opening_gave_it(tmp_path: Path):
    """The registry row the hub was opened under is its page, as a board's is: `_kept_page` answers
    it for the hub's file, so the address a link or a redirect carries never changes."""
    from avlib import registry

    assert board.hub_page() is None
    board.hub_path().parent.mkdir(parents=True)
    board.hub_path().write_text("<p>Boards</p>")
    registry.save_page("doc", str(tmp_path / "notes.html"))
    registry.save_page("app", "app:http://localhost:5173 " + str(tmp_path))
    # No row of the hub's file yet.
    assert board.hub_page() is None
    registry.save_page("hub", str(board.hub_path()))
    assert board.hub_page() == "hub"
    # A stale row of a hub file that is gone is no page.
    board.hub_path().unlink()
    assert board.hub_page() is None


def test_registered_boards_are_read_from_the_page_registry(tmp_path: Path, monkeypatch):
    from avlib import registry

    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
    north, south, gone = (tmp_path / name for name in ("north", "south", "gone"))
    for project in (north, south):
        board.page_path(project).parent.mkdir(parents=True)
        board.page_path(project).write_text("<p>board</p>")
    (tmp_path / "notes.html").write_text("<p>notes</p>")
    registry.save_page("old", str(board.page_path(north)))
    registry.save_page("doc", str(tmp_path / "notes.html"))
    registry.save_page("app", "app:http://localhost:5173 " + str(north))
    registry.save_page("lost", str(board.page_path(gone)))
    registry.save_page("south", str(board.page_path(south)))
    registry.save_page("new", str(board.page_path(north)))
    # One per repo whose page file is there, by the page it was last opened under.
    assert board.registered() == {north: "new", south: "south"}
