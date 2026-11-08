"""A branch push needs a finished `tests/run.sh --strict` log for the pushed tree (tools/push_gate.py)."""

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import push_gate  # noqa: E402

TREE = "1" * 40
OTHER = "2" * 40
SHA = "a" * 40
ZERO = "0" * 40
BRANCH = [("refs/heads/feature", SHA)]
LISTED = """
[[failure]]
kind = "test"
match = "wsl/tests/test_flaky.py::FlakyTests::test_flake"
why = "known flake"
follow_up = "fix the race"
"""


def write_log(logs: Path, name: str, tree: str = TREE, command: str = "tests/run.sh --strict",
              code: int | None = 0, body: str = "pass wsl 20s\n") -> Path:
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{name}.log"
    log.write_text(f"state={tree}\nlongrun: {name} in /some dir: {command} \n{body}")
    if code is not None:
        (logs / f"{name}.log.exit").write_text(f"{code}\n")
    return log


def gate(logs: Path, refs: list[tuple[str, str]] = BRANCH, allowlist: str = LISTED) -> str:
    return push_gate.check(refs, logs, {SHA: TREE}.__getitem__, lambda sha: allowlist)


@pytest.fixture
def repo(tmp_path: Path) -> tuple[Path, str, str]:
    root = tmp_path / "push gate repo"
    git = ["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / "file.txt").write_text("content\n")
    subprocess.run([*git, "add", "file.txt"], check=True)
    subprocess.run([*git, "commit", "-qm", "initial"], check=True)
    sha, tree = subprocess.run([*git, "rev-parse", "HEAD", "HEAD^{tree}"], check=True, capture_output=True,
                               text=True).stdout.split()
    return root, sha, tree


def test_push_without_a_log_is_refused_with_the_command(repo, capsys):
    root, sha, _ = repo
    code = push_gate.main({}, f"refs/heads/feature {sha} refs/heads/feature {ZERO}\n", root)
    err = capsys.readouterr().err
    assert code == 1
    assert "~/dotfiles/skills/shared/scripts/longrun.sh start strict -- tests/run.sh --strict" in err
    assert "A passing log for this tree unblocks the push." in err


def test_matching_passing_log_allows_the_push(repo, capsys):
    root, sha, tree = repo
    write_log(root / ".agent-local/logs", "strict-pass", tree)
    # pre-commit reads git's stdin itself and hands the hook the first ref as variables.
    env = {"PRE_COMMIT_REMOTE_BRANCH": "refs/heads/feature", "PRE_COMMIT_TO_REF": sha,
           "PRE_COMMIT_LOCAL_BRANCH": "refs/heads/feature"}
    assert push_gate.main(env, "", root) == 0, capsys.readouterr().err


@pytest.mark.pure
def test_stale_running_or_non_strict_logs_do_not_count(tmp_path):
    logs = tmp_path / "logs"
    write_log(logs, "stale", tree=OTHER)
    write_log(logs, "running", code=None)
    write_log(logs, "fast", command="tests/run.sh --fast")
    write_log(logs, "changed", command="tests/run.sh --strict --changed")
    write_log(logs, "wrapped", command="known-gate.sh tests/run.sh --strict")
    message = gate(logs)
    assert "no finished `tests/run.sh --strict` log" in message
    assert "still running" in message and "running.log" in message
    write_log(logs, "now-finished", code=0)
    assert gate(logs) == ""


@pytest.mark.pure
def test_only_allowlisted_failures_pass(tmp_path):
    logs = tmp_path / "logs"
    listed = ("wsl/tests/test_slow.py::SlowTests::test_a unmarked 4.1s > 2.2s\n"
              "FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - AssertionError\n"
              "fail wsl 20s\npass skills 60s\n")
    write_log(logs, "listed", code=1, body=listed)
    assert gate(logs) == ""

    unlisted = listed.replace("fail wsl", "FAILED wsl/tests/test_new.py::NewTests::test_new - boom\nfail wsl")
    write_log(logs, "listed", code=1, body=unlisted)
    message = gate(logs)
    assert "wsl/tests/test_new.py::NewTests::test_new" in message
    assert "test_flake" not in message

    # An overrun does not excuse a real failure of the same test, nor a suite that failed unparsed.
    write_log(logs, "listed", code=1, body="FAILED wsl/tests/test_slow.py::SlowTests::test_a - boom\nfail wsl 20s\n")
    assert "wsl/tests/test_slow.py::SlowTests::test_a" in gate(logs)
    write_log(logs, "listed", code=1, body="LOGIC TEST: 520 passed, 1 failed\nfail wezterm 40s\n")
    assert "suite wezterm" in gate(logs)
    write_log(logs, "listed", code=1, body="pass wsl 20s\n")
    assert "exit 1" in gate(logs)


@pytest.mark.pure
def test_budget_overruns_never_block_a_push(tmp_path):
    logs = tmp_path / "logs"
    # Only --strict enforces budgets, and host load moves them; a suite failing on them alone still pushes.
    over = ("tests/bootstrap/check_test.py::test_base_links unmarked 3.4s > 2.5s\nfail bootstrap 141s\n"
            "skills/todo/scripts/test_todo_git.py::test_landing slow 29.0s > 13.7s\nfail skills 107s\n")
    write_log(logs, "loaded", code=1, body=over)
    assert gate(logs, allowlist="") == ""

    # An overrun does not hide a real failure in the same suite.
    write_log(logs, "loaded", code=1,
              body=over.replace("fail skills", "FAILED skills/x/test_y.py::test_z - boom\nfail skills"))
    assert "skills/x/test_y.py::test_z" in gate(logs, allowlist="")


@pytest.mark.pure
def test_main_deletes_and_tags_pass_through(tmp_path):
    stdin = (f"refs/heads/main {SHA} refs/heads/main {OTHER}\n"
             f"refs/heads/master {SHA} refs/heads/master {OTHER}\n"
             f"(delete) {ZERO} refs/heads/old {OTHER}\n"
             f"refs/tags/v1 {SHA} refs/tags/v1 {ZERO}\n")
    refs = push_gate.pushed({}, stdin)
    assert refs == []

    def never(sha: str) -> str:
        raise AssertionError("looked up a tree for a pass-through ref")
    assert push_gate.check(refs, tmp_path / "missing", never, never) == ""


@pytest.mark.pure
def test_the_repo_allowlist_names_a_reason_and_follow_up_for_each_entry():
    entries = tomllib.loads((ROOT / "tests/known-failures.toml").read_text()).get("failure", [])
    assert push_gate.entries((ROOT / "tests/known-failures.toml").read_text()) == entries
