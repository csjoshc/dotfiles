"""todo.py's drive and feature rules on records built by hand: no Git, no process.

hand_built.py holds the records; test_todo_git.py checks that the rules conclude the same from a real
repository in each state. The expected texts are what the verbs print for these states.
"""

import importlib
import sys
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")

pytestmark = pytest.mark.pure

edit, snapshot = hand_built.edit, hand_built.snapshot

TEMPLATES = (Path(__file__).resolve().parents[1] / "references/execution-templates.md").read_text()
A_PATH = ".agent-local/tickets/a.md"


@pytest.fixture
def root(tmp_path):
    return tmp_path.resolve()


def build(root, state="healthy", feature_tip="", **differs):
    """Facts as gather builds them: the drive on disk and the hand-built records of one repository state.
    feature_tip is the feature's commit once it moved on; differs changes fields of the feature record."""
    dag = root / hand_built.DAG
    records = hand_built.feature_state(state, root, feature_tip=feature_tip)
    header, entries = todo.parse_dag(dag.read_text())
    return todo.drive_facts(dag, header, entries, records.worktrees, replace(records.seen, **differs))


# What status prints after "Feature identity: FAIL: " for each state; "" where it prints OK.
IDENTITY = {
    "healthy": "",
    "primary-as-feature": "Feature-Worktree {root}/repo is not a linked worktree of {root}/repo",
    "another-branch": "Feature-Branch feature is not checked out at {root}/feature (found elsewhere)",
    "detached": "Feature-Branch feature is not checked out at {root}/feature (found detached HEAD)",
    "dirty": "Feature-Worktree {root}/feature is not clean",
    "default-branch": "Feature-Branch feature is a default branch",
    "never-added": "Feature-Worktree {root}/absent is not a linked worktree of {root}/repo",
    "directory-gone": "Feature-Worktree {root}/feature is not a linked worktree of {root}/repo",
}


@pytest.mark.parametrize("state", [next(iter(hand_built.FEATURE_STATES))])
def test_feature_errors_name_each_broken_identity(root, state):
    # red-first: exempt preservation; these are the texts status printed when gather() judged the feature itself
    hand_built.drive_files(root, state)
    facts = build(root, state)
    error = IDENTITY[state].format(root=root)
    assert facts.feature_errors == ((error,) if error else ())
    assert todo.status(facts).splitlines()[4] == "Feature identity: " + (f"FAIL: {error}" if error else "OK")


REFUSALS = {
    "missing-header": "DAG header missing; add lines:\nFeature-Worktree: <absolute path>\n"
                      "Feature-Branch: <branch name>\nBaseline-Log: <absolute path>",
    "ambiguous-id": "B: expected one ticket by id, found 2; add an explicit Path",
    "outside-path": "A: invalid ticket path: ../outside.md",
    "symlink": "symlink ticket path: {tickets}/link.md",
    "mismatched-id": "{tickets}/c.md: expected id A, found C",
    "missing-ticket": "cannot read {tickets}/missing.md: "
                      "[Errno 2] No such file or directory: '{tickets}/missing.md'",
    "foreign-dependency": "dependency C is not in this DAG",
    "cycle": "dependency cycle at A",
    "duplicate-field": "duplicate field: Stage",
}


@pytest.mark.parametrize("problem", [next(iter(REFUSALS))])
def test_an_invalid_drive_refuses_with_its_reason(root, problem):
    # red-first: exempt preservation; these are the reasons status gave for each drive before the split
    dag = hand_built.drive_files(root)
    tickets = root / hand_built.TICKETS
    if problem == "missing-header":
        dag.write_text("| Ticket | Intent |\n|---|---|\n| A | one |\n")
    elif problem == "ambiguous-id":
        (tickets / "duplicate.md").write_bytes((tickets / "b.md").read_bytes())
    elif problem == "outside-path":
        edit(dag, A_PATH, "../outside.md")
    elif problem == "symlink":
        # The target is a well-formed ticket A, so only the rule on the path can refuse it.
        (root / "outside.md").write_bytes((tickets / "a.md").read_bytes())
        (tickets / "link.md").symlink_to(root / "outside.md")
        edit(dag, A_PATH, ".agent-local/tickets/link.md")
    elif problem == "mismatched-id":
        edit(dag, A_PATH, ".agent-local/tickets/c.md")
    elif problem == "missing-ticket":
        edit(dag, A_PATH, ".agent-local/tickets/missing.md")
    elif problem == "foreign-dependency":
        edit(tickets / "a.md", "Depends-On: []", "Depends-On: [C]")
    elif problem == "cycle":
        edit(tickets / "a.md", "Depends-On: []", "Depends-On: [B]")
        edit(tickets / "b.md", "Depends-On: []", "Depends-On: [A]")
    else:
        edit(tickets / "a.md", "Stage: NEW", "Stage: NEW\nStage: BUILD")
    before = snapshot(root)
    with pytest.raises(todo.TodoError) as refusal:
        build(root)
    assert str(refusal.value) == REFUSALS[problem].format(tickets=tickets)
    assert snapshot(root) == before








STALE = ("Baseline-Log is stale: its first line is {first!r}, the tree of neither the feature tip (state={tree}) nor "
         "an earlier commit the branch holds; run the baseline on the tip, or name a finished log of that tree")
# What status prints after "WARNING: " for each state of the baseline log; "" where it prints no warning.
BASELINE = {
    "tip": "",
    "earlier-commit": "",
    "another-tree": STALE.format(first="state=base", tree=hand_built.TREE),
    "no-log": "missing Baseline-Log: {log}",
}


