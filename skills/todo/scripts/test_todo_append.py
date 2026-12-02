"""todo.py append: a written ticket joins a plan under way, its neighbours made to wait on it.

The verb runs on records built by hand (hand_built.py): gather() and the bead settle are replaced
so no process starts, and the tests check what append prints, refuses and leaves in the repository
and the plan files, never which command read a fact. The one end-to-end test drives a real
repository through main and is marked slow.
"""

import importlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
plan_io = importlib.import_module("plan_io")
drive_ops = importlib.import_module("drive_ops")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
append = importlib.import_module("append")
cancel = importlib.import_module("cancel")

edit, ticket, snapshot = hand_built.edit, hand_built.ticket, hand_built.snapshot
NOW = hand_built.NOW

ROWS = [
    "A | .agent-local/tickets/a.md | the first ticket | - | low",
    "B | .agent-local/tickets/b.md | the second ticket | - | low",
    "C | .agent-local/tickets/c.md | the third ticket | - | low",
]


class Clock(datetime):
    """The one time append stamps: facts.now, so the row's date is fixed."""

    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat(NOW)


def plan(root, rows, *extra_columns):
    """The example drive's DAG, with a table of the five columns append's row fills, plus any extra."""
    dag = root / hand_built.DAG
    header = dag.read_text().split("| Ticket")[0]
    cols = ["Ticket", "Path", "Intent", "Depends-On", "Risk", *extra_columns]
    dag.write_text(header + "| " + " | ".join(cols) + " |\n" + "|" + "---|" * len(cols) + "\n"
                   + "".join(f"| {row} |\n" for row in rows))


def drive(root):
    """Facts of the drive on disk, as gather() builds them."""
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def fields(path):
    return todo.parse_ticket(path.read_text())


def row_of(root, ticket_id):
    """The DAG's lines and the index of ticket_id's row."""
    lines = (root / hand_built.DAG).read_text().splitlines()
    return lines, next(i for i, line in enumerate(lines) if line.startswith(f"| {ticket_id} |"))


def left_as(root, name, stage, **more):
    """A ticket as a verb's write leaves it at `stage`, none of the verb's bead steps run."""
    text = ticket(root, name).read_text()
    start = text.index("Stage: ")
    extra = "".join(f"\n{key.replace('_', '-')}: {json.dumps(item)}" for key, item in more.items())
    ticket(root, name).write_text(text[:start] + f'Stage: "{stage}"{extra}' + text[text.index("\n", start):])


def gate(root, deps):
    """Append gate ticket G to the plan, waiting on deps."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text() + "| G | .agent-local/tickets/g.md | the gate | A | - |\n")
    source = ticket(root).read_text()
    (root / hand_built.TICKETS / "g.md").write_text(
        source.replace("id: A", "id: G").replace("Stage: NEW", 'Stage: NEW\nType: "integration-gate"')
              .replace("Depends-On: []", f"Depends-On: [{', '.join(deps)}]")
              .replace("path: a.py", "path: g.py"))


def new_ticket(root, name="N", extra="", deps="[]", files="n.py"):
    """A spec-written NEW ticket on disk under the tickets folder, not yet a row of the plan."""
    path = root / hand_built.TICKETS / f"{name.lower()}.md"
    path.write_text(
        f"---\nid: {name}\ntitle: the missing piece\nStage: NEW\nDepends-On: {deps}\nRisk: low\n{extra}"
        f"Files:\n  - action: MODIFY\n    path: {files}\n---\n"
        "## Scope\nAdd what the plan missed.\n\n## Acceptance Criteria → Tests\nIt works.\n\n## Verify\ntrue\n")
    return path


def args_for(root, path, reason="why it joined", after=None):
    argv = ["append", str(root / hand_built.DAG), str(path), "--reason", reason]
    if after is not None:
        argv += ["--after", after]
    return todo.build_parser()[0].parse_args(argv)


def appended(root, path, **kw):
    return append.run(args_for(root, path, **kw))


@pytest.fixture
def root(tmp_path):
    root = tmp_path.resolve()
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    plan(root, ROWS)
    return root


@pytest.fixture(autouse=True)
def write_state(request, monkeypatch):
    """The drive-wide write check answered as a healthy drive, for every test on the hand-built drive."""
    if "root" in request.fixturenames:
        return hand_built.write_states(monkeypatch, request.getfixturevalue("root"))
    return None


@pytest.fixture
def gathered(root, monkeypatch):
    """gather() replaced by the hand-built drive, the time fixed, and the bead settle recorded."""
    calls = []
    monkeypatch.setattr(drive_ops, "gather", lambda dag: drive(root))
    monkeypatch.setattr(
        sync, "settle_beads",
        lambda facts: calls.append((facts, (root / hand_built.DAG).read_text())))
    monkeypatch.setattr(append, "datetime", Clock)
    return calls


@pytest.mark.pure
def test_an_indented_fence_hides_its_sample_rows_from_every_dag_read():
    # A plan documents its table shape with an example fenced inside a list; those rows are not tickets.
    plan = (
        "1. Paste this shape:\n"
        "   ```md\n"
        "| Ticket | Intent |\n"
        "|---|---|\n"
        "| Z | sample |\n"
        "   ```\n"
        "\n"
        "| Ticket | Intent |\n"
        "|---|---|\n"
        "| A | One |\n"
    )
    _, rows = plan_io.scan_dag(plan)
    assert [row[0] for row in rows] == ["A"]
    columns, found = append.table(plan)
    assert columns == ["ticket", "intent"] and [row[1] for row in found] == ["A"]
    marked = cancel.dag_marked(plan, {"A": "(cancelled)"})
    assert "| A | One (cancelled) |" in marked
    assert "| Z | sample |" in marked


@pytest.mark.pure
def test_append_refuses_an_original_ticket_of_the_plan(root, gathered):
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="already a ticket"):
        appended(root, ticket(root, "b"))
    assert snapshot(root) == before




























































def setup_git(cwd, *args, input=None):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                            timeout=10, input=input)
    assert result.returncode == 0, result.stderr
    return result.stdout


def build_repository(root):
    """A primary `repo` cloned from a bare origin, and the `feature` and `other` worktrees the example
    drive names, all at one commit."""
    origin = root / "origin.git"
    origin.mkdir(parents=True)
    setup_git(origin, "init", "-q", "--bare", "--template=", "--initial-branch=main")
    setup_git(origin, "fast-import", "--quiet", "--done", input=(
        "commit refs/heads/main\ncommitter Test <test@example.invalid> 1700000000 +0000\n"
        "data 4\nbase\n\ndone\n"
    ))
    setup_git(root, "clone", "-q", "--local", "--no-hardlinks", "--template=", str(origin), str(root / "repo"))
    (root / "repo/.git/info").mkdir(exist_ok=True)
    (root / "repo/.git/info/exclude").write_text(".agent-local/\n.worktrees/\n")
    setup_git(root / "repo", "worktree", "add", "-qb", "feature", str(root / "feature"))
    setup_git(root / "repo", "worktree", "add", "-qb", "other", str(root / "other"))


