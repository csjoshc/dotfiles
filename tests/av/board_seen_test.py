"""`board.refresh`'s `seen` (`board/live.py`): the shaped data of each look that read the tracker, handed over
last. Pure."""

import json
from pathlib import Path

import pytest
from avlib import board
from board_support import _answers, _issue

pytestmark = pytest.mark.pure


def test_seen_gets_the_data_of_every_look_that_read_the_tracker(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    seen: list[dict] = []

    page = board.refresh(tmp_path, seen=seen.append)

    assert page is not None and [[i["title"] for i in data["issues"]] for data in seen] == [["first name"]]
    # The snapshot did not move, so no page is written: the look is handed over all the same.
    written = page.stat().st_mtime_ns
    assert board.refresh(tmp_path, seen=seen.append) == page and page.stat().st_mtime_ns == written
    assert [[i["id"] for i in data["issues"]] for data in seen] == [["p-1"], ["p-1"]]
    # bd gives no answer: nothing was looked at.
    monkeypatch.setattr(board.inputs, "_bd", lambda project, *args: None if args[0] == "export" else answers[args[0]])
    assert board.refresh(tmp_path, seen=seen.append) is None and len(seen) == 2


def test_seen_runs_after_the_page_is_written(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = board.page_path(tmp_path)
    read: list[tuple[str, str]] = []  # the page and the snapshot, as each look's `seen` found them

    def seen(data: dict) -> None:
        read.append((page.read_text(), board.snapshot_path(page).read_text()))

    assert board.refresh(tmp_path, seen=seen) == page
    answers["export"] = json.dumps(_issue("p-1", title="second name"))
    assert board.refresh(tmp_path, seen=seen) == page

    assert "first name" in read[0][0] and "second name" in read[1][0] and "first name" not in read[1][0]
    assert read[1][1].startswith(answers["export"]) and read[1][1] == board.snapshot_path(page).read_text()

    # A `seen` that refreshes the board again is not written over by the look that called it.
    def moves_on(data: dict) -> None:
        answers["export"] = json.dumps(_issue("p-1", title="fourth name"))
        board.refresh(tmp_path)

    answers["export"] = json.dumps(_issue("p-1", title="third name"))
    assert board.refresh(tmp_path, seen=moves_on) == page
    assert "fourth name" in page.read_text() and board.snapshot_path(page).read_text().startswith(answers["export"])
