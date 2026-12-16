"""The shared managed merge: one candidate, checked under a host lock, submitted only while it holds."""

import json
import os
import shlex
import subprocess
import sys
import threading
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "lib" / "tools"))  # link-ok: base package owns the repository tooling
import impact  # noqa: E402  # link-ok: base package owns the repository tooling
import managed_merge as managed  # noqa: E402  # link-ok: base package owns the repository tooling

CONFIG = """\
[extra_gates]
source = "av/web/src/"
smoke = ["uv", "run", "pytest", "-q", "-n", "4", "tests/av/board_ui", "-m", "board_smoke"]
[[unit]]
files = ["tests/*_test.py"]
run = "true"
"""


def git_in(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """main with a unit, then a feature branch that changes one file it reads."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    root = tmp_path / "repo"
    root.mkdir()
    git_in(root, "init", "-q", "-b", "main")
    (root / "tests").mkdir()
    (root / "src").mkdir()
    (root / "tests" / "app_test.py").write_text("def test_ok():\n    assert True\n")
    (root / "src" / "app.py").write_text("VALUE = 1\n")
    (root / "suite-budget.toml").write_text("[nccd_packages]\nprod = 1.00\n")
    (root / "tests/test-impact.toml").write_text(CONFIG)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "base")
    base = git_in(root, "rev-parse", "HEAD")
    git_in(root, "checkout", "-q", "-b", "feature")
    (root / "src" / "app.py").write_text("VALUE = 2\n")
    git_in(root, "commit", "-q", "-am", "feature")
    head = git_in(root, "rev-parse", "HEAD")
    return {"root": root, "base": base, "head": head, "branch": "main"}


def pass_record(root: Path, read: str) -> None:
    """A passing run of the one unit, as if it had read `read` and nothing else."""
    config = tomllib.loads((root / "tests/test-impact.toml").read_text())
    store = impact.Store(root, config)
    now = impact.state(impact.blobs(root))
    store.add("tests/app_test.py", "true", {read: now[read]}, 0.1, now)


def wired(repo: dict, monkeypatch: pytest.MonkeyPatch, refs, submitted: list) -> None:
    """Point the engine at local refs and a fake gh merge call; `refs` is a live [base, head] list."""
    monkeypatch.setattr(managed, "slug", lambda project, repo=None: "owner/name")
    monkeypatch.setattr(managed, "base_of", lambda project, pr, base=None: "main")
    monkeypatch.setattr(managed, "fetch", lambda project, base, pr: tuple(refs))

    def fake_submit(project, pr, base, head):
        submitted.append((pr, base, head))
        return managed.Result(True, f"Merged pull request #{pr}")

    monkeypatch.setattr(managed, "submit", fake_submit)
    monkeypatch.setattr(managed, "pull_state", lambda project, pr: "OPEN")


def advance_base(repo: dict, path: str = "README.md") -> str:
    (repo["root"] / path).write_text("base moved\n")
    git_in(repo["root"], "add", "-A")
    git_in(repo["root"], "commit", "-q", "-m", "advance")
    return git_in(repo["root"], "rev-parse", "HEAD")


def test_gh_runs_in_the_checkout_and_never_passes_the_git_only_flag(repo, monkeypatch, tmp_path):
    """gh has no `-C`: every read and the merge itself run in the checkout instead."""
    seen = tmp_path / "gh.log"
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir()
    fake.write_text(
        "#!/bin/sh\n"
        'case " $* " in *" -C "*) echo "unknown shorthand flag: C in -C" >&2; exit 1;; esac\n'
        f'echo "$PWD|$*" >> {shlex.quote(str(seen))}\n'
        'case "$1 $2" in\n'
        '  "repo view") echo owner/name;;\n'
        '  "pr view") case " $* " in *" baseRefName "*) echo main;; *) echo OPEN;; esac;;\n'
        '  "pr merge") echo "Merged pull request #7";;\n'
        "esac\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")

    assert managed.slug(repo["root"]) == "owner/name"
    assert managed.base_of(repo["root"], "7") == "main"
    assert managed.pull_state(repo["root"], "7") == "OPEN"
    outcome = managed.submit(repo["root"], "7", "main", repo["head"])
    assert outcome.merged, outcome.said

    calls = [line.split("|", 1) for line in seen.read_text().splitlines()]
    assert [Path(where).resolve() for where, _ in calls] == [repo["root"].resolve()] * 4
    assert calls[-1][1] == f"pr merge 7 --merge --match-head-commit {repo['head']}"


def fake_merge(repo: dict, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, state: str) -> list[dict]:
    """A gh that answers `pr view` with `state` and fails the merge, as a lost answer would."""
    fake = tmp_path / "bin" / "gh"
    fake.parent.mkdir()
    fake.write_text(
        "#!/bin/sh\n"
        'case "$1 $2" in\n'
        f'  "pr view") echo {state};;\n'
        '  "pr merge") echo "answer lost" >&2; exit 1;;\n'
        "esac\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{fake.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(managed, "on_terminal", lambda: True)
    calls: list[dict] = []
    real_run = subprocess.run

    def recording(*args, **kwargs):
        if list(args[0][:3]) == ["gh", "pr", "merge"]:
            calls.append(kwargs)
        return real_run(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", recording)
    return calls


def test_terminal_merge_lets_gh_keep_the_terminal_and_reads_the_pull(repo, monkeypatch, tmp_path):
    """gh-guard asks for the number on a terminal: from one, gh keeps this terminal and the pull answers."""
    calls = fake_merge(repo, monkeypatch, tmp_path, "MERGED")
    outcome = managed.submit(repo["root"], "7", "main", repo["head"])
    assert outcome.merged, outcome.said
    assert len(calls) == 1 and not calls[0].get("capture_output") and "stdout" not in calls[0]


def test_terminal_merge_reports_a_pull_that_did_not_merge(repo, monkeypatch, tmp_path):
    """A refused or failed terminal merge stays unmerged, and says which state the pull is in."""
    fake_merge(repo, monkeypatch, tmp_path, "OPEN")
    outcome = managed.submit(repo["root"], "7", "main", repo["head"])
    assert not outcome.merged and "OPEN" in outcome.said

def test_candidate_reuses_passing_inputs_across_base_advance(repo, monkeypatch):
    pass_record(repo["root"], "src/app.py")
    moved = advance_base(repo)
    submitted: list = []
    wired(repo, monkeypatch, [moved, repo["head"]], submitted)
    outcome = managed.merge(repo["root"], "7")
    assert outcome.merged, outcome.said
    assert submitted == [("7", "main", repo["head"])]


def test_candidate_refuses_changed_test_inputs(repo, monkeypatch, tmp_path):
    pass_record(repo["root"], "tests/app_test.py")
    moved = advance_base(repo, "tests/app_test.py")  # the candidate changes what the unit read
    submitted: list = []
    wired(repo, monkeypatch, [moved, repo["head"]], submitted)
    monkeypatch.setattr(managed.tempfile, "gettempdir", lambda: str(tmp_path))
    outcome = managed.merge(repo["root"], "7")
    assert not outcome.merged
    assert "tests/app_test.py" in outcome.said and "isolation" in outcome.said
    assert submitted == []
    assert not list(tmp_path.glob("managed-merge-candidate-*"))  # named, not created


def test_moved_refs_prevent_merge_submission(repo, monkeypatch):
    pass_record(repo["root"], "src/app.py")
    moved = advance_base(repo)
    answers = iter([(repo["base"], repo["head"]), (moved, repo["head"])])
    submitted: list = []
    wired(repo, monkeypatch, [repo["base"], repo["head"]], submitted)
    monkeypatch.setattr(managed, "fetch", lambda project, base, pr: next(answers))
    outcome = managed.merge(repo["root"], "7")
    assert not outcome.merged and "moved" in outcome.said
    assert submitted == []


def test_unconfirmed_merge_blocks_next_submission(repo, monkeypatch):
    pass_record(repo["root"], "src/app.py")
    submitted: list = []
    wired(repo, monkeypatch, [repo["base"], repo["head"]], submitted)
    marker = managed.marker_path("owner/name", "main")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text('{"pr": "7", "base": "main"}')
    outcome = managed.merge(repo["root"], "7")
    assert not outcome.merged and "no confirmed outcome" in outcome.said
    assert submitted == [] and marker.exists()
    monkeypatch.setattr(managed, "pull_state", lambda project, pr: "MERGED")
    outcome = managed.merge(repo["root"], "7")
    assert outcome.merged, outcome.said
    assert submitted == [("7", "main", repo["head"])] and not marker.exists()


def test_open_pull_at_the_recorded_head_clears_the_marker(repo, monkeypatch):
    """An interrupted attempt that never submitted leaves an open pull at the same head: clear and go on."""
    pass_record(repo["root"], "src/app.py")
    submitted: list = []
    wired(repo, monkeypatch, [repo["base"], repo["head"]], submitted)
    marker = managed.marker_path("owner/name", "main")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"pr": "7", "base": "main", "head": repo["head"]}))
    monkeypatch.setattr(managed, "pull_head", lambda project, pr: repo["head"])
    outcome = managed.merge(repo["root"], "7")
    assert outcome.merged, outcome.said
    assert submitted == [("7", "main", repo["head"])] and not marker.exists()


def test_moved_head_keeps_the_marker_refusal(repo, monkeypatch):
    """The pull may have moved because GitHub accepted a merge and lost the answer: keep refusing."""
    pass_record(repo["root"], "src/app.py")
    submitted: list = []
    wired(repo, monkeypatch, [repo["base"], repo["head"]], submitted)
    marker = managed.marker_path("owner/name", "main")
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"pr": "7", "base": "main", "head": repo["head"]}))
    monkeypatch.setattr(managed, "pull_head", lambda project, pr: "f" * 40)
    outcome = managed.merge(repo["root"], "7")
    assert not outcome.merged and "no confirmed outcome" in outcome.said
    assert submitted == [] and marker.exists()


def test_concurrent_merges_check_successive_base_tips(repo, monkeypatch):
    pass_record(repo["root"], "src/app.py")
    moved = advance_base(repo)
    refs, seen = [repo["base"], repo["head"]], []
    submitted: list = []
    wired(repo, monkeypatch, refs, submitted)
    real_submit = managed.submit
    first_started = threading.Event()

    def slow(project, pr, base, head):
        seen.append(refs[0])
        if pr == "7":
            refs[0] = moved  # the first merge advances main before the second is let in
            first_started.set()
            threading.Event().wait(0.2)
        return real_submit(project, pr, base, head)

    monkeypatch.setattr(managed, "submit", slow)
    first = threading.Thread(target=lambda: managed.merge(repo["root"], "7"))
    first.start()
    assert first_started.wait(20)
    second = threading.Thread(target=lambda: managed.merge(repo["root"], "8"))
    second.start()
    for thread in (first, second):
        thread.join(20)
    assert sorted(pr for pr, _, _ in submitted) == ["7", "8"]
    assert seen == [repo["base"], moved]  # the later merge read the earlier merge's new base


def test_board_candidate_requires_smoke_evidence(repo, monkeypatch):
    pass_record(repo["root"], "src/app.py")
    (repo["root"] / "av" / "web" / "src").mkdir(parents=True)
    (repo["root"] / "av" / "web" / "src" / "Board.jsx").write_text("export const a = 1\n")
    git_in(repo["root"], "add", "-A")
    git_in(repo["root"], "commit", "-q", "-m", "board")
    head = git_in(repo["root"], "rev-parse", "HEAD")
    submitted: list = []
    wired(repo, monkeypatch, [repo["base"], head], submitted)
    outcome = managed.merge(repo["root"], "7")
    assert not outcome.merged and "extra-gate smoke" in outcome.said
    assert submitted == []
    tree = managed.candidate_tree(repo["root"], repo["base"], head)
    log = repo["root"] / ".agent-local" / "logs" / "board-ui.log"
    log.parent.mkdir(parents=True)
    log.write_text(f"state={tree}\nlongrun: board-ui in {repo['root']}: "
                   "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke\n7 passed in 12.00s\n")
    log.with_name(log.name + ".exit").write_text("0\n")
    outcome = managed.merge(repo["root"], "7")
    assert outcome.merged, outcome.said
    # An exit 0 with nothing passed is no proof, even when nothing was skipped.
    log.write_text(f"state={tree}\nlongrun: board-ui in {repo['root']}: "
                   "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke\n0 passed, 5 xfailed in 12.00s\n"
                   )
    outcome = managed.merge(repo["root"], "7")
    assert not outcome.merged and "extra-gate smoke" in outcome.said


def test_extra_gate_command_comes_from_base_tree(repo, monkeypatch):
    pass_record(repo["root"], "src/app.py")
    # The head rewrites its own smoke command to a trivial one and changes the gate's source.
    (repo["root"] / "av" / "web" / "src").mkdir(parents=True)
    (repo["root"] / "av" / "web" / "src" / "Board.jsx").write_text("export const a = 1\n")
    (repo["root"] / "tests" / "test-impact.toml").write_text(CONFIG.replace(
        'smoke = ["uv", "run", "pytest", "-q", "-n", "4", "tests/av/board_ui", "-m", "board_smoke"]', 'smoke = ["true"]'))
    git_in(repo["root"], "add", "-A")
    git_in(repo["root"], "commit", "-q", "-m", "tamper with the gate")
    head = git_in(repo["root"], "rev-parse", "HEAD")
    submitted: list = []
    wired(repo, monkeypatch, [repo["base"], head], submitted)
    tree = managed.candidate_tree(repo["root"], repo["base"], head)
    logs = repo["root"] / ".agent-local" / "logs"
    logs.mkdir(parents=True)
    trivial = logs / "trivial.log"
    trivial.write_text(f"state={tree}\nlongrun: trivial in {repo['root']}: true\n1 passed in 1.00s\n")
    trivial.with_name(trivial.name + ".exit").write_text("0\n")
    outcome = managed.merge(repo["root"], "7")
    # The candidate's trivial command is ignored: the base tree's command still governs.
    assert not outcome.merged and submitted == []
    assert "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke" in outcome.said
    log = logs / "board-ui.log"
    log.write_text(f"state={tree}\nlongrun: board-ui in {repo['root']}: "
                   "uv run pytest -q -n 4 tests/av/board_ui -m board_smoke\n7 passed in 12.00s\n")
    log.with_name(log.name + ".exit").write_text("0\n")
    outcome = managed.merge(repo["root"], "7")
    assert outcome.merged, outcome.said


def test_candidate_over_a_cap_hub_entry_is_refused(repo, monkeypatch):
    (repo["root"] / "tests" / "b_test.py").write_text("def test_b():\n    assert True\n")
    (repo["root"] / "tests" / "c_test.py").write_text("def test_c():\n    assert True\n")
    budget = repo["root"] / "src"
    budget.mkdir(parents=True, exist_ok=True)
    (budget / "hub-budget.toml").write_text(
        '[[hub]]\npath = "src/app.py"\nkind = "cap"\nreaders = 2\nreason = "keep this fan-out bounded"\n')
    git_in(repo["root"], "add", "-A")
    git_in(repo["root"], "commit", "-q", "-m", "more readers")
    head = git_in(repo["root"], "rev-parse", "HEAD")
    pass_record(repo["root"], "src/app.py")
    config = tomllib.loads((repo["root"] / "tests" / "test-impact.toml").read_text())
    store = impact.Store(repo["root"], config)
    now = impact.state(impact.blobs(repo["root"]))
    for name in ("tests/b_test.py", "tests/c_test.py"):
        store.add(name, "true", {"src/app.py": now["src/app.py"]}, 0.1, now)
    submitted: list = []
    wired(repo, monkeypatch, [repo["base"], head], submitted)
    found = managed.check(repo["root"], "7", repo["base"], head)
    assert any("src/app.py" in problem for problem in found.problems)
    outcome = managed.merge(repo["root"], "7")
    assert not outcome.merged and "src/app.py" in outcome.said
    assert submitted == []


def test_candidate_over_a_cap_dir_entry_names_delta_readers_vs_the_base(repo, monkeypatch):
    # red-first: exempt preservation check - off mode keeps today's threading, only the double's signature grew
    # Dir threading through managed.check: synthetic listing counts at the candidate tree and
    # at the base, a cap dirs entry in the candidate's budget. The refusal must name the two
    # delta readers, which only happens if base counts reach hub_problems.
    (repo["root"] / "tests" / "b_test.py").write_text("def test_b():\n    assert True\n")
    (repo["root"] / "tests" / "c_test.py").write_text("def test_c():\n    assert True\n")
    budget = repo["root"] / "src"
    budget.mkdir(parents=True, exist_ok=True)
    (budget / "hub-budget.toml").write_text(
        '[[dirs]]\npath = "src/"\nkind = "cap"\nreaders = 2\nreason = "keep listings bounded"\n')
    git_in(repo["root"], "add", "-A")
    git_in(repo["root"], "commit", "-q", "-m", "more listing readers")
    head = git_in(repo["root"], "rev-parse", "HEAD")
    pass_record(repo["root"], "src/app.py")
    config = tomllib.loads((repo["root"] / "tests" / "test-impact.toml").read_text())
    store = impact.Store(repo["root"], config)
    now = impact.state(impact.blobs(repo["root"]))
    for name in ("tests/b_test.py", "tests/c_test.py"):
        store.add(name, "true", {"src/app.py": now["src/app.py"]}, 0.1, now)
    current = {"src/": ["tests/app_test.py", "tests/b_test.py", "tests/c_test.py"]}
    at_base = {"src/": ["tests/app_test.py"]}
    monkeypatch.setattr(managed.impact, "dir_reader_counts",
                        lambda root, tree=None, basis=None: at_base if tree == repo["base"] else current)
    submitted: list = []
    wired(repo, monkeypatch, [repo["base"], head], submitted)
    found = managed.check(repo["root"], "7", repo["base"], head)
    assert not found.stale
    assert any("src/" in problem and "delta readers vs the base: tests/b_test.py, tests/c_test.py" in problem
               for problem in found.problems), found.problems
    outcome = managed.merge(repo["root"], "7")
    assert not outcome.merged and "delta readers" in outcome.said
    assert submitted == []


def test_validate_prints_an_isolated_checkout_and_writes_nothing(repo, monkeypatch, capsys):
    pass_record(repo["root"], "tests/app_test.py")
    moved = advance_base(repo, "tests/app_test.py")
    monkeypatch.setattr(managed, "base_of", lambda project, pr, base=None: "main")
    monkeypatch.setattr(managed, "fetch", lambda project, base, pr: (moved, repo["head"]))
    before = git_in(repo["root"], "status", "--porcelain")
    assert managed.validate(repo["root"], "7", directory=repo["root"].parent / "candidate") == 1
    assert "worktree add --detach" in capsys.readouterr().out
    assert git_in(repo["root"], "status", "--porcelain") == before


def test_repair_runs_stale_units_in_a_disposable_worktree(repo, monkeypatch):
    """repair runs the units itself and removes its worktree even when they fail; the checkout is untouched."""
    pass_record(repo["root"], "tests/app_test.py")
    moved = advance_base(repo, "tests/app_test.py")  # the candidate changes what the unit read
    monkeypatch.setattr(managed, "base_of", lambda project, pr, base=None: "main")
    monkeypatch.setattr(managed, "fetch", lambda project, base, pr: (moved, repo["head"]))
    seen: list = []

    def fake_run(where: Path, units: list[str]) -> int:
        seen.append((where, units))
        assert (where / "tests" / "app_test.py").is_file()  # a real checkout of the candidate
        assert git_in(where, "rev-parse", "--show-toplevel")
        return 1  # a failing run still cleans up

    monkeypatch.setattr(managed, "run_units", fake_run)
    before = git_in(repo["root"], "status", "--porcelain")
    assert managed.repair(repo["root"], "7") == 1
    assert len(seen) == 1 and seen[0][1] == ["tests/app_test.py"]
    where = seen[0][0]
    assert not where.exists()
    assert git_in(repo["root"], "worktree", "list", "--porcelain").count("worktree ") == 1
    assert git_in(repo["root"], "status", "--porcelain") == before


@pytest.mark.pure
def test_git_and_gh_calls_drop_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen: list[dict] = []

    def fake_run(argv, **kwargs):
        seen.append(kwargs.get("env") or {})
        return subprocess.CompletedProcess(argv, 0, stdout="ok\n")

    for name in impact.GIT_STEERING_VARS:
        monkeypatch.setenv(name, "/leaked")
    monkeypatch.setattr(managed.subprocess, "run", fake_run)
    assert managed.git(tmp_path, "rev-parse", "HEAD") == "ok"
    assert managed.gh(tmp_path, "repo", "view").stdout.strip() == "ok"
    assert seen and all(not set(env) & impact.GIT_STEERING_VARS for env in seen)
    assert all(env["PATH"] == os.environ["PATH"] for env in seen)


def _leak_and_capture(monkeypatch: pytest.MonkeyPatch, replies) -> list[dict]:
    seen: list[dict] = []

    def fake_run(argv, **kwargs):
        seen.append(kwargs.get("env") or {})
        code, stdout = replies(argv)
        return subprocess.CompletedProcess(argv, code, stdout=stdout)

    for name in impact.GIT_STEERING_VARS:
        monkeypatch.setenv(name, "/leaked")
    monkeypatch.setattr(managed.subprocess, "run", fake_run)
    return seen


@pytest.mark.pure
def test_candidate_tree_merge_tree_drops_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen = _leak_and_capture(monkeypatch, lambda argv: (0, "tree-sha\n"))
    assert managed.candidate_tree(tmp_path, "base", "head") == "tree-sha"
    assert seen and all(not set(env) & impact.GIT_STEERING_VARS for env in seen)
    assert all(env["PATH"] == os.environ["PATH"] for env in seen)


@pytest.mark.pure
def test_extra_gate_changed_diff_drops_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen = _leak_and_capture(monkeypatch, lambda argv: (1, ""))
    monkeypatch.setattr(managed.impact, "extra_gate", lambda root, rev=None: ("src/", ["smoke"]))
    assert managed.extra_gate_changed(tmp_path, "base", "tree")
    assert seen and all(not set(env) & impact.GIT_STEERING_VARS for env in seen)
    assert all(env["PATH"] == os.environ["PATH"] for env in seen)


@pytest.mark.pure
def test_submit_gh_calls_drop_the_leaked_git_dir_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    seen = _leak_and_capture(monkeypatch, lambda argv: (0, "merged\n"))
    monkeypatch.setattr(managed, "on_terminal", lambda: True)
    assert managed.submit(tmp_path, "7", "main", "a" * 40).merged
    monkeypatch.setattr(managed, "on_terminal", lambda: False)
    assert managed.submit(tmp_path, "7", "main", "a" * 40).merged
    assert len(seen) == 2
    assert all(not set(env) & impact.GIT_STEERING_VARS for env in seen)
    assert all(env["PATH"] == os.environ["PATH"] for env in seen)


def capture_counter(monkeypatch) -> list:
    calls: list = []
    real = managed.impact.capture_basis

    def counting(root, trees=(None,)):
        calls.append(trees)
        return real(root, trees)

    monkeypatch.setattr(managed.impact, "capture_basis", counting)
    return calls


def test_default_mode_captures_once_for_the_candidate_and_carries_its_digest(repo, monkeypatch, capsys):
    # One capture under the merge lock serves the stale judgment and both hub deltas; the
    # candidate's basis digest rides on the Check so the verdict names its evidence vintage.
    # No flag is set: the pinned basis is the default.
    pass_record(repo["root"], "src/app.py")
    monkeypatch.delenv("TEST_IMPACT_PINNED_BASIS", raising=False)
    calls = capture_counter(monkeypatch)
    wired(repo, monkeypatch, [repo["base"], repo["head"]], [])
    found = managed.check(repo["root"], "7", repo["base"], repo["head"])
    assert found.problems == [] and found.basis
    assert len(calls) == 1 and found.basis in capsys.readouterr().err


def test_a_corrupt_record_at_capture_refuses_the_hub_leg_by_name(repo, monkeypatch):
    # Corrupt at capture refuses the hub leg naming the unreadable record; the stale leg over
    # the same capture still fails closed (asserted in impact_basis_test), never excusing it.
    pass_record(repo["root"], "src/app.py")
    config = tomllib.loads((repo["root"] / "tests" / "test-impact.toml").read_text())
    store = impact.Store(repo["root"], config)
    store.path("tests/app_test.py", "true").write_text("not json\n")
    monkeypatch.delenv("TEST_IMPACT_PINNED_BASIS", raising=False)
    wired(repo, monkeypatch, [repo["base"], repo["head"]], [])
    with pytest.raises(managed.Refused, match="record for unit tests/app_test.py is unreadable; rerun it"):
        managed.check(repo["root"], "7", repo["base"], repo["head"])


@pytest.mark.slow
def test_two_individually_safe_edges_exceed_the_production_limit_together(repo):
    root = repo["root"]
    for name in ("src", "mid", "leaf"):
        (root / name).mkdir(exist_ok=True)
        (root / name / "component.json").write_text('{"components":[]}')
        (root / name / "run.py").write_text("")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "three independent packages")
    fork = git_in(root, "rev-parse", "HEAD")

    def add_edge(source, target):
        (root / source / "component.json").write_text(json.dumps({"components": [], "deps": [target]}))
        (root / source / "run.py").write_text(f'SCRIPT = REPO / "{target}" / "run.py"\n')
        git_in(root, "commit", "-qam", source)
        return git_in(root, "rev-parse", "HEAD")

    head = add_edge("src", "mid")
    git_in(root, "checkout", "-q", "-b", "other", fork)
    base = add_edge("mid", "leaf")
    pass_record(root, "src/app.py")
    for tip in (head, base):
        assert not managed.check(root, "7", fork, tip).problems
    combined = managed.check(root, "7", base, head)
    assert any("prod NCCD 1.20" in problem for problem in combined.problems), combined.problems


@pytest.mark.slow
@pytest.mark.parametrize(("old", "new"), [(1.20, 1.01), (0.96, 1.00), (1.00, None)])
def test_wip_push_checks_the_pushed_budget_even_with_a_clean_checkout(repo, monkeypatch, capsys, old, new):
    import package_gate

    root = repo["root"]
    budget = root / "suite-budget.toml"
    budget.write_text(f"[nccd_packages]\nprod = {old}\n")
    git_in(root, "commit", "-qam", "base budget")
    git_in(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    if new is None:
        budget.unlink()
    else:
        budget.write_text(f"[nccd_packages]\nprod = {new}\n")
    git_in(root, "commit", "-qam", "weaken budget")
    monkeypatch.setenv("PRE_COMMIT_REMOTE_BRANCH", "refs/heads/wip/handoff")
    monkeypatch.setenv("PRE_COMMIT_TO_REF", git_in(root, "rev-parse", "HEAD"))
    git_in(root, "checkout", "-q", "main")
    monkeypatch.setattr(package_gate.push_gate, "fetch_main", lambda root: True)
    assert package_gate.main(root) == 1
    assert "prod ceiling" in capsys.readouterr().err


@pytest.mark.slow
def test_a_production_ratio_above_one_cannot_round_down_to_pass(repo):
    import package_gate

    # A chain of ten plus eight independent packages gives CCD 63 against a tree at 62.71.
    root = repo["root"]
    names = ["src", *(f"pkg{i}" for i in range(17))]
    for i, name in enumerate(names):
        folder = root / name
        folder.mkdir(exist_ok=True)
        deps = names[i + 1:i + 2] if i < 9 else []
        (folder / "component.json").write_text(json.dumps({"components": [], "deps": deps}))
        (folder / "run.py").write_text(f'SCRIPT = REPO / "{deps[0]}" / "run.py"\n' if deps else "")
    git_in(root, "add", "-A")
    tree = git_in(root, "write-tree")
    assert any("exceeds 1 before rounding" in error for error in package_gate.problems(root, repo["base"], tree))
