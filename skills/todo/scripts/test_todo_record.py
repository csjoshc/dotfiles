"""todo.py's record rules on records built by hand: no Git, no process.

hand_built.py holds the records; test_todo_git.py checks that the rules conclude the same from a real
repository in each state. The expected texts are what record prints for these states.
"""

import importlib
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")

pytestmark = pytest.mark.pure

edit, snapshot, ticket, paths = hand_built.edit, hand_built.snapshot, hand_built.ticket, hand_built.paths

TIP, SHA, EXTRA, NOW = hand_built.TIP, hand_built.SHA, hand_built.EXTRA, hand_built.NOW
BUILT: dict[str, Any] = {"current_report": b"AC evidence\n"}
ONE_COMMIT = "owned Worktree must contain exactly one commit past recorded Base"


@pytest.fixture
def root(tmp_path):
    """The example drive, ready to dispatch, in a repository that exists only as hand-built records."""
    root = tmp_path.resolve()
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    return root


def fields(root, name="a"):
    return todo.parse_ticket(ticket(root, name).read_text())


def record(root, message, workers=None, **observed):
    """Plan a returned message on hand-built records and write the tickets the plan changes, as record
    does once its second look agrees. workers gives each COMPLETE result's worker as (state, files).
    A refusal carries the BUILD lines record adds to it."""
    records = todo.parse_records(message)
    states = {name: hand_built.worker_state(state, root, name, **files)
              for name, (state, files) in (workers or {}).items()}
    try:
        facts = hand_built.write_facts(root, [item.id for item in records], states, records=records, **observed)
        changes = todo.plan_record(facts, records)
    except todo.TodoError as exc:
        raise todo.with_build_lines(exc, records) from exc
    for change in changes:
        if change.updates:
            change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    return "".join(change.output for change in changes)


def outcomes(root, messages, workers=None):
    """What record prints for each message in turn; a refusal is 'refused: <reason>' and writes nothing."""
    printed = []
    for message in messages:
        before = snapshot(root)
        try:
            printed.append(record(root, message, workers))
        except todo.TodoError as exc:
            assert snapshot(root) == before
            printed.append(f"refused: {exc}")
    return printed


# problem: the worker's state, the files read beside Git, the commit the COMPLETE line names, and the reason.
CONTRADICTIONS: dict[str, tuple[str, dict[str, Any], str, str]] = {
    "sha": ("one-commit", BUILT, "f" * 40, "A: COMPLETE sha is not the owned branch tip"),
    "zero": ("fresh", BUILT, TIP, f"A: {ONE_COMMIT}"),
    # The newest of the two commits names a planning id: a message counts only on a branch of one commit.
    "two": ("two-commits", {**BUILT, "message": "A: more work\n"}, EXTRA,
            f"A: branch must be Base or one commit past Base with matching rebased patch: feature-a; {ONE_COMMIT}"),
    "dirty": ("dirty", BUILT, SHA, "A: Worktree is not clean: {worker}"),
    "branch": ("detached", BUILT, SHA, "A: foreign, locked or ambiguous registration: {worker} / feature-a"),
    "base": ("fresh", {**BUILT, "tip": SHA}, SHA, f"A: {ONE_COMMIT}"),
    "invalid-base": ("one-commit", BUILT, SHA, "Base needs a full commit sha"),
    "report": ("one-commit", {}, SHA, "A: builder Report file is missing"),
    "hash": ("one-commit", BUILT, SHA, "A: Ticket-Hash changed since dispatch"),
    "ownership": ("one-commit", {**BUILT, "entered": False},
                  SHA, "A: worker ownership differs: expected {worker} on feature-a"),
    "foreign-log": ("one-commit", {**BUILT, "entered": False, "landing_exit": "1\n"},
                    SHA, "A: foreign Landing-Log attempt: {reports}/B-1-failed.log"),
    "symlink-exit": ("one-commit", BUILT, SHA,
                     "owned path must stay under {reports}: {reports}/A-1-failed.log.exit"),
    "planning-id": ("one-commit", {**BUILT, "message": "A: builder work\n\nImplements ADR-7.\n\n"}, SHA,
                    "A: commit message names planning ids (A, ADR-7); they are local bookkeeping and stay off "
                    "GitHub, so amend the message to drop them"),
}


@pytest.mark.parametrize("problem", [next(iter(CONTRADICTIONS))])
def test_a_complete_result_refuses_each_disk_contradiction_with_the_build_line(root, problem):
    # red-first: exempt preservation; the reasons and BUILD lines record gave for each worker before the split
    state, files, sha, reason = CONTRADICTIONS[problem]
    named = paths(root)
    hand_built.dispatch(root)
    report = named["worker"] / ".agent-local/reviews/A-report.md"
    if "current_report" in files:
        report.parent.mkdir(parents=True)
        report.write_bytes(files["current_report"])
    if problem in {"base", "invalid-base"}:
        edit(ticket(root), f'Base: "{TIP}"', f'Base: "{SHA if problem == "base" else "invalid"}"')
    elif problem == "hash":
        edit(ticket(root), "Test\n", "changed Scope\n")
    elif problem == "ownership":
        edit(ticket(root), "feature-a", "other")
    elif problem in {"foreign-log", "symlink-exit"}:
        log = named["reports"] / ("B-1-failed.log" if problem == "foreign-log" else "A-1-failed.log")
        log.parent.mkdir()
        log.write_text("state=failed\n")
        if problem == "foreign-log":
            Path(f"{log}.exit").write_text("1\n")
        else:
            (root / "outside.exit").write_text("1\n")
            Path(f"{log}.exit").symlink_to(root / "outside.exit")
        edit(ticket(root), 'Stage: "BUILD"', f'Stage: "BUILD"\nLanding-Log: {log}')
    before = snapshot(root)
    with pytest.raises(todo.TodoError) as refused:
        record(root, f"RESULT: A COMPLETE {sha}", {"A": (state, files)})
    reason = reason.format(**named)
    assert str(refused.value) == f"{reason}\nRESULT: A BUILD {reason.removeprefix('A: ')}"
    assert snapshot(root) == before
    # The BUILD line it printed is recorded, with the report when the worker is still the ticket's.
    line = "RESULT: A BUILD disk evidence needs repair"
    note = "; worker ownership differs; report not attached" if problem == "ownership" else ""
    assert record(root, line) == f"{line}: recorded{note}\n"
    assert fields(root)["Builder-Result"] == f"BUILD disk evidence needs repair ({NOW})"
    assert fields(root).get("Report") == (str(report) if problem not in {"report", "ownership"} else None)


def test_record_adds_the_build_line_to_a_refusal_before_it_plans(root):
    # red-first: exempt preservation; record gave this refusal and line before the split
    # The helper above adds the BUILD lines the way record does; this is record itself, on a result it
    # refuses before it looks at the repository.
    facts = hand_built.write_facts(root, ["A"], {}, records=[])
    with pytest.raises(todo.TodoError) as refused:
        todo.record(facts, f"RESULT: Z COMPLETE {SHA}")
    assert str(refused.value) == "ids not in this DAG: Z\nRESULT: Z BUILD ids not in this DAG: Z"


BOUNDARIES = {
    "worker-caller": "caller is inside recorded worker {worker}",
    "dirty-feature": "Feature-Worktree {root}/feature is not clean",
    "wrong-feature": "Feature-Branch other is not checked out at {root}/feature (found feature)",
}






