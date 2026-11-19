import os
import subprocess
import sys
import time
from pathlib import Path

SCRIPT = Path(__file__).with_name("longrun_retention.py")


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
