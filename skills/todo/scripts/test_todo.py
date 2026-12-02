import importlib
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
drive_ops = importlib.import_module("drive_ops")

pytestmark = pytest.mark.pure


def test_landing_states_expose_deterministic_commands_without_selecting_work():
    fields = {"Stage": "BUILD", "Worktree": "/repo/.worktrees/drive-a", "Builder-Result": "COMPLETE " + "a" * 40,
              "Review": "VERIFIED", "Dispatches": "1"}
    ticket = todo.Ticket("A", Path("/tickets/a.md"), fields, True)
    facts = todo.Facts(tickets=[ticket], dag=Path("/repo/.agent-local/plan/drive/task-sequence.md"),
                       header={"Feature-Worktree": "/feature", "Feature-Branch": "feature", "Baseline-Log": "/base"})
    ticket.scratch_present = True
    assert todo.plan(facts)[0].state == "landing-pending"
    assert "Next: A:" in todo.status(facts) and "land" in todo.status(facts)
    fields["Landing-Log"] = "/repo/.agent-local/plan/drive/reports/A-1-failure.log"
    assert todo.plan(facts)[0].state == "landing-failed"
    assert todo.next_action(facts, ticket, "landing-failed") == (
        f"python3 {Path(cast(str, todo.__file__)).resolve()} land {facts.dag} A"
    )
    ticket.scratch_present = False
    assert "after-wave" in todo.status(facts)
    ticket.scratch_present = True
    fields["Landed"] = "a" * 40 + " on feature"
    assert todo.plan(facts)[0].state == "landing"
    assert "land" in todo.status(facts)
    facts.feature_errors = ("feature moved",)
    assert "Next: A: HALT: feature moved" in todo.status(facts)


def test_process_boundary_allows_only_bounded_git_state_and_tidy_probe(tmp_path, monkeypatch, capsys):
    with pytest.raises(SystemExit) as help_exit:
        todo.main(["land", "--help"])
    assert help_exit.value.code == 0 and "--log" in capsys.readouterr().out
    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, "state=proof\n", "")

    monkeypatch.setattr(drive_ops.subprocess, "run", run)
    prefix = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(tmp_path)]
    longrun = str(Path(cast(str, todo.__file__)).resolve().parents[2] / "shared/scripts/longrun.sh")
    for argv in (
        [longrun, "state"], ["lsof", "-d", "cwd", "-FpRcn"],
        prefix + ["worktree", "add", "--detach", str(tmp_path / ".worktrees/candidate"), "a" * 40],
        prefix + ["merge", "--ff-only", "b" * 40],
        [sys.executable, "-B", str(tmp_path / "tests/scope.py"), "--paths", "a.py"],
    ):
        assert todo.process_run(tmp_path, argv).stdout == "state=proof\n"
    assert len(calls) == 5
    assert all(kwargs["timeout"] == 10 and kwargs["cwd"] == tmp_path
               and kwargs.get("shell", False) is False and kwargs["capture_output"]
               for _, kwargs in calls)
    for argv in (
        ["pytest", "-q"], [sys.executable, "-c", "pass"], [sys.executable, "-B", "/elsewhere/scope.py", "--paths", "a"], [longrun, "start", "suite"],
        [longrun, "wait", "log"], ["bash", "-c", "true"], prefix + ["rebase", "main"],
        prefix + ["checkout", "main"], prefix + ["switch", "main"], prefix + ["reset", "--hard"],
        prefix + ["update-ref", "refs/heads/main", "a" * 40], prefix + ["branch", "-f", "main"],
        prefix + ["worktree", "remove", "--force", str(tmp_path / ".worktrees/candidate")],
        prefix + ["worktree", "remove", str(tmp_path / "foreign")],
        prefix + ["worktree", "add", "--detach", str(tmp_path / "foreign"), "a" * 40],
        prefix + ["commit", "-am", "unrequested"],
        prefix + ["diff", "--output=unrequested", "HEAD"],
        prefix + ["diff", "--ext-diff", "HEAD"],
        prefix + ["diff", "--no-ext-diff", "--binary", "a" * 40, "b" * 40],
        prefix + ["status", "--porcelain", "--ignored"],
        prefix + ["log", "-p", "a" * 40],
    ):
        with pytest.raises(todo.TodoError, match="unlisted"):
            todo.process_run(tmp_path, argv)
    with pytest.raises(todo.TodoError):
        todo.process_run(tmp_path.parent, prefix + ["status", "--porcelain"])
    assert len(calls) == 5


def definition_ticket():
    text = ('---\nid: A\nStage: NEW\nDepends-On: []\nFiles:\n  - action: MODIFY\n'
            '    path: a.py\n---\n## Scope\none\n## Acceptance Criteria → Tests\n'
            'two\n## Verify\ntrue\n## Notes\nunchanged\n')
    return todo.Ticket("A", Path("/tickets/a.md"), todo.parse_ticket(text), text=text)


























def brief_facts():
    return todo.Facts(
        header={"Feature-Worktree": "/repo/feature", "Feature-Branch": "feature", "Baseline-Log": "/repo/base.log"},
        feature_tip="c" * 40,
        templates=(Path(__file__).resolve().parents[1] / "references/execution-templates.md").read_text(),
        tickets=[
            todo.Ticket(ticket_id, Path(f"/tickets/{ticket_id}.md"), {
                "Stage": "BUILD", "Depends-On": [], "Worktree": f"/work/{ticket_id}", "Branch": f"feat/{ticket_id}",
                "Base": "a" * 40, "Builder-Result": f"COMPLETE {'b' * 40} (2026-11-05T12:00:00Z)",
                "Report": f"/work/{ticket_id}/report.md",
            })
            for ticket_id in ("A", "B")
        ],
    )
























def write_plan(primary: Path, slug: str, tickets: dict[str, str], header: bool = True) -> Path:
    plan = primary / ".agent-local/plan" / slug
    folder = primary / ".agent-local/tickets" / slug
    plan.mkdir(parents=True)
    folder.mkdir(parents=True)
    rows = []
    for number, (ticket_id, fields) in enumerate(tickets.items(), 1):
        path = folder / f"{number:03d}-{ticket_id.lower()}.md"
        path.write_text(f"---\nid: {ticket_id}\n{fields}\n---\n## Scope\n")
        rows.append(f"| {ticket_id} | {path.relative_to(primary)} |")
    lines = [f"Feature-Worktree: {primary}/.worktrees/{slug}", f"Feature-Branch: feat/{slug}",
             f"Baseline-Log: {plan}/reports/base.log"] if header else []
    dag = plan / "task-sequence.md"
    dag.write_text("\n".join([f"# {slug}", *lines, "", "| Ticket | Path |", "|---|---|", *rows, ""]))
    return dag






