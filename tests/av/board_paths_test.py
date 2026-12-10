"""`av board`: where a board's files and the hub live (`board/paths.py`). Pure."""

from pathlib import Path

import pytest
from avlib.board import paths

pytestmark = pytest.mark.pure


def test_snapshot_path_lives_next_to_the_page(tmp_path: Path):
    snap = paths.page_path(tmp_path)
    assert snap.name == "index.html" and paths.snapshot_path(snap).name == "snapshot.txt"


@pytest.mark.slow
def test_the_hub_is_no_board_page_and_has_a_directory_of_its_own(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
    path = paths.hub_path()
    assert not paths.is_page(path)
    # The content port serves a page's whole directory: the hub's holds no state file of av's.
    assert path.parent != tmp_path / "state" and path.is_relative_to(tmp_path / "state")
