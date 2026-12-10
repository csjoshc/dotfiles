"""A branch push needs every test-impact unit its change reaches to have passed (lib/tools/push_gate.py)."""  # link-ok: base package owns the repository tooling

import re
import shutil
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest
from shared_tree import build_once_for

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "tools"))
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling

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
# The gate section the base (origin/main) tree carries: the push gate reads its source and
# smoke command from there, never from the pushed tree.
GATE_CONFIG = ('[extra_gates]\nsource = "av/web/src/"\n'
               'smoke = ["uv", "run", "pytest", "-q", "-n", "4", "tests/av/board_ui", "-m", "board_smoke"]\n'
               '[[unit]]\nname = "content"\nrun = "grep -q content file.txt"\n')


def write_log(root: Path, name: str, tree: str = TREE, command: str = "tests/run.sh --strict",
              code: int | None = 0, body: str = "pass wsl 20s\n", ran_in: Path | None = None, pid: str = "") -> Path:
    """A longrun.sh log in root's .agent-local/logs, of `command` started in `ran_in` (default: root).
    For an unfinished run, pid holds the contents of its optional .pid sidecar."""
    logs = root / ".agent-local/logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / f"{name}.log"
    log.write_text(f"state={tree}\nlongrun: {name} in {ran_in or root}: {command} \n{body}")
    if code is not None:
        (logs / f"{name}.log.exit").write_text(f"{code}\n")
    elif pid:
        (logs / f"{name}.log.pid").write_text(pid + "\n")
    return log


@pytest.mark.pure
@pytest.mark.parametrize(("unit", "touches_gate"), [
    ("wsl", False), ("windows", False), ("skills/hooks/adapters/omp/merge-gate.test.ts", False),
    ("av/web/src/fixture-board.test.jsx", True),
])
def test_no_log_covers_a_stale_unit(tmp_path, unit, touches_gate):
    write_log(tmp_path, "fast", command=FAST, body="pass bootstrap 20s\n")

    if touches_gate:
        write_log(tmp_path, "board-ui", command=BOARD_UI, body="5 passed in 1.0s\n")

    def check(stale):
        return push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: "", lambda _: stale,
                               touches_gate=lambda _: touches_gate,
                               smoke_of=lambda _: BOARD_UI.split(), source_of=lambda _: "av/web/src/")

    error = check({unit: []})
    assert "impact.py run" in error and unit in error  # link-ok: base package owns the repository tooling
    # Nor does a strict log that ran that suite: only the unit's own record counts.
    write_log(tmp_path, "strict", body=f"pass {unit} 20s\n")
    assert check({unit: []}) == error
    assert ".agent-local/logs" not in error
    if touches_gate:
        assert "stale Vitest units" in error
        assert check({}) == ""


def git_in(root: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           *args], input=stdin, check=True, capture_output=True, text=True).stdout.strip()


def fetched(root: Path) -> bool:
    """A fetch of origin main that found nothing new; no test reaches a remote."""
    return True


def push(root: Path, sha: str, fetch=fetched) -> int:
    # No repair by default: these cases judge the plan, and a real refresh would start a run in the repo.
    return push_gate.main({}, f"refs/heads/feature {sha} refs/heads/feature {ZERO}\n", root, fetch,
                          refresh_tree=lambda root, tree: (False, ""))


def build_repo(root: Path) -> None:
    """A branch one commit past origin/main; file.txt is a path no group covers."""
    git_in(root.parent, "init", "-q", "--template=", str(root))
    (root / "tests").mkdir(parents=True)
    (root / "tests/test-impact.toml").write_text(GATE_CONFIG)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "base")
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


def advance_main_with_config(root: Path, config: str) -> str:
    """origin/main gains a commit whose selected config is `config`, as a merged base change would give."""
    main_tip = git_in(root, "rev-parse", "refs/remotes/origin/main")
    git_in(root, "checkout", "-q", main_tip)
    (root / "tests/test-impact.toml").write_text(config)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "base gate config")
    tip = git_in(root, "rev-parse", "HEAD")
    git_in(root, "update-ref", "refs/remotes/origin/main", tip)
    git_in(root, "checkout", "-q", "-")
    return tip


def test_push_with_a_stale_unit_is_refused_with_the_command(repo, capsys):
    root = repo
    sha = commit_units(root)
    assert push(root, sha) == 1
    err = capsys.readouterr().err
    assert push_gate.RUN_IMPACT in err
    assert "content: no passing run recorded" in err


@pytest.mark.pure
def test_a_stale_push_starts_the_catch_up_and_passes_once_the_records_land(tmp_path):
    reads = iter([{"wsl": ["file.txt"]}, {}])
    asked = []

    def repair(sha):
        asked.append(sha)
        return True, ""

    assert push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: "", lambda _: next(reads),
                           repair=repair) == ""
    assert asked == [SHA]


@pytest.mark.pure
def test_preflight_problems_surface_in_a_refusal_without_changing_the_verdict(tmp_path):
    def check(stale):
        return push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: "", lambda _: stale,
                               preflight_of=lambda _: ["docker is unreachable (start Docker Desktop or colima start)"])
    error = check({"wsl": ["file.txt"]})
    assert "wsl" in error and "start Docker Desktop or colima start" in error and "preflight" in error
    assert check({}) == "", "preflight problems alone do not refuse in this ticket"


@pytest.mark.pure
def test_a_catch_up_still_running_is_named_below_the_refusal(tmp_path):
    error = push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: "",
                            lambda _: {"wsl": ["file.txt"]},
                            repair=lambda sha: (False, "push-gate: it is still running in the background (log)"))
    assert "impact.py run" in error and "still running in the background (log)" in error


def test_refresh_starts_the_queued_run_and_asks_for_a_reread(tmp_path, monkeypatch):
    root = tmp_path / "checkout"
    logs = root / ".agent-local/logs"
    logs.mkdir(parents=True)
    calls, tree = tmp_path / "calls", "b" * 40
    fake = tmp_path / "longrun.sh"
    fake.write_text("#!/bin/sh\n"
                    f'echo "$@" >> "{calls}"\n'
                    'case "$1" in\n'
                    f'  state) echo "state={tree}" ;;\n'
                    f'  start) echo "longrun: started impact pid=1 log={logs}/impact-1.log eta=~1m" ;;\n'
                    '  wait) exit 0 ;;\n'
                    'esac\n')
    fake.chmod(0o755)
    monkeypatch.setattr(push_gate.impact, "LONGRUN", fake)
    assert push_gate.refresh(root, tree) == (True, "")
    assert "start impact" in calls.read_text()


def test_refresh_refuses_a_checkout_holding_other_content(tmp_path, monkeypatch):
    fake = tmp_path / "longrun.sh"
    fake.write_text('#!/bin/sh\necho "state=cccc"\n')
    fake.chmod(0o755)
    monkeypatch.setattr(push_gate.impact, "LONGRUN", fake)
    repaired, note = push_gate.refresh(tmp_path, "b" * 40)
    assert repaired is False and "content other than this commit" in note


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
    env = {"PRE_COMMIT_REMOTE_BRANCH": "refs/heads/feature", "PRE_COMMIT_TO_REF": sha,
           "PRE_COMMIT_LOCAL_BRANCH": "refs/heads/feature"}
    assert push_gate.main(env, "", root, fetched) == 0, capsys.readouterr().err
    # A record is of the content a unit read, not of a tree: a later origin/main does not age it.
    advance_origin_main(root)
    assert push(root, sha) == 0, capsys.readouterr().err
    git_in(root, "rebase", "-q", "origin/main")
    rebased = git_in(root, "rev-parse", "HEAD")
    assert rebased != sha
    assert push(root, rebased) == 0, capsys.readouterr().err
    (root / "file.txt").write_text("content, edited\n")
    git_in(root, "commit", "-qam", "edit")
    assert push(root, git_in(root, "rev-parse", "HEAD")) == 1
    assert "content: file.txt" in capsys.readouterr().err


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


def commit_units(root: Path) -> str:
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "tests/test-impact.toml").write_text(GATE_CONFIG)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "--allow-empty", "-m", "units")
    return git_in(root, "rev-parse", "HEAD")


def run_units(root: Path) -> None:
    subprocess.run([sys.executable, "-B", str(ROOT / "lib/tools/impact.py"), "run"], cwd=root, check=True,
                   capture_output=True)


@pytest.mark.pure
@pytest.mark.parametrize("bad", [
    pytest.param(LISTED.replace("[[failure]]", "[failure]"), id="a-table-not-an-array"),
    pytest.param(LISTED + 'expires = "2027-01-01"\n', id="an-unknown-key"),
    pytest.param(LISTED.replace('kind = "test"', 'kind = "budget"'), id="an-unknown-kind"),
    pytest.param(LISTED.replace('why = "known flake"', 'why = " "'), id="a-blank-reason"),
    pytest.param(LISTED.replace("review_by = 2030-01-10", 'review_by = "2030-01-10"'), id="a-review-date-as-text"),
    pytest.param(LISTED.replace("review_by = 2030-01-10", "review_by = 2030-01-10T00:00:00"), id="a-review-datetime"),
    pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "*"), id="every-failure"),
    pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "*::test_flake"), id="any-file"),
    pytest.param(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", "wsl*"), id="no-file-before-the-wildcard"),
])
def test_the_allowlist_refuses_shapes_that_excuse_too_much_or_nothing(bad):
    with pytest.raises(ValueError, match=r"known-failures\.toml"):
        push_gate.entries(bad, TODAY)


@pytest.mark.pure
def test_the_allowlist_refuses_a_match_listed_twice():
    # The second copy excuses nothing more, and outlives the fix that removes the first.
    with pytest.raises(ValueError, match="known-failures.toml: .*listed twice.*test_flake"):  # link-ok: base package owns the repository tooling
        push_gate.entries(LISTED + LISTED, TODAY)


@pytest.mark.pure
def test_an_allowlist_entry_names_a_file_or_module_then_may_wildcard():
    for match in ("skills/todo/scripts/test_todo_git.py::*", "wsl/tests/test_*.py::*::test_flake",
                  "logic_test.LogicTests.test_*"):
        assert push_gate.entries(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", match), TODAY)


@pytest.mark.pure
@pytest.mark.parametrize("match", ["wsl/*", "tests/*", "wsl/tests/*", "wsl/tests/*.py::*", "*.LogicTests.test_*", "wsl/tests/test_flaky.py"])
def test_an_allowlist_entry_that_names_no_test_file_or_module_is_refused(match):
    with pytest.raises(ValueError, match="names a test file or module before any wildcard"):
        push_gate.entries(LISTED.replace("wsl/tests/test_flaky.py::FlakyTests::test_flake", match), TODAY)


@pytest.mark.pure
def test_an_allowlist_entry_needs_a_review_date():
    with pytest.raises(ValueError, match="known-failures.toml: .*review_by"):
        push_gate.entries(LISTED.replace("review_by = 2030-01-10\n", ""), TODAY)


@pytest.mark.pure
def test_a_review_date_more_than_30_days_out_is_refused():
    # A far date is a permanent entry by another name.
    with pytest.raises(ValueError, match="known-failures.toml: .*review_by.*2030-02-01"):
        push_gate.entries(LISTED.replace("2030-01-10", "2030-02-01"), TODAY)
    assert push_gate.entries(LISTED.replace("2030-01-10", "2030-01-31"), TODAY)


@pytest.mark.pure
def test_an_expired_entry_no_longer_excuses_a_failure(tmp_path, capsys):
    root = tmp_path / "checkout"
    write_log(root, "failing", command=BOARD_UI, code=1,
              body="FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\n1 failed in 1.0s\n")
    message = board_gate(root, allowlist=LISTED.replace("2030-01-10", "2029-12-31"))
    assert "wsl/tests/test_flaky.py::FlakyTests::test_flake" in message
    assert "fix the race" in message and "2029-12-31" in message
    # The refusal names it; a separate warning would say it twice.
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_an_unused_expired_entry_only_warns(tmp_path, capsys):
    root = tmp_path / "checkout"
    write_log(root, "passing", command=BOARD_UI, body="5 passed in 1.0s\n")
    assert board_gate(root, allowlist=LISTED.replace("2030-01-10", "2029-12-31")) == ""
    warning = capsys.readouterr().err.splitlines()
    assert len(warning) == 1
    assert "wsl/tests/test_flaky.py::FlakyTests::test_flake" in warning[0] and "2029-12-31" in warning[0]
    assert board_gate(root) == "" and capsys.readouterr().err == ""


BOARD_UI = "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke"
BOARD_UI_RUN = str(push_gate.impact.LONGRUN) + " start board-ui -- " + BOARD_UI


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


@pytest.mark.parametrize("allowlist_path", ("utils/tools/known-failures.toml", "lib/tools/known-failures.toml"))
def test_push_reads_allowlist_from_the_pushed_tree(passing_repo, capsys, allowlist_path):
    root = passing_repo
    board_source = root / "av/web/src/app.ts"
    board_source.parent.mkdir(parents=True)
    board_source.write_text("export {};\n")
    allowlist = root / allowlist_path
    allowlist.parent.mkdir(parents=True)
    allowlist.write_text(LISTED.replace("2030-01-10", date.today().isoformat()))
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "board change with allowlist")
    sha, tree = git_in(root, "rev-parse", "HEAD", "HEAD^{tree}").split()
    write_log(root, "board-ui", tree, command=BOARD_UI, code=1,
              body="FAILED wsl/tests/test_flaky.py::FlakyTests::test_flake - boom\n1 failed in 1.0s\n")
    assert push(root, sha) == 0, capsys.readouterr().err


def test_extra_gate_candidate_tamper_is_ignored(passing_repo, capsys):
    """The pushed tree rewrites its own smoke command to a trivial one: the base tree's command still
    governs, so a log of the trivial command does not stand in for it."""
    root = passing_repo
    board_source = root / "av/web/src/app.ts"
    board_source.parent.mkdir(parents=True)
    board_source.write_text("export {};\n")
    (root / "tests").mkdir(parents=True, exist_ok=True)
    (root / "tests/test-impact.toml").write_text('[extra_gates]\nsource = "av/web/src/"\n'
        'smoke = ["true"]\n'
        '[[unit]]\nname = "content"\nrun = "grep -q content file.txt"\n')
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "board source")
    sha, tree = git_in(root, "rev-parse", "HEAD", "HEAD^{tree}").split()
    write_log(root, "trivial", tree, command="true", body="1 passed in 1.0s\n")
    assert push(root, sha) == 1
    err = capsys.readouterr().err
    assert BOARD_UI_RUN in err and "start board-ui -- true" not in err
    write_log(root, "board-ui", tree, command=BOARD_UI, body="7 passed in 3.0s\n")
    assert push(root, sha) == 0, capsys.readouterr().err


def test_extra_gate_missing_key_refuses(passing_repo, capsys):
    """The base tree names a source but no smoke command: the push refuses naming the missing key."""
    root = passing_repo
    sha = git_in(root, "rev-parse", "HEAD")
    advance_main_with_config(root, '[extra_gates]\nsource = "av/web/src/"\n'
                                   '[[unit]]\nname = "content"\nrun = "grep -q content file.txt"\n')
    assert push(root, sha) == 1
    assert "[extra_gates] smoke is missing" in capsys.readouterr().err


def test_extra_gate_explicitly_disabled_skips(passing_repo, capsys):
    """enabled = false in the base config is the explicit disable: a source-touching change
    needs no smoke log."""
    root = passing_repo
    advance_main_with_config(root, '[extra_gates]\nenabled = false\n'
                                   '[[unit]]\nname = "content"\nrun = "grep -q content file.txt"\n')
    board_source = root / "av/web/src/app.ts"
    board_source.parent.mkdir(parents=True)
    board_source.write_text("export {};\n")
    git_in(root, "add", "av")
    git_in(root, "commit", "-qm", "board source")
    sha = git_in(root, "rev-parse", "HEAD")
    assert push(root, sha) == 0, capsys.readouterr().err


def board_gate(root: Path, allowlist: str = LISTED) -> str:
    return push_gate.check(BRANCH, root, {SHA: TREE}.__getitem__, lambda sha: allowlist, lambda sha: {},
                           today=lambda: TODAY, touches_gate=lambda sha: True,
                           smoke_of=lambda sha: BOARD_UI.split(), source_of=lambda sha: "av/web/src/")


MISSING_PREREQ = """
[[failure]]
kind = "missing_prereq"
match = "wsl"
why = "docker is unreachable"
follow_up = "rerun the wsl units once docker is back"
review_by = 2030-01-10
"""


def docker_gate(tmp_path, stale, allowlist=MISSING_PREREQ, down=True, launchers=("wsl",), own=None,
                board=False, give_own=True, **kw):
    if own is None:
        own = {name: [] for name in stale}
    extra = {"own_reasons_of": lambda _: own} if give_own else {}
    return push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: allowlist, lambda _: stale,
                           today=lambda: TODAY, touches_gate=lambda _: board,
                           smoke_of=lambda _: BOARD_UI.split(), source_of=lambda _: "av/web/src/",
                           docker_down=lambda: down, launchers_of=lambda _: set(launchers), **extra, **kw)


@pytest.mark.pure
def test_docker_down_with_exact_entries_excuses_only_container_staleness(tmp_path, capsys):
    stale = {"wsl": ["nested unit checks/sum.check: src/sum.sh"]}
    assert docker_gate(tmp_path, stale, launchers=("wsl", "windows")) == ""
    err = capsys.readouterr().err
    assert "refs/heads/feature" in err and "wsl" in err and "Docker unreachable" in err and "2030-01-10" in err
    # Excusal skips only the stale refusal: a hub refusal over the same tree still refuses.
    message = docker_gate(tmp_path, stale, hubs_of=lambda _: {"src/hub.py": ["a", "b", "c"]},
                          hub_budget_of=lambda _: CAP)
    assert "src/hub.py" in message and "no passing run on this commit" not in message
    capsys.readouterr()


@pytest.mark.pure
def test_docker_up_or_a_non_container_unit_still_refuses(tmp_path, capsys):
    stale = {"wsl": ["src/sum.sh"]}
    up = docker_gate(tmp_path, stale, down=False)
    assert "wsl" in up and "impact.py run" in up and "missing_prereq entry" not in up
    assert "excused" not in capsys.readouterr().err
    # Even with an exact entry, a stale unit the pushed tree does not launch is not excused.
    both = MISSING_PREREQ + MISSING_PREREQ.replace('match = "wsl"', 'match = "content"')
    message = docker_gate(tmp_path, {"wsl": ["src/sum.sh"], "content": ["file.txt"]}, allowlist=both,
                          own={"wsl": [], "content": []})
    assert "content" in message and "no passing run on this commit" in message
    capsys.readouterr()


@pytest.mark.pure
def test_an_expired_missing_prereq_entry_excuses_nothing(tmp_path, capsys):
    message = docker_gate(tmp_path, {"wsl": ["src/sum.sh"]},
                          allowlist=MISSING_PREREQ.replace("2030-01-10", "2029-12-31"))
    assert "'wsl' expired on 2029-12-31" in message and "rerun the wsl units once docker is back" in message
    assert "further commit" in message
    assert capsys.readouterr().err == "", "the refusal names the expired entry, so no second warning"


@pytest.mark.pure
@pytest.mark.parametrize("match", ["w*", "wsl/*", "wsl/", "*", "wsl::*?"])
def test_a_missing_prereq_match_with_a_wildcard_is_refused(match):
    with pytest.raises(ValueError, match="missing_prereq"):
        push_gate.entries(MISSING_PREREQ.replace('match = "wsl"', f'match = "{match}"'), TODAY)
    exact = MISSING_PREREQ.replace('match = "wsl"', 'match = "av/web/src/widget.test.jsx"')
    assert push_gate.entries(exact, TODAY)


@pytest.mark.pure
def test_excused_staleness_does_not_excuse_the_board(tmp_path, capsys):
    message = docker_gate(tmp_path, {"wsl": ["nested unit checks/sum.check: src/sum.sh"]}, board=True)
    assert "changes av/web/src/" in message and "extra gate smoke" in message
    assert "test-impact unit(s) have no passing run" not in message
    assert "Docker unreachable" in capsys.readouterr().err


@pytest.mark.pure
def test_docker_down_does_not_excuse_a_launchers_own_runner_change(tmp_path, capsys):
    refused = docker_gate(tmp_path, {"wsl": ["tests/run.sh"]}, own={"wsl": ["tests/run.sh"]})
    assert "tests/run.sh" in refused
    assert "no entry excuses a launcher's own changed inputs" in refused
    assert "rerun" in refused and "once Docker is back" in refused
    assert "excused" not in capsys.readouterr().err
    # The same launcher stale only by inside propagation excuses again (AC-1's other direction).
    assert docker_gate(tmp_path, {"wsl": ["nested unit checks/sum.check: src/sum.sh"]},
                       own={"wsl": []}) == ""
    assert "Docker unreachable" in capsys.readouterr().err
    # Without own_reasons_of there is no proof the staleness is propagated, so nothing is excused.
    refused = docker_gate(tmp_path, {"wsl": ["src/sum.sh"]}, give_own=False)
    assert "wsl" in refused and "no passing run on this commit" in refused
    capsys.readouterr()


CAP = '[[hub]]\npath = "src/hub.py"\nkind = "cap"\nreaders = 2\nreason = "keep bounded"\n'

def hub_expect(tmp_path, counts, budget, needles=(), stale=None, absent=()):
    error = push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: "", lambda _: stale or {},
                            today=lambda: TODAY, hubs_of=lambda _: counts, hub_budget_of=lambda _: budget)
    assert (error == "" if not needles else all(n in error for n in needles)) and all(n not in error for n in absent), error
    return error

def test_push_over_a_cap_hub_entry_refuses_naming_the_entry_and_readers(tmp_path): hub_expect(tmp_path, {"src/hub.py": ["a", "b", "c"]}, CAP, needles=("src/hub.py", "1 reader(s) past its count", "narrow"), absent=("past its count: c", "delta readers"))

def test_push_at_a_cap_hub_entry_count_passes(tmp_path): hub_expect(tmp_path, {"src/hub.py": ["a", "b"]}, CAP)

def test_push_over_a_classified_hub_without_an_entry_update_passes(tmp_path): hub_expect(tmp_path, {"src/hub.py": ["a", "b", "c"]}, CAP.replace('kind = "cap"', 'kind = "classified"'))

def test_push_at_a_classified_hubs_updated_count_passes(tmp_path): hub_expect(tmp_path, {"src/hub.py": ["a", "b", "c"]}, CAP.replace('kind = "cap"', 'kind = "classified"').replace("readers = 2", "readers = 3").replace("keep bounded", "shared invariant, recorded"))

def test_push_with_an_unlisted_fifty_one_reader_file_refuses_naming_add_or_narrow(tmp_path): hub_expect(tmp_path, {"src/new.py": [f"u{n}" for n in range(51)]}, "", needles=("src/new.py", "classified", "narrow"))

def test_push_with_an_unlisted_fifty_reader_file_passes(tmp_path): hub_expect(tmp_path, {"src/new.py": [f"u{n}" for n in range(50)]}, "")

def test_push_without_a_passing_record_defers_to_the_repair_run_rather_than_the_hub_gate(tmp_path): hub_expect(tmp_path, {"src/hub.py": ["a", "b"]}, CAP, needles=("some_unit", "no passing run"), stale={"some_unit": []}, absent=("src/hub.py", "hub"))

def test_push_with_a_renamed_hub_entry_moved_in_the_same_change_passes(tmp_path): hub_expect(tmp_path, {"src/moved_hub.py": ["a", "b"]}, CAP.replace("src/hub.py", "src/moved_hub.py"))

def test_push_with_a_malformed_hub_entry_refuses_naming_it(tmp_path):
    bad = [CAP.replace('reason = "keep bounded"', 'reason = "keep bounded"\nextra = 1'), CAP.replace('kind = "cap"\n', ""), CAP.replace('kind = "cap"', 'kind = "open"'),
           CAP.replace("readers = 2", "readers = 0"), CAP.replace("readers = 2", 'readers = "2"'), CAP + CAP]
    for budget in bad:
        with pytest.raises(ValueError, match=r"hub-budget\.toml: .*src/hub\.py"): hub_expect(tmp_path, {"src/hub.py": ["a"]}, budget)
    with pytest.raises(ValueError, match="both or neither"): push_gate.check(BRANCH, tmp_path, {SHA: TREE}.__getitem__, lambda _: "", lambda _: {}, hubs_of=lambda _: {})
