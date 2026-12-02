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




