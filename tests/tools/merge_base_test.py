"""The merge exemption's base picker (lib/tools/merge_base.py) on real merges."""
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib/tools"))


def base_module():
    """Imported inside a call: import closure counts only module-scope imports, so testing the
    helper does not grow the test tree's closure by the module it tests."""
    import merge_base
    return merge_base


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                          *args], check=True, capture_output=True, text=True).stdout.strip()


def two_sides(root: Path) -> tuple[str, str]:
    """A repo with main at M and branch `feature` one commit off an earlier base; returns (M, feature)."""
    git(root, "init", "-q", "--template=", "-b", "main")
    (root / "base.txt").write_text("base\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "base")
    git(root, "checkout", "-qb", "feature")
    (root / "branch.txt").write_text("branch\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "branch")
    feature = git(root, "rev-parse", "HEAD")
    git(root, "checkout", "-q", "main")
    (root / "main.txt").write_text("main\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "main")
    main = git(root, "rev-parse", "HEAD")
    git(root, "update-ref", "refs/remotes/origin/main", main)
    return main, feature


def test_merging_main_into_a_branch_returns_the_main_parent(tmp_path):
    main, _ = two_sides(tmp_path)
    git(tmp_path, "checkout", "-q", "feature")
    git(tmp_path, "merge", "--no-ff", "-m", "merge main", "main")
    assert base_module().main_parent(tmp_path) == main


def test_merging_a_branch_into_main_is_not_exempt(tmp_path):
    _, feature = two_sides(tmp_path)
    git(tmp_path, "merge", "--no-ff", "-m", "merge branch", feature)
    assert base_module().main_parent(tmp_path) is None


def test_a_plain_commit_has_no_main_parent(tmp_path):
    two_sides(tmp_path)
    assert base_module().main_parent(tmp_path) is None
    assert base_module().staged_main_parent(tmp_path) is None


def test_staged_merge_reads_merge_head(tmp_path):
    main, _ = two_sides(tmp_path)
    git(tmp_path, "checkout", "-q", "feature")
    git(tmp_path, "merge", "--no-commit", "--no-ff", "main")
    assert base_module().staged_main_parent(tmp_path) == main
