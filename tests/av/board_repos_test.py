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


# def test_registered_boards_are_read_from_the_page_registry(tmp_path: Path, monkeypatch):
#     from avlib import registry
#
#     monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
#     north, south, gone = (tmp_path / name for name in ("north", "south", "gone"))
#     for project in (north, south):
#         board.page_path(project).parent.mkdir(parents=True)
#         board.page_path(project).write_text("<p>board</p>")
#     (tmp_path / "notes.html").write_text("<p>notes</p>")
#     registry.save_page("old", str(board.page_path(north)))
#     registry.save_page("doc", str(tmp_path / "notes.html"))
#     registry.save_page("app", "app:http://localhost:5173 " + str(north))
#     registry.save_page("lost", str(board.page_path(gone)))
#     registry.save_page("south", str(board.page_path(south)))
#     registry.save_page("new", str(board.page_path(north)))
#     # One per repo whose page file is there, by the page it was last opened under.
#     assert board.registered() == {north: "new", south: "south"}


# def test_a_board_whose_file_went_is_dropped_with_no_registry_change(tmp_path: Path, monkeypatch):
#     from avlib import registry
#
#     monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
#     project = tmp_path / "north"
#     board.page_path(project).parent.mkdir(parents=True)
#     board.page_path(project).write_text("<p>board</p>")
#     registry.save_page("north", str(board.page_path(project)))
#     assert board.registered() == {project: "north"} and board.repos.key_of(project) == "north"
#     board.page_path(project).unlink()
#     assert board.registered() == {} and board.repos.key_of(project) is None


# def test_the_registry_is_read_again_only_once_it_moved(tmp_path: Path, monkeypatch):
#     """Every streamed agent chunk asks for both: while pages.json has not moved, neither parses it."""
#     from avlib import registry
#
#     monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
#     project = tmp_path / "north"
#     board.page_path(project).parent.mkdir(parents=True)
#     board.page_path(project).write_text("<p>board</p>")
#     board.write_hub()
#     registry.save_page("north", str(board.page_path(project)))
#     registry.save_page("hub", str(board.hub_path()))
#     reads = []
#     load = registry.load_pages
#
#     def counted() -> dict[str, str]:
#         reads.append(1)
#         return load()
#
#     monkeypatch.setattr(registry, "load_pages", counted)
#     for _ in range(3):
#         assert board.registered() == {project: "north"} and board.hub_page() == "hub"
#         assert board.repos.key_of(project) == "north"
#     assert len(reads) == 1
#     registry.save_page("again", str(board.hub_path()))  # which reads it once itself
#     assert board.registered() == {project: "north"} and board.hub_page() == "again"
#     assert len(reads) == 3
