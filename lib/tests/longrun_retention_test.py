import os

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one
import runpy
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "lib/tools/longrun_retention.py"  # link-ok: base package owns the repository tooling


def test_report_only_lists_old_finished_unpinned_bundles(tmp_path: Path) -> None:
    old = time.time() - 31 * 86400
    for name in ("old", "active", "pinned", "recent", "unrelated"):
        log = tmp_path / f"{name}.log"
        log.write_text("ordinary log\n" if name == "unrelated" else "state=abc\nlongrun: job\n")
        log.with_suffix(".log.pid").write_text("100 1 job\n")
        if name != "active":
            exit_file = log.with_suffix(".log.exit")
            exit_file.write_text("0\n")
            if name != "recent":
                os.utime(exit_file, (old, old))
    (tmp_path / "pinned.log.keep").touch()
    before = sorted(tmp_path.iterdir())

    report = subprocess.run(
        [sys.executable, str(SCRIPT), "--dir", str(tmp_path)],
        check=True, capture_output=True, text=True,
    )

    assert report.stdout.splitlines() == [str(tmp_path / "old.log")]
    assert sorted(tmp_path.iterdir()) == before


def test_repo_scans_default_log_dirs_in_linked_worktrees(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    linked = tmp_path / "linked worktree"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
         "-c", "commit.gpgsign=false", "commit", "-qm", "Start", "--allow-empty"],
        check=True,
    )
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(linked)], check=True)
    logs = linked / ".agent-local" / "logs"
    logs.mkdir(parents=True)
    log = logs / "build.log"
    log.write_text("state=abc\nlongrun: job\n")
    log.with_suffix(".log.pid").touch()
    result = log.with_suffix(".log.exit")
    result.write_text("1\n")
    old = time.time() - 31 * 86400
    os.utime(result, (old, old))

    report = subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", str(repo)],
        check=True, capture_output=True, text=True,
    )

    assert report.stdout.splitlines() == [str(log.resolve())]

    moved = linked.rename(tmp_path / "moved outside Git")
    subprocess.run(["git", "init", "-q", str(linked)], check=True)
    new_logs = linked / ".agent-local" / "logs"
    new_logs.mkdir(parents=True)
    for path in (moved / ".agent-local" / "logs").iterdir():
        shutil.copy2(path, new_logs / path.name)
    report = subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", str(repo)],
        check=True, capture_output=True, text=True,
    )
    assert report.stdout == ""

    other = tmp_path / "another linked worktree"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", "--detach", str(other)], check=True)
    (linked / ".git").rename(tmp_path / "foreign Git metadata")
    shutil.copy2(other / ".git", linked / ".git")
    report = subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", str(repo)],
        check=True, capture_output=True, text=True,
    )
    assert report.stdout == ""


def test_unreadable_bundle_does_not_hide_later_candidates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    old = time.time() - 31 * 86400
    for name in ("a-unreadable", "b-readable"):
        log = tmp_path / f"{name}.log"
        log.write_text("state=abc\nlongrun: job\n")
        log.with_suffix(".log.pid").touch()
        result = log.with_suffix(".log.exit")
        result.write_text("0\n")
        os.utime(result, (old, old))

    original_open = Path.open

    def open_log(path: Path, *args: Any, **kwargs: Any) -> Any:
        if path.name == "a-unreadable.log.exit":
            raise PermissionError("unreadable sidecar")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_log)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--dir", str(tmp_path)])
    runpy.run_path(str(SCRIPT), run_name="__main__")

    output = capsys.readouterr()
    assert output.out.splitlines() == [str(tmp_path / "b-readable.log")]
    assert "a-unreadable.log" in output.err
