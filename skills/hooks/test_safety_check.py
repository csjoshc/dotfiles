"""safety-check.sh warns a session whose cc-safety-net cannot run or does not block. It never blocks."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

CHECK = Path(__file__).parent / "safety-check.sh"
REAL = shutil.which("cc-safety-net", path=f"{Path.home() / '.local/bin'}{os.pathsep}{os.environ['PATH']}")
# What the installed guard answers for a command it blocks, per integration flag.
BLOCKS = {
    "--coding-cli": '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny"}}',
    "--devin": '{"decision":"block","reason":"BLOCKED by CC Safety Net"}',
}


def guard(tmp_path: Path, body: str) -> Path:
    """A stand-in cc-safety-net that records its arguments and payload, then runs `body`."""
    path = tmp_path / "bin dir" / "cc-safety-net"  # a space: the registered command quotes its words
    path.parent.mkdir()
    path.write_text(f'#!/bin/sh\necho "$*" > "{tmp_path}/args"\ncat > "{tmp_path}/payload"\n{body}\n')
    path.chmod(0o755)
    return path


def check(binary: Path | str, flag: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["/bin/sh", str(CHECK), str(binary), flag], capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=60, check=False, env={**os.environ, **env})


def warning(proc: subprocess.CompletedProcess[str]) -> str:
    """The text the session is told. The check exits 0 either way: it warns, the session still runs."""
    assert (proc.returncode, proc.stderr) == (0, ""), proc.stderr
    output = json.loads(proc.stdout)["hookSpecificOutput"]
    assert output["hookEventName"] == "SessionStart"
    return output["additionalContext"]


@pytest.mark.parametrize(("flag", "tool"), [("--coding-cli", "Bash"), ("--devin", "exec")])
def test_a_guard_that_blocks_the_test_command_says_nothing(tmp_path: Path, flag: str, tool: str) -> None:
    proc = check(guard(tmp_path, f"printf '%s' '{BLOCKS[flag]}'"), flag)
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, "", "")
    assert (tmp_path / "args").read_text().split() == ["hook", flag]
    payload = json.loads((tmp_path / "payload").read_text())
    # Each harness's own shell tool name: the guard answers nothing for a name it does not know.
    assert (payload["tool_name"], payload["tool_input"]["command"]) == (tool, "git reset --hard")


@pytest.mark.parametrize("flag", ["--coding-cli", "--devin"])
def test_a_guard_that_cannot_start_warns_the_session(tmp_path: Path, flag: str) -> None:
    # `#!/usr/bin/env node` on a PATH with no node ends the same way: exit 127 and no answer.
    text = warning(check(tmp_path / "no-such-guard", flag))
    assert "WARNING [safety-net]" in text and "could not run (exit 127)" in text and "Tell the user" in text


def test_a_guard_that_crashes_reports_its_exit_status(tmp_path: Path) -> None:
    assert "could not run (exit 3)" in warning(check(guard(tmp_path, "exit 3"), "--devin"))


def test_a_guard_that_runs_but_lets_the_test_command_through_warns(tmp_path: Path) -> None:
    # A guard whose rules are off answers nothing for a command it should block.
    assert "did not block" in warning(check(guard(tmp_path, "exit 0"), "--coding-cli"))


def test_claude_code_also_shows_the_warning_to_the_user(tmp_path: Path) -> None:
    claude = json.loads(check(tmp_path / "no-such-guard", "--coding-cli").stdout)
    devin = json.loads(check(tmp_path / "no-such-guard", "--devin").stdout)
    assert claude["systemMessage"] == claude["hookSpecificOutput"]["additionalContext"]
    assert list(devin) == ["hookSpecificOutput"]  # Devin documents no field shown to the user


@pytest.mark.skipif(REAL is None, reason="cc-safety-net is not installed")
@pytest.mark.parametrize("flag", ["--coding-cli", "--devin"])
def test_the_installed_guard_passes_the_check(tmp_path: Path, flag: str) -> None:
    # Pins the two answers the check looks for: a format change upstream would warn in every session.
    proc = check(str(REAL), flag, HOME=str(tmp_path))
    assert (proc.returncode, proc.stdout) == (0, ""), proc.stdout
