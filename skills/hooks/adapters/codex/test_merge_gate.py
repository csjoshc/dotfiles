"""The Codex adapter turns the gate's verdict into Codex's deny JSON and never fails open."""

import json
import os
import shutil
import subprocess
from pathlib import Path

ADAPTER = Path(__file__).with_name("merge-gate.py")
WRAPPER = Path(__file__).with_name("merge-gate.sh")
GATE = Path(__file__).resolve().parents[2] / "merge-gate.py"
FILTER = GATE.with_name("merge-gate-filter.sh")


def sandbox(tmp_path: Path, gate: str | None = None, gate_exists: bool = True,
            filter_exists: bool = True) -> Path:
    """A hooks/ tree shaped like ~/.skills, so the adapter resolves the gate the same way."""
    hooks = tmp_path / "hooks"
    (hooks / "adapters" / "codex").mkdir(parents=True)
    shutil.copy2(ADAPTER, hooks / "adapters" / "codex" / "merge-gate.py")
    shutil.copy2(WRAPPER, hooks / "adapters" / "codex" / "merge-gate.sh")
    if filter_exists:
        shutil.copy2(FILTER, hooks / "merge-gate-filter.sh")
    if gate_exists:
        (hooks / "merge-gate.py").write_text(gate if gate is not None else GATE.read_text())
    return hooks / "adapters" / "codex" / "merge-gate.sh"


def run(wrapper: Path, payload: dict, env: dict | None = None, timeout: int = 30):
    full = {k: v for k, v in os.environ.items() if k != "MERGE_GATE_PYTHON"} | (env or {})
    return subprocess.run(["/bin/sh", str(wrapper)], input=json.dumps(payload),
                          capture_output=True, text=True, check=False, cwd="/", env=full,
                          timeout=timeout)


def decision(proc: subprocess.CompletedProcess) -> dict:
    return json.loads(proc.stdout)["hookSpecificOutput"]


def shell_cmd(command: str) -> dict:
    return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}


# Which calls the gate blocks is skills/hooks/test_merge_gate.py's job; these stubs pin the adapter's mapping.
ALLOW = "import sys\nsys.stdin.read()\n"
DENY = "import sys\nsys.stdin.read()\nprint('BLOCKED [merge-gate]: stub reason', file=sys.stderr)\nsys.exit(2)\n"


def test_an_allowing_gate_prints_nothing(tmp_path: Path) -> None:
    proc = run(sandbox(tmp_path, gate=ALLOW), shell_cmd("gh pr view 55"))
    assert proc.returncode == 0
    assert proc.stdout == ""




















