"""The work template's gates: a throwaway tree built from work_template proves the copied hooks refuse
what they should and pass a clean change.

Each case builds its own tree, copies the template's pre-commit.yaml and git hooks in, and installs only
the tools that case needs. A hook whose tool is absent must skip with a named reason, never fail; the
cost guard is the one thing that refuses, and only the full suite it guards.

Runs by explicit path from the impact batch unit (work_template is not in pyproject's testpaths).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TEMPLATE = REPO / "work_template"


def run(*cmd: str, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, timeout=120, check=False)


def git(tree: Path, *args: str) -> None:
    result = run("git", *args, cwd=tree)
    assert result.returncode == 0, result.stderr


def make_repo(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    """A git tree carrying the template's config and hooks, and nothing else."""
    tree = tmp_path / "tree"
    tree.mkdir()
    git(tree, "init", "-q")
    git(tree, "config", "user.email", "template@example.com")
    git(tree, "config", "user.name", "Template Test")
    hooks = tree / ".git/hooks"
    hooks.mkdir(parents=True, exist_ok=True)
    for hook in (TEMPLATE / "git/hooks").iterdir():
        shutil.copy2(hook, hooks / hook.name)
        (hooks / hook.name).chmod(0o755)
    shutil.copy2(TEMPLATE / "pre-commit.yaml", tree / "gate-config.yaml")
    home = tmp_path / "home"
    home.mkdir()
    env = {
        **os.environ,
        "HOME": str(home),
        "PRE_COMMIT_HOME": str(tmp_path / "pre-commit"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
    }
    env.pop("DT_FULL_SUITE_OK", None)
    return tree, env


def install_coupling(tree: Path) -> None:
    tools = tree / "gate-bin"
    tools.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REPO / "lib/tools/coupling.py", tools / "coupling.py")


def install_cost_guard(tree: Path) -> None:
    tools = tree / "gate-bin"
    tools.mkdir(parents=True, exist_ok=True)
    shutil.copy2(TEMPLATE / "lib/tools/cost_guard.sh", tools / "cost_guard.sh")


def gate_env(tree: Path, env: dict[str, str], suite: Path | None = None) -> dict[str, str]:
    """The bootstrap line: where the consuming tree keeps its gate scripts, and its suite."""
    env["GATE_TOOLS"] = str(tree / "gate-bin")
    if suite is not None:
        env["GATE_SUITE"] = str(suite)
    return env


def commit(tree: Path, message: str) -> None:
    git(tree, "add", "-A")
    git(tree, "commit", "-qm", message)


def pre_commit(tree: Path, env: dict[str, str], hook: str, stage: str = "pre-commit") -> subprocess.CompletedProcess[str]:
    return run("pre-commit", "run", hook, "--all-files", "--hook-stage", stage, "-c", "gate-config.yaml", cwd=tree, env=env)


@pytest.mark.slow
def test_coupling_hook_refuses_a_new_loop_and_passes_a_clean_change(tmp_path):
    tree, env = make_repo(tmp_path)
    install_coupling(tree)
    gate_env(tree, env)
    (tree / "a").mkdir()
    (tree / "b").mkdir()
    (tree / "a/x.py").write_text('TARGET = "b/y.py"\n')
    (tree / "b/y.py").write_text("# reads nothing yet\n")
    commit(tree, "one direction")

    # b now reads a, which already reaches b: a loop the commit did not have.
    (tree / "b/y.py").write_text('TARGET = "a/x.py"\n')
    git(tree, "add", "b/y.py")
    refused = pre_commit(tree, env, "coupling")
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "loop" in (refused.stdout + refused.stderr), refused.stdout + refused.stderr

    # Undo the loop and keep a small clean edit: the same hook passes.
    (tree / "b/y.py").write_text("# reads nothing\n")
    (tree / "a/x.py").write_text('TARGET = "b/y.py"\n# a small clean edit\n')
    git(tree, "add", "-A")
    passed = pre_commit(tree, env, "coupling")
    assert passed.returncode == 0, passed.stdout + passed.stderr


@pytest.mark.slow
def test_every_hook_skips_with_a_named_reason_when_its_tool_is_absent(tmp_path):
    tree, env = make_repo(tmp_path)
    (tree / "NOTES.md").write_text("a fresh tree\n")
    commit(tree, "initial")
    for stage in ("pre-commit", "pre-push"):
        result = run("pre-commit", "run", "--all-files", "--hook-stage", stage, "-c", "gate-config.yaml", cwd=tree, env=env)
        assert result.returncode == 0, result.stdout + result.stderr
        assert "SKIP" in result.stdout + result.stderr, result.stdout + result.stderr


@pytest.mark.slow
def test_pre_push_refuses_the_full_suite_without_the_owner_token(tmp_path):
    tree, env = make_repo(tmp_path)
    install_cost_guard(tree)
    suite = tree / "suite.sh"
    suite.write_text('#!/bin/sh\necho ran > "$PWD/suite-ran"\nexit 0\n')
    suite.chmod(0o755)
    gate_env(tree, env, suite)

    refused = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert refused.returncode == 2, refused.stdout + refused.stderr
    assert "refused: a full suite run needs the owner's token DT_FULL_SUITE_OK=1" in refused.stderr, refused.stderr
    assert not (tree / "suite-ran").exists(), "a refused run started the suite"

    env["DT_FULL_SUITE_OK"] = "1"
    accepted = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert (tree / "suite-ran").read_text().strip() == "ran"
    audit = (tree / ".agent-local/logs/cost-guard.log").read_text().splitlines()
    assert [line.split("result=")[1].split()[0] for line in audit] == ["refused", "accepted"], audit


@pytest.mark.slow
def test_pre_push_warns_and_continues_when_a_gate_is_missing(tmp_path):
    tree, env = make_repo(tmp_path)
    clean = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert "WARNING [pre-push]: push gate is missing" in clean.stderr, clean.stderr


def test_cost_guard_refuses_a_token_that_is_not_1_and_allows_1(tmp_path):
    tree, env = make_repo(tmp_path)
    install_cost_guard(tree)
    guard = tree / "gate-bin" / "cost_guard.sh"
    for token in ("0", "yes", "true"):
        env["DT_FULL_SUITE_OK"] = token
        result = run("sh", str(guard), cwd=tree, env=env)
        assert result.returncode == 2, (token, result.stdout + result.stderr)
        assert f"is '{token}', not 1" in result.stderr, result.stderr
    env["DT_FULL_SUITE_OK"] = "1"
    allowed = run("sh", str(guard), cwd=tree, env=env)
    assert allowed.returncode == 0, allowed.stdout + allowed.stderr
    audit = (tree / ".agent-local/logs/cost-guard.log").read_text().splitlines()
    assert audit[-1].split("result=")[1].startswith("accepted"), audit


@pytest.mark.slow
def test_pre_push_runs_the_push_gate_when_present(tmp_path):
    tree, env = make_repo(tmp_path)
    gate_env(tree, env)
    gate = tree / "gate-bin" / "push_gate.py"
    gate.parent.mkdir(parents=True)
    gate.write_text('from pathlib import Path\nPath("gate-ran").write_text("yes")\n')
    result = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tree / "gate-ran").read_text() == "yes"


@pytest.mark.slow
def test_pre_push_does_not_run_the_suite_without_a_cost_guard(tmp_path):
    tree, env = make_repo(tmp_path)
    suite = tree / "suite.sh"
    suite.write_text('#!/bin/sh\necho ran > "$PWD/suite-ran"\n')
    suite.chmod(0o755)
    gate_env(tree, env, suite)
    result = run(str(tree / ".git/hooks/pre-push"), cwd=tree, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "cost guard is missing" in result.stderr, result.stderr
    assert not (tree / "suite-ran").exists(), "an unguarded suite ran"


@pytest.mark.slow
def test_coupling_against_skips_when_origin_main_is_not_fetched(tmp_path):
    tree, env = make_repo(tmp_path)
    install_coupling(tree)
    gate_env(tree, env)
    (tree / "NOTES.md").write_text("a fresh tree\n")
    commit(tree, "initial")
    result = pre_commit(tree, env, "coupling-against", stage="pre-push")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SKIP coupling-against: origin/main is not fetched" in result.stdout + result.stderr


@pytest.mark.slow
def test_cost_guard_hook_refuses_the_suite_without_the_token(tmp_path):
    tree, env = make_repo(tmp_path)
    install_cost_guard(tree)
    suite = tree / "suite.sh"
    suite.write_text('#!/bin/sh\necho ran > "$PWD/suite-ran"\n')
    suite.chmod(0o755)
    gate_env(tree, env, suite)

    refused = pre_commit(tree, env, "cost-guard", stage="pre-push")
    assert refused.returncode == 1, refused.stdout + refused.stderr
    assert "refused: a full suite run needs the owner's token" in refused.stdout + refused.stderr
    assert not (tree / "suite-ran").exists()

    env["DT_FULL_SUITE_OK"] = "1"
    accepted = pre_commit(tree, env, "cost-guard", stage="pre-push")
    assert accepted.returncode == 0, accepted.stdout + accepted.stderr
    assert (tree / "suite-ran").exists()


def test_the_template_ships_the_gates_and_their_documented_prerequisite():
    config = TEMPLATE.joinpath("pre-commit.yaml").read_text()
    for hook in ("coupling", "coupling-against", "import-closure", "contention",
                 "complexity-ratchet", "suite-budget", "cost-guard"):
        assert f"id: {hook}" in config, hook
    assert TEMPLATE.joinpath("git/hooks/pre-push").is_file()
    assert TEMPLATE.joinpath("lib/tools/cost_guard.sh").is_file()
    readme = TEMPLATE.joinpath("README.md").read_text()
    for gate in ("cost guard", "push gate", "coupling", "import closure", "contention", "suite budget"):
        assert gate in readme.lower(), gate
