"""One plan that grows, shrinks and asks a question, driven through todo.main on real Git and bd.

The growth verbs and the tracker settle were built side by side, each tested against stand-ins for
the others, so this file is the one place the real `bd` meets the real verbs. One fixture runs the
drive once on a scratch repository and a tracker `bd init` makes, both under the test's temporary
directory, and keeps each verb's output, every status and `bd export` as the drive left them; the
tests read what the run captured.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import pickle
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
drive_ops = importlib.import_module("drive_ops")
sys.path.append(str(Path(__file__).resolve().parents[3] / "tests"))
built_once = importlib.import_module("shared_tree").built_once

pytestmark = [
    pytest.mark.slow,
    pytest.mark.e2e,
    pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd"),
]

ANSWER = "the flag is off by default"
D_REASON = "a missed piece of scope"
C_REASON = "scope dropped"
B_RETITLED = "the second ticket, reworded"
SECTIONS = "\n## Scope\n\nTest.\n\n## Acceptance Criteria → Tests\n\nIt works.\n\n## Verify\n\ntrue\n"


def setup_git(cwd: Path, *args: str, input: str | None = None) -> str:
    """One git call in the world, in test words."""
    result = subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=10, input=input)
    assert result.returncode == 0, result.stderr
    return result.stdout


def bd_run(primary: Path, *args: str) -> str:
    """One bd call in the primary checkout, where the tracker lives."""
    result = subprocess.run(
        ["bd", *args], cwd=primary, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, (args, result.stderr, result.stdout)
    return result.stdout


def exported(primary: Path) -> dict[str, dict[str, Any]]:
    """`bd export` as a map by bead id, issue records only."""
    rows = (json.loads(line) for line in bd_run(primary, "export").splitlines() if line.strip())
    return {row["id"]: row for row in rows if row.get("_type", "issue") == "issue"}


def children(primary: Path, epic: str) -> list[dict[str, Any]]:
    """`bd list --parent <epic> --all --limit 0 --json`: every bead under the epic, closed included."""
    return json.loads(bd_run(primary, "list", "--parent", epic, "--all", "--limit", "0", "--json"))


def parent_of(bead: dict[str, Any]) -> str | None:
    """The bead's parent-child edge, or None."""
    return next((dep["depends_on_id"] for dep in bead.get("dependencies", [])
                 if dep["type"] == "parent-child"), None)


def waits_on(bead: dict[str, Any]) -> list[str]:
    """The beads this one blocks on, sorted so a set compares without order."""
    return sorted(dep["depends_on_id"] for dep in bead.get("dependencies", [])
                  if dep["type"] == "blocks")


def metadata(bead: dict[str, Any]) -> dict[str, Any]:
    return bead.get("metadata") or {}


def fields_of(text: str) -> dict[str, Any]:
    return todo.parse_ticket(text)


def row(status: str, ticket_id: str) -> dict[str, str]:
    """One ticket's status line as a key=value map."""
    line = next(item for item in status.splitlines() if item.startswith(f"{ticket_id}\t"))
    return dict(pair.split("=", 1) for pair in line.split("\t")[1:])


def ticket_text(*frontmatter: str) -> str:
    return "---\n" + "\n".join(frontmatter) + "\n---\n" + SECTIONS


def build_repository(root: Path) -> None:
    """A primary `repo` cloned from a bare origin, and `feature`, a worktree on a branch of its own
    name. One commit on main; .agent-local and .worktrees are ignored."""
    origin = root / "origin.git"
    origin.mkdir(parents=True)
    setup_git(origin, "init", "-q", "--bare", "--template=", "--initial-branch=main")
    setup_git(origin, "fast-import", "--quiet", "--done", input=(
        "commit refs/heads/main\ncommitter Test <test@example.invalid> 1700000000 +0000\n"
        "data 4\nbase\n\ndone\n"))
    primary = root / "repo"
    setup_git(root, "clone", "-q", "--local", "--no-hardlinks", "--template=", str(origin), str(primary))
    (primary / ".git/info").mkdir(exist_ok=True)
    (primary / ".git/info/exclude").write_text(".agent-local/\n.worktrees/\n")
    setup_git(primary, "worktree", "add", "-qb", "feature", str(root / "feature"))


def write_plan(root: Path) -> None:
    """The plan before the drive: A, B and C and a gate that waits on all three, plus the ticket
    files the two appends and the two refused appends will be handed."""
    primary = root / "repo"
    plan, tickets = primary / ".agent-local/plan/example", primary / ".agent-local/tickets"
    plan.mkdir(parents=True)
    tickets.mkdir()
    (plan / "task-sequence.md").write_text(
        f"Feature-Worktree: {root}/feature\n"
        "Feature-Branch: feature\n"
        f"Baseline-Log: {plan}/base.log\n"
        "| Ticket | Path | Intent | Depends-On | Risk |\n"
        "|---|---|---|---|---|\n"
        "| A | .agent-local/tickets/a.md | the first ticket | - | low |\n"
        "| B | .agent-local/tickets/b.md | the second ticket | - | low |\n"
        "| C | .agent-local/tickets/c.md | the third ticket | - | low |\n"
        "| G | .agent-local/tickets/g.md | the gate | A, B, C | - |\n")
    files = ("Files:", "  - action: MODIFY", "    path: {}")
    written = {
        "a": ticket_text("id: A", "title: the first ticket", "Stage: NEW", "Depends-On: []",
                         "Risk: low", files[0], files[1], files[2].format("a.py")),
        "b": ticket_text("id: B", "title: the second ticket", "Stage: NEW", "Depends-On: []",
                         "Risk: low", files[0], files[1], files[2].format("b.py")),
        "c": ticket_text("id: C", "title: the third ticket", "Stage: NEW", "Depends-On: []",
                         "Risk: low", files[0], files[1], files[2].format("c.py")),
        "g": ticket_text("id: G", "title: the gate", 'Type: "integration-gate"', "Stage: NEW",
                         "Depends-On: [A, B, C]", "Risk: low",
                         "Files:", "  - action: VERIFY", "    path: g.py"),
        "d": ticket_text("id: D", "title: the appended ticket", "Stage: NEW", "Depends-On: [A]",
                         "Gate: G", "Risk: low", files[0], files[1], files[2].format("d.py")),
        "s": ticket_text("id: S", "title: the spike", "Type: spike", "Stage: NEW", "Depends-On: []",
                         "Blocks: [B]", "Time-Box: 30m", "Risk: low",
                         "Files:", "  - action: VERIFY", "    path: s.py"),
        # e.md writes the path A writes and does not wait on it: the overlap refusal.
        "e": ticket_text("id: E", "title: the refused ticket", "Stage: NEW", "Depends-On: []",
                         "Risk: low", files[0], files[1], files[2].format("a.py")),
        # q.md is a spike with a written path: the spike's own form fault.
        "q": ticket_text("id: Q", "title: the refused spike", "Type: spike", "Stage: NEW",
                         "Depends-On: []", "Time-Box: 30m", "Risk: low",
                         files[0], files[1], files[2].format("q.py")),
    }
    for name, text in written.items():
        (tickets / f"{name}.md").write_text(text)


def git_listed(primary: Path) -> dict[str, list[str]]:
    """The worktrees and branch names Git lists in the primary, sorted so equality is a set."""
    return {
        "worktrees": sorted(line.split(maxsplit=1)[0] for line in
                            setup_git(primary, "worktree", "list").splitlines() if line.strip()),
        "branches": sorted(setup_git(primary, "branch", "--format=%(refname:short)").split()),
    }


def read_all(tickets: Path) -> dict[str, str]:
    return {path.name: path.read_text() for path in sorted(tickets.glob("*.md"))}


def edit_file(path: Path, old: str, new: str) -> None:
    """A hand edit: the old text must be there, so a changed fixture cannot turn the edit into a no-op."""
    text = path.read_text()
    assert old in text, old
    path.write_text(text.replace(old, new))


def build_drive(tree: Path) -> dict[str, Any]:
    """The drive, run once: dispatch A; refuse two appends; append D and the spike S; dispatch S,
    write its note and record its answer; cancel C; the hand edit; a status after each step and one
    more after the edit. Everything the tests read is captured here."""
    root, home = tree / "world", tree / "home"
    home.mkdir()
    kept: dict[str, Any] = {"stdout": {}, "stderr": {}, "status": {}, "export": {},
                            "children": {}, "dag": {}, "tickets": {}, "snap": {}, "git": {}}
    env = {"HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
           "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}
    with pytest.MonkeyPatch.context() as patch:
        for key in [key for key in os.environ if key.startswith("GIT_")]:
            patch.delenv(key)
        for key, item in env.items():
            patch.setenv(key, item)
        patch.setattr(drive_ops, "lsof_output", lambda: "")
        build_repository(root)
        primary = root / "repo"
        bd_run(primary, "init", "--skip-agents", "--skip-hooks", "--prefix", "t")
        write_plan(root)
        plan = primary / ".agent-local/plan/example"
        tickets = primary / ".agent-local/tickets"
        tip_tree = setup_git(root / "feature", "rev-parse", "HEAD^{tree}").strip()
        (plan / "base.log").write_text(f"state={tip_tree}\n")
        (plan / "base.log.exit").write_text("0\n")
        patch.chdir(root)
        dag = str(plan / "task-sequence.md")

        def call(argv: list[str]) -> tuple[int, str, str]:
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = todo.main(argv)
            return rc, out.getvalue(), err.getvalue()

        def said(argv: list[str]) -> tuple[str, str]:
            rc, out, err = call(argv)
            assert rc == 0, (argv, err)
            return out, err

        def refused(argv: list[str]) -> str:
            rc, out, err = call(argv)
            assert rc == 1 and not out and err.startswith("todo: ") and err.endswith("\n"), (
                argv, rc, out, err)
            return err

        def snap() -> dict[str, Any]:
            return {"dag": (plan / "task-sequence.md").read_text(),
                    "tickets": read_all(tickets), "export": exported(primary)}

        kept["stdout"]["dispatch_a"], kept["stderr"]["dispatch_a"] = said(
            ["dispatch", dag, "A", "--out", str(tree / "briefs")])
        kept["status"]["dispatched"], kept["stderr"]["dispatched"] = said(["status", dag])
        epic = next(bead_id for bead_id, bead in exported(primary).items()
                    if bead["issue_type"] == "epic")
        kept["snap"]["before_refused_append"] = snap()
        kept["stderr"]["append_e"] = refused(
            ["append", dag, str(tickets / "e.md"), "--reason", "another change"])
        kept["snap"]["after_refused_append"] = snap()
        kept["stderr"]["append_q"] = refused(
            ["append", dag, str(tickets / "q.md"), "--reason", "another question"])
        kept["stdout"]["append_d"], kept["stderr"]["append_d"] = said(
            ["append", dag, str(tickets / "d.md"), "--reason", D_REASON])
        kept["status"]["appended_d"], kept["stderr"]["appended_d"] = said(["status", dag])
        kept["export"]["appended_d"] = exported(primary)
        kept["children"]["appended_d"] = children(primary, epic)
        kept["dag"]["appended_d"] = (plan / "task-sequence.md").read_text()
        kept["tickets"]["appended_d"] = read_all(tickets)
        kept["stdout"]["append_s"], kept["stderr"]["append_s"] = said(
            ["append", dag, str(tickets / "s.md"), "--reason", "an open question"])
        kept["status"]["appended_s"], kept["stderr"]["appended_s"] = said(["status", dag])
        kept["git"]["before_spike"] = git_listed(primary)
        kept["stdout"]["dispatch_s"], kept["stderr"]["dispatch_s"] = said(
            ["dispatch", dag, "S", "--out", str(tree / "briefs")])
        kept["git"]["after_spike"] = git_listed(primary)
        note = plan / "reports" / "S-note.md"
        note.parent.mkdir(exist_ok=True)
        note.write_text(ANSWER + "\n")
        kept["stdout"]["record_s"], kept["stderr"]["record_s"] = said(
            ["record", dag, f"RESULT: S COMPLETE {ANSWER}"])
        kept["stderr"]["land_s"] = refused(["land", dag, "S"])
        kept["status"]["answered_s"], kept["stderr"]["answered_s"] = said(["status", dag])
        kept["export"]["answered_s"] = exported(primary)
        kept["children"]["answered_s"] = children(primary, epic)
        kept["tickets"]["answered_s"] = read_all(tickets)
        kept["stdout"]["cancel_c"], kept["stderr"]["cancel_c"] = said(
            ["cancel", dag, "C", "--reason", C_REASON])
        kept["status"]["cancelled_c"], kept["stderr"]["cancelled_c"] = said(["status", dag])
        kept["export"]["cancelled_c"] = exported(primary)
        kept["children"]["cancelled_c"] = children(primary, epic)
        kept["dag"]["cancelled_c"] = (plan / "task-sequence.md").read_text()
        kept["tickets"]["cancelled_c"] = read_all(tickets)
        # The hand edit a status meets: B's title changes, D's row leaves the table and its id
        # leaves the gate's Depends-On, in the ticket file and in the table's cell alike.
        edit_file(tickets / "b.md", "title: the second ticket\n", f"title: {B_RETITLED}\n")
        edit_file(tickets / "g.md", "Depends-On: [A, B, C, D]", "Depends-On: [A, B, C]")
        dag_text = (plan / "task-sequence.md").read_text().replace(
            "| A, B, C, D |", "| A, B, C |")
        dag_text = "".join(line for line in dag_text.splitlines(keepends=True)
                           if not line.startswith("| D |"))
        assert "| D |" not in dag_text
        (plan / "task-sequence.md").write_text(dag_text)
        kept["status"]["edited"], kept["stderr"]["edited"] = said(["status", dag])
        kept["export"]["edited"] = exported(primary)
        kept["children"]["edited"] = children(primary, epic)
        kept["status"]["settled"], kept["stderr"]["settled"] = said(["status", dag])
        kept["export"]["settled"] = exported(primary)
        kept["dag"]["final"] = (plan / "task-sequence.md").read_text()
        kept["tickets"]["final"] = read_all(tickets)
        kept["beads"] = {
            name: fields_of((tickets / f"{name}.md").read_text()).get("Bead")
            for name in ("a", "b", "c", "d", "s")}
        kept["beads"]["epic"] = epic
    return kept


@pytest.fixture(scope="session")
def drive(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """The drive's captured results; built once and shared between workers through a pickle."""
    base = tmp_path_factory.getbasetemp().resolve()
    shared = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    saved = built_once(shared, "todo-grown-drive", lambda tree: (tree / "drive.pickle").write_bytes(
        pickle.dumps(build_drive(tree))))
    return pickle.loads((saved / "drive.pickle").read_bytes())


def test_an_appended_ticket_reaches_the_tracker_with_its_links_and_counts(drive):
    """After append D and a status, D's bead sits under the epic blocked on A's and marked as added,
    the epic counts the growth, and status prints the same line with the gate waiting on D."""
    issues = drive["export"]["appended_d"]
    beads = drive["beads"]
    d = issues[beads["d"]]
    assert parent_of(d) == beads["epic"]
    assert waits_on(d) == [beads["a"]]
    assert metadata(d)["todo_added_at"] and metadata(d)["todo_added_reason"] == D_REASON
    epic = issues[beads["epic"]]
    assert str(metadata(epic)["todo_original"]) == "3"
    assert str(metadata(epic)["todo_added"]) == "1"
    status = drive["status"]["appended_d"]
    assert "Growth: original=3 added=1 cancelled=0" in status
    # The gate's ticket file gained D's id, and the drive holds the gate waiting on it.
    assert "D" in fields_of(drive["tickets"]["appended_d"]["g.md"])["Depends-On"]
    assert row(status, "G")["state"] == "waiting"


def test_an_appended_spike_is_answered_and_never_landed(drive):
    """The spike's bead is of bd's spike type; its dispatch makes no worktree or branch; the recorded
    answer leaves S complete with its note as Report and its bead closed; B is ready; land refuses."""
    issues = drive["export"]["answered_s"]
    beads = drive["beads"]
    s = issues[beads["s"]]
    assert s["issue_type"] == "spike"
    assert drive["git"]["before_spike"] == drive["git"]["after_spike"]
    s_fields = fields_of(drive["tickets"]["answered_s"]["s.md"])
    assert s_fields["Stage"] == "COMPLETE"
    assert str(s_fields["Report"]).endswith("/reports/S-note.md")
    assert s["status"] == "closed"
    assert s["close_reason"] == f"Spike answered: {ANSWER}"
    # B gained S in its Depends-On when the spike blocked it, and the edge reached the tracker too.
    assert fields_of(drive["tickets"]["answered_s"]["b.md"])["Depends-On"] == ["S"]
    assert waits_on(issues[beads["b"]]) == [beads["s"]]
    assert row(drive["status"]["answered_s"], "B")["state"] == "ready"
    assert "a spike ends in a note; it is never landed" in drive["stderr"]["land_s"]


def test_a_cancelled_ticket_leaves_the_drive_and_closes_its_bead(drive):
    """After cancel C and a status, C's bead is closed with the plan's reason, the epic counts one
    cancelled, C's row stays in the table, and the gate's wait on C is over."""
    issues = drive["export"]["cancelled_c"]
    beads = drive["beads"]
    c = issues[beads["c"]]
    assert (c["status"], c["close_reason"]) == ("closed", f"Cancelled by the plan: {C_REASON}")
    assert str(metadata(issues[beads["epic"]])["todo_cancelled"]) == "1"
    assert re.search(r"^\| C \|", drive["dag"]["cancelled_c"], re.M)
    # A cancelled dependency keeps its place in the gate's Depends-On for the record, but a gate
    # waits only on live tickets: the call went through with the gate behind C, the gate's state is
    # still waiting on the live ones, and no warning names it as held by a cancelled ticket.
    assert "C" in fields_of(drive["tickets"]["cancelled_c"]["g.md"])["Depends-On"]
    assert "C: CANCELLED" in drive["stdout"]["cancel_c"]
    status = drive["status"]["cancelled_c"]
    assert row(status, "G")["state"] == "waiting"
    assert "G: depends on cancelled" not in status


def test_a_hand_edit_is_met_by_the_next_status(drive):
    """After the hand edit and a status, B's bead holds the new title, D's bead is closed as removed
    from the plan, and a second status leaves the export as the first wrote it but for the touch of
    the bead whose builder is still out."""
    issues = drive["export"]["edited"]
    beads = drive["beads"]
    assert issues[beads["b"]]["title"] == f"B: {B_RETITLED}"
    d = issues[beads["d"]]
    assert (d["status"], d["close_reason"]) == (
        "closed", "Cancelled by the plan: removed from the task sequence")
    before, after = drive["export"]["edited"], drive["export"]["settled"]
    assert before.keys() == after.keys()
    for bead_id, first in before.items():
        first, second = dict(first), dict(after[bead_id])
        if bead_id == beads["a"]:
            # The in-flight bead's touch is the one change a second status makes: todo_touched must
            # have moved (and bd moves updated_at with it); both are then set aside for the compare.
            first_meta, second_meta = dict(metadata(first)), dict(metadata(second))
            assert first_meta["todo_touched"] != second_meta["todo_touched"]
            first_meta["todo_touched"] = second_meta["todo_touched"] = "-"
            first["metadata"], second["metadata"] = first_meta, second_meta
            first["updated_at"] = second["updated_at"] = "-"
        assert first == second, bead_id


def test_a_refused_append_leaves_the_plan_and_the_tracker_alone(drive):
    """A new ticket that writes the path A is building, without waiting on A, is refused and writes
    nothing: the DAG, the ticket files and the tracker are exactly as before the call."""
    assert "overlapping Files" in drive["stderr"]["append_e"]
    assert drive["snap"]["before_refused_append"] == drive["snap"]["after_refused_append"]


def test_append_takes_a_spike_only_in_its_form(drive):
    """A spike ticket file with a written path is refused with the spike's own form fault."""
    assert "a spike's Files only read; q.py is written" in drive["stderr"]["append_q"]
