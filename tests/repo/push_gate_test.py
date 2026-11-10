"""A branch push needs a finished `tests/run.sh --strict` log for the pushed tree (utils/tools/push_gate.py)."""

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "utils" / "tools"))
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


def write_log(root: Path, name: str, tree: str = TREE, command: str = "tests/run.sh --strict",
              code: int | None = 0, body: str = "pass wsl 20s\n", ran_in: Path | None = None,
              pid: str = "") -> Path:
    """A longrun.sh log in root's .agent-local/logs, of `command` started in `ran_in` (default: root).
    An unfinished one (code None) is this process's own job unless `pid` names another .pid line."""
    logs = root / ".agent-local/logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{name}.log"
    log.write_text(f"state={tree}\nlongrun: {name} in {ran_in or root}: {command} \n{body}")
    if code is not None:
        (logs / f"{name}.log.exit").write_text(f"{code}\n")
    else:
        (logs / f"{name}.log.pid").write_text((pid or f"{os.getpid()} 0 {name}") + "\n")
    return log


def gate(root: Path, refs: list[tuple[str, str]] = BRANCH, allowlist: str = LISTED) -> str:
    return push_gate.check(refs, root, {SHA: TREE}.__getitem__, lambda sha: allowlist)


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
    assert "~/dotfiles/skills/shared/scripts/longrun.sh start strict --serial strict:2 -- tests/run.sh --strict" in err
    assert "A passing log for this tree unblocks the push." in err


def test_matching_passing_log_allows_the_push(repo, capsys):
    root, sha, tree = repo
    write_log(root, "strict-pass", tree)
    # pre-commit reads git's stdin itself and hands the hook the first ref as variables.
    env = {"PRE_COMMIT_REMOTE_BRANCH": "refs/heads/feature", "PRE_COMMIT_TO_REF": sha,
           "PRE_COMMIT_LOCAL_BRANCH": "refs/heads/feature"}
    assert push_gate.main(env, "", root) == 0, capsys.readouterr().err


@pytest.mark.pure
def test_stale_running_or_non_strict_logs_do_not_count(tmp_path):
    root = tmp_path / "checkout"
    write_log(root, "stale", tree=OTHER)
    write_log(root, "running", code=None)
    write_log(root, "fast", command="tests/run.sh --fast")
    write_log(root, "changed", command="tests/run.sh --strict --changed")
    write_log(root, "wrapped", command="known-gate.sh tests/run.sh --strict")
    message = gate(root)
    assert "no finished `tests/run.sh --strict` log" in message
    assert "still running" in message and "running.log" in message
    write_log(root, "now-finished", code=0)
    assert gate(root) == ""


def test_a_run_that_died_without_finishing_is_not_still_running(tmp_path):
    root = tmp_path / "checkout"
    gone = subprocess.Popen(["sleep", "0"])
    gone.wait()
    # A killed job never writes .exit: its pid is gone, or reused by a process started at another time.
    write_log(root, "killed", code=None, pid=f"{gone.pid} 0 killed")
    message = gate(root)
    assert "still running" not in message
    assert "died without finishing" in message and "killed.log" in message
    write_log(root, "killed", code=None, pid=f"{os.getpid()} 0 killed Mon Jan  1 00:00:00 2001")
    assert "died without finishing" in gate(root)
    # No .pid at all is a job nobody can wait on, not a running one.
    (root / ".agent-local/logs/killed.log.pid").unlink()
    assert "died without finishing" in gate(root)


@pytest.mark.pure
def test_a_suite_that_names_fewer_failures_than_it_counted_blocks(tmp_path):
    # tests/suites/skills.sh once kept only the last lines of pytest's output: with three failures the
    # log showed two FAILED ids and `3 failed`, and listing those two would have passed the third.
    root = tmp_path / "checkout"
    cut = ("FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - AssertionError\n"
           "3 failed, 40 passed in 9.1s\nfail wsl 20s\n")
    write_log(root, "cut", code=1, body=cut)
    message = gate(root)
    assert "names 1 of 3" in message and "suite wsl" in message
    whole = ("FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - AssertionError\n"
             "1 failed, 40 passed in 9.1s\nfail wsl 20s\n")
    write_log(root, "cut", code=1, body=whole)
    assert gate(root) == ""
    # Two pytest runs in one suite (wsl/tests/run.sh) add up; errors count too.
    two = ("ERROR wsl/tests/test_flaky.py::FlakyTests::test_flake - setup\n1 error in 2.0s\n"
           "FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\n1 failed in 3.0s\nfail wsl 20s\n")
    write_log(root, "cut", code=1, body=two)
    assert gate(root) == ""


@pytest.mark.pure
def test_only_allowlisted_failures_pass(tmp_path):
    root = tmp_path / "checkout"
    listed = ("wsl/tests/test_slow.py::SlowTests::test_a unmarked 4.1s > 2.2s\n"
              "FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - AssertionError\n"
              "fail wsl 20s\npass skills 60s\n")
    write_log(root, "listed", code=1, body=listed)
    assert gate(root) == ""

    unlisted = listed.replace("fail wsl", "FAILED wsl/tests/test_new.py::NewTests::test_new - boom\nfail wsl")
    write_log(root, "listed", code=1, body=unlisted)
    message = gate(root)
    assert "wsl/tests/test_new.py::NewTests::test_new" in message
    assert "test_flake" not in message

    # An overrun does not excuse a real failure of the same test, nor a suite that failed unparsed.
    write_log(root, "listed", code=1, body="FAILED wsl/tests/test_slow.py::SlowTests::test_a - boom\nfail wsl 20s\n")
    assert "wsl/tests/test_slow.py::SlowTests::test_a" in gate(root)
    write_log(root, "listed", code=1, body="LOGIC TEST: 520 passed, 1 failed\nfail wezterm 40s\n")
    assert "suite wezterm" in gate(root)
    write_log(root, "listed", code=1, body="pass wsl 20s\n")
    assert "exit 1" in gate(root)


@pytest.mark.pure
def test_only_suites_the_runner_marks_over_budget_only_are_excused(tmp_path):
    root = tmp_path / "checkout"
    over = ("tests/bootstrap/check_test.py::test_base_links unmarked 3.4s > 2.5s\n"
            "fail bootstrap 141s (over budget only)\n"
            "skills/todo/scripts/test_todo_git.py::test_landing slow 29.0s > 13.7s\n"
            "fail skills 107s (over budget only)\n")
    write_log(root, "loaded", code=1, body=over)
    assert gate(root, allowlist="") == ""

    # Without the marker an overrun is no excuse: the suite may also have failed in dt lint or Lua tests.
    write_log(root, "loaded", code=1, body=over.replace("fail bootstrap 141s (over budget only)", "fail bootstrap 141s"))
    assert "suite bootstrap" in gate(root, allowlist="")

    # A marked suite that also names a failing test still blocks on that test.
    write_log(root, "loaded", code=1,
              body=over.replace("fail skills", "FAILED skills/x/test_y.py::test_z - boom\nfail skills"))
    assert "skills/x/test_y.py::test_z" in gate(root, allowlist="")


@pytest.mark.pure
def test_a_suite_strict_failed_for_skipping_blocks_even_beside_a_budget_only_suite(tmp_path):
    root = tmp_path / "checkout"
    body = ("skip wsl: missing: docker (start Docker Desktop or colima start) 1s\n"
            "strict: wsl skipped (missing: docker (start Docker Desktop or colima start))\n"
            "fail skills 107s (over budget only)\n")
    write_log(root, "nodocker", code=1, body=body)
    assert "suite wsl skipped under --strict" in gate(root, allowlist="")


@pytest.mark.pure
def test_a_log_of_another_checkouts_run_sh_does_not_count(tmp_path):
    root, other = tmp_path / "checkout", tmp_path / "primary"
    # longrun records this checkout's tree, but the absolute run.sh tested the other checkout.
    write_log(root, "elsewhere", command=f"{other}/tests/run.sh --strict")
    write_log(root, "started-elsewhere", ran_in=other)
    assert "no finished `tests/run.sh --strict` log" in gate(root)
    write_log(root, "absolute-here", command=f"{root}/tests/run.sh --strict")
    assert gate(root) == ""


@pytest.mark.pure
def test_an_unparseable_unrelated_log_does_not_break_the_gate(tmp_path):
    root = tmp_path / "checkout"
    write_log(root, "odd", tree=OTHER, command="python3 -c $'it\\'s\\n'")
    write_log(root, "odd-same-tree", command="python3 -c $'it\\'s\\n'")
    write_log(root, "strict")
    assert gate(root) == ""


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


@pytest.mark.pure
@pytest.mark.parametrize("bad", [
    pytest.param(LISTED.replace("[[failure]]", "[failure]"), id="a-table-not-an-array"),
    pytest.param(LISTED + 'expires = "2027-01-01"\n', id="an-unknown-key"),
    pytest.param(LISTED.replace('kind = "test"', 'kind = "budget"'), id="an-unknown-kind"),
    pytest.param(LISTED.replace('why = "known flake"', 'why = " "'), id="a-blank-reason"),
    pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "*"), id="every-failure"),
    pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "*::test_flake"), id="any-file"),
    pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "wsl*"), id="no-file-before-the-wildcard"),
])
def test_the_allowlist_refuses_shapes_that_excuse_too_much_or_nothing(tmp_path, bad):
    # A refused list is a refused push with the reason, not a traceback and not a pass.
    root = tmp_path / "checkout"
    write_log(root, "failing", code=1, body="FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\nfail wsl 20s\n")
    with pytest.raises(ValueError, match="known-failures.toml"):
        gate(root, allowlist=bad)


@pytest.mark.pure
def test_an_allowlist_entry_names_a_file_or_module_then_may_wildcard():
    for match in ("skills/todo/scripts/test_todo_git.py::*", "wsl/tests/test_*.py::*::test_flake",
                  "logic_test.LogicTests.test_*"):
        assert push_gate.entries(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", match))
