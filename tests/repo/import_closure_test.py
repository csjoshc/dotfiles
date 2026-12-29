"""lib/tools/import_closure.py: a test tree may not reach more of the package than it did on the base.

The check is driven as the hook runs it, a subprocess over a throwaway git repo, so the test imports
nothing from the tool: a test that imported it would itself grow its tree's closure, which is the
thing under test.
"""
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "lib/tools/import_closure.py"


def write(repo: Path, path: str, text: str) -> None:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
                   check=True, capture_output=True, timeout=30)


def commit(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "tree")


def run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", str(SCRIPT), *args], cwd=repo, capture_output=True,
                          text=True, timeout=120)


def reached(result: subprocess.CompletedProcess) -> int:
    match = re.search(r"(\d+) package modules reached", result.stdout)
    assert match, result.stdout + result.stderr
    return int(match.group(1))


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A package with two modules, and one test tree reaching the first of them."""
    git(tmp_path, "init", "-q")
    write(tmp_path, "pkg/__init__.py", "")
    write(tmp_path, "pkg/a.py", "VALUE = 1\n")
    write(tmp_path, "pkg/b.py", "VALUE = 2\n")
    write(tmp_path, "tests/unit/test_x.py", "from pkg.a import VALUE\n\ndef test_x():\n    assert VALUE\n")
    commit(tmp_path)
    return tmp_path


def test_a_new_import_grows_a_test_tree_and_fails(tree: Path):
    write(tree, "tests/unit/test_x.py", "from pkg.a import VALUE\nfrom pkg.b import VALUE as OTHER\n")
    git(tree, "add", "-A")
    result = run(tree, "--base", "HEAD")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAIL tests/unit/: 1 -> 2, grew by 1: pkg/b.py" in result.stdout, result.stdout


def test_an_unchanged_or_smaller_closure_passes(tree: Path):
    assert run(tree, "--base", "HEAD").returncode == 0
    write(tree, "tests/unit/test_x.py", "def test_x():\n    assert True\n")
    git(tree, "add", "-A")
    result = run(tree, "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "no test tree reaches more" in result.stdout


def test_a_function_local_import_does_not_count(tree: Path):
    write(tree, "tests/unit/test_x.py", "def test_x():\n    from pkg.b import VALUE\n    assert VALUE\n")
    git(tree, "add", "-A")
    result = run(tree, "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr


def test_the_closure_is_transitive_through_the_package(tree: Path):
    write(tree, "pkg/a.py", "from pkg.b import VALUE\n")
    commit(tree)
    result = run(tree, "--base", "HEAD~1")  # at HEAD~1 nothing reached b
    assert result.returncode == 1, result.stdout + result.stderr
    assert "pkg/b.py" in result.stdout


def test_a_module_rename_with_the_same_closure_passes(tree: Path):
    # The path set changes but the count does not: a rename is not import-surface growth.
    (tree / "pkg/a.py").rename(tree / "pkg/c.py")
    write(tree, "tests/unit/test_x.py", "from pkg.c import VALUE\n")
    git(tree, "add", "-A")
    result = run(tree, "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "no test tree reaches more" in result.stdout


def test_a_shared_test_helper_counts_a_package_module_once(tree: Path):
    write(tree, "tests/unit/test_y.py", "from pkg.a import VALUE\n")
    commit(tree)
    result = run(tree, "--base", "HEAD")
    assert reached(result) == 1, result.stdout


def test_a_docstring_only_package_init_counts_no_module(tree: Path):
    # A package init with no module-scope imports pulls nothing in, so reaching it reaches no module.
    write(tree, "pkg/__init__.py", '"""The pkg package."""\n')
    commit(tree)
    write(tree, "tests/unit/test_x.py", "import pkg\n")
    git(tree, "add", "-A")
    result = run(tree, "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr
    assert reached(result) == 0, result.stdout


def test_splitting_a_package_init_into_a_submodule_is_count_neutral(tree: Path):
    # The fat init imports pkg.a; moving its code to a submodule that imports pkg.a and leaving a
    # docstring-only init behind reaches the same modules. The importing init counts itself, so the
    # pair before the split reaches the init and pkg.a.
    write(tree, "pkg/__init__.py", '"""The pkg package."""\nimport pkg.a\nVALUE = pkg.a.VALUE\n')
    write(tree, "tests/unit/test_x.py", "from pkg import VALUE\n")
    commit(tree)
    before = run(tree, "--base", "HEAD")
    assert before.returncode == 0, before.stdout + before.stderr
    assert reached(before) == 2, before.stdout
    write(tree, "pkg/supervisor.py", "from pkg.a import VALUE\n")
    write(tree, "pkg/__init__.py", '"""The pkg package."""\n')
    write(tree, "tests/unit/test_x.py", "from pkg.supervisor import VALUE\n")
    git(tree, "add", "-A")
    result = run(tree, "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr
    assert reached(result) == reached(before), result.stdout


def test_a_package_init_import_counts_for_a_tree_that_reaches_it(tree: Path):
    # `from pkg.a import VALUE` runs pkg/__init__.py too, so growth there is the tree's growth.
    write(tree, "tests/unit/test_x.py", "from pkg.a import VALUE\n")
    commit(tree)
    write(tree, "pkg/__init__.py", "import pkg.b\n")
    git(tree, "add", "-A")
    result = run(tree, "--base", "HEAD")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "pkg/b.py" in result.stdout, result.stdout


def test_staged_judges_the_index_not_the_working_tree(tree: Path):
    write(tree, "tests/unit/test_z.py", "def test_z():\n    assert True\n")
    commit(tree)
    # An unstaged import, and a staged change in the same tree so it is judged.
    write(tree, "tests/unit/test_x.py", "from pkg.a import VALUE\nfrom pkg.b import VALUE as OTHER\n")
    write(tree, "tests/unit/test_z.py", "# staged comment\ndef test_z():\n    assert True\n")
    git(tree, "add", "tests/unit/test_z.py")
    result = run(tree, "--staged", "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr
    git(tree, "add", "tests/unit/test_x.py")
    result = run(tree, "--staged", "--base", "HEAD")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "pkg/b.py" in result.stdout


def test_staged_against_origin_main_finds_growth_from_an_earlier_commit(tree: Path):
    # The hook's base: origin/main at the fixture tree. Growth lands in one commit, an unrelated
    # commit follows with a clean index, and the staged check still judges the branch as a whole.
    git(tree, "update-ref", "refs/remotes/origin/main", "HEAD")
    write(tree, "tests/unit/test_x.py", "from pkg.a import VALUE\nfrom pkg.b import VALUE as OTHER\n")
    commit(tree)
    write(tree, "notes.txt", "unrelated\n")
    commit(tree)
    result = run(tree, "--staged")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "FAIL tests/unit/: 1 -> 2, grew by 1: pkg/b.py" in result.stdout, result.stdout


def test_staged_against_origin_main_passes_without_growth(tree: Path):
    git(tree, "update-ref", "refs/remotes/origin/main", "HEAD")
    write(tree, "tests/unit/test_x.py", "# a comment\nfrom pkg.a import VALUE\n")
    commit(tree)
    result = run(tree, "--staged")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "no test tree reaches more" in result.stdout


def test_each_test_tree_is_discovered_and_named(tree: Path):
    write(tree, "tests/other/test_y.py", "from pkg.b import VALUE\n")
    commit(tree)
    result = run(tree, "--base", "HEAD")
    assert "2 test trees judged" in result.stdout, result.stdout


def test_a_moved_test_does_not_lower_the_union(tree: Path):
    write(tree, "pkg/big.py", "X = 1\n")
    write(tree, "tests/unit/test_x.py", "from pkg.big import X\n")
    commit(tree)
    before = run(tree, "--base", "HEAD")
    assert before.returncode == 0, before.stdout + before.stderr
    (tree / "tests/moved").mkdir()
    (tree / "tests/unit/test_x.py").rename(tree / "tests/moved/test_x.py")
    git(tree, "add", "-A")
    moved = run(tree, "--base", "HEAD")
    # The new tree has no baseline; the union still reaches pkg/big.py, so the move buys nothing.
    assert moved.returncode == 0, moved.stdout + moved.stderr
    assert reached(moved) == reached(before)
    assert "tests/moved/ is new since" in moved.stdout
    # A further import in the moved tree is still counted, through the union.
    write(tree, "pkg/fresh.py", "Y = 1\n")
    write(tree, "tests/moved/test_x.py", "from pkg.big import X\nfrom pkg.fresh import Y\n")
    git(tree, "add", "-A")
    grown = run(tree, "--base", "HEAD")
    assert grown.returncode == 1, grown.stdout + grown.stderr
    assert "all test trees" in grown.stdout and "pkg/fresh.py" in grown.stdout


def test_a_missing_base_fails_open(tree: Path):
    result = run(tree, "--base", "origin/nope")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "no origin/nope commit" in result.stderr


@pytest.mark.slow
def test_the_real_tree_passes_against_head():
    result = run(REPO, "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_merge_is_judged_against_both_parents(tmp_path: Path):
    # Each side grows its test tree by one module; the merge reaches both and grows nothing.
    git(tmp_path, "init", "-q", "-b", "trunk")
    write(tmp_path, "pkg/__init__.py", "")
    for name in ("a", "b", "c"):
        write(tmp_path, f"pkg/{name}.py", "VALUE = 1\n")
    write(tmp_path, "tests/unit/test_x.py", "from pkg.a import VALUE\n")
    commit(tmp_path)
    git(tmp_path, "branch", "side")
    write(tmp_path, "tests/unit/test_x.py", "from pkg.a import VALUE\nfrom pkg.b import VALUE as OTHER\n")
    commit(tmp_path)
    git(tmp_path, "checkout", "-q", "side")
    write(tmp_path, "tests/unit/test_y.py", "from pkg.a import VALUE\nfrom pkg.c import VALUE as OTHER\n")
    commit(tmp_path)
    git(tmp_path, "merge", "--no-commit", "--no-ff", "trunk")
    result = run(tmp_path, "--staged", "--base", "HEAD")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "and its other parent" in result.stdout, result.stdout
    # A module neither parent reached is still growth the merge brought.
    write(tmp_path, "pkg/d.py", "VALUE = 4\n")
    write(tmp_path, "tests/unit/test_x.py",
          "from pkg.a import VALUE\nfrom pkg.b import VALUE as OTHER\nfrom pkg.d import VALUE as FOURTH\n")
    git(tmp_path, "add", "-A")
    result = run(tmp_path, "--staged", "--base", "HEAD")
    assert result.returncode == 1, result.stdout
    assert "pkg/d.py" in result.stdout, result.stdout
