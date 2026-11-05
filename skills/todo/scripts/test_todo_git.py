import importlib
import os
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")


@pytest.fixture(scope="session")
def built(tmp_path_factory):
    root = tmp_path_factory.mktemp("todo-built").resolve()
    home = root / "home"
    home.mkdir()
    env = {key: item for key, item in os.environ.items() if not key.startswith("GIT_")}
    env.update(HOME=str(home), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
               GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid")
    with pytest.MonkeyPatch.context() as patch:
        for key in list(os.environ):
            if key.startswith("GIT_"):
                patch.delenv(key)
        for key, item in env.items():
            patch.setenv(key, item)
        origin = root / "origin.git"
        origin.mkdir()
        todo.run(origin, "init", "-q", "--bare", "--template=", "--initial-branch=main")
        todo.run(origin, "fast-import", "--quiet", "--done", input=(
            "commit refs/heads/main\ncommitter Test <test@example.invalid> 1700000000 +0000\n"
            "data 4\nbase\n\ndone\n"
        ))
        primary = root / "repo"
        todo.run(root, "clone", "-q", "--local", "--no-hardlinks", "--template=", str(origin), str(primary))
        (primary / ".git/info").mkdir(exist_ok=True)
        (primary / ".git/info/exclude").write_text(".agent-local/\n.worktrees/\n")
        todo.run(primary, "worktree", "add", "-qb", "feature", str(root / "feature"))
        todo.run(primary, "worktree", "add", "-qb", "other", str(root / "other"))
    return root, env


@pytest.fixture
def world(built, tmp_path, monkeypatch):
    source, env = built
    root = tmp_path / "world"
    shutil.copytree(source, root)
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    for key, item in env.items():
        monkeypatch.setenv(key, item)
    primary = root / "repo"
    for name in ("feature", "other"):
        (root / name / ".git").write_text(f"gitdir: {primary}/.git/worktrees/{name}\n")
        (primary / f".git/worktrees/{name}/gitdir").write_text(f"{root}/{name}/.git\n")
    plan = primary / ".agent-local/plan/example"
    tickets = primary / ".agent-local/tickets"
    plan.mkdir(parents=True)
    tickets.mkdir(parents=True)
    (plan / "task-sequence.md").write_text(
        f"Feature-Worktree: {root}/feature\nFeature-Branch: feature\nBaseline-Log: {plan}/base.log\n"
        "| Ticket | Path |\n|---|---|\n| A | .agent-local/tickets/a.md |\n| B | - |\n"
    )
    for ticket_id in ("A", "B", "C"):
        (tickets / f"{ticket_id.lower()}.md").write_text(
            f"---\nid: {ticket_id}\ntitle: {ticket_id}\nStage: NEW\nDepends-On: []\n"
            "Files:\n  - action: MODIFY\n    path: source.py\n---\n## Scope\nTest\n"
        )
    return root, plan / "task-sequence.md"


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


@pytest.mark.parametrize("caller", ["feature", "other"])
def test_status_reads_only_dag_tickets_from_primary_without_writes(world, monkeypatch, capsys, caller):
    root, dag = world
    monkeypatch.chdir(root / caller)
    before = snapshot(root)
    calls = []
    real = todo.run

    def recording(cwd, *args, **kwargs):
        calls.append(args)
        return real(cwd, *args, **kwargs)

    monkeypatch.setattr(todo, "run", recording)
    assert todo.main(["status", str(dag)]) == 0
    output = capsys.readouterr().out
    assert f"Primary: {root}/repo\n" in output
    assert "Feature identity: OK" in output
    rows = [line for line in output.splitlines() if "\tStage=" in line]
    assert [row.split("\t")[0] for row in rows] == ["A", "B"]
    assert all("\tstate=ready\tWorktree=no\tBuilder-Result=-\tReview=-\tLanded=-" in row for row in rows)
    assert calls and {args[0] for args in calls} <= {"worktree", "rev-parse", "symbolic-ref", "status"}
    assert all(args[:3] == ("worktree", "list", "--porcelain") for args in calls if args[0] == "worktree")
    assert snapshot(root) == before


@pytest.mark.parametrize("problem", ["missing-header", "ambiguous-id", "outside-path", "symlink", "mismatched-id",
                                    "missing-ticket", "foreign-dependency", "cycle", "duplicate-field"])
def test_status_refuses_invalid_drive_without_partial_output_or_writes(world, capsys, problem):
    root, dag = world
    tickets = root / "repo/.agent-local/tickets"
    if problem == "missing-header":
        dag.write_text("| Ticket | Intent |\n|---|---|\n| A | one |\n")
    elif problem == "ambiguous-id":
        (tickets / "duplicate.md").write_bytes((tickets / "b.md").read_bytes())
    elif problem == "outside-path":
        dag.write_text(dag.read_text().replace(".agent-local/tickets/a.md", "../outside.md"))
    elif problem == "symlink":
        (tickets / "link.md").symlink_to(root / "other/.git")
        dag.write_text(dag.read_text().replace(".agent-local/tickets/a.md", ".agent-local/tickets/link.md"))
    elif problem == "mismatched-id":
        dag.write_text(dag.read_text().replace(".agent-local/tickets/a.md", ".agent-local/tickets/c.md"))
    elif problem == "missing-ticket":
        dag.write_text(dag.read_text().replace(".agent-local/tickets/a.md", ".agent-local/tickets/missing.md"))
    elif problem == "foreign-dependency":
        (tickets / "a.md").write_text((tickets / "a.md").read_text().replace("Depends-On: []", "Depends-On: [C]"))
    elif problem == "cycle":
        for ticket_id, dep in (("a", "B"), ("b", "A")):
            path = tickets / f"{ticket_id}.md"
            path.write_text(path.read_text().replace("Depends-On: []", f"Depends-On: [{dep}]"))
    else:
        (tickets / "a.md").write_text((tickets / "a.md").read_text().replace("Stage: NEW", "Stage: NEW\nStage: BUILD"))
    before = snapshot(root)
    assert todo.main(["status", str(dag)]) == 1
    output = capsys.readouterr()
    assert not output.out
    assert output.err.startswith("todo: ")
    if problem == "missing-header":
        assert all(key in output.err for key in ("Feature-Worktree", "Feature-Branch", "Baseline-Log"))
    assert snapshot(root) == before


@pytest.mark.parametrize(("change", "expected"), [
    ("primary", "not a linked worktree"), ("branch", "checked out"), ("dirty", "not clean"),
    ("default", "default branch"), ("missing", "not a linked worktree"),
])
def test_feature_identity_is_reported_as_fact(world, capsys, change, expected):
    root, dag = world
    if change == "primary":
        dag.write_text(dag.read_text().replace(f"{root}/feature", f"{root}/repo"))
    elif change == "branch":
        dag.write_text(dag.read_text().replace("Feature-Branch: feature", "Feature-Branch: other"))
    elif change == "dirty":
        (root / "feature/untracked").write_text("dirty")
    elif change == "default":
        todo.run(root / "repo", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feature")
    else:
        dag.write_text(dag.read_text().replace(f"{root}/feature", f"{root}/absent"))
    before = snapshot(root)
    assert todo.main(["status", str(dag)]) == 0
    output = capsys.readouterr().out
    assert "Feature identity: FAIL" in output and expected in output
    assert snapshot(root) == before


def test_brief_commands_read_only_git_and_match_ticket_inputs(world, monkeypatch, capsys):
    root, dag = world
    tickets = root / "repo/.agent-local/tickets"
    sha = todo.run(root / "feature", "rev-parse", "HEAD").strip()
    path = tickets / "a.md"
    path.write_text(path.read_text().replace(
        "Stage: NEW", f"Stage: BUILD\nWorktree: {root}/other\nBranch: other\nBase: {sha}\n"
        f"Builder-Result: COMPLETE {sha} (2026-11-05T12:00:00Z)\nReport: {root}/report.md"
    ))
    calls = []
    real = todo.run

    def recording(cwd, *args, **kwargs):
        calls.append(args)
        return real(cwd, *args, **kwargs)

    monkeypatch.setattr(todo, "run", recording)
    before = snapshot(root)
    assert todo.main(["brief", str(dag), "review", "A"]) == 0
    review = capsys.readouterr().out
    assert f"**Ticket:** {path}" in review and f"**Commit:** {sha}" in review
    assert snapshot(root) == before
    path.write_text(path.read_text().replace("Stage: BUILD", "Stage: COMPLETE"))
    gate = tickets / "b.md"
    gate.write_text(gate.read_text().replace("Stage: NEW", "Stage: NEW\nType: integration-gate")
                    .replace("Depends-On: []", "Depends-On: [A]"))
    before = snapshot(root)
    assert todo.main(["brief", str(dag), "gate", "B"]) == 0
    output = capsys.readouterr().out
    assert f"**Slice tickets:** {path}" in output and "GATE B: PASS" in output
    assert calls and {args[0] for args in calls} <= {"worktree", "rev-parse", "symbolic-ref", "status"}
    assert snapshot(root) == before
