"""A branch push needs every test-impact unit its change reaches to have passed (utils/tools/push_gate.py)."""

import os
import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from shared_tree import build_once_for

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
review_by = 2030-01-10
"""
# The gate's clock in these tests, so an entry's review date never depends on the calendar.
TODAY = date(2030, 1, 1)
FAST = "tests/run.sh --fast"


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
    return push_gate.check(refs, root, {SHA: TREE}.__getitem__, lambda sha: allowlist, lambda sha: {},
                           today=lambda: TODAY)


@pytest.mark.pure
@pytest.mark.parametrize("unit", ["wsl", "windows", "skills/hooks/adapters/omp/merge-gate.test.ts"])
def test_no_log_covers_a_stale_unit(tmp_path, unit):
    write_log(tmp_path, "fast", command=FAST, body="pass bootstrap 20s\n")

    def check(stale):
        return push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: "", lambda _: stale)

    error = check({unit: []})
    assert "impact.py run" in error and unit in error
    # Nor does a strict log that ran that suite: only the unit's own record counts.
    write_log(tmp_path, "strict", body=f"pass {unit} 20s\n")
    assert check({unit: []}) == error
    assert ".agent-local/logs" not in error


def git_in(root: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           *args], input=stdin, check=True, capture_output=True, text=True).stdout.strip()


def fetched(root: Path) -> bool:
    """A fetch of origin main that found nothing new; no test reaches a remote."""
    return True


def push(root: Path, sha: str, fetch=fetched) -> int:
    return push_gate.main({}, f"refs/heads/feature {sha} refs/heads/feature {ZERO}\n", root, fetch)


def build_repo(root: Path) -> None:
    """A branch one commit past origin/main; file.txt is a path no group covers."""
    git_in(root.parent, "init", "-q", "--template=", str(root))
    git_in(root, "commit", "-q", "--allow-empty", "-m", "base")
    git_in(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    (root / "file.txt").write_text("content\n")
    git_in(root, "add", "file.txt")
    git_in(root, "commit", "-qm", "initial")



@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return build_once_for(tmp_path_factory)("push-gate", build_repo)


@pytest.fixture(scope="session")
def passing_template(repo_template: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    def prepare(root: Path) -> None:
        shutil.copytree(repo_template, root, dirs_exist_ok=True)
        commit_units(root)
        run_units(root)
        # Copies need the passing record, not the scratch checkout that generated it.
        shutil.rmtree(root / ".git/test-impact/slots", ignore_errors=True)

    return build_once_for(tmp_path_factory)("push-gate-passing", prepare)


@pytest.fixture
def repo(repo_template: Path, tmp_path: Path) -> Path:
    return shutil.copytree(repo_template, tmp_path / "push gate repo")


@pytest.fixture
def passing_repo(passing_template: Path, tmp_path: Path) -> Path:
    return shutil.copytree(passing_template, tmp_path / "push gate repo")


def advance_origin_main(root: Path, tree: str | None = None) -> str:
    """origin/main gains a commit the branch lacks, as a fetch after another PR merged would give."""
    base = git_in(root, "rev-parse", "refs/remotes/origin/main")
    tip = git_in(root, "commit-tree", "-p", base, "-m", "another PR", tree or f"{base}^{{tree}}")
    git_in(root, "update-ref", "refs/remotes/origin/main", tip)
    return tip


def test_push_with_a_stale_unit_is_refused_with_the_command(repo, capsys):
    root = repo
    sha = commit_units(root)
    assert push(root, sha) == 1
    err = capsys.readouterr().err
    assert push_gate.RUN_IMPACT in err
    assert "content: no passing run recorded" in err


def test_a_passing_fast_log_does_not_stand_in_for_a_stale_unit(repo, capsys):
    """One rule: a log is not evidence of a unit, or the scoped run and the gate could disagree."""
    root = repo
    sha = commit_units(root)
    write_log(root, "fast-pass", git_in(root, "rev-parse", f"{sha}^{{tree}}"), command=FAST)
    assert push(root, sha) == 1
    assert "no passing run on this commit's content" in capsys.readouterr().err


def test_a_unit_that_passed_on_the_content_lets_the_push_through(passing_repo, capsys):
    root = passing_repo
    sha = git_in(root, "rev-parse", "HEAD")
    assert push(root, sha) == 0, capsys.readouterr().err
    # A record is of the content a unit read, not of a tree: a later origin/main does not age it.
    advance_origin_main(root)
    assert push(root, sha) == 0, capsys.readouterr().err


def test_main_only_board_change_does_not_require_a_board_log(passing_repo, capsys):
    root = passing_repo
    sha = git_in(root, "rev-parse", "HEAD")
    board_blob = git_in(root, "hash-object", "-w", "--stdin", stdin="export const value = 1;")
    board_tree = git_in(root, "mktree", stdin=f"100644 blob {board_blob}\tboard.js\n")
    for folder in ("src", "web", "av"):
        board_tree = git_in(root, "mktree", stdin=f"040000 tree {board_tree}\t{folder}\n")
    advance_origin_main(root, board_tree)
    assert push(root, sha) == 0, capsys.readouterr().err


def test_push_without_common_history_refuses_to_assume_board_unchanged(passing_repo, capsys):
    root = passing_repo
    sha = git_in(root, "rev-parse", "HEAD")
    tree = git_in(root, "rev-parse", f"{sha}^{{tree}}")
    unrelated = git_in(root, "commit-tree", "-m", "unrelated root", tree)
    git_in(root, "update-ref", "refs/remotes/origin/main", unrelated)
    assert push(root, sha) == 1
    assert "cannot establish a unique merge base" in capsys.readouterr().err


def test_push_with_multiple_merge_bases_refuses_to_pick_one(passing_repo, capsys):
    root = passing_repo
    sha = git_in(root, "rev-parse", "HEAD")
    tree = git_in(root, "rev-parse", f"{sha}^{{tree}}")
    base = git_in(root, "rev-parse", "refs/remotes/origin/main")
    other = git_in(root, "commit-tree", "-p", base, "-m", "parallel change", tree)
    feature = git_in(root, "commit-tree", "-p", sha, "-p", other, "-m", "feature merge", tree)
    main = git_in(root, "commit-tree", "-p", other, "-p", sha, "-m", "main merge", tree)
    git_in(root, "update-ref", "refs/remotes/origin/main", main)
    assert push(root, feature) == 1
    assert "cannot establish a unique merge base" in capsys.readouterr().err


def test_the_board_smoke_tier_keeps_a_journey():
    """The gate runs `-m board_smoke`: with every such marker commented out it selects nothing, and a push
    changing av/web/src could not show a log the gate accepts."""
    marker = re.compile(r"^@pytest\.mark\.board_smoke$", re.M)
    board_ui = ROOT / "tests" / "av" / "board_ui"
    journeys = [p.name for p in board_ui.glob("*_test.py") if marker.search(p.read_text())]
    assert journeys, "no board_smoke journey is active: the web push gate would find no test to run"


# def test_a_commit_whose_test_impact_units_all_passed_on_its_content_needs_no_log(repo, capsys):
#     root, _, _ = repo
#     sha = commit_units(root)
#     assert push(root, sha) == 1
#     err = capsys.readouterr().err
#     assert "content: no passing run recorded" in err and push_gate.RUN_IMPACT in err
#     run_units(root)
#     assert push(root, sha) == 0, capsys.readouterr().err
#     # The next commit changes what the unit read: its record is for other content.
#     (root / "file.txt").write_text("content, edited\n")
#     git_in(root, "commit", "-qam", "edit")
#     assert push(root, git_in(root, "rev-parse", "HEAD")) == 1
#     assert "content: file.txt" in capsys.readouterr().err


def commit_units(root: Path) -> str:
    (root / "test-impact.toml").write_text('[[unit]]\nname = "content"\nrun = "grep -q content file.txt"\n')
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "units")
    return git_in(root, "rev-parse", "HEAD")


def run_units(root: Path) -> None:
    subprocess.run([sys.executable, "-B", str(ROOT / "skills/shared/scripts/impact.py"), "run"], cwd=root, check=True,
                   capture_output=True)


# def test_a_rebased_branch_with_no_stale_unit_passes(repo, capsys):
#     root, _, _ = repo
#     commit_units(root)
#     advance_origin_main(root)
#     git_in(root, "rebase", "-q", "origin/main")
#     run_units(root)
#     assert push(root, git_in(root, "rev-parse", "HEAD")) == 0, capsys.readouterr().err
#     assert capsys.readouterr().err == ""


# def test_matching_passing_log_allows_the_push(repo, capsys):
#     root, sha, tree = repo
#     write_log(root, "strict-pass", tree)
#     # pre-commit reads git's stdin itself and hands the hook the first ref as variables.
#     env = {"PRE_COMMIT_REMOTE_BRANCH": "refs/heads/feature", "PRE_COMMIT_TO_REF": sha,
#            "PRE_COMMIT_LOCAL_BRANCH": "refs/heads/feature"}
#     assert push_gate.main(env, "", root, fetched) == 0, capsys.readouterr().err


# @pytest.mark.pure
# def test_stale_running_or_narrowed_logs_do_not_count(tmp_path):
#     root = tmp_path / "checkout"
#     write_log(root, "stale", tree=OTHER)
#     write_log(root, "running", code=None)
#     write_log(root, "one-suite", command="tests/run.sh --fast --skills")
#     write_log(root, "changed", command="tests/run.sh --changed=origin/main")
#     write_log(root, "wrapped", command="known-gate.sh tests/run.sh --strict")
#     # red-first: exempt a --changed log counted only for a scoped push, which is gone; for this push it never counted
#     message = gate(root)
#     assert "no finished `tests/run.sh --fast` log" in message
#     assert "still running" in message and "running.log" in message
#     write_log(root, "now-finished", code=0)
#     assert gate(root) == ""


# def test_a_run_that_died_without_finishing_is_not_still_running(tmp_path):
#     root = tmp_path / "checkout"
#     gone = subprocess.Popen(["sleep", "0"])
#     gone.wait()
#     # A killed job never writes .exit: its pid is gone, or reused by a process started at another time.
#     write_log(root, "killed", code=None, pid=f"{gone.pid} 0 killed")
#     message = gate(root)
#     assert "still running" not in message
#     assert "died without finishing" in message and "killed.log" in message
#     write_log(root, "killed", code=None, pid=f"{os.getpid()} 0 killed Mon Jan  1 00:00:00 2001")
#     assert "died without finishing" in gate(root)
#     # No .pid at all is a job nobody can wait on, not a running one.
#     (root / ".agent-local/logs/killed.log.pid").unlink()
#     assert "died without finishing" in gate(root)


# @pytest.mark.pure
# def test_a_suite_that_names_fewer_failures_than_it_counted_blocks(tmp_path):
#     # tests/suites/skills.sh once kept only the last lines of pytest's output: with three failures the
#     # log showed two FAILED ids and `3 failed`, and listing those two would have passed the third.
#     root = tmp_path / "checkout"
#     cut = ("FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - AssertionError\n"
#            "3 failed, 40 passed in 9.1s\nfail wsl 20s\n")
#     write_log(root, "cut", code=1, body=cut)
#     message = gate(root)
#     assert "names 1 of 3" in message and "suite wsl" in message
#     whole = ("FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - AssertionError\n"
#              "1 failed, 40 passed in 9.1s\nfail wsl 20s\n")
#     write_log(root, "cut", code=1, body=whole)
#     assert gate(root) == ""
#     # Two pytest runs in one suite (wsl/tests/run.sh) add up; errors count too.
#     two = ("ERROR wsl/tests/test_flaky.py::FlakyTests::test_flake - setup\n1 error in 2.0s\n"
#            "FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\n1 failed in 3.0s\nfail wsl 20s\n")
#     write_log(root, "cut", code=1, body=two)
#     assert gate(root) == ""
#     # A unittest file run as a script counts its failures in its own last line.
#     script = ("FAIL: test_flake (wsl.tests.test_flaky.FlakyTests.test_flake)\nFAILED (failures=1, errors=1)\nfail wsl 20s\n")
#     write_log(root, "cut", code=1, body=script)
#     assert "names 1 of 2" in gate(root)


# @pytest.mark.pure
# def test_a_check_that_ends_with_no_summary_is_a_failure_no_listed_one_hides(tmp_path):
#     # wsl/tests/run.sh names a script that crashed before it could name a test; the listed flake beside it
#     # used to be all the gate saw of that suite.
#     root = tmp_path / "checkout"
#     crashed = ("FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\n1 failed, 10 passed in 5.0s\n"
#                "FAILED tests/bootstrap/notes_store_test.py::failed-naming-no-test\nfail wsl 20s\n")
#     write_log(root, "crashed", code=1, body=crashed)
#     assert "tests/bootstrap/notes_store_test.py::failed-naming-no-test" in gate(root)


# @pytest.mark.pure
# def test_only_allowlisted_failures_pass(tmp_path):
#     root = tmp_path / "checkout"
#     listed = ("wsl/tests/test_slow.py::SlowTests::test_a unmarked 4.1s > 2.2s\n"
#               "FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - AssertionError\n"
#               "fail wsl 20s\npass skills 60s\n")
#     write_log(root, "listed", code=1, body=listed)
#     assert gate(root) == ""
#     assert gate(root, allowlist=LISTED.replace("2030-01-10", TODAY.isoformat())) == ""
#
#     unlisted = listed.replace("fail wsl", "FAILED wsl/tests/test_new.py::NewTests::test_new - boom\nfail wsl")
#     write_log(root, "listed", code=1, body=unlisted)
#     message = gate(root)
#     assert "wsl/tests/test_new.py::NewTests::test_new" in message
#     assert "test_flake" not in message
#
#     # An overrun does not excuse a real failure of the same test, nor a suite that failed unparsed.
#     write_log(root, "listed", code=1, body="FAILED wsl/tests/test_slow.py::SlowTests::test_a - boom\nfail wsl 20s\n")
#     assert "wsl/tests/test_slow.py::SlowTests::test_a" in gate(root)
#     write_log(root, "listed", code=1, body="LOGIC TEST: 520 passed, 1 failed\nfail wezterm 40s\n")
#     assert "suite wezterm" in gate(root)
#     write_log(root, "listed", code=1, body="pass wsl 20s\n")
#     assert "exit 1" in gate(root)


# @pytest.mark.pure
# def test_a_suite_strict_failed_for_skipping_blocks_even_beside_a_passing_suite(tmp_path):
#     root = tmp_path / "checkout"
#     body = ("skip wsl: missing: docker (start Docker Desktop or colima start) 1s\n"
#             "strict: wsl skipped (missing: docker (start Docker Desktop or colima start))\n"
#             "pass skills 107s\n")
#     write_log(root, "nodocker", code=1, body=body)
#     assert "suite wsl skipped under --strict" in gate(root, allowlist="")


# @pytest.mark.pure
# def test_a_log_of_another_checkouts_run_sh_does_not_count(tmp_path):
#     root, other = tmp_path / "checkout", tmp_path / "primary"
#     # longrun records this checkout's tree, but the absolute run.sh tested the other checkout.
#     write_log(root, "elsewhere", command=f"{other}/tests/run.sh --strict")
#     write_log(root, "started-elsewhere", ran_in=other)
#     assert "no finished `tests/run.sh --fast` log" in gate(root)
#     write_log(root, "absolute-here", command=f"{root}/tests/run.sh --strict")
#     assert gate(root) == ""


# @pytest.mark.pure
# def test_an_unparseable_unrelated_log_does_not_break_the_gate(tmp_path):
#     root = tmp_path / "checkout"
#     write_log(root, "odd", tree=OTHER, command="python3 -c $'it\\'s\\n'")
#     write_log(root, "odd-same-tree", command="python3 -c $'it\\'s\\n'")
#     write_log(root, "strict")
#     assert gate(root) == ""


# @pytest.mark.pure
# def test_main_deletes_and_tags_pass_through(tmp_path):
#     stdin = (f"refs/heads/main {SHA} refs/heads/main {OTHER}\n"
#              f"refs/heads/master {SHA} refs/heads/master {OTHER}\n"
#              f"(delete) {ZERO} refs/heads/old {OTHER}\n"
#              f"refs/tags/v1 {SHA} refs/tags/v1 {ZERO}\n")
#     refs = push_gate.pushed({}, stdin)
#     assert refs == []
#
#     def never(sha: str) -> str:
#         raise AssertionError("looked up a tree for a pass-through ref")
#     assert push_gate.check(refs, tmp_path / "missing", never, never) == ""
#

# @pytest.mark.pure
# def test_the_repo_allowlist_names_a_reason_and_follow_up_for_each_entry():
#     entries = tomllib.loads((ROOT / "tests/known-failures.toml").read_text()).get("failure", [])
#     assert push_gate.entries((ROOT / "tests/known-failures.toml").read_text(), date.today()) == entries
#     assert all(type(entry["review_by"]) is date for entry in entries)
#     # mypy 2.x passes the edit_check hook's tests, so no entry excuses them.
#     assert not [entry["match"] for entry in entries if "test_edit_check" in entry["match"]]


# @pytest.mark.pure
# @pytest.mark.parametrize("bad", [
#     pytest.param(LISTED.replace("[[failure]]", "[failure]"), id="a-table-not-an-array"),
#     pytest.param(LISTED + 'expires = "2027-01-01"\n', id="an-unknown-key"),
#     pytest.param(LISTED.replace('kind = "test"', 'kind = "budget"'), id="an-unknown-kind"),
#     pytest.param(LISTED.replace('why = "known flake"', 'why = " "'), id="a-blank-reason"),
#     pytest.param(LISTED.replace("review_by = 2030-01-10", 'review_by = "2030-01-10"'), id="a-review-date-as-text"),
#     pytest.param(LISTED.replace("review_by = 2030-01-10", "review_by = 2030-01-10T00:00:00"), id="a-review-datetime"),
#     pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "*"), id="every-failure"),
#     pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "*::test_flake"), id="any-file"),
#     pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "wsl*"), id="no-file-before-the-wildcard"),
# ])
# def test_the_allowlist_refuses_shapes_that_excuse_too_much_or_nothing(tmp_path, bad):
#     # A refused list is a refused push with the reason, not a traceback and not a pass.
#     root = tmp_path / "checkout"
#     write_log(root, "failing", code=1, body="FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\nfail wsl 20s\n")
#     with pytest.raises(ValueError, match="known-failures.toml"):
#         gate(root, allowlist=bad)


# @pytest.mark.pure
# def test_the_allowlist_refuses_a_match_listed_twice():
#     # The second copy excuses nothing more, and outlives the fix that removes the first.
#     with pytest.raises(ValueError, match="known-failures.toml: .*listed twice.*test_flake"):
#         push_gate.entries(LISTED + LISTED, TODAY)


# @pytest.mark.pure
# def test_an_allowlist_entry_names_a_file_or_module_then_may_wildcard():
#     for match in ("skills/todo/scripts/test_todo_git.py::*", "wsl/tests/test_*.py::*::test_flake",
#                   "logic_test.LogicTests.test_*"):
#         assert push_gate.entries(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", match), TODAY)


# @pytest.mark.pure
# @pytest.mark.parametrize("match", ["wsl/*", "tests/*", "wsl/tests/*", "wsl/tests/*.py::*", "*.LogicTests.test_*", "wsl/tests/test_flaky.py"])
# def test_an_allowlist_entry_that_names_no_test_file_or_module_is_refused(match):
#     with pytest.raises(ValueError, match="names a test file or module before any wildcard"):
#         push_gate.entries(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", match), TODAY)


# @pytest.mark.pure
# def test_an_allowlist_entry_needs_a_review_date():
#     with pytest.raises(ValueError, match="known-failures.toml: .*review_by"):
#         push_gate.entries(LISTED.replace("review_by = 2030-01-10\n", ""), TODAY)


# @pytest.mark.pure
# def test_a_review_date_more_than_30_days_out_is_refused():
#     # A far date is a permanent entry by another name.
#     with pytest.raises(ValueError, match="known-failures.toml: .*review_by.*2030-02-01"):
#         push_gate.entries(LISTED.replace("2030-01-10", "2030-02-01"), TODAY)
#     assert push_gate.entries(LISTED.replace("2030-01-10", "2030-01-31"), TODAY)


# @pytest.mark.pure
# def test_an_expired_entry_no_longer_excuses_a_failure(tmp_path, capsys):
#     root = tmp_path / "checkout"
#     write_log(root, "failing", code=1, body="FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\nfail wsl 20s\n")
#     message = gate(root, allowlist=LISTED.replace("2030-01-10", "2029-12-31"))
#     assert "wsl/tests/test_flaky.py::FlakyTests::test_flake" in message
#     assert "fix the race" in message and "2029-12-31" in message
#     # The refusal names it; a separate warning would say it twice.
#     assert capsys.readouterr().err == ""


# @pytest.mark.pure
# def test_an_unused_expired_entry_only_warns(tmp_path, capsys):
#     root = tmp_path / "checkout"
#     write_log(root, "passing")
#     assert gate(root, allowlist=LISTED.replace("2030-01-10", "2029-12-31")) == ""
#     warning = capsys.readouterr().err.splitlines()
#     assert len(warning) == 1
#     assert "wsl/tests/test_flaky.py::FlakyTests::test_flake" in warning[0] and "2029-12-31" in warning[0]
#     assert gate(root) == "" and capsys.readouterr().err == ""


# @pytest.mark.pure
# def test_a_fast_log_allows_the_push(tmp_path):
#     # red-first: exempt a --fast log passed this push before; only the scoped parametrization is gone
#     root = tmp_path / "checkout"
#     write_log(root, "fast", command=FAST)
#     assert gate(root) == ""


# @pytest.mark.pure
# def test_a_fast_log_whose_suite_skipped_for_a_missing_tool_blocks(tmp_path):
#     # red-first: exempt the missing-prerequisite rule for --fast logs is unchanged
#     # --strict fails such a run itself; --fast exits 0, and no full run backs it up on every push any more.
#     root = tmp_path / "checkout"
#     write_log(root, "fast", command=FAST, body="skip bootstrap: missing: uv 0s\npass skills 30s\n")
#     assert "suite bootstrap skipped (missing: uv)" in gate(root, allowlist="")
#     # A suite --fast leaves out on purpose ran nothing by design, not for a missing tool.
#     write_log(root, "fast", command=FAST, body="skip wsl: left out under --fast (no fast tier) 0s\npass skills 30s\n")
#     assert gate(root) == ""


BOARD_UI = "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke"
BOARD_UI_RUN = "~/dotfiles/skills/shared/scripts/longrun.sh start board-ui -- " + BOARD_UI


def test_divergent_feature_board_change_still_needs_smoke_proof(passing_repo, capsys):
    root = passing_repo
    board_source = root / "av/web/src/app.ts"
    board_source.parent.mkdir(parents=True)
    board_source.write_text("export {};\n")
    git_in(root, "add", "av")
    git_in(root, "commit", "-qm", "board source")
    sha, tree = git_in(root, "rev-parse", "HEAD", "HEAD^{tree}").split()
    advance_origin_main(root)
    assert push(root, sha) == 1
    assert BOARD_UI_RUN in capsys.readouterr().err
    write_log(root, "board-ui", tree, command=BOARD_UI, body="5 passed in 10.1s\n")
    assert push(root, sha) == 0, capsys.readouterr().err


def test_the_board_smoke_command_comes_from_the_pushed_tree(passing_repo, capsys):
    """A configured command is the one the gate asks for, and a log of the default does not stand in for it."""
    root = passing_repo
    board_source = root / "av/web/src/app.ts"
    board_source.parent.mkdir(parents=True)
    board_source.write_text("export {};\n")
    (root / "test-impact.toml").write_text(
        '[managed_merge]\nboard_smoke = ["pytest", "-q", "tests/av/board_ui", "-m", "board_smoke"]\n'
        '[[unit]]\nname = "content"\nrun = "grep -q content file.txt"\n')
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "board source")
    sha, tree = git_in(root, "rev-parse", "HEAD", "HEAD^{tree}").split()
    write_log(root, "default-board-ui", tree, command=BOARD_UI, body="5 passed in 10.1s\n")
    assert push(root, sha) == 1
    assert "longrun.sh start board-ui -- pytest -q tests/av/board_ui -m board_smoke" in capsys.readouterr().err
    write_log(root, "board-ui", tree, command="pytest -q tests/av/board_ui -m board_smoke",
              body="7 passed in 3.0s\n")
    assert push(root, sha) == 0, capsys.readouterr().err


# def test_a_push_not_touching_the_board_source_needs_no_board_ui_log(repo, capsys):
#     root, _, _ = repo
#     sha = commit_units(root)
#     run_units(root)
#     assert push(root, sha) == 0, capsys.readouterr().err


def board_gate(root: Path, touches: bool = True, allowlist: str = LISTED) -> str:
    return push_gate.check(BRANCH, root, {SHA: TREE}.__getitem__, lambda sha: allowlist, lambda sha: {},
                           today=lambda: TODAY, touches_board=lambda sha: touches)


# @pytest.mark.pure
# def test_a_board_ui_log_is_judged_like_a_run_sh_log(tmp_path):
#     root = tmp_path / "checkout"
#     assert board_gate(root, touches=False) == ""
#     # A --fast log does not stand in for it, nor a different pytest selection or one on another tree.
#     write_log(root, "fast", command=FAST)
#     write_log(root, "full-board", command="uv run pytest -q -n 4 tests/av/board_ui")
#     write_log(root, "stale", tree=OTHER, command=BOARD_UI)
#     assert BOARD_UI_RUN in board_gate(root)
#     # A run in which every test skipped (no agent-browser, no Chrome, no board packages) exits 0 and proves nothing.
#     write_log(root, "board-ui", command=BOARD_UI, body="sssss\n5 skipped in 1.83s\n")
#     assert "suite board_ui skipped (missing: a prerequisite; no test passed)" in board_gate(root)
#     # Pytest subtest summaries include multi-word labels (`160 subtests passed`); they still count as passed.
#     write_log(
#         root,
#         "board-ui",
#         command=BOARD_UI,
#         body="5 passed, 1 warning, 4 subtests passed in 10.1s\n",
#     )
#     assert board_gate(root) == ""
#     failed = ("FAILED tests/av/board_ui/board_ui_cards_test.py::test_card - boom\n"
#               "1 failed, 80 passed in 30.1s\n")
#     write_log(root, "board-ui", command=BOARD_UI, code=1, body=failed)
#     message = board_gate(root)
#     assert "tests/av/board_ui/board_ui_cards_test.py::test_card" in message and BOARD_UI_RUN in message
#     listed = LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake",
#                             "tests/av/board_ui/board_ui_cards_test.py::test_card")
#     assert board_gate(root, allowlist=listed) == ""
#     # A failing exit that names no test is a failure no entry excuses.
#     write_log(root, "board-ui", command=BOARD_UI, code=1, body="INTERNALERROR> boom\n")
#     assert "suite board_ui failed with no test id it names" in board_gate(root, allowlist=listed)


# @pytest.mark.pure
# def test_board_smoke_does_not_replace_stale_web_units(tmp_path):
#     root = tmp_path / "checkout"
#     unit = "av/web/src/App.test.jsx"
#     write_log(root, "fast", command=FAST)
#     write_log(root, "board-ui", command=BOARD_UI, body="5 passed in 10.1s\n")
#     message = push_gate.check(
#         BRANCH, root, lambda sha: TREE, lambda sha: "", lambda sha: {unit: ["av/web/src/App.jsx"]},
#         today=lambda: TODAY, touches_board=lambda sha: True,
#     )
#     assert unit in message and "Vitest" in message


# @pytest.mark.pure
# def test_board_smoke_requires_journeys_that_skip_to_run(tmp_path):
#     root = tmp_path / "checkout"
#     write_log(root, "board-ui", command=BOARD_UI, body="4 passed, 1 skipped in 10.1s\n")
#     assert "1 skipped" in board_gate(root)
