"""avlib.tracker is the one place av starts bd: its reads answer what bd printed, or None for any
answer that is not one, and every module's bd call reaches the one binding a test replaces."""

import subprocess
from pathlib import Path

import pytest
from avlib import core, runs, tracker
from avlib.board import inputs

pytestmark = pytest.mark.pure


def test_a_read_is_what_bd_printed_or_none(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    answers = {"export": (0, "row\n"), "ready": (1, "Error: no tracker"), "history": None}
    asked = []

    def run(argv: list[str], timeout: float, cwd: Path | None = None) -> tuple[int, str]:
        asked.append((argv, timeout, cwd))
        answer = answers[argv[1]]
        if answer is None:
            raise subprocess.TimeoutExpired(argv, timeout)
        return answer

    monkeypatch.setattr(core, "run", run)
    assert tracker.export(tmp_path) == "row\n"
    assert tracker.ready(tmp_path) is None
    assert tracker.history(tmp_path, "p-1") is None
    assert asked == [(["bd", "export"], tracker.TIMEOUT, tmp_path), (["bd", "ready", "--json"], tracker.TIMEOUT, tmp_path),
                     (["bd", "history", "p-1", "--json"], tracker.TIMEOUT, tmp_path)]
    monkeypatch.setattr(core, "run", lambda *args, **kwargs: (_ for _ in ()).throw(FileNotFoundError(2, "No such file", "bd")))
    assert tracker.export(tmp_path) is None


def test_every_bd_call_goes_through_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen: list[list[str]] = []

    def run(project: Path, argv: list[str]) -> tuple[int, str]:
        seen.append(argv)
        return 0, "[]" if argv[1] == "ready" else ""

    monkeypatch.setattr(tracker, "run", run)
    inputs.collect(tmp_path)
    assert inputs.fix(tmp_path, ["bd", "close", "p-1", "--reason", "x"])
    assert runs.touch(tmp_path, "p-1", "2026-11-18T10:00:00Z") is None
    assert [argv[:2] for argv in seen] == [["bd", "export"], ["bd", "ready"], ["bd", "close"], ["bd", "update"]]

