"""todo.py's drive and feature rules on records built by hand: no Git, no process.

hand_built.py holds the records; test_todo_git.py checks that a real repository gives the same ones.
The expected texts are what the verbs printed for these states when gather() still judged what it read.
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


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def edit(path, old, new):
    """Replace text that must be there, so a changed fixture cannot turn a case into a no-op."""
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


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


@pytest.mark.parametrize("state", hand_built.FEATURE_STATES)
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


@pytest.mark.parametrize("problem", REFUSALS)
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


def test_ticket_lookup_by_id_skips_scratch_and_symlinks(root):
    # red-first: exempt preservation; the lookup rule did not change, its test left real git
    hand_built.drive_files(root)
    tickets = root / hand_built.TICKETS
    (tickets / "named").mkdir()
    (tickets / "b.md").rename(tickets / "named/b.md")
    copy = (tickets / "named/b.md").read_bytes()
    (tickets / "tdd").mkdir()
    (tickets / "tdd/duplicate.md").write_bytes(copy)
    (root / "elsewhere").mkdir()
    (root / "elsewhere/duplicate.md").write_bytes(copy)
    (tickets / "escape").symlink_to(root / "elsewhere", target_is_directory=True)
    (tickets / "alias.md").symlink_to(tickets / "named/b.md")
    assert [ticket.path for ticket in build(root).tickets] == [tickets / "a.md", tickets / "named/b.md"]
    (tickets / "named/duplicate.md").write_bytes(copy)
    with pytest.raises(todo.TodoError) as refusal:
        build(root)
    assert str(refusal.value) == "B: expected one ticket by id, found 2; add an explicit Path"


def test_status_lists_only_the_drives_tickets(root):
    # red-first: exempt preservation; this is status's output for the example drive before the split
    dag = hand_built.drive_files(root)
    (root / hand_built.TICKETS / "foreign.md").write_text("---\nid: [broken\n---\n")
    before = snapshot(root)
    lines = todo.status(build(root)).splitlines()
    assert lines[:5] == [f"Primary: {root}/repo", f"Feature-Worktree: {root}/feature", "Feature-Branch: feature",
                         f"Baseline-Log: {dag.parent}/base.log", "Feature identity: OK"]
    row = ("\tStage=NEW\tstate=ready\tWorktree=no\tBuilder-Result=-\tReview=-\tLanded=-"
           "\tScratch=no\tLanding-Log=-\tKind=implementation")
    assert [line for line in lines if "\tStage=" in line] == ["A" + row, "B" + row]
    assert snapshot(root) == before


def test_briefs_carry_the_ticket_inputs(root):
    # red-first: exempt preservation; the briefs are unchanged, the feature tip now reaches them from a record
    hand_built.drive_files(root)
    tickets = root / hand_built.TICKETS
    sha = "b" * 40
    edit(tickets / "a.md", "Stage: NEW", f"Stage: BUILD\nWorktree: {root}/other\nBranch: other\nBase: {sha}\n"
         f"Builder-Result: COMPLETE {sha} (2026-11-05T12:00:00Z)\nReport: {root}/report.md")
    before = snapshot(root)
    facts = build(root)
    facts.templates = TEMPLATES
    review = todo.brief(facts, "review", ["A"])
    assert f"**Ticket:** {tickets}/a.md\n" in review and f"**Commit:** {sha}\n" in review
    assert snapshot(root) == before
    edit(tickets / "a.md", "Stage: BUILD", "Stage: COMPLETE")
    edit(tickets / "b.md", "Stage: NEW", "Stage: NEW\nType: integration-gate")
    edit(tickets / "b.md", "Depends-On: []", "Depends-On: [A]")
    before = snapshot(root)
    facts = build(root)
    facts.templates = TEMPLATES
    gate = todo.brief(facts, "gate", ["B"])
    assert f"**Slice tickets:** {tickets}/a.md\n" in gate and "GATE B: PASS" in gate
    assert f"**Feature worktree:** {root}/feature at {hand_built.TIP}\n" in gate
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


def test_status_warns_when_the_baseline_log_is_of_no_tree_the_branch_holds(root):
    log = hand_built.drive_files(root).parent / "base.log"

    def warnings(facts, seen):
        lines = todo.status(facts, seen).splitlines()
        found = [number for number, line in enumerate(lines) if line.startswith("WARNING: ")]
        # The warning follows the feature's identity, before the tickets.
        assert found in ([], [5]) and lines[4].startswith("Feature identity: ")
        return [lines[number].removeprefix("WARNING: ") for number in found]

    # The feature holds the candidate, one commit past the default branch.
    facts = build(root, feature_tip=hand_built.CANDIDATE)
    assert set(BASELINE) == set(hand_built.baseline_states())
    for state, (line, _) in hand_built.baseline_states().items():
        log.unlink(missing_ok=True)
        if line is not None:
            log.write_text(f"{line}\nsuite output\n")
        seen, warning = hand_built.baseline_seen(state), BASELINE[state].format(log=log)
        assert warnings(facts, seen) == ([warning] if warning else []), state
        # Git is asked for the branch's trees only where the record holds them; the rest is read from the log.
        if seen.held is None:
            assert todo.observe_baseline(facts) == seen, state
    # With no origin/HEAD the commit where the feature left the default branch is unknown: only the tip counts.
    adrift = build(root, feature_tip=hand_built.CANDIDATE, default="")
    log.write_text(f"state={hand_built.TIP_TREE}\n")
    seen = todo.observe_baseline(adrift)
    assert seen == todo.BaselineSeen(first=f"state={hand_built.TIP_TREE}")
    assert warnings(adrift, seen) == [STALE.format(first=f"state={hand_built.TIP_TREE}", tree=hand_built.TREE)]
    # A feature that is no linked worktree has no tree to compare the log with: nothing is read, nothing warned.
    hand_built.drive_files(root / "unlinked", "never-added")
    unlinked = build(root / "unlinked", "never-added")
    assert todo.observe_baseline(unlinked) is None and warnings(unlinked, None) == []
    # Status asked without what it read of the log warns of nothing.
    assert warnings(facts, None) == []
