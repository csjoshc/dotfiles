"""Hub counts are derived, so two branches adding a reader merge cleanly (lib/tools/hub_budget.py).

The stored-count form is the control: two branches bumping one classified line conflict. The
derived form leaves the line alone, so the same two branches merge, and the gate judges the
combined reader set without an edit.
"""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "lib" / "tools" / "hub_budget.py"  # link-ok: the dry-run contract is the CLI's, run as the tool itself
sys.path.insert(0, str(ROOT / "lib" / "tools"))
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling

CLASSIFIED = ('hub = [\n'
              '{ path = "src/hub.py", kind = "classified", readers = 40, reason = "read by many units" },\n'
              ']\n')
CAP = ('hub = [\n'
       '{ path = "src/cap.py", kind = "cap", readers = 5, reason = "keep bounded" },\n'
       ']\n')


def git_in(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def repo(root: Path, budget: str) -> Path:
    root.mkdir(parents=True)
    git_in(root, "init", "-q", "--template=", "-b", "main")
    (root / "src").mkdir()
    (root / "src/hub.py").write_text("x = 1\n")
    (root / "hub-budget.toml").write_text(budget)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "budget")
    return root


def branch_edit(root: Path, name: str, count: int) -> None:
    """A branch that bumps the stored classified count, the hand-edited form."""
    git_in(root, "checkout", "-q", "-b", name, "main")
    path = root / "hub-budget.toml"
    path.write_text(path.read_text().replace("readers = 40", f"readers = {count}"))
    git_in(root, "commit", "-qam", f"bump to {count}")


def branch_reader(root: Path, name: str) -> None:
    """A branch that adds a reader and edits no budget line, the derived form."""
    git_in(root, "checkout", "-q", "-b", name, "main")
    (root / f"src/{name}_test.py").write_text("import src.hub\n")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", f"add {name}")


def merge(root: Path, into: str, name: str) -> subprocess.CompletedProcess[str]:
    """Merge `name` into `into`, the order two branches actually meet in."""
    git_in(root, "checkout", "-q", into)
    # The root conftest gives every test a fresh HOME, so the merge commit needs the identity here.
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           "merge", "--no-edit", name], capture_output=True, text=True)


def test_the_stored_count_form_conflicts_when_two_branches_bump_one_line(tmp_path):
    root = repo(tmp_path / "repo", CLASSIFIED)
    branch_edit(root, "one", 41)
    branch_edit(root, "two", 42)
    merged = merge(root, "one", "two")
    assert merged.returncode != 0
    assert "<<<<<<<" in (root / "hub-budget.toml").read_text()


def test_the_derived_form_merges_two_branches_adding_readers(tmp_path):
    budget = tmp_path / "hub-budget.toml"
    budget.write_text(CLASSIFIED)
    assert push_gate.hub_sync_file(budget, check=False) == ["src/hub.py"]
    assert "readers" not in budget.read_text()
    root = repo(tmp_path / "repo", budget.read_text())
    branch_reader(root, "one")
    branch_reader(root, "two")
    merged = merge(root, "one", "two")
    assert merged.returncode == 0, merged.stderr
    # Both readers survive the merge, and the gate judges their combined count with no edit.
    assert (root / "src/one_test.py").exists() and (root / "src/two_test.py").exists()
    entries = push_gate.hub_entries((root / "hub-budget.toml").read_text())
    assert push_gate.hub_problems({"src/hub.py": ["one", "two"]}, entries) == []


def test_sync_keeps_a_cap_ceiling_and_is_idempotent(tmp_path):
    budget = tmp_path / "hub-budget.toml"
    budget.write_text(CLASSIFIED + CAP)
    assert push_gate.hub_sync_file(budget, check=False) == ["src/hub.py"]
    once = budget.read_text()
    assert "readers = 5" in once and "readers = 40" not in once
    assert push_gate.hub_sync_file(budget, check=False) == []
    assert budget.read_text() == once


def test_check_mode_writes_nothing_and_reports_the_stored_count(tmp_path):
    budget = tmp_path / "hub-budget.toml"
    budget.write_text(CLASSIFIED)
    assert push_gate.hub_sync_file(budget, check=True) == ["src/hub.py"]
    assert budget.read_text() == CLASSIFIED


def test_sync_prunes_stale_recount_notes_with_the_count(tmp_path):
    # The notes described a stored number; once the count is derived they are dead weight and
    # the next reader would take them for the count still being held here.
    budget = tmp_path / "hub-budget.toml"
    budget.write_text('hub = [\n{ path = "src/hub.py", kind = "classified", readers = 40, '
                      'reason = "many readers; recounted 2026-12-07 on newest records; recounted 2026-12-07 again" },\n]\n')
    assert push_gate.hub_sync_file(budget, check=False) == ["src/hub.py"]
    text = budget.read_text()
    assert "recounted" not in text and "many readers" in text and "readers =" not in text


@pytest.mark.slow
def test_sync_dry_run_writes_nothing(tmp_path):
    # Through the command line, as the contention tests run theirs: importing hub_budget here
    # would grow the import closure of tests/repo by that module.
    root = repo(tmp_path / "repo", CLASSIFIED)
    done = subprocess.run([sys.executable, "-B", str(TOOL),
                           "sync", "hub-budget.toml", "--dry-run"], cwd=root,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert (root / "hub-budget.toml").read_text() == CLASSIFIED, "a dry run must not mutate the checkout"
