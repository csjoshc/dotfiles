"""Unreachable hub budget entries refuse instead of passing silently (lib/tools/push_gate.py).

Split from push_gate_test.py, which sits at the 600-line ratchet ceiling; the scratch-repo
style and helpers mirror that file."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib" / "tools"))
import push_gate  # noqa: E402  # link-ok: base package owns the repository tooling

CAP = '[[hub]]\npath = "src/hub.py"\nkind = "cap"\nreaders = 2\nreason = "keep bounded"\n'


def git_in(root: Path, *args: str, stdin: str | None = None) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                           *args], input=stdin, check=True, capture_output=True, text=True).stdout.strip()


def hub_repo(root: Path, budget: str | None, path: str = "src/hub-budget.toml") -> str:
    """A scratch repo whose HEAD commits `budget` at `path` (None: no budget file) beside src/hub.py."""
    git_in(root.parent, "init", "-q", "--template=", str(root))
    (root / "src").mkdir()
    (root / "src" / "hub.py").write_text("x = 1\n")
    if budget is not None:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(budget)
    git_in(root, "add", "-A")
    git_in(root, "commit", "-qm", "budget")
    return git_in(root, "rev-parse", "HEAD")


def hub_tree_problems(root: Path, rev: str) -> list[str]:
    return push_gate.hub_problems({"src/hub.py": ["a", "b", "c"]},
                                  push_gate.hub_entries(push_gate.hub_budget_at(root, rev)))


def test_hub_budget_text_needs_exactly_the_hub_key():
    # Blank text is a tree with no budget file; anything else must carry the hub key with entries,
    # or a misspelling would silently drop every cap the file was filed to enforce.
    assert push_gate.hub_entries("") == []
    assert push_gate.hub_entries(CAP)[0]["path"] == "src/hub.py"
    for text in (CAP.replace("[[hub]]", "[[hubs]]"), "hub = []\n", "# no entries\n",
                 CAP + '\nextra = 1\n'):
        with pytest.raises(ValueError, match="hub"): push_gate.hub_entries(text)


def test_a_committed_budget_with_a_misspelled_hub_key_refuses_naming_the_file(tmp_path):
    rev = hub_repo(tmp_path / "repo", CAP.replace("[[hub]]", "[[hubs]]"))
    with pytest.raises(ValueError) as caught: hub_tree_problems(tmp_path / "repo", rev)
    assert "src/hub-budget.toml" in str(caught.value) and "top level" in str(caught.value)


def test_a_committed_empty_budget_file_refuses_naming_it(tmp_path):
    rev = hub_repo(tmp_path / "repo", "")
    with pytest.raises(ValueError, match=r"src/hub-budget\.toml: .*empty"): hub_tree_problems(tmp_path / "repo", rev)


@pytest.mark.parametrize("path", ["src/typoed.py", "./src/hub.py"], ids=["typoed", "dot-slash"])
def test_a_hub_entry_for_no_file_of_the_tree_refuses_naming_it(tmp_path, path):
    # The held counts hold every tracked file, so a path they lack caps nothing: typoed, ./-prefixed
    # or renamed away, it must refuse instead of passing over its cap.
    rev = hub_repo(tmp_path / "repo", CAP.replace("src/hub.py", path))
    problems = hub_tree_problems(tmp_path / "repo", rev)
    assert len(problems) == 1 and f"{path} has a hub entry" in problems[0]


def test_a_budget_file_below_a_folder_refuses_naming_it(tmp_path):
    rev = hub_repo(tmp_path / "repo", CAP, path="src/sub/hub-budget.toml")
    with pytest.raises(ValueError, match=r"src/sub/hub-budget\.toml"): hub_tree_problems(tmp_path / "repo", rev)


def test_hub_budget_at_an_unknown_rev_refuses(tmp_path):
    hub_repo(tmp_path / "repo", CAP)
    with pytest.raises(ValueError, match="cannot list the tree"): push_gate.hub_budget_at(tmp_path / "repo", "no-such-rev")


def test_hub_budget_reads_the_committed_tree_not_the_worktree_or_index(tmp_path):
    # A raise to 99 held only in the working tree, or only in the index, must not clear the
    # committed cap of 2 over 3 readers: hub_budget_at reads the pushed tree by git show.
    root = tmp_path / "repo"
    rev = hub_repo(root, CAP)
    assert len(hub_tree_problems(root, rev)) == 1 and "src/hub.py" in hub_tree_problems(root, rev)[0]
    (root / "src" / "hub-budget.toml").write_text(CAP.replace("readers = 2", "readers = 99"))
    assert "src/hub.py" in hub_tree_problems(root, rev)[0]
    git_in(root, "add", "src/hub-budget.toml")
    assert "src/hub.py" in hub_tree_problems(root, rev)[0]
    assert "readers = 2" in push_gate.hub_budget_at(root, rev)
