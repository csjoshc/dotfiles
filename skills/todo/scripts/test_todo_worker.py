"""todo.py's worker, write-check and dispatch rules on records built by hand: no Git, no process.

hand_built.py holds the records; test_todo_git.py checks that the rules conclude the same from a real
repository in each state. The expected texts are what dispatch and record print for these states.
"""

import importlib
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")

pytestmark = pytest.mark.pure

edit, snapshot, ticket, paths = hand_built.edit, hand_built.snapshot, hand_built.ticket, hand_built.paths

TIP, SHA, MOVED = hand_built.TIP, hand_built.SHA, hand_built.MOVED
REGISTRATION = "foreign, locked or ambiguous registration: {worker} / feature-a"
SHAPE = "branch must be Base or one commit past Base with matching rebased patch: feature-a"
REPORT = "{worker}/.agent-local/reviews/A-report.md"


@pytest.fixture
def root(tmp_path):
    """The example drive, ready to dispatch, in a repository that exists only as hand-built records."""
    root = tmp_path.resolve()
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    return root


def dispatched(root, lines=""):
    """Ticket A as dispatch leaves it, then the frontmatter lines a later verb or the case adds."""
    hand_built.dispatch(root)
    if lines:
        edit(ticket(root), 'Stage: "BUILD"', 'Stage: "BUILD"\n' + lines.format(**paths(root)))


def plan(root, ids, workers, gone=False, **observed):
    """What dispatch plans when each ticket's worker is in the named state, with the files read beside Git.
    A refusal while the facts are judged is dispatch's refusal too."""
    states = {name: hand_built.worker_state(state, root, name, **files) for name, (state, files) in workers.items()}
    return todo.plan_dispatch(hand_built.write_facts(root, ids, states, **observed), ids, gone)


def refusal(root, ids, workers, gone=False, **observed):
    before = snapshot(root)
    with pytest.raises(todo.TodoError) as refused:
        plan(root, ids, workers, gone, **observed)
    assert snapshot(root) == before
    return str(refused.value)


# problem: the worker's state, the files read beside Git, and the errors the worker carries.
OWNERSHIP: dict[str, tuple[str, dict[str, Any], list[str]]] = {
    "fresh": ("fresh", {}, []),
    "one-commit": ("one-commit", {}, []),
    "never-dispatched": ("absent", {}, []),
    "recorded-branch-differs": ("one-commit", {"entered": False},
                                ["worker ownership differs: expected {worker} on feature-a"]),
    "branch-registered-elsewhere": ("foreign-registration", {}, [REGISTRATION]),
    "path-registered-to-another-branch": ("taken-path", {}, [REGISTRATION]),
    "locked": ("locked", {}, [REGISTRATION]),
    "detached": ("detached", {}, [REGISTRATION]),
    "unregistered-path": ("path-only", {}, ["foreign worker path: {worker}"]),
    "another-branch-checked-out": ("another-branch", {}, ["worker is on another branch: {worker}"]),
    "log-of-a-later-attempt": ("one-commit", {"entered": False, "landing_exit": "1\n"},
                               ["foreign Landing-Log attempt: {reports}/A-2-failed.log"]),
}


@pytest.mark.parametrize("problem", [next(iter(OWNERSHIP))])
def test_worker_errors_name_each_ownership_problem(root, problem):
    state, files, errors = OWNERSHIP[problem]
    if problem != "never-dispatched":
        dispatched(root, "Landing-Log: {reports}/A-2-failed.log" if problem == "log-of-a-later-attempt" else "")
    if problem == "recorded-branch-differs":
        edit(ticket(root), "feature-a", "other")
    facts = hand_built.write_facts(root, ["A"], {"A": hand_built.worker_state(state, root, **files)})
    assert facts.workers["A"].errors == [error.format(**paths(root)) for error in errors]


def test_a_worker_path_git_does_not_register_is_foreign_without_a_look_inside(root):
    # Nothing is looked at inside a path Git does not register, so the record of one holds no answer about
    # a .git file, and the path is foreign all the same. A registered path is the ticket's own with that
    # file, and foreign without it.
    dispatched(root)
    unregistered, own = (hand_built.worker_state(state, root) for state in ("path-only", "fresh"))
    fileless = hand_built.WorkerState(own.listed, replace(own.seen, git_file=False, **hand_built.OUTSIDE))
    errors = [hand_built.write_facts(root, ["A"], {"A": worker}).workers["A"].errors
              for worker in (unregistered, own, fileless)]
    foreign = [f"foreign worker path: {hand_built.worker_path(root)}"]
    assert errors == [foreign, [], foreign]


RETURNED = "Builder-Result: COMPLETE " + SHA + "\nReport: {reports}/A-1-report.md"
EJECTED = RETURNED.replace("\n", "\nReview: VERIFIED\n") + "\nLanding-Log: {reports}/A-1-candidate.log"
ARCHIVED: dict[str, Any] = {"archived_report": b"report"}
EVIDENCE: dict[str, Any] = {**ARCHIVED, "landing_exit": "1\n"}
# shape: the ticket lines, the worker's state, the feature tip when it moved, and the judged base,
# count of commits past it and errors.
SHAPES: dict[str, tuple[str, tuple[str, dict[str, Any]], str, tuple[str, int, list[str]]]] = {
    "at-base": ("", ("fresh", {}), "", (TIP, 0, [])),
    "one-commit": ("", ("one-commit", {}), "", (TIP, 1, [])),
    "two-commits": ("", ("two-commits", {}), "", (TIP, 2, [SHAPE])),
    "one-commit-on-another-parent": ("", ("one-commit", {}), "", (MOVED, 1, [SHAPE])),
    "rebased-after-failure": (EJECTED, ("rebased", EVIDENCE), MOVED, (MOVED, 1, [])),
    "rebased-with-another-patch": (EJECTED, ("rebased-changed", EVIDENCE), MOVED, (TIP, 2, [SHAPE])),
    "rebased-without-failure": (RETURNED, ("rebased-unasked", ARCHIVED), MOVED, (TIP, 2, [SHAPE])),
    # The rule on its own: the observer reads no patch ids for a ticket whose landing did not fail.
    "same-patch-without-failure": (RETURNED, ("rebased", ARCHIVED), MOVED, (TIP, 2, [SHAPE])),
}




WRITE_ERRORS = {
    "healthy": [],
    "inside-worker": ["caller is inside recorded worker {worker}"],
    "agent-local-tracked": [".agent-local/ must be ignored"],
    "worktrees-tracked": [".worktrees/ must be ignored"],
    "baseline-unfinished": ["missing finished Baseline-Log: {plan}/base.log"],
    "sidecar-invalid": ["invalid Baseline-Log exit sidecar: {plan}/base.log"],
}






PREFLIGHT = {
    "overlap": "A, B: overlapping Files",
    "parent-path": "A, B: overlapping Files",
    "case-alias": "A, B: overlapping Files",
    "medium": "A, B: a high Risk ticket runs solo",
    "high": "A, B: a high Risk ticket runs solo",
    "dependency": "B: Depends-On must be COMPLETE",
    "gate": "B: a gate is reviewed with brief gate, not dispatched",
    "foreign-branch": "B: worker ownership differs: expected {root}/repo/.worktrees/example-b on feature-b",
    "dirty-feature": "Feature-Worktree {root}/feature is not clean",
    "wrong-feature": "Feature-Branch other is not checked out at {root}/feature (found feature)",
    "primary-feature": "Feature-Worktree {root}/repo is not a linked worktree of {root}/repo",
    "not-ignored": ".worktrees/ must be ignored",
    "path-collision": "B: foreign worker path: {root}/repo/.worktrees/example-b",
    "branch-collision": "B: path or branch collision: {root}/repo/.worktrees/example-b / feature-b",
    "escape": "B: unsafe Files path: ../outside",
    "symlink": "owned path must stay under {root}/feature: {root}/feature/escape/b.py",
    "missing-baseline": "missing finished Baseline-Log: {plan}/base.log",
}






def reads(root, name, path):
    """Add a VERIFY entry to the ticket's Files: a path it only reads and must keep green."""
    edit(ticket(root, name), f"    path: {name}.py\n", f"    path: {name}.py\n  - action: VERIFY\n    path: {path}\n")








WITH_REPORT: dict[str, Any] = {"current_report": b"report"}
# problem: the returned ticket's worker, the files read beside Git, and why --gone may not resume it.
RESUMES: dict[str, tuple[str, dict[str, Any], str]] = {
    "locked": ("locked", WITH_REPORT, f"A: {REGISTRATION}"),
    "foreign-registration": ("foreign-registration", {},
                             f"A: {REGISTRATION}; missing required Report and archive: {REPORT}"),
    "missing-branch": ("absent", {}, f"A: missing required Report and archive: {REPORT}"),
    "missing-report": ("fresh", {}, f"A: missing required Report and archive: {REPORT}"),
    "missing-log": ("fresh", {"entered": False, **WITH_REPORT},
                    "A: foreign Landing-Log attempt: {reports}/lost; missing required Landing-Log: {reports}/lost"),
    "archive-collision": ("fresh", {**WITH_REPORT, "archived_report": b"different evidence"},
                          "A: report archive collision: {reports}/A-1-report.md"),
    "landed": ("fresh", WITH_REPORT, "A: dispatch requires NEW or unlanded BUILD"),
    "foreign-path": ("fresh", {"entered": False, **WITH_REPORT},
                     "A: worker ownership differs: expected {worker} on feature-a; "
                     "foreign Report: {root}/other/.agent-local/reviews/A-report.md"),
}










# What Git prints for the builder's one commit, and the planning ids that message names.
NAMED = {
    "feat: add value\n\nUnblocks B, per ADR-12.\n\n": ("ADR-12", "B"),
    "AP-3: add value\n\n": ("AP-3",),
    "A: add value\n\n": ("A",),
}
AMEND = ("commit message names planning ids ({ids}); they are local bookkeeping and stay off GitHub, "
         "so amend the message to drop them")


