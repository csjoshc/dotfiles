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


def paths(root):
    """The names the expected texts are written with."""
    return {"root": root, "worker": hand_built.worker_path(root),
            "reports": (root / hand_built.DAG).parent / "reports"}


def ticket(root, name="a"):
    return root / hand_built.TICKETS / f"{name}.md"


def fields(root, name="a"):
    return todo.parse_ticket(ticket(root, name).read_text())


def edit(path, old, new):
    """Replace text that must be there, so a changed fixture cannot turn a case into a no-op."""
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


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


@pytest.mark.parametrize("problem", CONTRADICTIONS)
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


@pytest.mark.parametrize("line", [
    "RESULT: A BUILD failed: build # blocked", "RESULT: A FAILED failed: build # blocked",
    "STAGE A: FAILED failed: build # blocked",
    "STAGE A: BLOCKED upstream: build # blocked UNBLOCK-CHECK test -f ready",
])
@pytest.mark.parametrize("boundary", BOUNDARIES)
def test_failure_lines_obey_feature_identity_and_one_writer(root, line, boundary):
    # red-first: exempt preservation; the reasons record gave at each boundary before the split
    hand_built.dispatch(root)
    observed = {"worker-caller": {"write": "inside-worker"}, "dirty-feature": {"feature": "dirty"}}.get(boundary, {})
    if boundary == "wrong-feature":
        edit(root / hand_built.DAG, "Feature-Branch: feature", "Feature-Branch: other")
    before = snapshot(root)
    with pytest.raises(todo.TodoError) as refused:
        record(root, line, **observed)
    assert str(refused.value) == BOUNDARIES[boundary].format(**paths(root))
    assert snapshot(root) == before


def test_a_later_line_does_not_replace_a_finished_result_ticket_or_gate(root):
    # red-first: exempt preservation; record gave these refusals before this test; none held them
    a, b = ticket(root), ticket(root, "b")
    hand_built.dispatch(root)
    # A recorded COMPLETE stands until the ticket is dispatched again.
    complete, stands = f"RESULT: A COMPLETE {SHA}", "refused: A: redispatch before replacing a recorded COMPLETE"
    assert outcomes(root, [complete, "RESULT: A BUILD second thoughts", "RESULT: A FAILED gave up", complete],
                    {"A": ("one-commit", BUILT)}) == [f"{complete}: recorded\n", stands, stands, f"{complete}: unchanged\n"]
    # A ticket whose commit has landed, and then a COMPLETE one, is past the orchestrator's FAILED and BLOCKED.
    stages = ["STAGE A: FAILED stop", "STAGE A: BLOCKED upstream UNBLOCK-CHECK test -f ready"]
    landed = 'Stage: "BUILD"\nLanded: already'
    for was, now in (('Stage: "BUILD"', landed), (landed, 'Stage: "COMPLETE"')):
        edit(a, was, now)
        assert outcomes(root, stages) == ["refused: A: cannot change a completed or landed ticket"] * 2
    # A gate that is COMPLETE with no PASS on record was not completed by a gate review: nothing is recorded over it.
    edit(b, "Stage: NEW", "Stage: COMPLETE\nType: integration-gate")
    edit(b, "Depends-On: []", "Depends-On: [A]")
    assert outcomes(root, ["GATE B: PASS", "GATE B: FAIL"]) == ["refused: B: COMPLETE gate has no recorded PASS"] * 2


@pytest.mark.parametrize("lines", ["malformed-review", "gate", "stage", "hashless", "batch"])
def test_recorded_lines_change_only_what_they_name(root, lines):
    # red-first: exempt preservation; what record printed and wrote for these lines before the split
    a, b = ticket(root), ticket(root, "b")
    built = {name: ("one-commit", BUILT) for name in "ABCD"}
    if lines == "malformed-review":
        hand_built.dispatch(root)
        assert outcomes(root, [f"RESULT: A COMPLETE {SHA}"], built) == [f"RESULT: A COMPLETE {SHA}: recorded\n"]
        malformed = "evidence review is malformed (shared/EVIDENCE_REVIEWER.md, Output contract):\n"
        table = "# Evidence Review - A\n| AC | Verdict | Evidence |\n|---|---|---|\n| AC-1 | PASS | it passed |\n"
        for message, problem in (("# VERDICT A: VERIFIED", "A: no `# Evidence Review - A` section"),
                                 (table + "# VERDICT A: VERIFIED",
                                  "A AC-1: PASS evidence must quote a `state=` or exit line")):
            before = snapshot(root)
            # record refuses the message before it looks at the repository.
            with pytest.raises(todo.TodoError) as refused:
                todo.record(hand_built.write_facts(root, ["A"], {}, records=[]), message)
            assert str(refused.value) == malformed + problem and snapshot(root) == before
    elif lines == "gate":
        edit(b, "Stage: NEW", "Stage: NEW\nType: integration-gate")
        edit(b, "Depends-On: []", "Depends-On: [A]")
        assert outcomes(root, ["GATE B: PASS", "GATE A: PASS"]) == [
            "refused: B: gate needs COMPLETE dependencies", "refused: A: GATE needs a gate ticket"]
        edit(a, "Stage: NEW", "Stage: COMPLETE")
        assert outcomes(root, ["GATE B: FAIL", "GATE B: FAIL"]) == ["GATE B: FAIL: recorded\n", "GATE B: FAIL: unchanged\n"]
        assert (fields(root, "b")["Stage"], fields(root, "b")["Review"]) == ("NEW", f"FAIL ({NOW})")
        assert outcomes(root, ["GATE B: PASS", "GATE B: FAIL", "GATE B: PASS"]) == [
            "GATE B: PASS: recorded\n", "refused: B: cannot change away from PASS", "GATE B: PASS: unchanged\n"]
        gate = fields(root, "b")
        assert (gate["Stage"], gate["Review"], gate["Completed-At"]) == ("COMPLETE", f"PASS ({NOW})", NOW)
    elif lines == "stage":
        blocked = "STAGE A: BLOCKED upstream: build # blocked UNBLOCK-CHECK test -f 'ready: yes # now'"
        assert outcomes(root, [blocked, blocked]) == [f"{blocked}: recorded\n", f"{blocked}: unchanged\n"]
        stage = fields(root)
        assert (stage["Stage"], stage["Blocked-By"], stage["Unblock-Check"]) == (
            "BLOCKED", "upstream: build # blocked", "test -f 'ready: yes # now'")
        failed = "STAGE A: FAILED stop: broken # upstream"
        assert outcomes(root, [failed]) == [f"{failed}: recorded\n"]
        assert fields(root)["Stage"] == "FAILED" and not {"Blocked-By", "Unblock-Check"} & set(fields(root))
        # A replacement that fails leaves what was there, and no temporary file beside it.
        (root / "held").mkdir()
        (root / "held/kept").write_text("kept")
        with pytest.raises(OSError):
            todo.atomic_write(root / "held", b"new")
        assert (root / "held/kept").read_text() == "kept" and not list(root.glob(".held.*"))
    elif lines == "hashless":
        hand_built.dispatch(root)
        for outcome in ("BUILD", "FAILED"):
            line = f"RESULT: A {outcome} blocked: build # failed"
            assert outcomes(root, [line]) == [f"{line}: recorded\n"]
            assert fields(root)["Builder-Result"] == f"{outcome} blocked: build # failed ({NOW})"
        a.write_text("".join(line for line in a.read_text().splitlines(keepends=True)
                             if not line.startswith("Ticket-Hash:")))
        complete = f"RESULT: A COMPLETE {SHA}"
        assert outcomes(root, [complete], built) == [f"{complete}: recorded; Ticket-Hash absent: comparison skipped\n"]
        verdicts = ["DRIFT-DETECTED", "EVIDENCE-INSUFFICIENT", "VERIFIED", "VERIFIED"]
        assert outcomes(root, [f"# VERDICT A: {verdict}" for verdict in verdicts]) == [
            *(f"# VERDICT A: {verdict}: recorded\n" for verdict in verdicts[:3]), "# VERDICT A: VERIFIED: unchanged\n"]
    else:
        for name in ("C", "D"):
            ticket(root, name.lower()).write_text(b.read_text().replace("id: B", f"id: {name}")
                                                  .replace("b.py", f"{name.lower()}.py"))
        edit(root / hand_built.DAG, "| B | - |\n", "| B | - |\n| C | - |\n| D | - |\n")
        for name in "ABCD":
            hand_built.dispatch(root, name)
        assert outcomes(root, ["# VERDICT A: VERIFIED"]) == ["refused: A: verdict needs an earlier COMPLETE"]
        results = [f"RESULT: {name} COMPLETE {SHA}" for name in "ABCD"]
        assert outcomes(root, ["\n".join(results)], built) == ["".join(f"{line}: recorded\n" for line in results)]
        # Only the trailing lines count: the verdict above the explanation names no ticket of this drive.
        verdicts = [f"# VERDICT {name}: VERIFIED" for name in "ABCD"]
        batch = "# VERDICT not-in-dag: VERIFIED\nExplanation.\n" + "\n".join(verdicts)
        assert outcomes(root, [batch]) == ["".join(f"{line}: recorded\n" for line in verdicts)]
        assert outcomes(root, ["# VERDICT A: VERIFIED\n# VERDICT B: DRIFT-DETECTED"]) == [
            "refused: B: cannot change away from VERIFIED"]
