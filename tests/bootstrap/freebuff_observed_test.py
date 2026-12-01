"""bin/freebuff-observed runs Freebuff in a memory-capped scope and logs its start and exit."""

import os
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "bin/freebuff-observed"


def stub(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/bash\n{body}\n")
    path.chmod(0o755)


def test_logs_start_and_exit_and_passes_the_status_through(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "logger.txt"
    scope_args = tmp_path / "systemd-run.txt"
    freebuff_args = tmp_path / "freebuff.txt"
    stub(bin_dir / "logger", f'printf "%s\\n" "$*" >> "{log}"')
    # Records its own arguments, then runs what follows `--`, as systemd-run --scope does.
    stub(bin_dir / "systemd-run",
         f'printf "%s\\n" "$@" > "{scope_args}"\n'
         'while [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"')
    stub(bin_dir / "freebuff", f'printf "%s\\n" "$@" > "{freebuff_args}"\nexit 7')
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"}

    run = subprocess.run([str(SCRIPT), "--secret-arg", "two words"], env=env,
                         capture_output=True, text=True, timeout=30)

    assert run.returncode == 7, run.stderr
    assert freebuff_args.read_text().splitlines() == ["--secret-arg", "two words"]
    assert "-p\nMemoryMax=512M" in scope_args.read_text()
    lines = log.read_text().splitlines()
    assert len(lines) == 2, lines
    start = re.fullmatch(r"-t freebuff-launch -- start scope=freebuff-(\d+)\.scope launcher_pid=(\d+)", lines[0])
    assert start and start[1] == start[2], lines[0]
    assert lines[1] == f"-t freebuff-launch -- exit scope=freebuff-{start[1]}.scope status=7"
    assert "secret" not in log.read_text()
