"""A /todo drive's run record on the beads of its tickets in flight: the one record of who holds a
/todo ticket, so the board shows the drive's agent.

On records built by hand and the tracker in fake_beads.py: no Git, no process, but for the last test,
which writes the record on the installed `bd` as test_beads.py does for the other steps. One test
holds the record's key names to the board's own in the av module that owns them: they are copied into
beads.py, which may not import av, and this file is what fails when the copies drift.
"""

import importlib
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
beads_steps = importlib.import_module("beads")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
fake_beads = importlib.import_module("fake_beads")

DAG = ".agent-local/plan/example/task-sequence.md"
TICKET_A = ".agent-local/tickets/a.md"
NOW = "2026-11-05T12:00:00.000000+00:00"
RUN = ("/work/a", "feature-a", "feature", "codex", "thread-7")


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
    return todo.parse_ticket(hand_built.ticket(root, name).read_text())


def held(bd):
    return {bead["id"]: bead for bead in map(json.loads, bd.export().splitlines())}


def dispatch(root, ticket_id="A", worker="absent"):
    """Dispatch one ticket as the verb does once its second look agrees: the planner's change written
    to the ticket, then the bead steps."""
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


@pytest.mark.pure
def test_a_run_is_written_beside_the_touch(root, bd):
    epic = beads_steps.epic(bd, DAG, "Example plan").bead
    bead = beads_steps.ticket(bd, epic, TICKET_A, "A: A").bead
    assert beads_steps.claim(bd, bead).happened
    assert beads_steps.touch(bd, bead, NOW).happened

    did = beads_steps.record_run(bd, bead, *RUN)

    assert did.happened and did.bead == bead
    assert held(bd)[bead]["metadata"] == {
        "todo_touched": NOW, "av_worktree": "/work/a", "av_branch": "feature-a", "av_base": "feature",
        "av_harness": "codex", "av_session": "thread-7", "av_driver": "todo"}


@pytest.mark.pure
def test_a_dispatched_ticket_names_the_drives_agent_on_its_bead(root, bd, monkeypatch):
    monkeypatch.setenv("CODEX_THREAD_ID", "thread-7")

    dispatch(root)

    meta = held(bd)[fields(root)["Bead"]]["metadata"]
    assert meta["av_worktree"] == str(hand_built.worker_path(root))
    assert (meta["av_branch"], meta["av_base"]) == ("feature-a", "feature")
    assert (meta["av_harness"], meta["av_session"]) == ("codex", "thread-7")
    assert meta["av_driver"] == "todo"


@pytest.mark.pure
def test_status_names_the_session_that_drives_now(root, bd, monkeypatch, capsys):
    monkeypatch.setenv("CODEX_THREAD_ID", "thread-old")
    dispatch(root)
    bead = fields(root)["Bead"]
    assert held(bd)[bead]["metadata"]["av_session"] == "thread-old"

    monkeypatch.setenv("CODEX_THREAD_ID", "thread-new")
    todo.settle_beads(drive(root))

    meta = held(bd)[bead]["metadata"]
    assert (meta["av_harness"], meta["av_session"]) == ("codex", "thread-new")
    assert meta["av_worktree"] == str(hand_built.worker_path(root))
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_refused_run_step_only_warns(root, bd, monkeypatch, capsys):
    def refusing(args):
        if args[:1] == ["update"] and "--set-metadata" in args:
            return False, "Error: the tracker is full"
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: refusing)
    dispatch(root)

    held_bead = held(bd)[fields(root)["Bead"]]
    # The claim before the refused step stands; the verb's own result is the bead steps' to keep.
    assert held_bead["status"] == "in_progress" and "av_driver" not in held_bead.get("metadata", {})
    assert capsys.readouterr().err.splitlines() == [
        "todo: warning: A: bead step 'record_run' did not happen: Error: the tracker is full"]


@pytest.mark.pure
def test_the_records_key_names_are_the_boards(monkeypatch):
    path = Path(__file__).resolve().parents[3] / "av/avlib/runs.py"  # link-ok: the names are av's; this test is the check the copy stays equal
    # runs.py is a module of its package and imports avlib.core: the repo's av folder goes first on
    # the import path for this load alone, and sys.path and sys.modules are left as found. The load
    # adds avlib's modules, so each name it added is dropped again, whatever it imported.
    monkeypatch.syspath_prepend(str(path.parent.parent))
    before = set(sys.modules)
    try:
        spec = importlib.util.spec_from_file_location("av_runs", path)
        assert spec is not None and spec.loader is not None
        runs = importlib.util.module_from_spec(spec)
        # Dataclasses resolve string annotations through the module registry.
        with monkeypatch.context() as importing:
            importing.setitem(sys.modules, spec.name, runs)
            spec.loader.exec_module(runs)
    finally:
        for name in set(sys.modules) - before:
            if name == "avlib" or name.startswith("avlib."):
                del sys.modules[name]

    assert (beads_steps.RUN_KEYS, beads_steps.DRIVER, beads_steps.TODO_DRIVE) == (
        runs.RUN_KEYS, runs.DRIVER, runs.TODO_DRIVE)
    # red-first: exempt preservation pin - the cleanup above is unchanged; its check sits in the test
    # that loads, so it holds in any order or worker: no later test imports what this load made importable.
    # Earlier tests in the same run may have imported avlib themselves; only what this load added is checked.
    assert "avlib" not in set(sys.modules) - before


def exported(text: str) -> list[dict]:
    """The beads in what `bd export` prints, which holds other kinds of record too."""
    records = [json.loads(line) for line in text.splitlines() if line.strip()]
    return [r for r in records if r.get("_type", "issue") == "issue"]


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_the_installed_bd_holds_the_record_as_the_fake_does(tmp_path, bd):
    def real(*args):
        return subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, timeout=120)

    assert real("git", "init", "-q", ".").returncode == 0
    assert real("bd", "init", "--skip-agents", "--skip-hooks", "--prefix", "t").returncode == 0

    def write_on(run, export):
        epic = beads_steps.epic(run, DAG, "Example plan").bead
        bead = beads_steps.ticket(run, epic, TICKET_A, "Ticket a").bead
        assert beads_steps.claim(run, bead).happened
        assert beads_steps.touch(run, bead, NOW).happened
        assert beads_steps.record_run(run, bead, *RUN).happened
        return next(b["metadata"] for b in exported(export()) if b["id"] == bead)

    on_real = write_on(beads_steps.runner(tmp_path), lambda: real("bd", "export").stdout)
    on_fake = write_on(bd, bd.export)
    assert on_real == on_fake == {
        "todo_touched": NOW, "av_worktree": "/work/a", "av_branch": "feature-a", "av_base": "feature",
        "av_harness": "codex", "av_session": "thread-7", "av_driver": "todo"}
