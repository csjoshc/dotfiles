"""The contention ratchet refuses shared-interface growth without a split plan (lib/tools/contention.py).

Runs the real command line in scratch repos: the test never imports the tool, so the
import-closure ratchet that it enforces is not itself grown by testing it.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "lib" / "tools" / "contention.py"

BASE = ('hub = [\n'
        '{ path = "src/hub.py", kind = "classified", reason = "read by many units" },\n'
        '{ path = "src/cap.py", kind = "cap", readers = 5, reason = "keep bounded" },\n'
        ']\n')


def git_in(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           *args], check=True, capture_output=True, text=True).stdout.strip()


def repo(root: Path, budget: str = BASE) -> Path:
    root.mkdir(parents=True)
    git_in(root, "init", "-q", "--template=", "-b", "main")
    (root / "src").mkdir()
    (root / "src/hub.py").write_text("x = 1\n")
    (root / "src/cap.py").write_text("y = 2\n")
    (root / "hub-budget.toml").write_text(budget)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "budget")
    # The ratchet's reference is origin/main, as in a working checkout.
    git_in(root, "update-ref", "refs/remotes/origin/main", git_in(root, "rev-parse", "HEAD"))
    return root


def run_tool(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", str(TOOL), "--staged"], cwd=root,
                          capture_output=True, text=True)


def ratchet(root: Path, budget: str) -> subprocess.CompletedProcess[str]:
    """Stage `budget` and judge it against origin/main."""
    (root / "hub-budget.toml").write_text(budget)
    git_in(root, "add", "-A")
    return run_tool(root)


def test_a_new_shared_interface_without_a_plan_is_refused(tmp_path):
    root = repo(tmp_path / "repo")
    done = ratchet(root, BASE.replace('reason = "read by many units"',
                                     'reason = "read by many units" },\n{ path = "src/new.py", kind = "classified", reason = "new fan-in"'))
    assert done.returncode == 1
    assert "src/new.py" in done.stderr and "no split plan" in done.stderr


def test_a_new_shared_interface_with_a_plan_passes(tmp_path):
    root = repo(tmp_path / "repo")
    done = ratchet(root, BASE.replace('reason = "read by many units"',
                                     'reason = "read by many units" },\n{ path = "src/new.py", kind = "classified", plan = "split routes from handlers", reason = "new fan-in"'))
    assert done.returncode == 0, done.stderr


def test_a_new_dirs_entry_needs_a_plan(tmp_path):
    root = repo(tmp_path / "repo")
    listed = BASE + 'dirs = [\n{ path = "src/", kind = "classified", reason = "listing" },\n]\n'
    done = ratchet(root, listed)
    assert done.returncode == 1 and "src/ is a new shared-interface dirs entry" in done.stderr
    planned = listed.replace('reason = "listing"', 'reason = "listing", plan = "split the fixture tree"')
    assert ratchet(root, planned).returncode == 0


def test_a_raised_cap_is_refused_and_a_lowered_one_passes(tmp_path):
    root = repo(tmp_path / "repo")
    done = ratchet(root, BASE.replace("readers = 5", "readers = 6"))
    assert done.returncode == 1 and "raises its cap 5 -> 6" in done.stderr
    assert ratchet(root, BASE.replace("readers = 5", "readers = 4")).returncode == 0


def test_a_cap_turned_classified_needs_a_plan(tmp_path):
    root = repo(tmp_path / "repo")
    loosened = BASE.replace('{ path = "src/cap.py", kind = "cap", readers = 5, reason = "keep bounded" }',
                            '{ path = "src/cap.py", kind = "classified", reason = "keep bounded" }')
    done = ratchet(root, loosened)
    assert done.returncode == 1 and "went from a cap" in done.stderr
    assert ratchet(root, loosened.replace('reason = "keep bounded"',
                                          'reason = "keep bounded", plan = "split the request path"')).returncode == 0


def test_a_cap_raised_through_a_classified_flip_is_refused(tmp_path):
    # The two-commit bypass: origin/main holds cap 5; one commit loosens it to classified with a
    # plan, the next turns it back into a cap at 1000. Comparing with HEAD alone would see no
    # ceiling on the second commit, so the base ceiling is what must be compared.
    root = repo(tmp_path / "repo")
    loosened = BASE.replace('{ path = "src/cap.py", kind = "cap", readers = 5, reason = "keep bounded" }',
                            '{ path = "src/cap.py", kind = "classified", plan = "split it", reason = "keep bounded" }')
    assert ratchet(root, loosened).returncode == 0
    git_in(root, "commit", "-qm", "loosen the cap")
    raised = loosened.replace('kind = "classified", plan = "split it"', 'kind = "cap", readers = 1000')
    done = ratchet(root, raised)
    assert done.returncode == 1 and "raises its cap 5 -> 1000" in done.stderr


def test_removing_an_entry_is_refused_until_its_path_is_gone(tmp_path):
    root = repo(tmp_path / "repo")
    removed = BASE.replace('{ path = "src/hub.py", kind = "classified", reason = "read by many units" },\n', "")
    done = ratchet(root, removed)
    assert done.returncode == 1 and "src/hub.py is removed" in done.stderr and "still exists" in done.stderr
    (root / "src/hub.py").unlink()
    assert ratchet(root, removed).returncode == 0


def test_tightening_a_classified_entry_to_a_cap_passes(tmp_path):
    root = repo(tmp_path / "repo")
    tightened = BASE.replace('{ path = "src/hub.py", kind = "classified", reason = "read by many units" }',
                             '{ path = "src/hub.py", kind = "cap", readers = 3, reason = "bounded now" }')
    assert ratchet(root, tightened).returncode == 0


def test_deleting_a_budget_file_is_refused_while_its_paths_exist(tmp_path):
    root = repo(tmp_path / "repo")
    (root / "hub-budget.toml").unlink()
    git_in(root, "add", "-A")
    done = run_tool(root)
    assert done.returncode == 1 and "hub-budget.toml is deleted" in done.stderr
    # Once every path it listed is gone from the tree, the file may go with them.
    (root / "src/hub.py").unlink()
    (root / "src/cap.py").unlink()
    git_in(root, "add", "-A")
    assert run_tool(root).returncode == 0


def test_an_initial_commit_has_no_base_and_passes(tmp_path):
    root = tmp_path / "fresh"
    root.mkdir()
    git_in(root, "init", "-q", "--template=", "-b", "main")
    (root / "hub-budget.toml").write_text(BASE)
    git_in(root, "add", "-A")
    done = run_tool(root)
    assert done.returncode == 0 and "nothing to ratchet" in done.stderr


def test_a_path_listed_in_two_budget_files_is_refused(tmp_path):
    root = repo(tmp_path / "repo")
    (root / "src/hub-budget.toml").write_text('hub = [\n{ path = "src/hub.py", kind = "classified", reason = "again" },\n]\n')
    git_in(root, "add", "-A")
    done = run_tool(root)
    assert done.returncode == 1 and "listed in both" in done.stderr
