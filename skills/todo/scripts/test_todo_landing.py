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
drive_ops = importlib.import_module("drive_ops")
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


@pytest.mark.parametrize("moment", PASSING)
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


@pytest.mark.parametrize("fault", INTERRUPTED)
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


def test_a_scratch_at_the_feature_tip_is_picked_only_when_the_patch_is_not_there(tmp_path):
    # red-first: exempt preservation; restated with this file's refusal helper; the states and texts are the same
    # The scratch sits at the feature tip in all of these. What tells them apart is read, not inferred:
    # whether that commit carries the reviewed patch, and whether its passing log is archived.
    assert step(tmp_path, "scratch-added") == "pick"
    # A feature tip with a parent has a diff to compare: another ticket's change there is not this patch.
    unpicked = {"candidate_parents": (EXTRA,), "reviewed_diff": hand_built.DIFF, "candidate_diff": OTHER_DIFF}
    assert step(tmp_path, "scratch-added", seen=unpicked) == "pick"
    # The feature was fast-forwarded to the candidate and the Landed write was lost.
    assert step(tmp_path, "promoted") == "record Landed"
    assert refusal(tmp_path, "promoted-unevidenced") == "promoted patch lacks archived passing evidence"


def test_an_empty_reviewed_commit_lands_through_every_step(tmp_path):
    # A zero-diff reviewed commit: both diffs read as "" (read, not unread). Its pick onto the feature tip
    # carries that empty patch, and the landing goes to COMPLETE with no tree change to carry. A promoted
    # empty candidate whose log is gone is still refused, not picked again.
    empty = {"reviewed_diff": "", "candidate_diff": ""}
    for moment in ("picked", "log-supplied", "evidence-archived", "promoted", "landed", "report-archived",
                   "scratch-removed", "worker-removed", "branch-deleted", "completed"):
        assert step(tmp_path, moment, seen=empty) == PASSING[moment], moment
    assert refusal(tmp_path, "promoted-unevidenced", seen=empty) == (
        "promoted patch lacks archived passing evidence")


def test_the_pick_allows_an_empty_commit_and_no_other_shape_is_admitted(tmp_path, monkeypatch):
    # The pick is the one widened shape: cherry-pick --allow-empty <sha>. A plain pick and the abort stay,
    # and nothing else cherry-pick-shaped is admitted.
    cwd = tmp_path.resolve()
    assert drive_ops.git_allowed(["cherry-pick", "--allow-empty", SHA], cwd)
    assert drive_ops.git_allowed(["cherry-pick", SHA], cwd)
    assert not drive_ops.git_allowed(["cherry-pick", "--allow-empty", "--abort"], cwd)
    assert not drive_ops.git_allowed(["cherry-pick", "--allow-empty", SHA, EXTRA], cwd)
    assert not drive_ops.git_allowed(["cherry-pick", "--allow-empty", "not-a-sha"], cwd)
    picks = [shape for shape in drive_ops.GIT_SHAPES if shape[0] == "cherry-pick"]
    assert picks == [("cherry-pick", drive_ops.full_sha),
                     ("cherry-pick", "--allow-empty", drive_ops.full_sha),
                     ("cherry-pick", "--abort")]
    # And the pick act uses that shape (a no-op for a pick that has changes, so non-empty landings keep
    # their outcome through the same candidate, promotion and cleanup steps).
    state = landing(tmp_path, "scratch-added")
    calls = []

    def fake_run(cwd, *args, **kwargs):
        calls.append((cwd, args))
        return f"{CANDIDATE}\n"

    monkeypatch.setattr(drive_ops, "run", fake_run)
    todo.act_landing(state.facts, state.ticket, state.worker, state.seen, state.log, todo.Step.PICK)
    assert calls[0][1][0] == "cherry-pick" and "--allow-empty" in calls[0][1] and SHA in calls[0][1]


def test_a_scratch_back_at_the_feature_tip_after_the_pick_refuses(tmp_path):
    # red-first: exempt preservation; restated with this file's refusal helper; the states and texts are the same
    # Land picked in this call and read the scratch's commit: the feature tip again, as when another writer
    # reset the scratch or a hook took the commit back. The commit read is the candidate, so it is compared
    # and refused. Asked whether it was picked, it would be picked a second time.
    assert refusal(tmp_path, "scratch-added", seen={"picked": True}) == (
        "candidate or reviewed commit is not a single-parent patch")
    # A feature tip with a parent has a diff to compare, and it is another ticket's change.
    another = {"candidate_parents": (EXTRA,), "reviewed_diff": hand_built.DIFF, "candidate_diff": OTHER_DIFF}
    assert refusal(tmp_path, "scratch-added", seen={"picked": True, **another}) == (
        "candidate does not contain the exact reviewed patch")


def test_landing_accepts_a_pick_that_differs_from_the_reviewed_patch_only_in_index_lines(tmp_path):
    # An intermediate ticket changed the same file, so the pick's parent blob differs and its index
    # line names other blobs than the reviewed diff's, though the change carried is the same one.
    reviewed = "diff --git a/a.py b/a.py\nindex 1111111..2222222 100644\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n+value = 1\n"
    picked = reviewed.replace("index 1111111..2222222", "index 3333333..4444444")
    only_index = {"reviewed_diff": reviewed, "candidate_diff": picked}
    assert step(tmp_path, "picked", seen=only_index) == "ask for the test run"
    assert step(tmp_path, "log-supplied", seen=only_index) == "archive the evidence"
    # Dropping index lines must not widen acceptance: a different change in the hunk still refuses.
    changed = {"reviewed_diff": reviewed, "candidate_diff": picked.replace("+value = 1", "+value = 2")}
    assert refusal(tmp_path, "log-supplied", seen=changed) == "candidate does not contain the exact reviewed patch"


def test_a_promoted_patch_rests_on_the_log_found_with_the_patch(tmp_path):
    # red-first: exempt preservation; restated with this file's refusal helper; the states and texts are the same
    # The feature holds the candidate and the Landed write was lost. The archived log is looked for with the
    # patch, and that look says the promotion was tested. With the log named it is not looked for again, and
    # a later look that missed it would change nothing.
    assert step(tmp_path, "promoted", supplied=True) == "record Landed"
    assert step(tmp_path, "promoted", supplied=True, seen={"archived": False}) == "record Landed"
    # With no log named the rerun rests on the archive, so it is looked for again once the promotion is read.
    # Gone by then, the rerun has no evidence to read: the evidence rule refuses, not the pick rule.
    assert refusal(tmp_path, "promoted", seen={"archived": False}) == (
        "promoted candidate lacks archived passing evidence")


FAILING = ["failing-log-supplied", "failing-evidence-archived", "failure-recorded", "failure-report-archived",
           "ejected"]
EJECTION = ["archive the evidence", "record the failed log", "archive the report", "remove the scratch",
            "keep the ejected worker"]


def test_a_failing_log_ejects_the_ticket_and_keeps_the_worker(tmp_path):
    # red-first: exempt preservation; the moments and steps moved into two lists; same assertions
    steps = [step(tmp_path, moment) for moment in FAILING]
    assert steps == EJECTION
    # The feature never moves, and the worker and its branch stay for the rebase and the corrected dispatch.
    assert not {"promote", "record Landed", "remove the worker", "delete the branch", "complete"} & set(steps)
    # A rerun that names the failed log again changes none of it.
    assert [step(tmp_path, moment, supplied=True) for moment in FAILING] == steps


def test_the_branch_tip_is_read_again_after_the_removals(tmp_path):
    # red-first: exempt preservation; restated with this file's refusal helper; the states and texts are the same
    # Cleanup began with the worker and its branch gone, so its first read found no tip. The read that decides
    # is the one made again once nothing is left to remove: the branch may be back by then.
    assert step(tmp_path, "branch-deleted") == "complete"
    assert step(tmp_path, "branch-deleted", seen={"branch_after": SHA}) == "delete the branch"
    assert refusal(tmp_path, "branch-deleted", seen={"branch_after": hand_built.LATER}) == (
        "worker branch moved before deletion")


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


@pytest.mark.parametrize("problem", UNTRUSTED)
def test_untrusted_evidence_never_reaches_a_promotion(tmp_path, problem):
    # red-first: exempt preservation; the reasons land --log gave for these states on real Git
    moment, differs, seen, reason = UNTRUSTED[problem]
    if problem not in UNREADABLE:
        assert refusal(tmp_path, moment, differs, seen) == reason
        return
    # The record holds no evidence yet. Land reads the named log and its exit sidecar from the disk, and asks
    # Git for the candidate's tree only once it has both: what it cannot read ends the call as the file error.
    state = landing(tmp_path, moment, **differs)
    log, sidecar = state.log, Path(f"{state.log}.exit")
    log.parent.mkdir()
    log.write_bytes(hand_built.LOG)
    sidecar.write_bytes(b"0\n")
    if problem == "linked-exit":
        sidecar.rename(log.with_name("kept.exit"))
        sidecar.symlink_to(log.with_name("kept.exit"))
    elif problem != "foreign-log":
        (log if problem == "missing-log" else sidecar).unlink()
    named = state.facts.primary.parent / "foreign.log" if problem == "foreign-log" else log
    with pytest.raises((todo.TodoError, OSError)) as refused:
        todo.observe_evidence(state.facts, state.ticket, state.worker, state.seen, named)
    assert plain(tmp_path, refused) == reason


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


@pytest.mark.parametrize("problem", UNSAFE)
def test_cleanup_never_removes_a_worker_that_could_lose_something(tmp_path, problem):
    # red-first: exempt preservation; the reasons land gave for these workers on real Git
    moment, differs, seen, reason = UNSAFE[problem]
    # A refusal: no step removes the worker, and the ticket is not completed.
    assert refusal(tmp_path, moment, differs, seen) == reason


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


@pytest.mark.parametrize("problem", PRECONDITIONS)
def test_landing_preconditions_refuse_before_any_step(tmp_path, problem):
    # red-first: exempt preservation; the reasons land gave for these tickets on real Git
    moment, differs, seen, reason = PRECONDITIONS[problem]
    assert refusal(tmp_path, moment, differs, seen) == reason


def test_a_message_that_names_planning_ids_stops_only_a_landing_without_its_scratch(tmp_path):
    # The commit was recorded and VERIFIED before land refused such a message. Land refuses where it would add
    # the scratch, so a landing that has its scratch goes on as it would have.
    named = {"message": "A: add value\n\n"}
    assert refusal(tmp_path, "verified", named) == (
        "commit message names planning ids (A); they are local bookkeeping and stay off GitHub, so amend the "
        "message to drop them: dispatch --gone, then record and review the amended commit")
    assert step(tmp_path, "scratch-added", **named) == "pick"
    assert step(tmp_path, "picked", **named) == "ask for the test run"


def test_landing_is_serial_and_a_failed_combination_never_moves_the_feature(tmp_path):
    # red-first: exempt preservation; what land did for two tickets on real Git
    # Ticket B may not start while A holds a scratch, nor while A is promoted and not yet COMPLETE. Land
    # refuses before it reads anything of B.
    for moment in ("picked", "scratch-removed"):
        with pytest.raises(todo.TodoError) as refused:
            todo.land(landing(tmp_path, moment).facts, "B", None)
        assert str(refused.value) == "finish landing A before landing B"
    # Two changes that each pass alone. The other one landed first, so A's commit is picked onto it, and the
    # test run on the two together fails: A is ejected, and no step moves the feature off the first change.
    together = {"parent": MOVED, "feature": MOVED}
    assert [step(tmp_path, moment, **together) for moment in FAILING] == EJECTION
    # The worker stays on the commit that failed, and is dispatched again only once it is rebased onto the
    # first change.
    with pytest.raises(todo.TodoError) as refused:
        todo.plan_dispatch(landing(tmp_path, "ejected", **together).facts, ["A"], gone=True)
    assert str(refused.value) == "A: after-wave rebase onto the feature tip is required before dispatch"


def test_landing_resumes_from_whatever_evidence_survives(tmp_path):
    # red-first: exempt preservation; what a rerun of land did in these four states on real Git
    # Promoted, the Landed write lost and the archived log gone: nothing vouches for the commit the feature
    # holds. The rerun halts there; it names no second pick.
    assert refusal(tmp_path, "promoted-unevidenced") == "promoted patch lacks archived passing evidence"
    # A ticket from before Dispatches was recorded: its failure is archived under attempt zero, a rerun finds
    # the candidate in that name, and the next dispatch counts from there and keeps the log.
    legacy = {"attempt": "0"}
    assert [step(tmp_path, moment, **legacy) for moment in FAILING] == EJECTION
    ejected = landing(tmp_path, "ejected", **legacy)
    assert todo.landing_archive(ejected.facts, ejected.ticket, CANDIDATE).name == f"A-0-{CANDIDATE}.log"
    (change,) = todo.plan_dispatch(ejected.facts, ["A"], gone=True)
    assert change.updates["Dispatches"] == "1" and "Landing-Log" not in change.updates
    # A failed scratch that holds durable local state: the failure is recorded first, then the scratch is
    # kept, and the ticket cannot be dispatched over it.
    assert step(tmp_path, "failing-evidence-archived") == "record the failed log"
    durable = removal("scratch", durable=("plan/",), live=None)
    assert refusal(tmp_path, "failure-recorded", seen=durable) == f"durable local state at {SCRATCH}: plan/"
    with pytest.raises(todo.TodoError) as refused:
        todo.plan_dispatch(landing(tmp_path, "failure-recorded").facts, ["A"], gone=True)
    assert str(refused.value) == "A: retained scratch candidate; finish land cleanup before dispatch"
    # The worker's directory was deleted by hand once the scratch was gone. Git still lists it and the branch
    # survives: the rerun removes the registration, then the branch, with the report it archived before.
    lost = landing(tmp_path, "scratch-removed", worker="directory-gone")
    assert lost.worker.report == hand_built.REPORT and decide(lost) == "remove the worker"
    assert replay(tmp_path, "worker-removed", supplied=False) == ["delete the branch", "complete"]


def test_an_archive_never_overwrites_different_bytes(tmp_path):
    # red-first: exempt preservation; the archive writes are unchanged
    # What was read of the archive decides first. A copy with other bytes refuses under its own path, the
    # evidence and the report alike; a copy with the same bytes is the step already done.
    assert refusal(tmp_path, "log-supplied", seen={"copies": (OTHER_COPY, None)}) == f"archive collision: {ARCHIVE}"
    assert refusal(tmp_path, "landed", seen={"report_copy": b"another report\n"}) == (
        f"archive collision: {REPORTS}/A-1-report.md")
    assert step(tmp_path, "evidence-archived", supplied=True) == "promote"
    assert step(tmp_path, "report-copied") == "archive the report"
    # The write, on real files: the same bytes are accepted, other bytes refuse and leave what is there.
    reports = tmp_path / "reports"
    archive = reports / "A-1-report.md"
    for _ in range(2):
        todo.archive_bytes(archive, b"evidence\n", reports)
    with pytest.raises(todo.TodoError) as refused:
        todo.archive_bytes(archive, b"another report\n", reports)
    assert str(refused.value) == f"archive collision: {archive}" and archive.read_bytes() == b"evidence\n"
    # Two writers of one archive: the write that comes second fails, and leaves the first one's bytes and
    # no temporary file.
    with pytest.raises(FileExistsError):
        todo.atomic_write(archive, b"another report\n", exclusive=True)
    assert archive.read_bytes() == b"evidence\n" and [path.name for path in reports.iterdir()] == ["A-1-report.md"]
