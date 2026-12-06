"""dt_record, the last step of a full bootstrap: skipped under dt up and --dry-run, and never fatal.

A fake repo holds lib/shell/common.sh and a stub installed dt at ~/.local/bin/dt that logs its argv,  # link-ok: base package owns the shared shell library
so no real dt runs; dt_record finds it on the ~/.local/bin prefix it puts first on PATH.
"""
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SYSTEM_PATH = "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def call(tmp_path: Path, dry: int, stub_exit: int = 0, **env: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    common, dt = tmp_path / "lib/shell/common.sh", tmp_path / ".local/bin/dt"
    for path in (common, dt):
        path.parent.mkdir(parents=True)
    common.write_text((REPO / "lib/shell/common.sh").read_text())
    log = tmp_path / "argv.log"
    dt.write_text(f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{log}'\nexit {stub_exit}\n")
    dt.chmod(0o755)
    script = f'set -euo pipefail; REPO={tmp_path}; DRY={dry}; STAMP=x; . "$REPO/lib/shell/common.sh"; dt_record; echo end'
    result = subprocess.run(["bash", "-c", script], env={"PATH": SYSTEM_PATH, "HOME": str(tmp_path), **env},
                            capture_output=True, text=True, timeout=30)
    return result, log


def test_records_on_a_full_run(tmp_path):
    result, log = call(tmp_path, dry=0)
    assert result.returncode == 0, result.stderr
    assert log.read_text() == "up --record\n"


@pytest.mark.slow
def test_skipped_as_a_dt_up_apply_step_and_on_dry_run(tmp_path):
    result, log = call(tmp_path / "parent", dry=0, DT_PARENT="1")
    assert result.stdout == "end\n" and not log.exists()
    result, log = call(tmp_path / "dry", dry=1)
    assert "[dry-run] dt up --record" in result.stdout and not log.exists()


@pytest.mark.slow
def test_a_failed_record_warns_and_the_run_goes_on(tmp_path):
    result, log = call(tmp_path, dry=0, stub_exit=1)
    assert result.returncode == 0, result.stderr
    assert "WARN     dt up --record failed" in result.stdout and result.stdout.endswith("end\n")
