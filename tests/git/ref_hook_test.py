"""git/template's reference-transaction stub: a phase it ignores costs no process, and git still finishes.

Throwaway repos and HOME with the real guard linked, so the real ~/.config/git is never read.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
STUB = REPO / "git/template/hooks/reference-transaction"
POLICY = REPO / "git/guard/branch-policy.sh"


def test_policy_lists_names_and_matches_literally():
    result = subprocess.run(
        ["/bin/sh", "-c", '. "$1"; protected_branch_list; '
         'is_protected_branch main && ! is_protected_branch "ma*" && ! is_protected_branch trunk',
         "policy", str(POLICY)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["dev", "main", "master"]


@pytest.fixture(params=["copy", "symlink"])
def policy_deployment(tmp_path: Path, request):
    home = tmp_path / "home with spaces"
    config = home / ".config/git"
    config.mkdir(parents=True)
    for source, name in [(POLICY, "branch-policy"),
                         (REPO / "git/guard/protect-branches.sh", "protect-branches"),
                         (REPO / "git/guard/protect-refs.sh", "protect-refs"),
                         (STUB, "reference-transaction")]:
        if request.param == "copy":
            shutil.copy2(source, config / name)
        else:
            (config / name).symlink_to(source)
    repo = tmp_path / "repository with spaces"
    env = {**os.environ, "HOME": str(home)}
    subprocess.run(["git", "init", "-q", "--template=", str(repo)],
                   env=env, check=True, capture_output=True, timeout=10)
    return config, repo, env


def guard_result(deployment, entry, branch="feature", *, phase="prepared", count=1, delete=True):
    config, repo, env = deployment
    zero = "0" * 40
    if entry == "protect-branches":
        args = ["origin"]
        line = f"(delete) {zero} refs/heads/{branch} {'1' * 40}\n"
    else:
        args = [phase]
        line = f"{'1' * 40} {zero if delete else '2' * 40} refs/heads/{branch}\n"
    return subprocess.run(["/bin/sh", str(config / entry), *args], input=line * count,
                          env=env, cwd=repo, capture_output=True, text=True, timeout=10)


@pytest.mark.slow
def test_all_shell_entrypoints_share_the_policy(policy_deployment):
    config, _, _ = policy_deployment
    for entry in ("protect-branches", "protect-refs", "reference-transaction"):
        for branch in ("main", "master", "dev"):
            result = guard_result(policy_deployment, entry, branch)
            assert result.returncode != 0 and "BLOCKED" in result.stderr, (entry, branch, result.stderr)
        for branch in ("trunk", "feature", "mainly"):
            result = guard_result(policy_deployment, entry, branch)
            assert result.returncode == 0, (entry, branch, result.stderr)
    (config / "protect-refs").unlink()
    for branch in ("main", "master", "dev", "trunk", "feature"):
        result = guard_result(policy_deployment, "reference-transaction", branch)
        assert (result.returncode != 0) == (branch in {"main", "master", "dev"}), result.stderr


@pytest.mark.slow
def test_shell_policy_extension_is_literal_and_loaded_once(policy_deployment):
    config, _, env = policy_deployment
    policy = config / "branch-policy"
    original = policy.read_text()
    policy.unlink()
    policy.write_text(original.replace("dev\n", "dev\nrelease/v1.2\n") +
                      '\nprintf x >> "$HOME/policy-loads"\n')
    for entry in ("protect-branches", "protect-refs", "reference-transaction"):
        result = guard_result(policy_deployment, entry, "release/v1.2")
        assert result.returncode != 0 and "BLOCKED" in result.stderr, result.stderr
        result = guard_result(policy_deployment, entry, "release/v1X2", count=2_000, delete=False)
        assert result.returncode == 0, result.stderr
    (config / "protect-refs").unlink()
    assert guard_result(policy_deployment, "reference-transaction", "release/v1.2").returncode != 0
    assert guard_result(policy_deployment, "reference-transaction", "release/v1X2",
                        count=2_000, delete=False).returncode == 0
    assert (Path(env["HOME"]) / "policy-loads").read_text() == "x" * 8


@pytest.mark.parametrize("contents", [None, "if then\n", ""])
def test_missing_or_broken_policy_fails_closed(policy_deployment, contents):
    config, _, _ = policy_deployment
    (config / "branch-policy").unlink()
    if contents is not None:
        (config / "branch-policy").write_text(contents)
    for entry in ("protect-branches", "protect-refs", "reference-transaction"):
        assert guard_result(policy_deployment, entry).returncode != 0, entry
    (config / "protect-refs").unlink()
    assert guard_result(policy_deployment, "reference-transaction").returncode != 0
    for phase in ("preparing", "committed", "aborted"):
        assert guard_result(policy_deployment, "reference-transaction", phase=phase).returncode == 0


def test_missing_executable_with_valid_policy_blocks_only_protected_refs(policy_deployment):
    config, repo, env = policy_deployment
    (config / "protect-refs").unlink()
    (config / "protect-refs").write_text("#!/bin/sh\nexit 99\n")
    assert guard_result(policy_deployment, "reference-transaction", "main").returncode != 0
    assert guard_result(policy_deployment, "reference-transaction", "feature").returncode == 0
    result = subprocess.run(["/bin/sh", str(config / "reference-transaction"), "prepared"],
                            input="0 0 refs/heads/main", env=env, cwd=repo,
                            capture_output=True, text=True, timeout=10)
    assert result.returncode != 0, result.stderr


# Git 2.56 sends "preparing" before "prepared"; 2.43 starts at "prepared". The stub only
# acts on "prepared", so every other phase must exit without starting a command.
@pytest.mark.parametrize("phase", ["preparing", "committed", "aborted"])
def test_the_stub_runs_no_command_for_a_phase_it_ignores(tmp_path: Path, phase: str):
    # An empty PATH turns any command the stub starts into "not found" on stderr.
    (tmp_path / "bin").mkdir()
    result = subprocess.run(["/bin/sh", str(STUB), phase], input="0 0 refs/tags/t\n" * 20_000, capture_output=True,
                            text=True, env={"PATH": str(tmp_path / "bin"), "HOME": str(tmp_path)}, timeout=10)
    assert (result.returncode, result.stderr) == (0, ""), result.stderr


@pytest.mark.slow
def test_git_completes_a_large_transaction_the_stub_does_not_read(tmp_path: Path):
    # red-first: exempt preservation; git must ignore EPIPE on stdin the new stub leaves unread
    home = tmp_path / "home"
    (home / ".config/git").mkdir(parents=True)
    (home / ".config/git/protect-refs").symlink_to(REPO / "git/guard/protect-refs.sh")
    (home / ".config/git/branch-policy").symlink_to(POLICY)
    env = {**os.environ, "HOME": str(home), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
    repo = tmp_path / "repo"

    def git(*args: str, **kwargs) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(["git", "-C", str(repo), *args], env=kwargs.pop("env", env), capture_output=True,
                                text=True, timeout=30, **kwargs)
        assert result.returncode == 0, result.stderr
        return result

    subprocess.run(["git", "init", "-q", "-b", "main", f"--template={REPO / 'git/template'}", str(repo)],
                   env=env, check=True, timeout=30)
    git("-c", "core.hooksPath=/dev/null", "commit", "-q", "--allow-empty", "-m", "init")
    head = git("rev-parse", "HEAD").stdout.strip()
    # 1,000 tags put about 95 KB on the hook's stdin, past the 64 KiB pipe buffer.
    tags = "".join(f"create refs/tags/t{i:04d} {head}\n" for i in range(1000))
    trace = tmp_path / "trace"
    git("update-ref", "--stdin", input=tags, env={**env, "GIT_TRACE": str(trace)})
    assert len(git("for-each-ref", "--format=x", "refs/tags").stdout.splitlines()) == 1000
    runs = trace.read_text()
    # Git 2.56 also traces "preparing"; 2.43 only "prepared". Assert the phase the stub acts on.
    assert "reference-transaction prepared" in runs, runs
    assert "reference-transaction committed" in runs, runs
