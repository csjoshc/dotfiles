"""A close the plan makes of a bead that an open bead still blocks: the tracker refuses it,
so beads.close asks once more with --force and answers that second step.

The installed `bd` (1.3.4) refuses `bd close` on such a bead as
`cannot close blocked issue: <id> is blocked by [<id>] (use --force to override)`. The first
two tests inject that refusal over the tracker in fake_beads.py; the last runs the real `bd`
on a scratch tracker and holds the fake to its words.
"""

import importlib
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
fake_beads = importlib.import_module("fake_beads")
beads_steps = importlib.import_module("beads")

edit, ticket = hand_built.edit, hand_built.ticket
DAG = ".agent-local/plan/example/task-sequence.md"
TICKETS = ".agent-local/tickets/"
REMOVED = "Cancelled by the plan: removed from the task sequence"


@pytest.fixture
def root(tmp_path):
    root = tmp_path.resolve()
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    return root


@pytest.fixture
def bd(monkeypatch) -> Any:
    """The tracker of the drive's primary checkout, in memory."""
    tracker = fake_beads.FakeBeads(datetime(2026, 11, 5, 12, 0, tzinfo=UTC))
    monkeypatch.setattr(sync, "tracker", lambda project: tracker)
    return tracker


def fields(root, name="a"):
    return todo.parse_ticket(ticket(root, name).read_text())


def held(bd):
    return {bead["id"]: bead for bead in map(json.loads, bd.export().splitlines())}


def dispatch(root, ticket_id="A", worker="absent"):
    """Dispatch one ticket as the verb does: the planner's change written, then the bead steps."""
    facts = hand_built.write_facts(root, [ticket_id], {ticket_id: hand_built.worker_state(worker, root, ticket_id)})
    changes = todo.plan_dispatch(facts, [ticket_id])
    for change in changes:
        change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    todo.dispatch_beads(facts, changes)


def drive(root):
    """Facts of the drive on disk, as status reads them."""
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def blocking(bd: Any, bead: str, blocked_by: str) -> Callable[[list[str]], tuple[bool, str]]:
    """A tracker that refuses the close of `bead` in the installed `bd`'s words for a bead an
    open bead still blocks, and passes everything else - a retried close with --force included -
    through to the tracker in memory."""
    refusal = f"cannot close blocked issue: {bead} is blocked by [{blocked_by}] (use --force to override)"

    def run(args: list[str]) -> tuple[bool, str]:
        if args[:3] == ["close", bead, "--reason"] and "--force" not in args:
            return False, refusal
        return bd(args)

    return run


@pytest.mark.pure
def test_a_removed_rows_bead_closes_though_an_open_bead_blocks_it(root, bd, monkeypatch, capsys):
    """B waits on open A in the tracker; when B's row leaves the plan, status still closes its
    bead with the plan's reason for a removed row, and a second status warns of nothing."""
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    dispatch(root)
    a, b = fields(root)["Bead"], fields(root, "b")["Bead"]
    monkeypatch.setattr(sync, "tracker", lambda project: blocking(bd, b, a))
    edit(root / hand_built.DAG, "| B | - |\n", "")

    todo.settle_beads(drive(root))

    b_held = held(bd)[b]
    assert (b_held["status"], b_held["close_reason"]) == ("closed", REMOVED)
    assert capsys.readouterr().err == ""

    todo.settle_beads(drive(root))
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_cancelled_tickets_bead_closes_though_an_open_bead_blocks_it(root, bd, monkeypatch, capsys):
    """B cancelled while it still waits on open A: the tracker refuses the close as blocked,
    so the settle asks once more with --force and the bead keeps the cancel reason."""
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    dispatch(root)
    a, b = fields(root)["Bead"], fields(root, "b")["Bead"]
    monkeypatch.setattr(sync, "tracker", lambda project: blocking(bd, b, a))
    edit(ticket(root, "b"), "Stage: NEW", 'Stage: "CANCELLED"\nCancelled-Reason: "out of scope"')

    todo.settle_beads(drive(root))

    b_held = held(bd)[b]
    assert (b_held["status"], b_held["close_reason"]) == ("closed", "Cancelled by the plan: out of scope")
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_only_a_blocked_refusal_is_asked_again(bd):
    """An epic with an open child is refused in other words, which this change does not match:
    the refusal stands, no forced close is sent, and the same is true of any refusal that does
    not name a blocked bead. A blocked refusal is the one shape asked again."""
    epic = beads_steps.epic(bd, DAG, "Example plan").bead
    beads_steps.ticket(bd, epic, f"{TICKETS}a.md", "Ticket a")

    calls: list[list[str]] = []

    def watched(args):
        calls.append(args)
        return bd(args)

    step = beads_steps.close(watched, epic, "every ticket landed")
    assert not step.happened and "open child" in step.reason
    assert calls == [["close", epic, "--reason", "every ticket landed"]]

    for refusal in (
        "Error: database is locked",
        "cannot close t-9: 2 open child issue(s); close children first or use --force to override",
    ):
        sent: list[list[str]] = []

        def refusing(args, refusal=refusal, sent=sent):
            sent.append(args)
            return False, refusal

        step = beads_steps.close(refusing, "t-9", "done")
        assert not step.happened, refusal
        assert sent == [["close", "t-9", "--reason", "done"]], refusal

    sent = []

    def refusing_then_ok(args):
        sent.append(args)
        if len(sent) == 1:
            return False, "cannot close blocked issue: t-9 is blocked by [t-1] (use --force to override)"
        return True, "✓ Closed t-9\n"

    step = beads_steps.close(refusing_then_ok, "t-9", "done")
    assert step.happened
    assert sent == [["close", "t-9", "--reason", "done"], ["close", "t-9", "--reason", "done", "--force"]]


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_the_fake_refuses_a_blocked_close_as_the_installed_bd_does(tmp_path, bd):
    """A scratch tracker under tmp_path holds one bead blocked by an open one: `bd close`
    refuses it in the same words the fake prints for the same shape, and `bd close --force`
    closes it."""
    def real(*args):
        return subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, timeout=120)

    assert real("git", "init", "-q", ".").returncode == 0
    assert real("bd", "init", "--skip-agents", "--skip-hooks", "--prefix", "t").returncode == 0

    run = beads_steps.runner(tmp_path)
    epic = beads_steps.epic(run, DAG, "Example plan").bead
    a = beads_steps.ticket(run, epic, f"{TICKETS}a.md", "Ticket a").bead
    b = beads_steps.ticket(run, epic, f"{TICKETS}b.md", "Ticket b").bead
    assert beads_steps.depend(run, b, a).happened

    ok, real_refusal = run(["close", b, "--reason", "removed"])
    assert not ok
    ok, _ = run(["close", b, "--reason", "removed", "--force"])
    assert ok

    f_epic = beads_steps.epic(bd, DAG, "Example plan").bead
    f_a = beads_steps.ticket(bd, f_epic, f"{TICKETS}a.md", "Ticket a").bead
    f_b = beads_steps.ticket(bd, f_epic, f"{TICKETS}b.md", "Ticket b").bead
    assert beads_steps.depend(bd, f_b, f_a).happened

    ok, fake_refusal = bd(["close", f_b, "--reason", "removed"])
    assert not ok
    assert fake_refusal.replace(f_b, "B").replace(f_a, "A") == real_refusal.replace(b, "B").replace(a, "A")

    ok, _ = bd(["close", f_b, "--reason", "removed", "--force"])
    assert ok
    f_b_held = held(bd)[f_b]
    assert (f_b_held["status"], f_b_held["close_reason"]) == ("closed", "removed")
