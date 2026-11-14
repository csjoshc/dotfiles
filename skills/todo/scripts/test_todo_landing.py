"""todo.py's landing decision on records built by hand: no Git, no process.

hand_built.py holds the records of each moment of ticket A's landing. The landings in test_todo_git.py
run the same decision on what the observer reads from a real repository.
The steps are named here in the decision's own words, so a renamed or reordered step fails.
"""

import importlib
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")

pytestmark = pytest.mark.pure


def step(tmp_path, moment, seen=None, **differs):
    """The step the decision names at one moment of the landing, in a drive of its own under tmp_path.
    differs changes facts of the moment, and seen fields of the record the observer returned for it."""
    state = hand_built.landing_state(moment, Path(tempfile.mkdtemp(dir=tmp_path.resolve())), **differs)
    return todo.landing_step(state.facts, state.ticket, state.worker, replace(state.seen, **(seen or {})), state.log)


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
    "ff-advanced": ("promoted-then-advanced", "record Landed", (False, True)),
    "report-copy": ("report-copied", "archive the report", (False, True)),
    "report-repoint": ("report-archived", "remove the scratch", (False, True)),
    "scratch-remove": ("scratch-removed", "remove the worker", (False, True)),
    "worker-remove": ("worker-removed", "delete the branch", (False, True)),
    "branch-delete": ("branch-deleted", "complete", (False, True)),
}


@pytest.mark.parametrize("fault", INTERRUPTED)
def test_after_each_interruption_the_next_step_is_the_first_one_not_done(tmp_path, fault):
    moment, unfinished, reruns = INTERRUPTED[fault]
    order = list(INTERRUPTED)
    # A second pick would test one commit and promote another; a second promotion has nothing tested to move to.
    done = {"pick": fault != "scratch-add", "promote": order.index(fault) >= order.index("ff")}
    for supplied in reruns:
        named = step(tmp_path, moment, supplied=supplied)
        assert not done.get(named), f"{named} is already done after {fault}"
        assert named == unfinished


def test_a_scratch_at_the_feature_tip_is_picked_only_when_the_patch_is_not_there(tmp_path):
    # The scratch sits at the feature tip in all of these. What tells them apart is read, not inferred:
    # whether that commit carries the reviewed patch, and whether its passing log is archived.
    assert step(tmp_path, "scratch-added") == "pick"
    # A feature tip with a parent has a diff to compare: another ticket's change there is not this patch.
    unpicked = {"candidate_parents": (hand_built.EXTRA,), "reviewed_diff": hand_built.DIFF,
                "candidate_diff": "diff --git a/b.py b/b.py\n+value = 2\n"}
    assert step(tmp_path, "scratch-added", seen=unpicked) == "pick"
    # The feature was fast-forwarded to the candidate and the Landed write was lost.
    assert step(tmp_path, "promoted") == "record Landed"
    with pytest.raises(todo.TodoError) as refused:
        step(tmp_path, "promoted-unevidenced")
    assert str(refused.value) == "promoted patch lacks archived passing evidence"


def test_a_scratch_back_at_the_feature_tip_after_the_pick_refuses(tmp_path):
    # Land picked in this call and read the scratch's commit: the feature tip again, as when another writer
    # reset the scratch or a hook took the commit back. The commit read is the candidate, so it is compared
    # and refused. Asked whether it was picked, it would be picked a second time.
    with pytest.raises(todo.TodoError) as refused:
        step(tmp_path, "scratch-added", seen={"picked": True})
    assert str(refused.value) == "candidate or reviewed commit is not a single-parent patch"
    # A feature tip with a parent has a diff to compare, and it is another ticket's change.
    another = {"candidate_parents": (hand_built.EXTRA,), "reviewed_diff": hand_built.DIFF,
               "candidate_diff": "diff --git a/b.py b/b.py\n+value = 2\n"}
    with pytest.raises(todo.TodoError) as refused:
        step(tmp_path, "scratch-added", seen={"picked": True, **another})
    assert str(refused.value) == "candidate does not contain the exact reviewed patch"


def test_a_promoted_patch_rests_on_the_log_found_with_the_patch(tmp_path):
    # The feature holds the candidate and the Landed write was lost. The archived log is looked for with the
    # patch, and that look says the promotion was tested. With the log named it is not looked for again, and
    # a later look that missed it would change nothing.
    assert step(tmp_path, "promoted", supplied=True) == "record Landed"
    assert step(tmp_path, "promoted", supplied=True, seen={"archived": False}) == "record Landed"
    # With no log named the rerun rests on the archive, so it is looked for again once the promotion is read.
    # Gone by then, the rerun has no evidence to read: the evidence rule refuses, not the pick rule.
    with pytest.raises(todo.TodoError) as refused:
        step(tmp_path, "promoted", seen={"archived": False})
    assert str(refused.value) == "promoted candidate lacks archived passing evidence"


def test_a_failing_log_ejects_the_ticket_and_keeps_the_worker(tmp_path):
    failing = ["failing-log-supplied", "failing-evidence-archived", "failure-recorded", "failure-report-archived",
               "ejected"]
    steps = [step(tmp_path, moment) for moment in failing]
    assert steps == ["archive the evidence", "record the failed log", "archive the report", "remove the scratch",
                     "keep the ejected worker"]
    # The feature never moves, and the worker and its branch stay for the rebase and the corrected dispatch.
    assert not {"promote", "record Landed", "remove the worker", "delete the branch", "complete"} & set(steps)
    # A rerun that names the failed log again changes none of it.
    assert [step(tmp_path, moment, supplied=True) for moment in failing] == steps


def archived(tmp_path):
    """The moment both copies of the evidence are in reports/, with the log named again and the two files on
    the disk: the state and the copies' paths."""
    state = hand_built.landing_state("evidence-archived", Path(tempfile.mkdtemp(dir=tmp_path.resolve())), supplied=True)
    archive = state.log.with_name(f"A-1-{hand_built.CANDIDATE}.log")
    copies = {"log": archive, "exit": Path(f"{archive}.exit")}
    archive.parent.mkdir()
    copies["log"].write_bytes(hand_built.LOG)
    copies["exit"].write_bytes(b"0\n")
    return state, copies


def refusal(state):
    """What the decision refuses with once the copies are read from the disk, by the function land reads
    them with, in place of the hand-built ones."""
    seen = todo.observe_copies(state.facts, state.ticket, state.worker, replace(state.seen, copies=None), state.log)
    with pytest.raises(todo.TodoError) as refused:
        todo.landing_step(state.facts, state.ticket, state.worker, seen, state.log)
    return str(refused.value)


@pytest.mark.parametrize("copy", ["log", "exit"])
def test_a_symlinked_archive_copy_refuses_a_rerun(tmp_path, copy):
    # Both copies hold the right bytes; one is a symlink to a file beside it in reports/.
    state, copies = archived(tmp_path)
    linked = copies[copy]
    linked.rename(linked.with_name(f"kept-{copy}"))
    linked.symlink_to(linked.with_name(f"kept-{copy}"))
    assert refusal(state) == f"symlink in owned path: {linked}"


def test_an_archive_copy_linked_out_of_reports_refuses_a_rerun(tmp_path):
    # The exit copy is a symlink to the right bytes kept outside reports/: the refusal names the folder it left.
    state, copies = archived(tmp_path)
    linked, reports = copies["exit"], copies["exit"].parent
    linked.rename(reports.parent / "kept.exit")
    linked.symlink_to(reports.parent / "kept.exit")
    assert refusal(state) == f"owned path must stay under {reports}: {linked}"


def test_the_branch_tip_is_read_again_after_the_removals(tmp_path):
    # Cleanup began with the worker and its branch gone, so its first read found no tip. The read that decides
    # is the one made again once nothing is left to remove: the branch may be back by then.
    assert step(tmp_path, "branch-deleted") == "complete"
    assert step(tmp_path, "branch-deleted", seen={"branch_after": hand_built.SHA}) == "delete the branch"
    with pytest.raises(todo.TodoError) as refused:
        step(tmp_path, "branch-deleted", seen={"branch_after": hand_built.LATER})
    assert str(refused.value) == "worker branch moved before deletion"
