"""The joined board's data (`routes/joined.py`, `routes/board_repos.py`), read in-process. Pure."""

from pathlib import Path

import pytest
from avlib import board
from avlib.routes import joined

pytestmark = pytest.mark.pure


def test_a_tracker_that_answers_garbage_marks_its_repo_unavailable_and_keeps_the_others(tmp_path: Path, monkeypatch):
    north, south = tmp_path / "north", tmp_path / "south"
    monkeypatch.setattr(board, "registered", lambda: {north: "n1", south: "s1"})

    def collect(project):
        if project == north:
            raise ValueError("Expecting value: line 1 column 1 (char 0)")
        return "raw", {"issues": [{"id": "s-1", "title": "south task"}]}

    monkeypatch.setattr(board, "collect", collect)
    got = joined.snapshot()
    assert got["repos"] == [{"key": "n1", "name": "north", "available": False},
                            {"key": "s1", "name": "south", "available": True}]
    assert [task["title"] for task in got["tasks"]] == ["south task"]
