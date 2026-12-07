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


@pytest.mark.parametrize("problem", OWNERSHIP)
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


@pytest.mark.parametrize("shape", SHAPES)
def test_branch_shape_accepts_one_commit_or_a_matching_rebase_after_a_landing_failure(root, shape):
    # red-first: exempt preservation; the shapes dispatch and record accepted before the split, and their text
    lines, (state, files), feature_tip, expected = SHAPES[shape]
    dispatched(root, lines)
    if shape == "one-commit-on-another-parent":
        edit(ticket(root), f'Base: "{TIP}"', f'Base: "{MOVED}"')
    facts = hand_built.write_facts(root, ["A"], {"A": hand_built.worker_state(state, root, **files)},
                                   feature_tip=feature_tip)
    worker = facts.workers["A"]
    assert (worker.base, worker.count, worker.errors) == expected


WRITE_ERRORS = {
    "healthy": [],
    "inside-worker": ["caller is inside recorded worker {worker}"],
    "agent-local-tracked": [".agent-local/ must be ignored"],
    "worktrees-tracked": [".worktrees/ must be ignored"],
    "baseline-unfinished": ["missing finished Baseline-Log: {plan}/base.log"],
    "sidecar-invalid": ["invalid Baseline-Log exit sidecar: {plan}/base.log"],
}


@pytest.mark.parametrize("state", hand_built.WRITE_STATES)
def test_write_errors_name_each_unsafe_drive(root, state):
    # red-first: exempt preservation; the texts the write verbs gave for each drive before the split
    dispatched(root)
    facts = hand_built.write_facts(root, ["A"], {"A": hand_built.worker_state("fresh", root)}, write=state)
    assert facts.write_errors == [error.format(**paths(root)) for error in WRITE_ERRORS[state]]


def test_the_write_facts_hold_each_part_gather_write_composes(root):
    # red-first: exempt preservation; the facts are unchanged: hand_built.py held a copy of the steps that made them
    # One function of todo.py composes what a write verb needs. gather_write() gives it the real observers,
    # hand_built.write_facts() the records of this drive: ticket A is out with its builder, B is new.
    named, selects = paths(root), hand_built.SCOPE["selects"]
    gaps = ["suite/a_test.py", "skills/x/test_a.py", "skills/y/test_b.py"]
    dispatched(root)
    report = hand_built.worker_path(root) / ".agent-local/reviews/A-report.md"
    report.parent.mkdir(parents=True)
    report.write_bytes(b"AC evidence\n")
    # A BUILD or FAILED result is recorded from the report its builder left: the report is attached, and
    # the worker is not read. Each drive-wide write problem is among the write errors all the same.
    for outcome in ("BUILD", "FAILED"):
        returned = todo.parse_records(f"RESULT: A {outcome} stopped")
        for state, errors in WRITE_ERRORS.items():
            facts = hand_built.write_facts(root, ["A"], {}, write=state, records=returned)
            assert facts.write_errors == [error.format(**named) for error in errors], state
            worker = facts.workers["A"]
            assert (worker.exists, worker.current_report, worker.errors) == (True, b"AC evidence\n", [])
            assert (facts.workers_seen, facts.paths, facts.covering_gaps) == ({}, {}, {})
    # A dispatch holds the written Files of every ticket of the drive, and of the selected tickets alone
    # the worker, as read and as judged, and the tests that cover their Files.
    workers = {"A": hand_built.worker_state("fresh", root), "B": hand_built.worker_state("absent", root, "B")}

    def composed(ids):
        return hand_built.write_facts(root, ids, workers, scope={"A": selects, "B": selects})

    facts = composed(["A"])
    assert facts.paths == {name: (f"{root}/feature/{name.lower()}.py".casefold(),) for name in ("A", "B")}
    assert (list(facts.workers), facts.workers_seen) == (["A"], {"A": workers["A"].seen})
    assert (facts.covering_gaps, composed(["A", "B"]).covering_gaps) == ({"A": gaps}, {"A": gaps, "B": gaps})
    # Those tests are asked only of a ticket that may still be built: not of a gate, which is reviewed and
    # never dispatched, and not of a ticket that has landed.
    edit(ticket(root, "b"), "Stage: NEW", "Stage: NEW\nType: integration-gate")
    assert composed(["A", "B"]).covering_gaps == {"A": gaps}
    edit(ticket(root), 'Stage: "BUILD"', 'Stage: "BUILD"\nLanded: already')
    assert composed(["A", "B"]).covering_gaps == {}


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
    "wrong-feature": "Feature-Branch other is not checked out at {root}/feature (found feature); "
                      "fix: free other at {root}/other first (switch that worktree to another branch or remove it), "
                      "then git -C {root}/feature checkout other",
    "primary-feature": "Feature-Worktree {root}/repo is not a linked worktree of {root}/repo",
    "not-ignored": ".worktrees/ must be ignored",
    "path-collision": "B: foreign worker path: {root}/repo/.worktrees/example-b",
    "branch-collision": "B: path or branch collision: {root}/repo/.worktrees/example-b / feature-b",
    "escape": "B: unsafe Files path: ../outside",
    "symlink": "owned path must stay under {root}/feature: {root}/feature/escape/b.py",
    "missing-baseline": "missing finished Baseline-Log: {plan}/base.log",
}


@pytest.mark.parametrize("problem", PREFLIGHT)
def test_a_wave_refuses_whole_for_each_preflight_problem(root, problem):
    # red-first: exempt preservation; the reasons dispatch gave before the split, and main's for a high Risk ticket
    b, dag = ticket(root, "b"), root / hand_built.DAG
    worker = "absent"
    observed: dict[str, str] = {}
    if problem in {"overlap", "parent-path", "case-alias"}:
        edit(b, "b.py", {"overlap": "a.py", "parent-path": "a.py/child", "case-alias": "A.py"}[problem])
    elif problem in {"medium", "high"}:
        # B is high Risk, beside a low Risk ticket and beside a medium one.
        edit(b, "Risk: low", "Risk: high")
        if problem == "medium":
            edit(ticket(root), "Risk: low", "Risk: medium")
    elif problem == "dependency":
        edit(b, "Depends-On: []", "Depends-On: [A]")
    elif problem in {"gate", "foreign-branch"}:
        edit(b, "Stage: NEW", "Stage: NEW\n" + ("Type: integration-gate" if problem == "gate" else "Branch: someone-else"))
    elif problem == "dirty-feature":
        observed = {"feature": "dirty"}
    elif problem == "wrong-feature":
        edit(dag, "Feature-Branch: feature", "Feature-Branch: other")
    elif problem == "primary-feature":
        edit(dag, f"{root}/feature", f"{root}/repo")
        observed = {"feature": "primary-as-feature"}
    elif problem == "not-ignored":
        observed = {"write": "worktrees-tracked"}
    elif problem in {"path-collision", "branch-collision"}:
        worker = "path-only" if problem == "path-collision" else "branch-only"
    elif problem == "escape":
        edit(b, "b.py", "../outside")
    elif problem == "symlink":
        (root / "feature").mkdir()
        (root / "feature/escape").symlink_to(root / "other")
        edit(b, "b.py", "escape/b.py")
    else:
        observed = {"write": "baseline-unfinished"}
    reason = refusal(root, ["A", "B"], {"A": ("absent", {}), "B": (worker, {})}, **observed)
    assert reason == PREFLIGHT[problem].format(**paths(root))


@pytest.mark.parametrize("risks", ["low+medium", "medium+medium", "low+high", "high+medium", "high+high"])
def test_a_wave_runs_together_unless_a_ticket_is_high_risk(root, risks):
    # red-first: exempt preservation; the wave rule is the one main has; its real-git test left for this one
    new: dict[str, tuple[str, dict[str, Any]]] = {"A": ("absent", {}), "B": ("absent", {})}
    for name, risk in zip("ab", risks.split("+"), strict=True):
        if risk != "low":
            edit(ticket(root, name), "Risk: low", f"Risk: {risk}")
    if "high" in risks:
        assert refusal(root, ["A", "B"], new) == "A, B: a high Risk ticket runs solo"
        # Solo, each of the two is dispatched.
        assert [[change.operation for change in plan(root, [name], new)] for name in "AB"] == [["create"], ["create"]]
    else:
        # Their Files are disjoint (a.py, b.py): both workers are cut in one wave.
        changes = plan(root, ["A", "B"], new)
        assert [(change.ticket.id, change.operation, change.updates["Stage"]) for change in changes] == [
            ("A", "create", "BUILD"), ("B", "create", "BUILD")]


def reads(root, name, path):
    """Add a VERIFY entry to the ticket's Files: a path it only reads and must keep green."""
    edit(ticket(root, name), f"    path: {name}.py\n", f"    path: {name}.py\n  - action: VERIFY\n    path: {path}\n")


@pytest.mark.parametrize("shared", ["a-test-both-read", "the-file-one-writes"])
def test_a_wave_runs_together_when_no_path_is_written_by_two_of_its_tickets(root, shared):
    # Two tickets that read one test file, or one that reads what the other writes, do not conflict in Git,
    # and each landing tests the combination: only a path both write keeps them out of one wave.
    new: dict[str, tuple[str, dict[str, Any]]] = {"A": ("absent", {}), "B": ("absent", {})}
    if shared == "a-test-both-read":
        reads(root, "a", "suite/shared_test.py")
        reads(root, "b", "suite/shared_test.py")
    else:
        reads(root, "b", "a.py")
    changes = plan(root, ["A", "B"], new)
    assert [(change.ticket.id, change.operation, change.updates["Stage"]) for change in changes] == [
        ("A", "create", "BUILD"), ("B", "create", "BUILD")]
    # Reading is no way round the solo rule: with B high Risk the same wave is refused.
    edit(ticket(root, "b"), "Risk: low", "Risk: high")
    assert refusal(root, ["A", "B"], new) == "A, B: a high Risk ticket runs solo"


def test_a_ticket_out_with_its_builder_blocks_a_new_one_that_writes_its_path_and_not_one_that_reads_it(root):
    # A was dispatched earlier and is out with its builder on a.py; B alone is dispatched now.
    dispatched(root)
    workers: dict[str, tuple[str, dict[str, Any]]] = {"A": ("fresh", {}), "B": ("absent", {})}
    reads(root, "b", "a.py")
    (change,) = plan(root, ["B"], workers)
    assert (change.ticket.id, change.operation, change.updates["Stage"]) == ("B", "create", "BUILD")
    # Once B writes that path too, it waits for A to land.
    edit(ticket(root, "b"), "action: VERIFY", "action: DELETE")
    assert refusal(root, ["B"], workers) == "A, B: overlapping Files"


def test_a_wave_refuses_a_ticket_that_deletes_the_file_another_creates(root):
    # red-first: exempt preservation; every action but VERIFY wrote before reads stopped counting, and still does
    edit(ticket(root), "action: MODIFY", "action: CREATE")
    edit(ticket(root, "b"), "action: MODIFY\n    path: b.py", "action: DELETE\n    path: a.py")
    assert refusal(root, ["A", "B"], {"A": ("absent", {}), "B": ("absent", {})}) == "A, B: overlapping Files"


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


@pytest.mark.parametrize("problem", RESUMES)
def test_an_unsafe_resume_refuses_with_its_reason(root, problem):
    # red-first: exempt preservation; the reasons dispatch --gone gave for each worker before the split
    state, files, reason = RESUMES[problem]
    dispatched(root, f"Builder-Result: BUILD fix\nReport: {REPORT}")
    if problem == "missing-log":
        edit(ticket(root), 'Stage: "BUILD"', f'Stage: "BUILD"\nLanding-Log: {paths(root)["reports"]}/lost')
    elif problem == "landed":
        edit(ticket(root), 'Stage: "BUILD"', 'Stage: "BUILD"\nLanded: already')
    elif problem == "foreign-path":
        edit(ticket(root), str(paths(root)["worker"]), str(root / "other"))
    assert refusal(root, ["A"], {"A": (state, files)}, gone=True) == reason.format(**paths(root))


@pytest.mark.parametrize("builder", ["running", "returned"])
def test_a_worker_that_is_gone_is_recut_only_once_its_builder_is_said_to_be_gone(root, builder):
    # red-first: exempt preservation; dispatch gave these refusals before this test; none held them
    dispatched(root, "Builder-Result: BUILD fix" if builder == "returned" else "")
    # The worker directory is gone and Git lists nothing for it; the branch is still there.
    branch_only: dict[str, tuple[str, dict[str, Any]]] = {"A": ("branch-only", {})}
    assert refusal(root, ["A"], branch_only) == (
        "A: missing worker recovery needs --gone" if builder == "returned"
        else "A: missing worker; confirm builder gone with --gone")
    (change,) = plan(root, ["A"], branch_only, gone=True)
    assert (change.operation, change.updates["Dispatches"]) == ("recover", "2")
    # With the branch gone too there is nothing to recut the worker from, whatever the agent says.
    for gone in (False, True):
        assert refusal(root, ["A"], {"A": ("absent", {})}, gone=gone) == "A: missing owned branch feature-a"


def test_files_must_stay_inside_the_feature_and_name_their_covering_tests(root):
    # red-first: exempt preservation; what dispatch refused and planned for these Files before the split
    new: dict[str, tuple[str, dict[str, Any]]] = {"A": ("absent", {}), "B": ("absent", {})}
    selects, everything = hand_built.SCOPE["selects"], hand_built.SCOPE["everything"]
    assert refusal(root, ["A"], new, scope={"A": selects}) == (
        "A: Files omits the tests covering its paths: suite/a_test.py, skills/x/test_a.py, skills/y/test_b.py; "
        "add them as VERIFY or MODIFY")
    assert [change.operation for change in plan(root, ["A"], new, scope={"A": everything})] == ["create"]
    edit(ticket(root), "    path: a.py\n", "    path: a.py\n  - action: VERIFY\n    path: suite/a_test.py\n"
         "  - action: VERIFY\n    path: skills/x/test_a.py\n  - action: MODIFY\n    path: skills/y/test_b.py\n")
    assert [change.operation for change in plan(root, ["A"], new, scope={"A": selects})] == ["create"]
    # A tracked link inside the feature would let a builder write back through it.
    (root / "feature").mkdir()
    (root / "feature/target.py").write_text("owned by feature\n")
    (root / "feature/link.py").symlink_to(root / "feature/target.py")
    edit(ticket(root, "b"), "b.py", "link.py")
    assert refusal(root, ["A", "B"], new) == f"symlink in owned path: {root}/feature/link.py"
    # A path that leaves the feature is refused whether the ticket writes it or only reads it: through a
    # linked directory, and by its own name.
    (root / "feature/escape").symlink_to(root / "other")
    edit(ticket(root, "b"), "action: MODIFY\n    path: link.py", "action: VERIFY\n    path: escape/b.py")
    assert refusal(root, ["A", "B"], new) == f"owned path must stay under {root}/feature: {root}/feature/escape/b.py"
    edit(ticket(root, "b"), "escape/b.py", "../outside")
    assert refusal(root, ["A", "B"], new) == "B: unsafe Files path: ../outside"


def test_a_landing_failure_authorizes_only_the_unchanged_patch(root):
    # red-first: exempt preservation; what dispatch --gone refused and planned after a landing failure before the split
    named = paths(root)
    dispatched(root, EJECTED)
    assert refusal(root, ["A"], {"A": ("rebased-changed", EVIDENCE)}, gone=True, feature_tip=MOVED) == f"A: {SHAPE}"
    (change,) = plan(root, ["A"], {"A": ("rebased", EVIDENCE)}, gone=True, feature_tip=MOVED)
    assert (change.operation, change.updates["Base"], change.updates["Dispatches"]) == ("", MOVED, "2")
    assert f"**Base:** {MOVED}\n" in change.output
    assert f"**Landing failure (if landing ejected it):** {named['reports']}/A-1-candidate.log\n" in change.output
    # A failure of an earlier attempt says nothing about the commit this attempt returned.
    edit(ticket(root), 'Dispatches: "1"', 'Dispatches: "2"')
    edit(ticket(root), "Review: VERIFIED\n", "")
    edit(ticket(root), "A-1-report.md", "A-2-report.md")
    assert refusal(root, ["A"], {"A": ("one-commit", EVIDENCE)}, gone=True) == (
        "A: returned ticket needs failed review, changed hash or landing failure")


# What Git prints for the builder's one commit, and the planning ids that message names.
NAMED = {
    "feat: add value\n\nUnblocks B, per ADR-12.\n\n": ("ADR-12", "B"),
    "AP-3: add value\n\n": ("AP-3",),
    "A: add value\n\n": ("A",),
}
AMEND = ("commit message names planning ids ({ids}); they are local bookkeeping and stay off GitHub, "
         "so amend the message to drop them")


def test_a_commit_message_that_names_planning_ids_is_refused_until_it_is_amended(tmp_path):
    def verified(drive, message):
        """Ticket A recorded COMPLETE and VERIFIED in a drive of its own, as a commit from before the check:
        only its message differs."""
        return hand_built.landing_state("verified", tmp_path.resolve() / drive, message=message)

    result = todo.parse_records(f"RESULT: A COMPLETE {SHA}")
    for number, (message, ids) in enumerate(NAMED.items()):
        state = verified(f"named-{number}", message)
        assert state.worker.planning_ids == ids
        root = state.facts.primary.parent
        fix, before = AMEND.format(ids=", ".join(ids)), snapshot(root)
        # Landing refuses before it adds a scratch, and so before any step.
        with pytest.raises(todo.TodoError) as refused:
            todo.landing_step(state.facts, state.ticket, state.worker, state.seen, state.log)
        assert str(refused.value) == f"{fix}: dispatch --gone, then record and review the amended commit"
        # The same result is not recorded again; the builder gets the BUILD line to record instead.
        with pytest.raises(todo.TodoError) as refused:
            todo.plan_record(state.facts, result)
        assert str(refused.value) == f"A: {fix}\nRESULT: A BUILD {fix}"
        assert snapshot(root) == before
        # The refusal is not a dead end: the returned ticket may be dispatched again, to amend the message.
        (change,) = todo.plan_dispatch(state.facts, ["A"], gone=True)
        assert (change.operation, change.updates["Dispatches"]) == ("", "2")
        assert "You are resuming a ticket" in change.output
    # A token after a slash names a committed file, the stable pointer a message may need.
    for number, message in enumerate((hand_built.MESSAGE, "docs: add docs/ADR-12.md and move notes/A.md\n\n")):
        state = verified(f"unnamed-{number}", message)
        assert state.worker.planning_ids == ()
        assert todo.landing_step(state.facts, state.ticket, state.worker, state.seen, state.log) == "create the scratch"
        assert [change.updates for change in todo.plan_record(state.facts, result)] == [{}]
        with pytest.raises(todo.TodoError) as refused:
            todo.plan_dispatch(state.facts, ["A"], gone=True)
        assert str(refused.value) == "A: returned ticket needs failed review, changed hash or landing failure"
