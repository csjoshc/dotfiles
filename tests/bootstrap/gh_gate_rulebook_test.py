"""The gh-gate rulebook: a second layer behind skills/hooks/merge-gate.py, run by cc-safety-net.

cc-safety-net drops rule files that are symlinks without a word, so bootstrap copies them. The
first test runs guard_rules_sync, the part of bootstrap.sh that copies them; the rest drive the installed
cc-safety-net itself, and skip where it is not installed.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
RULES = REPO / "config/cc-safety-net/rules"
COPIED = ["rule.json", "gh-gate/rulebook.json"]
PATH = f"{Path.home() / '.local/bin'}{os.pathsep}{os.environ['PATH']}"
REAL = shutil.which("cc-safety-net", path=PATH)
needs_guard = pytest.mark.skipif(REAL is None, reason="cc-safety-net is not installed")


def shell(home: Path, script: str) -> subprocess.CompletedProcess[str]:
    """Runs `script` with utils/lib/common.sh sourced, as `home`'s user, against the real cc-safety-net."""
    env = {**os.environ, "HOME": str(home), "PATH": PATH, "REPO": str(REPO), "DRY": "0"}
    env.pop("CC_SAFETY_NET_HOME", None)
    return subprocess.run(["bash", "-c", f". '{REPO}/utils/lib/common.sh'; {script}"], env=env,
                          capture_output=True, text=True, timeout=60, check=False)


def verdict(home: Path, command: str) -> str:
    """'deny' or 'allow': what the Claude hook entry (`hook --coding-cli`) answers for a Bash command."""
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}
    run = subprocess.run([str(REAL), "hook", "--coding-cli"], input=json.dumps(payload), cwd=home,
                         env={**os.environ, "HOME": str(home)}, capture_output=True, text=True,
                         timeout=60, check=False)
    return "deny" if '"deny"' in run.stdout else "allow"


def test_bootstrap_copies_the_rulebook_as_real_files_and_keeps_the_users_rule_json(phase) -> None:
    box = phase("config/cc-safety-net/rules", libs=("utils/lib/common.sh",))
    home = box.home
    rules = home / ".cc-safety-net/rules"

    first = box.run("guard_rules_sync")
    assert first.returncode == 0, first.stdout
    for rel in COPIED:
        assert not (rules / rel).is_symlink() and (rules / rel).read_text() == (RULES / rel).read_text()
        assert f"copy     {rules / rel}\n" in first.stdout

    (rules / "gh-gate/rulebook.json").write_text("{}\n")
    (rules / "rule.json").write_text('{"version": 1, "rules": ["gh-gate", "mine"]}\n')
    second = box.run("guard_rules_sync")
    assert second.returncode == 0, second.stdout
    assert (rules / "gh-gate/rulebook.json").read_text() == (RULES / "gh-gate/rulebook.json").read_text()
    assert "mine" in (rules / "rule.json").read_text()

    third = box.run("guard_rules_sync")
    assert [line for line in third.stdout.splitlines() if line.startswith(f"copy     {rules}")] == []


@needs_guard
def test_the_rulebook_verifies_and_its_fixtures_hold(tmp_path: Path) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    run = subprocess.run([str(REAL), "rule", "verify"], cwd=tmp_path, env={**os.environ, "HOME": str(tmp_path)},
                         capture_output=True, text=True, timeout=60, check=False)
    assert run.returncode == 0, run.stdout + run.stderr


@needs_guard
@pytest.mark.parametrize("case", json.loads((RULES / "gh-gate/rulebook.json").read_text())["tests"],
                         ids=lambda case: case["command"])
def test_the_hook_denies_a_merge_in_any_spelling_of_gh(tmp_path: Path, case: dict[str, str]) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert verdict(tmp_path, case["command"]) == {"blocked": "deny", "allowed": "allow"}[case["expect"]]


@needs_guard
def test_the_hook_unwraps_sudo_before_applying_the_rulebook(tmp_path: Path) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert verdict(tmp_path, "sudo ~/.local/bin/gh pr merge 5") == "deny"


@needs_guard
def test_status_reports_a_rulebook_the_guard_cannot_use(tmp_path: Path) -> None:
    # Without the rulebook the guard still blocks git reset --hard, which is all the old probe asked.
    missing = shell(tmp_path, "guard_status")
    assert missing.returncode == 1 and "does not block gh pr merge" in missing.stdout

    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert shell(tmp_path, "guard_status").returncode == 0

    # cc-safety-net ignores a symlinked rulebook, silently; this is why bootstrap copies.
    rulebook = tmp_path / ".cc-safety-net/rules/gh-gate/rulebook.json"
    rulebook.unlink()
    rulebook.symlink_to(RULES / "gh-gate/rulebook.json")
    linked = shell(tmp_path, "guard_status")
    assert linked.returncode == 1 and "real files, not links" in linked.stdout
    # The DRIFT line says to rerun bootstrap, so its sync must turn the link back into a file.
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert not rulebook.is_symlink() and rulebook.read_bytes() == (RULES / "gh-gate/rulebook.json").read_bytes()
    assert shell(tmp_path, "guard_status").returncode == 0


@needs_guard
def test_status_reports_a_stale_rulebook_copy_and_sync_refreshes_it(tmp_path: Path) -> None:
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    rulebook = tmp_path / ".cc-safety-net/rules/gh-gate/rulebook.json"
    # Still valid and still blocking a merge, but not what the repo ships after a pull.
    rulebook.write_text(rulebook.read_text() + "\n")
    stale = shell(tmp_path, "guard_status")
    assert stale.returncode == 1 and "stale" in stale.stdout, stale.stdout
    assert shell(tmp_path, "guard_rules_sync").returncode == 0
    assert shell(tmp_path, "guard_status").returncode == 0
