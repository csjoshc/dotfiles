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


def run_tool(root: Path, base: str | None = None, staged: bool = True) -> subprocess.CompletedProcess[str]:
    extra = (["--staged"] if staged else []) + (["--base", base] if base is not None else [])
    return subprocess.run([sys.executable, "-B", str(TOOL), *extra], cwd=root,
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
    planned = BASE.replace('kind = "classified", reason = "read by many units"',
                             'kind = "classified", plan = "split it", reason = "read by many units"')
    root = repo(tmp_path / "repo", planned)
    removed = planned.replace('{ path = "src/hub.py", kind = "classified", plan = "split it", reason = "read by many units" },\n', "")
    done = ratchet(root, removed)
    assert done.returncode == 1 and "src/hub.py is removed" in done.stderr and "still exists" in done.stderr
    (root / "src/hub.py").unlink()
    assert ratchet(root, removed).returncode == 0


def test_removing_a_planless_classified_entry_passes(tmp_path):
    # A classified entry with no plan is a derived disposition, not policy: removing it resets
    # no ceiling, so it may go while its path exists (the derived-registry migration relies on it).
    root = repo(tmp_path / "repo")
    removed = BASE.replace('{ path = "src/hub.py", kind = "classified", reason = "read by many units" },\n', "")
    assert ratchet(root, removed).returncode == 0


def test_removing_a_lockfile_entry_passes(tmp_path):
    # A lockfile is not an interface (push_gate's exclusion): its entry is ignored there, so
    # removing it resets no ceiling and needs no plan.
    lock = '{ path = "package-lock.json", kind = "classified", reason = "read by many units" },\n'
    root = repo(tmp_path / "repo", BASE[:-2] + lock + "]\n")
    (root / "package-lock.json").write_text("{}\n")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "lockfile")
    git_in(root, "update-ref", "refs/remotes/origin/main", git_in(root, "rev-parse", "HEAD"))
    assert ratchet(root, BASE).returncode == 0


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


def committed(root: Path, message: str) -> None:
    git_in(root, "commit", "-qm", message)


AHEAD = 'hub = [\n{ path = "src/hub.py", kind = "classified", reason = "many units" },\n]\n'


def budget(*entries: str) -> str:
    return "hub = [\n" + "".join(f"{entry},\n" for entry in entries) + "]\n"


HUB = '{ path = "src/hub.py", kind = "classified", reason = "many units" }'
CAP = '{ path = "src/cap.py", kind = "cap", readers = 5, reason = "main grew it" }'


def ahead_repo(root: Path) -> str:
    """A feature branch whose origin/main is ahead of the main commit it can merge.

    origin/main (M2) added a cap entry the branch and the older main commit (M1) do not have, so
    merging M1 leaves the index without it while src/cap.py exists. Returns M1.
    """
    root.mkdir(parents=True)
    git_in(root, "init", "-q", "--template=", "-b", "main")
    (root / "src").mkdir()
    (root / "src/hub.py").write_text("x = 1\n")
    (root / "src/cap.py").write_text("y = 2\n")
    (root / "hub-budget.toml").write_text(budget(HUB))
    git_in(root, "add", "-A")
    committed(root, "base")
    git_in(root, "update-ref", "refs/remotes/origin/main", git_in(root, "rev-parse", "HEAD"))
    git_in(root, "checkout", "-qb", "feature")
    (root / "src/feat.py").write_text("z = 3\n")
    git_in(root, "add", "-A")
    committed(root, "branch")
    git_in(root, "checkout", "-q", "main")
    (root / "src/mid.py").write_text("m = 1\n")
    git_in(root, "add", "-A")
    committed(root, "main mid")
    mid = git_in(root, "rev-parse", "HEAD")
    (root / "hub-budget.toml").write_text(budget(HUB, CAP))
    git_in(root, "add", "-A")
    committed(root, "main tip")
    git_in(root, "update-ref", "refs/remotes/origin/main", git_in(root, "rev-parse", "HEAD"))
    git_in(root, "checkout", "-q", "feature")
    return mid


def test_a_merge_of_main_is_judged_against_the_main_it_merged(tmp_path):
    # red-first: against origin/main the entry it added is a removal, refused; against the merged
    # parent (M1) there is no entry to lose.
    root = tmp_path / "repo"
    mid = ahead_repo(root)
    git_in(root, "merge", "--no-commit", "--no-ff", mid)
    done = run_tool(root)
    assert done.returncode == 0, done.stderr


def test_a_merge_of_main_still_refuses_a_branch_entry_without_a_plan(tmp_path):
    root = tmp_path / "repo"
    mid = ahead_repo(root)
    git_in(root, "merge", "--no-commit", "--no-ff", mid)
    (root / "hub-budget.toml").write_text(
        budget(HUB, '{ path = "src/new.py", kind = "classified", reason = "branch fan-in" }'))
    git_in(root, "add", "hub-budget.toml")
    done = run_tool(root)
    assert done.returncode == 1 and "src/new.py" in done.stderr and "no split plan" in done.stderr


def test_a_main_side_entry_after_the_branch_point_is_not_charged_to_the_branch(tmp_path):
    # No merge in progress, and no explicit --base: the default base is the merge-base with
    # origin/main, which predates the cap entry main added after the branch point, so its
    # absence on this branch is no removal. The staged judgment uses the same branch point,
    # because the index sits on HEAD.
    root = tmp_path / "repo"
    ahead_repo(root)
    done = run_tool(root)
    assert done.returncode == 0, done.stderr


def test_a_branch_entry_without_a_plan_still_refuses_against_the_merge_base(tmp_path):
    # The merge-base default does not excuse the branch's own growth: an unplanned entry the
    # branch adds after the branch point is refused, merge in progress or not.
    root = tmp_path / "repo"
    ahead_repo(root)
    done = ratchet(root, budget(HUB, '{ path = "src/new.py", kind = "classified", reason = "branch fan-in" }'))
    assert done.returncode == 1 and "src/new.py" in done.stderr and "no split plan" in done.stderr


def test_a_committed_branch_is_judged_against_the_merge_base_without_staged(tmp_path):
    # Without --staged the judged tree is HEAD itself, and the default base is still the
    # merge-base: the cap entry main added after the branch point is not a removal there.
    root = tmp_path / "repo"
    ahead_repo(root)
    done = run_tool(root, staged=False)
    assert done.returncode == 0, done.stderr


def test_an_explicit_base_is_unchanged_by_the_merge_base_default(tmp_path):
    # An explicit --base origin/main still judges against the tip, merge exemption aside:
    # with no merge in progress, origin/main's entry is still a removal on this branch.
    root = tmp_path / "repo"
    ahead_repo(root)
    done = run_tool(root, base="origin/main")
    assert done.returncode == 1 and "src/cap.py is removed" in done.stderr


def test_a_plan_cannot_be_stripped_before_deleting_the_entry(tmp_path):
    planned = BASE.replace('kind = "classified"', 'kind = "classified", plan = "split routes"')
    root = repo(tmp_path / "repo", planned)
    done = ratchet(root, BASE)
    assert done.returncode == 1 and "src/hub.py" in done.stderr and "lost its split plan" in done.stderr
    assert ratchet(root, planned.replace("split routes", "isolate handler imports")).returncode == 0
    assert ratchet(root, BASE.replace('kind = "classified"', 'kind = "cap", readers = 5')).returncode == 0
