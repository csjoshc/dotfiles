"""The board writes no HTML: a refresh keeps the snapshot and a one-line record of the repo's page,
and the hub's file is the same record. The client draws the board from `board.json`. Pure."""

import json
from pathlib import Path

import pytest
from avlib import registry
from avlib.board import live, paths, repos
from board_support import _answers, _issue

pytestmark = pytest.mark.pure


def test_refresh_writes_no_html(tmp_path: Path, monkeypatch):
    answers = _answers(monkeypatch, _issue("p-1", title="first name"))
    page = live.refresh(tmp_path)
    assert page is not None
    # What an older refresh left beside the page: a ticket's page and a month's.
    (page.parent / "spec-x.html").write_text("<html>")
    (page.parent / "done-2026-11.html").write_text("<html>")
    answers["export"] = json.dumps(_issue("p-1", title="second name"))
    assert live.refresh(tmp_path) == page
    assert sorted(p.name for p in page.parent.iterdir()) == ["index.html", "snapshot.txt"]
    assert "second name" in paths.snapshot_path(page).read_text()
    record = page.read_text()
    assert "<" not in record and record.count("\n") == 1 and "one board" in record


def test_an_old_html_page_becomes_the_record_with_no_change_in_the_tracker(tmp_path: Path, monkeypatch):
    _answers(monkeypatch, _issue("p-1"))
    page = live.refresh(tmp_path)
    assert page is not None
    page.write_text("<!doctype html><html>the old board</html>")
    live.refresh(tmp_path)
    assert "<" not in page.read_text()



def test_the_hubs_file_is_the_same_record(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("AV_STATE", str(tmp_path / "state"))
    monkeypatch.setattr(registry, "load_pages", lambda: {})
    _answers(monkeypatch, _issue("p-1"))
    page = live.refresh(tmp_path)
    assert page is not None
    assert repos.write_hub().read_text() == page.read_text()

