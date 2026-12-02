"""todo.py's landing decision on records built by hand: no Git, no process.

hand_built.py holds the records of each moment of ticket A's landing. test_todo_git.py drives a real landing
through main and checks what it prints and leaves in the repository.
The steps and the refusals are named here in the decision's own words, so a renamed or reordered one fails.
"""

import importlib
import re
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")

pytestmark = pytest.mark.pure

TIP, SHA, EXTRA, MOVED = hand_built.TIP, hand_built.SHA, hand_built.EXTRA, hand_built.MOVED
CANDIDATE = hand_built.CANDIDATE
# The paths the refusals name. ROOT stands for the drive's root, here and in what a case gives.
WORKER = "ROOT/repo/.worktrees/example-a"
SCRATCH, REPORTS = f"{WORKER}-land", "ROOT/repo/.agent-local/plan/example/reports"
ARCHIVE = f"{REPORTS}/A-1-{CANDIDATE}.log"


def rooted(value, root):
    """value with ROOT replaced by the drive's root, in every text and path it holds."""
    if isinstance(value, str | Path):
        return type(value)(str(value).replace("ROOT", str(root)))
    if isinstance(value, dict):
        return {key: rooted(item, root) for key, item in value.items()}
    return tuple(rooted(item, root) for item in value) if isinstance(value, tuple) else value


def landing(tmp_path, moment, **differs):
    """One moment of the landing as hand-built records, in a drive of its own under tmp_path.
    differs changes facts of the moment."""
    root = Path(tempfile.mkdtemp(dir=tmp_path.resolve()))
    return hand_built.landing_state(moment, root, **rooted(differs, root))


def decide(state, seen=None):
    """What land decides at a moment, before it acts: the refusals that stop every write verb, then the landing
    decision on the record. seen changes fields of the record; a function gives them for the state."""
    todo.write_guard(state.facts)
    changed = rooted(seen(state) if callable(seen) else seen or {}, state.facts.primary.parent)
    return todo.landing_step(state.facts, state.ticket, state.worker, replace(state.seen, **changed), state.log)


def step(tmp_path, moment, seen=None, **differs):
    """The step the decision names at one moment of the landing."""
    return decide(landing(tmp_path, moment, **differs), seen)


def plain(tmp_path, refused):
    return re.sub(rf"{re.escape(str(tmp_path.resolve()))}/[^/' ]+", "ROOT", str(refused.value))


def refusal(tmp_path, moment, differs=None, seen=None):
    """Why land refuses at one moment of the landing. A refusal names no step, so nothing is written;
    one made while the worker is judged is land's refusal too."""
    with pytest.raises(todo.TodoError) as refused:
        step(tmp_path, moment, seen, **(differs or {}))
    return plain(tmp_path, refused)


def removal(which, **fields):
    """What cleanup read of the scratch or of the worker, with some of it changed. A read that stops the
    removal is the last one made, so the case leaves the later ones unread."""
    return lambda state: {f"{which}_removal": replace(
        getattr(state.seen, f"{which}_removal"), **rooted(fields, state.facts.primary.parent))}


def listing(add=None, lock="", drop=""):
    """Git's worktree records as cleanup lists them again: one more record, or the one of a path locked or gone."""
    def changed(state):
        root = state.facts.primary.parent
        records = [{**item, "locked": ""} if item["worktree"] == rooted(lock, root) else item
                   for item in state.seen.worktrees if item["worktree"] != rooted(drop, root)]
        return {"worktrees": (*records, *([add] if add else []))}
    return changed


OTHER_DIFF = "diff --git a/b.py b/b.py\n+value = 2\n"
LOG_COPY = todo.CopySeen(outside=False, linked=False, data=hand_built.LOG)
OTHER_COPY = todo.CopySeen(outside=False, linked=False, data=b"another run\n")
UNLOOKED_COPY = todo.CopySeen(outside=None, linked=None, data=b"another run\n")
INNER = {"worktree": f"{WORKER}/.worktrees/inner", "HEAD": SHA, "detached": ""}
ELSEWHERE = {"worktree": "ROOT/elsewhere", "HEAD": SHA, "branch": "refs/heads/feature-a"}

# Each point of a landing whose test run passes, and the one step not yet done there. The last two are the
# same answer: nothing is left but to say the ticket is COMPLETE.
PASSING = {
    "verified": "create the scratch",
    "scratch-added": "pick",
    "picked": "ask for the test run",
    "log-supplied": "archive the evidence",
    "evidence-archived": "promote",
    "promoted": "record Landed",
    "landed": "archive the report",
    "report-archived": "remove the scratch",
    "scratch-removed": "remove the worker",
    "worker-removed": "delete the branch",
    "branch-deleted": "complete",
    "completed": "complete",
}
ORDER = list(dict.fromkeys(PASSING.values()))


@pytest.mark.parametrize("moment", [next(iter(PASSING))])
def test_each_state_of_a_passing_landing_names_its_next_step(tmp_path, moment):
    assert step(tmp_path, moment) == PASSING[moment]


# The write each interruption follows, in the order a landing makes them: the moment it leaves behind, the
# first step not done there, and whether the rerun names the log (both: either rerun must give that step).
# Before the test run there is no log to name; a log copied without its exit sidecar is only usable by name.
INTERRUPTED = {
    "scratch-add": ("scratch-added", "pick", (False,)),
    "pick": ("picked", "ask for the test run", (False,)),
    "log-copy": ("log-copied", "archive the evidence", (True,)),
    "exit-copy": ("evidence-archived", "promote", (False, True)),
    "ff": ("promoted", "record Landed", (False, True)),
    "ff-advanced": ("promoted", "record Landed", (False, True)),
    "report-copy": ("report-copied", "archive the report", (False, True)),
    "report-repoint": ("report-archived", "remove the scratch", (False, True)),
    "scratch-remove": ("scratch-removed", "remove the worker", (False, True)),
    "worker-remove": ("worker-removed", "delete the branch", (False, True)),
    "branch-delete": ("branch-deleted", "complete", (False, True)),
}
# What each step leaves behind, as the facts of the moment that change (hand_built.UNLANDED names them).
# The test run is the agent's: once asked for, the log is named.
LEAVES = {
    "create the scratch": {"scratch": TIP, "read": "patch"},
    "pick": {"scratch": CANDIDATE, "read": "promotion"},
    "ask for the test run": {"supplied": True, "read": "evidence"},
    "archive the evidence": {"archived": ("log", "exit")},
    "promote": {"feature": CANDIDATE},
    "record Landed": {"landed": True, "read": "cleanup"},
    "archive the report": {"report": "archived"},
    "remove the scratch": {"scratch": ""},
    "remove the worker": {"worker": "branch", "read": "branch"},
    "delete the branch": {"worker": "absent"},
}


def replay(tmp_path, moment, supplied, **differs):
    """The steps the decision names from one moment to the end of the landing. Each is applied to the facts of
    the moment before the decision is asked again: test data for the next call, not a model of Git."""
    def unnamed(world):
        return {key: item for key, item in world.items() if key != "supplied"}

    world = {**hand_built.UNLANDED, **hand_built.LANDING_STATES[moment], **differs, "supplied": supplied}
    moments = [unnamed({**hand_built.UNLANDED, **facts, **differs}) for facts in hand_built.LANDING_STATES.values()]
    steps: list[str] = []
    while steps[-1:] != ["complete"]:
        # Every state on the way is a moment hand_built.py names, with or without the log named.
        assert unnamed(world) in moments, steps
        steps.append(step(tmp_path, moment, **world))
        assert steps.count(steps[-1]) == 1, steps
        world |= LEAVES.get(steps[-1], {})
    return steps


@pytest.mark.parametrize("fault", [next(iter(INTERRUPTED))])
def test_an_interrupted_landing_finishes_with_one_pick_and_one_promotion(tmp_path, fault):
    # red-first: exempt preservation; the order land resumed in when each interruption ran on real Git
    moment, unfinished, reruns = INTERRUPTED[fault]
    done = ORDER[:ORDER.index(unfinished)]
    # The feature may have gained a commit since the promotion: the candidate is landed all the same.
    advanced = {"feature": hand_built.LATER} if fault == "ff-advanced" else {}
    for supplied in reruns:
        # The rerun takes up at the first step not done and goes on in order: nothing done is named again.
        steps = replay(tmp_path, moment, supplied, **advanced)
        assert steps == ORDER[len(done):]
        # A second pick would test one commit and promote another; a second promotion has nothing tested to move to.
        assert [(done + steps).count(once) for once in ("pick", "promote", "complete")] == [1, 1, 1]








FAILING = ["failing-log-supplied", "failing-evidence-archived", "failure-recorded", "failure-report-archived",
           "ejected"]
EJECTION = ["archive the evidence", "record the failed log", "archive the report", "remove the scratch",
            "keep the ejected worker"]






# The tables below, one refusal a row: the moment of the landing, the facts of it that differ, the fields of the
# record that differ, and land's reason. A table's first rows are the states that were each a case on a real
# repository once; the rows after "The rules' other refusals" came with no case of their own.

# A picked candidate and the log of its test run, named with --log.
UNTRUSTED = {
    "missing-log": ("log-supplied", {"read": "promotion"}, {},
                    f"[Errno 2] No such file or directory: '{REPORTS}/wave.log'"),
    "missing-exit": ("log-supplied", {"read": "promotion"}, {},
                     f"[Errno 2] No such file or directory: '{REPORTS}/wave.log.exit'"),
    "unknown": ("log-supplied", {}, {"log": b"state=unknown-123\n"}, "stale or unknown landing log state"),
    "stale": ("log-supplied", {}, {"log": f"state={TIP}\n".encode()}, "stale or unknown landing log state"),
    "dirty": ("log-supplied", {"read": "scratch"}, {"dirty": True, "tip": None}, f"dirty scratch: {SCRATCH}"),
    "moved-feature": ("log-supplied", {"feature": MOVED, "read": "promotion"}, {},
                      "feature moved from candidate parent"),
    "changed-patch": ("log-supplied", {"read": "patch"}, {"candidate_diff": OTHER_DIFF},
                      "candidate does not contain the exact reviewed patch"),
    "foreign-log": ("log-supplied", {"read": "promotion"}, {},
                    f"owned path must stay under {REPORTS}: ROOT/foreign.log"),
    "archive-collision": ("log-supplied", {}, {"copies": (OTHER_COPY, None)}, f"archive collision: {ARCHIVE}"),
    # The rules' other refusals.
    "linked-exit": ("log-supplied", {"read": "promotion"}, {}, f"symlink in owned path: {REPORTS}/wave.log.exit"),
    "unfinished-exit": ("log-supplied", {}, {"log_exit": b"running\n"},
                        "landing log needs a finished numeric exit sidecar"),
    "exit-collision": ("log-supplied", {}, {"copies": (LOG_COPY, OTHER_COPY)}, f"archive collision: {ARCHIVE}.exit"),
    "log-before-scratch": ("verified", {"supplied": True}, {}, "missing scratch candidate; refusing supplied log"),
    "log-before-pick": ("scratch-added", {"supplied": True}, {}, "scratch has no picked candidate for supplied log"),
    "promoted-then-failing": ("promoted", {"supplied": True, "code": 1}, {},
                              "promoted candidate requires archived passing evidence"),
    "promoted-on-another-log": ("promoted", {"supplied": True}, {"copies": (UNLOOKED_COPY, None)},
                                "promoted candidate requires archived passing evidence"),
}
# The problems in which the named log or its sidecar cannot be read: the reason is the read's own.
UNREADABLE = {"missing-log", "missing-exit", "foreign-log", "linked-exit"}




# A passing landing ready for cleanup, and a worker or a scratch whose removal could lose something.
UNSAFE = {
    "durable": ("landed", {}, removal("worker", durable=("memory.md",), live=None),
                f"durable local state at {WORKER}: memory.md"),
    "live": ("landed", {}, removal("worker", live=((7, "node", f"{WORKER}/src"), (8, "zsh", "/elsewhere"), (9, "esbuild", WORKER))),
             f"live process under {WORKER}: node (pid 7), esbuild (pid 9); todo.py reap ends them"),
    "nested": ("landed", {}, listing(add=INNER), f"nested worktree under {WORKER}"),
    "dirty": ("landed", {"worker": "dirty"}, {}, "worker is dirty or its reviewed commit changed"),
    "foreign": ("landed", {"worker": "locked"}, {}, f"foreign, locked or ambiguous registration: {WORKER} / feature-a"),
    "unlanded": ("landed", {"worker": "two-commits"}, {},
                 "branch must be Base or one commit past Base with matching rebased patch: feature-a"),
    # The rules' other refusals: the worker or the scratch changed after land judged the worker.
    "dirtied-since": ("landed", {}, removal("worker", dirty=True, durable=None, live=None),
                      f"dirty cleanup path: {WORKER}"),
    "committed-since": ("landed", {}, removal("worker", head=EXTRA, dirty=None, durable=None, live=None),
                        f"unlanded commits at {WORKER}"),
    "locked-since": ("landed", {}, listing(lock=WORKER), f"foreign or locked cleanup registration: {WORKER}"),
    "branch-moved": ("landed", {}, {"branch_tip": EXTRA}, "worker branch has unlanded commits"),
    "branch-elsewhere": ("landed", {}, listing(add=ELSEWHERE), "worker branch checked out at foreign path"),
    "caller-in-scratch": ("landed", {}, removal("scratch", caller=Path(SCRATCH)),
                          f"caller is inside cleanup path: {SCRATCH}"),
    "scratch-unlisted": ("landed", {}, listing(drop=SCRATCH), f"foreign cleanup path: {SCRATCH}"),
    "scratch-locked": ("landed", {}, listing(lock=SCRATCH), f"foreign or locked cleanup registration: {SCRATCH}"),
    "scratch-committed": ("landed", {}, removal("scratch", head=EXTRA), f"unlanded commits at {SCRATCH}"),
    "scratch-dirtied": ("landed", {}, removal("scratch", dirty=True), f"dirty cleanup path: {SCRATCH}"),
    "failure-edited": ("failure-recorded", {}, {"failure_edited": True}, "A: ticket changed during landing"),
    "report-edited": ("report-archived", {}, {"report_edited": True}, "A: ticket changed during landing"),
}




# A VERIFIED ticket before its landing began, unless the row names a later moment.
PRECONDITIONS = {
    "review": ("verified", {"edits": (("VERIFIED", "EVIDENCE-INSUFFICIENT"),)}, {}, "land requires a VERIFIED worker"),
    "foreign-branch": ("verified", {"edits": (('"feature-a"', '"someone-else"'),), "entered": False}, {},
                       f"worker ownership differs: expected {WORKER} on feature-a"),
    "ownership": ("verified", {"edits": ((WORKER, "ROOT/foreign"),), "entered": False}, {},
                  f"worker ownership differs: expected {WORKER} on feature-a; "
                  "foreign Report: ROOT/foreign/.agent-local/reviews/A-report.md"),
    "hash": ("verified", {"edits": (("## Scope\nTest", "## Scope\nChanged"),)}, {},
             "Ticket-Hash changed; review the current scope"),
    "feature": ("verified", {"observed": {"feature": "dirty"}}, {}, "Feature-Worktree ROOT/feature is not clean"),
    "caller": ("verified", {"observed": {"write": "inside-worker"}}, {}, f"caller is inside recorded worker {WORKER}"),
    "missing-report": ("verified", {"report": "missing"}, {},
                       f"missing required Report and archive: {WORKER}/.agent-local/reviews/A-report.md"),
    "foreign-scratch": ("verified", {}, {"exists": True}, f"foreign, missing or locked scratch: {SCRATCH}"),
    # The rules' other refusals.
    "dispatch-count": ("verified", {"edits": (('Dispatches: "1"', 'Dispatches: "x"'),)}, {}, "A: invalid Dispatches"),
    "section-lost": ("verified", {"edits": (("\n## Verify\ntrue\n", "\n"),)}, {}, "A: expected one ## Verify section"),
    "branch-gone": ("verified", {"report": "archived", "worker": "absent"}, {},
                    "missing owned worker branch before landing"),
    "worker-gone": ("verified", {"report": "archived", "worker": "branch"}, {},
                    "missing worker; dispatch --gone before landing"),
    "result-names-no-commit": ("verified", {"edits": ((f"COMPLETE {SHA}", "COMPLETE abc123"),)}, {},
                               "Builder-Result needs a full commit sha"),
    "landed-names-no-commit": ("verified", {"edits": (("Review: ", 'Landed: "soon on feature"\nReview: '),)}, {},
                               "invalid Landed identity"),
    "landed-not-promoted": ("picked", {"landed": True}, {}, "Landed candidate does not match feature"),
    "failure-names-no-commit": ("verified", {"failed": True, "code": 1,
                                             "edits": ((f"A-1-{CANDIDATE}.log", "A-1-unnamed.log"),)}, {},
                                "failed landing has no owned candidate identity"),
    "failure-with-exit-zero": ("failure-recorded", {"code": 0}, {},
                               f"Landing-Log is not a finished failure: {ARCHIVE}"),
}










