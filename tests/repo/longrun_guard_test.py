"""longrun.sh's cost guard: a strict start needs the owner's DT_FULL_SUITE_OK=1 token, refuses without it,
and appends every attempt to .agent-local/logs/cost-guard.log (the run.sh half is in runner_test.py)."""

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def longrun(tmp_path: Path, *args: str, token: str | None = None) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if k != "DT_FULL_SUITE_OK"}
    if token is not None:
        env["DT_FULL_SUITE_OK"] = token
    env["XDG_STATE_HOME"] = str(tmp_path / "state")
    # Rig the load source low: the guard reads the host load, and a parallel suite run trips it.
    env.setdefault("LONG_RUNNING_LOADAVG", "0.01")
    return subprocess.run(["/bin/bash", str(ROOT / "lib/tools/longrun.sh"), *args], env=env, cwd=tmp_path,
                          capture_output=True, text=True, timeout=30, check=False)


def test_longrun_strict_start_refuses_without_the_owner_token(tmp_path):
    for guarded in (("strict", "--", "true"), ("strict", "--serial", "strict", "--", "true")):
        logs = tmp_path / f"logs-{len(guarded)}"
        result = longrun(tmp_path, "start", guarded[0], "--dir", str(logs), *guarded[1:])
        assert result.returncode == 2, result.stdout + result.stderr
        assert "refused: a strict suite run needs the owner's token DT_FULL_SUITE_OK=1" in result.stderr, result.stderr
        assert "AGENTS.md" in result.stderr, result.stderr
        assert not list(logs.glob("strict-*.log")), "a refused start created a job log"
        audit = (logs / "cost-guard.log").read_text().splitlines()
        assert len(audit) == 1 and "result=refused token=unset" in audit[0], audit


def test_longrun_strict_start_with_the_token_audits_and_runs(tmp_path):
    logs = tmp_path / "logs"
    # No --serial: the strict queue's lock is the machine's real one, and this only proves the start.
    result = longrun(tmp_path, "start", "strict", "--dir", str(logs), "--", "sh", "-c", "exit 0", token="1")
    assert result.returncode == 0, result.stderr
    assert "longrun: started strict" in result.stdout, result.stdout
    assert "result=accepted token=1" in (logs / "cost-guard.log").read_text()
