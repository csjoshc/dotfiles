"""The template's merge-queue shell fragment plans a batch and never merges it."""

import subprocess
from pathlib import Path

SHELL = Path(__file__).resolve().parents[1] / "shell" / "merge-queue.zsh"


def test_the_helper_forwards_to_the_planner_and_keeps_its_exit(tmp_path):
    log = tmp_path / "dt.log"
    binaries = tmp_path / "bin"
    binaries.mkdir()
    fake = binaries / "dt"
    fake.write_text(f'#!/bin/sh\necho "$*" >> "{log}"\nexit 7\n')
    fake.chmod(0o755)

    done = subprocess.run(  # boundary reason: the helper under test is zsh, so a zsh process proves it
        ["/bin/zsh", "-df", "-c", f'source "{SHELL}"; merge-queue --include 3,4; echo "rc=$?"'],
        env={"PATH": f"{binaries}:/usr/bin:/bin", "HOME": str(tmp_path)},
        capture_output=True, text=True, timeout=15,
    )

    assert log.read_text().strip() == "merge-queue plan --include 3,4"
    assert "rc=7" in done.stdout
    # The fragment gives the owner the merge commands; it must never run one itself.
    assert "pr merge" not in SHELL.read_text()
