"""The merge-queue planner: stack order, conflict classification, ceiling reconciliation, validation
wiring, and no merge of its own (lib/tools/merge_queue.py)."""  # link-ok: base package owns the repository tooling

import json
import os
import shlex
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "tools"))  # link-ok: base package owns the repository tooling
import merge_queue  # noqa: E402  # link-ok: base package owns the repository tooling

BASE = "a\nb\nc\nd\ne\nf\ng\nh\n"


def git_in(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def make_repo(tmp_path: Path) -> Path:
    """A checkout on main with a self-remote, so a pull ref can be fetched the way the planner does."""
    root = tmp_path / "repo"
    root.mkdir()
    git_in(root, "init", "-q", "--template=", "-b", "main")
    git_in(root, "config", "user.name", "Test")
    git_in(root, "config", "user.email", "test@example.invalid")
    (root / "app.txt").write_text(BASE)
    (root / "shared.txt").write_text(BASE)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "base")
    git_in(root, "remote", "add", "origin", str(root))
    git_in(root, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
    return root


def pull_branch(root: Path, number: int, name: str, base: str, edits: dict[str, str]) -> str:
    """A branch off `base` with these files changed, published as refs/pull/<number>/head."""
    git_in(root, "checkout", "-q", "-b", name, base)
    for path, text in edits.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", name)
    sha = git_in(root, "rev-parse", "HEAD")
    git_in(root, "checkout", "-q", "main")
    git_in(root, "update-ref", f"refs/pull/{number}/head", sha)
    git_in(root, "update-ref", f"refs/heads/{name}", sha)
    return sha


def fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pulls: list[dict]) -> Path:
    """A gh that answers `pr list` with `pulls` and records every call; `pr merge` is recorded too."""
    log = tmp_path / "gh.log"
    payload = tmp_path / "pulls.json"
    payload.write_text(json.dumps(pulls))
    binaries = tmp_path / "bin"
    binaries.mkdir()
    fake = binaries / "gh"
    fake.write_text(
        "#!/bin/sh\n"
        f'echo "$*" >> {shlex.quote(str(log))}\n'
        'case "$1 $2" in\n'
        f'  "pr list") cat {shlex.quote(str(payload))} ;;\n'
        f'  "pr merge") echo "MERGE $*" >> {shlex.quote(str(log))}; echo merged ;;\n'
        '  *) echo "unexpected gh: $*" >&2; exit 1 ;;\n'
        "esac\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{binaries}{os.pathsep}{os.environ['PATH']}")
    return log


def pull(number: int, head: str, base: str = "main", draft: bool = False) -> dict:
    return {"number": number, "headRefName": head, "baseRefName": base, "isDraft": draft, "title": head}


def budget_repo(tmp_path: Path, text: str) -> Path:
    """A checkout whose budget file records these ceilings, with a src/ folder for them to measure."""
    root = make_repo(tmp_path)
    (root / "budget.toml").write_text(text)
    (root / "src").mkdir()
    (root / "src" / "base.py").write_text("VALUE = 1\n")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "budget and src")
    git_in(root, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
    return root


def quiet(monkeypatch: pytest.MonkeyPatch, coupling: bool = True, run: bool = True) -> None:
    """Stand-ins for the expensive validators, so a test judges the plan around them."""
    monkeypatch.setattr(merge_queue, "validate_coupling",
                        lambda *a, **k: {"name": "coupling", "ok": coupling, "code": 0 if coupling else 1, "detail": ""})
    monkeypatch.setattr(merge_queue, "validate_impact",
                        lambda *a, **k: {"name": "impact", "ok": run, "code": 0 if run else 1, "detail": ""})


def plan(root: Path, **options) -> dict:
    return merge_queue.plan(root, merge_queue.Request(base="main", stamp="test", **options))


@pytest.mark.pure
def test_the_order_is_bottom_up_by_stack_then_by_number():
    pulls = [pull(9, "top", "middle"), pull(4, "middle", "bottom"), pull(2, "bottom", "main"), pull(7, "side", "main")]
    assert [entry["number"] for entry in merge_queue.ordered(pulls)] == [2, 7, 4, 9]


@pytest.mark.pure
def test_a_cycle_of_bases_is_refused():
    with pytest.raises(merge_queue.QueueError, match="cycle"):
        merge_queue.ordered([pull(1, "a", "b"), pull(2, "b", "a")])


@pytest.mark.pure
def test_a_bad_flag_is_a_usage_exit_three(capsys):
    assert merge_queue.main(["plan", "--no-such-flag"]) == 3
    assert "no-such-flag" in capsys.readouterr().err


def test_a_stack_merges_bottom_up_and_no_merge_command_runs(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"app.txt": "A\n" + BASE})
    pull_branch(root, 2, "feature-b", "feature-a", {"b.txt": "b\n"})
    log = fake_gh(tmp_path, monkeypatch, [pull(2, "feature-b", "feature-a"), pull(1, "feature-a")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1, 2]
    assert result["aborted"] == [] and result["exit"] == 0
    assert (Path(result["worktree"]) / "b.txt").read_text() == "b\n"
    assert result["commands"] == [
        f"python3 -B lib/tools/managed_merge.py merge {item['number']} --head {item['head']}"
        for item in result["merged"]
    ]
    assert "MERGE" not in log.read_text()  # the planner prints the commands and never runs one


def test_a_semantic_conflict_aborts_that_pull_and_continues(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"shared.txt": BASE.replace("b\n", "A-b\n", 1)})
    pull_branch(root, 2, "feature-b", "main", {"shared.txt": BASE.replace("b\n", "B-b\n", 1)})
    pull_branch(root, 3, "feature-c", "main", {"c.txt": "c\n"})
    log = fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a"), pull(2, "feature-b"), pull(3, "feature-c")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1, 3]
    assert [(entry["number"], entry["files"]) for entry in result["aborted"]] == [(2, ["shared.txt"])]
    assert "semantic conflict" in result["aborted"][0]["reason"]
    assert not result["commands"]
    assert result["exit"] == 2
    assert (Path(result["worktree"]) / "c.txt").read_text() == "c\n"
    assert "MERGE" not in log.read_text()


def test_an_aborted_pull_blocks_its_dependents(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"shared.txt": BASE.replace("b\n", "A-b\n", 1)})
    # B conflicts with A on the same line, and C is stacked on B: C's head carries B's commit.
    pull_branch(root, 2, "feature-b", "main", {"shared.txt": BASE.replace("b\n", "B-b\n", 1)})
    pull_branch(root, 3, "feature-c", "feature-b", {"c.txt": "c\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a"), pull(2, "feature-b"), pull(3, "feature-c", "feature-b")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1]
    assert [entry["number"] for entry in result["aborted"]] == [2, 3]
    assert "#2" in result["aborted"][1]["reason"] and result["exit"] == 2


def test_a_left_out_pull_blocks_its_dependents(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"a.txt": "a\n"})
    pull_branch(root, 2, "feature-b", "feature-a", {"b.txt": "b\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a", draft=True), pull(2, "feature-b", "feature-a")])
    quiet(monkeypatch)
    result = plan(root)

    assert result["merged"] == []
    assert [entry["number"] for entry in result["aborted"]] == [2]
    assert "#1 is left out (draft)" in result["aborted"][0]["reason"]


def test_include_exclude_and_drafts_are_recorded(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"a.txt": "a\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a"), pull(2, "feature-b"), pull(3, "feature-c", draft=True)])
    quiet(monkeypatch)
    result = plan(root, exclude={2})

    assert [entry["number"] for entry in result["merged"]] == [1]
    assert [(entry["number"], entry["reason"]) for entry in result["left_out"]] == [(2, "in --exclude"), (3, "draft")]


def test_a_missing_refs_pull_ref_falls_back_to_the_head_branch(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"a.txt": "a\n"})
    git_in(root, "update-ref", "-d", "refs/pull/1/head")
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1]


def test_a_pull_that_cannot_be_fetched_is_recorded_and_the_rest_continue(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"a.txt": "a\n"})
    pull_branch(root, 2, "feature-b", "main", {"b.txt": "b\n"})
    git_in(root, "update-ref", "-d", "refs/pull/1/head")
    git_in(root, "update-ref", "-d", "refs/heads/feature-a")
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a"), pull(2, "feature-b")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [2]
    assert [(entry["number"], "cannot fetch" in entry["reason"]) for entry in result["aborted"]] == [(1, True)]


def test_an_adjacent_conflict_is_semantic_under_a_plain_merge(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"app.txt": BASE.replace("c\n", "C-one\n", 1)})
    pull_branch(root, 2, "feature-b", "main", {"app.txt": BASE.replace("d\n", "D-two\n", 1)})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a"), pull(2, "feature-b")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1]
    assert [entry["number"] for entry in result["aborted"]] == [2]
    assert "plain merge" in result["aborted"][0]["reason"]
    assert result["exit"] == 2


def test_take_both_keeps_two_separated_changes(tmp_path, monkeypatch):
    target = tmp_path / "app.txt"
    target.write_text("a\nb\nc\n")
    blobs = {1: b"a\nb\nc\n", 2: b"A\nb\nc\n", 3: b"a\nb\nC\n"}
    monkeypatch.setattr(merge_queue, "stage", lambda worktree, number, path: blobs[number])
    monkeypatch.setattr(merge_queue, "stage_modes", lambda worktree, path: {1: "100644", 2: "100644", 3: "100644"})
    assert merge_queue.take_both(tmp_path, "app.txt")
    assert target.read_text() == "A\nb\nC\n"


def test_a_plain_merge_that_still_conflicts_is_refused(tmp_path, monkeypatch):
    # merge-file is the proof: repeated lines that look separable to a range guess still conflict.
    target = tmp_path / "x.txt"
    target.write_text("x\nx\ny\n")
    blobs = {1: b"x\nx\ny\n", 2: b"A\nx\ny\n", 3: b"x\nB\ny\n"}
    monkeypatch.setattr(merge_queue, "stage", lambda worktree, number, path: blobs[number])
    monkeypatch.setattr(merge_queue, "stage_modes", lambda worktree, path: {1: "100644", 2: "100644", 3: "100644"})
    assert not merge_queue.take_both(tmp_path, "x.txt")
    assert target.read_text() == "x\nx\ny\n"


def test_a_resolved_file_keeps_the_executable_bit(tmp_path, monkeypatch):
    target = tmp_path / "tool.sh"
    target.write_text("a\nb\nc\n")
    target.chmod(0o644)
    blobs = {1: b"a\nb\nc\n", 2: b"A\nb\nc\n", 3: b"a\nb\nC\n"}
    monkeypatch.setattr(merge_queue, "stage", lambda worktree, number, path: blobs[number])
    monkeypatch.setattr(merge_queue, "stage_modes", lambda worktree, path: {1: "100644", 2: "100755", 3: "100644"})
    assert merge_queue.take_both(tmp_path, "tool.sh")
    assert target.stat().st_mode & 0o100


@pytest.mark.pure
def test_a_symlink_path_is_never_replaced_by_a_regular_file(tmp_path, monkeypatch):
    target = tmp_path / "link"
    target.symlink_to("elsewhere")
    monkeypatch.setattr(merge_queue, "stage", lambda worktree, number, path: b"a\n")
    assert not merge_queue.take_both(tmp_path, "link")
    assert target.is_symlink()


@pytest.mark.parametrize(("coupling", "run"), [(False, True), (True, False)])
def test_a_failed_validation_exits_one(tmp_path, monkeypatch, coupling, run):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"a.txt": "a\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])
    quiet(monkeypatch, coupling=coupling, run=run)
    result = plan(root)

    assert not result["commands"]
    assert result["exit"] == 1
    assert [check["ok"] for check in result["validation"]] == [coupling, run]


def test_the_real_coupling_check_runs_in_the_batch(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"a.txt": "a\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])
    monkeypatch.setattr(merge_queue, "validate_impact",
                        lambda *a, **k: {"name": "impact", "ok": True, "code": 0, "detail": ""})
    result = plan(root)

    coupling = next(check for check in result["validation"] if check["name"] == "coupling")
    assert coupling["ok"] is True, coupling["detail"]


def test_the_budget_is_read_from_the_batch_worktree(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    pull_branch(root, 1, "feature-a", "main", {"a.txt": "a\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])
    seen = []

    def record(worktree, base, budget):
        seen.append(budget)
        return {"name": "coupling", "ok": True, "code": 0, "detail": ""}

    monkeypatch.setattr(merge_queue, "validate_coupling", record)
    monkeypatch.setattr(merge_queue, "validate_impact",
                        lambda *a, **k: {"name": "impact", "ok": True, "code": 0, "detail": ""})
    result = plan(root, budget=root / "suite-budget.toml")

    assert seen == [Path(result["worktree"]) / "suite-budget.toml"]


def test_a_batch_below_a_ceiling_gets_one_reconciliation_commit(tmp_path, monkeypatch):
    root = budget_repo(tmp_path, "max_nccd = 9.99\n[nccd_folders]\nsrc = 9.99\n")
    pull_branch(root, 1, "feature-a", "main", {"src/a.py": "VALUE = 2\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])
    quiet(monkeypatch)
    result = plan(root, budget=root / "budget.toml")

    assert not result["commands"]
    assert result["exit"] == 0
    lowered = result["reconcile"]["lowered"]
    assert {"repo", "src"} <= set(lowered)
    assert lowered["src"]["pulls"] == [1]
    assert result["reconcile"]["commit"]
    worktree = Path(result["worktree"])
    assert "9.99" not in (worktree / "budget.toml").read_text()
    assert git_in(worktree, "log", "-1", "--format=%s") == "chore(merge-queue): lower the coupling ceilings the batch lowered"
    assert git_in(worktree, "rev-parse", "HEAD") == result["reconcile"]["commit"]
    assert git_in(worktree, "rev-parse", "HEAD^") == result["merged"][0]["merge_commit"]  # one commit on the merge


def test_a_batch_above_a_ceiling_fails_and_names_the_folder_and_pulls(tmp_path, monkeypatch):
    root = budget_repo(tmp_path, "max_nccd = 9.99\n[nccd_folders]\nsrc = 0.01\n")
    pull_branch(root, 1, "feature-a", "main", {"src/a.py": "VALUE = 2\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])
    quiet(monkeypatch)
    result = plan(root, budget=root / "budget.toml")

    assert result["exit"] == 1
    assert result["reconcile"]["commit"] is None
    assert result["reconcile"]["raised"]["src"]["pulls"] == [1]
    detail = next(check["detail"] for check in result["validation"] if check["name"] == "coupling ceilings")
    assert "src" in detail and "#1" in detail


def test_a_batch_below_a_package_ceiling_gets_one_reconciliation_commit(tmp_path, monkeypatch):
    root = budget_repo(tmp_path, "[nccd_packages]\nprod = 9.99\n")
    pull_branch(root, 1, "feature-a", "main", {"src/a.py": "VALUE = 2\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])
    quiet(monkeypatch)
    result = plan(root, budget=root / "budget.toml")

    assert result["exit"] == 0
    lowered = result["reconcile"]["lowered"]
    assert lowered["prod"]["pulls"] == [1]
    assert result["reconcile"]["commit"]
    worktree = Path(result["worktree"])
    assert "9.99" not in (worktree / "budget.toml").read_text()


def test_a_batch_above_a_package_ceiling_fails_and_names_prod_and_pulls(tmp_path, monkeypatch):
    root = budget_repo(tmp_path, "[nccd_packages]\nprod = 0.01\n")
    pull_branch(root, 1, "feature-a", "main", {"src/a.py": "VALUE = 2\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])
    quiet(monkeypatch)
    result = plan(root, budget=root / "budget.toml")

    assert result["exit"] == 1
    assert result["reconcile"]["commit"] is None
    assert result["reconcile"]["raised"]["prod"]["pulls"] == [1]
    detail = next(check["detail"] for check in result["validation"] if check["name"] == "coupling ceilings")
    assert "prod" in detail and "#1" in detail


def test_validate_coupling_uses_package_mode_for_a_package_budget(tmp_path):
    root = budget_repo(tmp_path, "[nccd_packages]\nprod = 9.99\n")
    assert merge_queue.validate_coupling(root, "main", root / "budget.toml")["ok"] is True
    (root / "budget.toml").write_text("[nccd_packages]\nprod = 0.01\n")
    result = merge_queue.validate_coupling(root, "main", root / "budget.toml")
    assert result["ok"] is False and result["code"] == 1
    assert "budget: prod NCCD" in result["detail"]


def test_strict_runs_the_batch_worktrees_own_runner(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    (root / "tests").mkdir()
    record = tmp_path / "runner.log"
    (root / "tests" / "run.sh").write_text(
        "#!/bin/sh\n"
        f'echo "$0" >> {shlex.quote(str(record))}\n'
        f'git -C "$(dirname "$0")/.." rev-parse --show-toplevel >> {shlex.quote(str(record))}\n')
    (root / "tests" / "run.sh").chmod(0o755)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "runner")
    git_in(root, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
    pull_branch(root, 1, "feature-a", "main", {"a.txt": "a\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a")])

    fake_longrun = tmp_path / "longrun.sh"
    fake_longrun.write_text(
        "#!/bin/sh\n"
        "case \"$1\" in\n"
        "  start)\n"
        "    shift\n"
        "    while [ \"$1\" != \"--\" ]; do shift; done\n"
        "    shift\n"
        "    \"$@\" || exit $?\n"
        "    echo \"longrun: strict in .: log=/tmp/fake.log\"\n"
        "    ;;\n"
        "  wait) exit 0 ;;\n"
        "esac\n")
    fake_longrun.chmod(0o755)
    monkeypatch.setattr(merge_queue.impact, "LONGRUN", fake_longrun)
    quiet(monkeypatch)
    result = plan(root, strict=True, strict_runner=root / "tests" / "run.sh")

    strict = next(check for check in result["validation"] if check["name"] == "strict")
    assert strict["ok"] is True
    where, repo = record.read_text().splitlines()
    assert Path(where).resolve() == (Path(result["worktree"]) / "tests" / "run.sh").resolve()
    assert Path(repo).resolve() == Path(result["worktree"]).resolve()


def test_a_linked_worktree_is_refused(tmp_path):
    root = make_repo(tmp_path)
    linked = tmp_path / "linked"
    git_in(root, "worktree", "add", "-q", "-b", "other", str(linked), "main")
    with pytest.raises(merge_queue.QueueError, match="linked worktree"):
        plan(linked)


def test_strict_without_a_runner_is_a_usage_error(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git_in(root, "init", "-q", "--template=", "-b", "main")
    (root / "f").write_text("f\n")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "base")
    with pytest.raises(merge_queue.QueueError, match="strict"):
        merge_queue.plan(root, merge_queue.Request(base="main", strict=True))


HUB_BASE = ('hub = [\n'
            '{ path = "app.txt", kind = "classified", reason = "shared" },\n'
            ']\n')


def hub_repo(tmp_path: Path, text: str) -> Path:
    """A checkout carrying one hub budget and the file its entry names."""
    root = make_repo(tmp_path)
    (root / "hub-budget.toml").write_text(text)
    (root / "app.txt").write_text("app\n")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "hub budget")
    git_in(root, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
    return root


def test_a_hub_budget_conflict_readds_each_branchs_entry(tmp_path, monkeypatch):
    root = hub_repo(tmp_path, HUB_BASE)
    pull_branch(root, 1, "feature-a", "main", {
        "one.py": "one\n",
        "hub-budget.toml": HUB_BASE.replace("]\n", '{ path = "one.py", kind = "classified", plan = "split it", reason = "one" },\n]\n'),
    })
    pull_branch(root, 2, "feature-b", "main", {
        "two.py": "two\n",
        "hub-budget.toml": HUB_BASE.replace("]\n", '{ path = "two.py", kind = "classified", reason = "two" },\n]\n'),
    })
    fake_gh(tmp_path, monkeypatch, [pull(1, "feature-a"), pull(2, "feature-b")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1, 2]
    assert result["aborted"] == [] and result["exit"] == 0
    text = (Path(result["worktree"]) / "hub-budget.toml").read_text()
    for path in ("app.txt", "one.py"):
        assert f'path = "{path}"' in text
    # two.py's entry carried no plan: a derived disposition, not policy to splice.
    assert 'path = "two.py"' not in text
    assert "readers" not in text
    resolved = result["merged"][1]["resolved"]
    assert [entry["marker"] for entry in resolved] == ["mechanical (derived-file resolver: hub-budget.toml)"]


def test_a_cap_is_never_converted_or_raised_by_a_branch(tmp_path, monkeypatch):
    cap = ('hub = [\n'
           '{ path = "app.txt", kind = "cap", readers = 10, reason = "held" },\n'
           ']\n')
    root = hub_repo(tmp_path, cap)
    pull_branch(root, 1, "raise", "main", {"hub-budget.toml": cap.replace("readers = 10", "readers = 20")})
    pull_branch(root, 2, "convert", "main", {
        "hub-budget.toml": 'hub = [\n{ path = "app.txt", kind = "classified", reason = "converted" },\n]\n',
    })
    fake_gh(tmp_path, monkeypatch, [pull(1, "raise"), pull(2, "convert")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1, 2]
    text = (Path(result["worktree"]) / "hub-budget.toml").read_text()
    assert 'kind = "cap"' in text and "readers = 10" in text
    assert "classified" not in text and "readers = 20" not in text


def test_a_suite_budget_conflict_takes_the_lower_ceiling(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    budget = "# ceiling\nmax_fast_seconds = 60\nmax_disabled_cases = 0\n"
    (root / "suite-budget.toml").write_text(budget)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "suite budget")
    git_in(root, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
    pull_branch(root, 1, "fast-a", "main", {
        "suite-budget.toml": "# branch a\nmax_fast_seconds = 50\nmax_disabled_cases = 0\n",
    })
    pull_branch(root, 2, "fast-b", "main", {
        "suite-budget.toml": "# branch b\nmax_fast_seconds = 45\nmax_disabled_cases = 0\n",
    })
    fake_gh(tmp_path, monkeypatch, [pull(1, "fast-a"), pull(2, "fast-b")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1, 2]
    text = (Path(result["worktree"]) / "suite-budget.toml").read_text()
    assert tomllib.loads(text) == {"max_fast_seconds": 45, "max_disabled_cases": 0}
    assert not result["commands"]
    assert "# ceiling" in text and "branch" not in text
    assert result["merged"][1]["resolved"][0]["marker"] == \
        "mechanical (derived-file resolver: suite-budget.toml)"


def test_a_code_conflict_still_aborts(tmp_path, monkeypatch):
    root = make_repo(tmp_path)
    (root / "module.py").write_text("x = 0\n")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "module")
    git_in(root, "update-ref", "refs/remotes/origin/main", "refs/heads/main")
    pull_branch(root, 1, "code-a", "main", {"module.py": "x = 1\n"})
    pull_branch(root, 2, "code-b", "main", {"module.py": "x = 2\n"})
    fake_gh(tmp_path, monkeypatch, [pull(1, "code-a"), pull(2, "code-b")])
    quiet(monkeypatch)
    result = plan(root)

    assert [entry["number"] for entry in result["merged"]] == [1]
    assert [(entry["number"], entry["files"]) for entry in result["aborted"]] == [(2, ["module.py"])]
    assert result["exit"] == 2

def test_tightening_preserves_floor_and_scoped_ceilings(tmp_path, monkeypatch):
    def budget(floor, cap):
        return f"min_covered_fraction = {floor} # required\n[nccd_packages]\nprod = {cap}\n".encode()

    stages = [budget(0.8, 2), budget(0.85, 1.9), budget(0.92, 1.95)]
    monkeypatch.setattr(merge_queue, "stage", lambda root, i, path: stages[i-1])
    name = "suite-budget.toml"
    assert merge_queue.resolve_suite_budget(tmp_path, name)
    assert (tmp_path / name).read_bytes() == budget(0.92, 1.9)
    for invalid in (budget(0.7, 2), budget(1.2, 2), budget(0.9, -1), stages[0] + b"new = 1\n", b"invalid"):
        stages[2] = invalid
        assert merge_queue.resolve_suite_budget(tmp_path, name) is None
        assert (tmp_path / name).read_bytes() == budget(0.92, 1.9)


def test_budget_rewrites_whole_numbers_and_preserves_unchanged_formatting(tmp_path, monkeypatch):
    def budget(cap):
        return f"max_fast_seconds = {cap} # loop\nmax_strict_seconds = 2_000\n".encode()

    stages = [budget("1_200"), budget("1_100"), budget("1_000")]
    monkeypatch.setattr(merge_queue, "stage", lambda root, i, path: stages[i-1])
    name = "suite-budget.toml"
    assert merge_queue.resolve_suite_budget(tmp_path, name)
    assert (tmp_path / name).read_bytes() == budget("1000")


@pytest.mark.parametrize(("key", "invalid"), [
    ("max_fast_seconds", 0),
    ("max_strict_seconds_board", 0.9),
    ("max_stale_units", 0.5),
    ("max_smeared_units", 1.0),
    ("max_disabled_cases", -1),
])
def test_invalid_tighter_budget_is_refused(tmp_path, monkeypatch, key, invalid):
    stages = [f"{key} = {value}\n".encode() for value in (60, 40, invalid)]
    monkeypatch.setattr(merge_queue, "stage", lambda root, i, path: stages[i-1])
    assert merge_queue.resolve_suite_budget(tmp_path, "suite-budget.toml") is None
