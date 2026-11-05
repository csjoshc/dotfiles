import importlib
import io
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


def test_named_drive_id_lookup_excludes_scratch_and_symlinks(world, capsys):
    root, dag = world
    tickets = root / "repo/.agent-local/tickets"
    (tickets / "named").mkdir()
    (tickets / "b.md").rename(tickets / "named/b.md")
    (tickets / "tdd").mkdir()
    (tickets / "tdd/duplicate.md").write_bytes((tickets / "named/b.md").read_bytes())
    (tickets / "escape").symlink_to(root / "other", target_is_directory=True)
    (tickets / "alias.md").symlink_to(tickets / "named/b.md")
    assert todo.main(["status", str(dag)]) == 0
    assert "B\tStage=NEW\tstate=ready" in capsys.readouterr().out
    (tickets / "named/duplicate.md").write_bytes((tickets / "named/b.md").read_bytes())
    before = snapshot(root)
    assert todo.main(["status", str(dag)]) == 1
    assert "found 2" in capsys.readouterr().err
    assert snapshot(root) == before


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


def prepare_dispatch(world):
    root, dag = world
    (dag.parent / "base.log").write_text("state=base\n")
    (dag.parent / "base.log.exit").write_text("0\n")
    for name in ("a", "b"):
        path = root / f"repo/.agent-local/tickets/{name}.md"
        path.write_text(path.read_text().replace("Stage: NEW", "Stage: NEW\nRisk: low")
                        .replace("source.py", f"{name}.py")
                        + "\n## Acceptance Criteria → Tests\nWorks\n\n## Verify\ntrue\n")
    return root, dag


def test_dispatch_cuts_from_feature_tip_and_reprints_without_mutation(world, capsys, monkeypatch):
    root, dag = prepare_dispatch(world)
    monkeypatch.chdir(root / "feature")
    before = (root / "repo/.agent-local/tickets/a.md").read_text()
    tip = todo.run(root / "feature", "rev-parse", "HEAD").strip()
    calls = []
    real = todo.run

    def recording(cwd, *args, **kwargs):
        calls.append((cwd, args))
        return real(cwd, *args, **kwargs)

    monkeypatch.setattr(todo, "run", recording)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    output = capsys.readouterr().out
    worker = root / "repo/.worktrees/example-a"
    assert f"**Worktree:** {worker}" in output
    assert "**Branch:** feature-a" in output
    assert f"**Base:** {tip}" in output
    assert "RESULT: A COMPLETE <full commit sha>" in output
    assert "<absolute" not in output
    ticket = root / "repo/.agent-local/tickets/a.md"
    fields = todo.parse_ticket(ticket.read_text())
    assert fields["Dispatches"] == "1" and len(fields["Ticket-Hash"]) == 64
    assert fields["Stage"] == "BUILD" and fields["Base"] == tip
    assert ticket.read_text().split("---\n", 2)[2] == before.split("---\n", 2)[2]
    assert todo.run(worker, "rev-parse", "HEAD").strip() == tip
    saved = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    assert capsys.readouterr().out == output
    assert snapshot(root) == saved
    assert {args[0] for _, args in calls} <= {
        "worktree", "rev-parse", "symbolic-ref", "status", "check-ignore", "rev-list",
    }
    writes = [(cwd, args) for cwd, args in calls if args[:2] == ("worktree", "add")]
    assert writes == [(root / "repo", ("worktree", "add", "-b", "feature-a", str(worker), tip))]


@pytest.mark.parametrize("problem", [
    "overlap", "parent-path", "case-alias", "medium", "high", "dependency", "gate", "no-commit",
    "dirty-feature", "wrong-feature", "primary-feature", "not-ignored", "path-collision",
    "branch-collision", "escape", "symlink", "missing-baseline",
])
def test_dispatch_preflights_entire_wave_without_writes(world, capsys, problem):
    root, dag = prepare_dispatch(world)
    a = root / "repo/.agent-local/tickets/a.md"
    b = root / "repo/.agent-local/tickets/b.md"
    if problem in {"overlap", "parent-path", "case-alias"}:
        b.write_text(b.read_text().replace("b.py", {"overlap": "a.py", "parent-path": "a.py/child",
                                                   "case-alias": "A.py"}[problem]))
    elif problem in {"medium", "high"}:
        b.write_text(b.read_text().replace("Risk: low", f"Risk: {problem}"))
    elif problem in {"dependency", "gate", "no-commit"}:
        b.write_text(b.read_text().replace("Depends-On: []", "Depends-On: [A]") if problem == "dependency"
                     else b.read_text().replace("Stage: NEW", "Stage: NEW\n" + (
                         "Type: integration-gate" if problem == "gate" else "Branch: none")))
    elif problem == "dirty-feature":
        (root / "feature/dirty").write_text("dirty")
    elif problem in {"wrong-feature", "primary-feature"}:
        dag.write_text(dag.read_text().replace("Feature-Branch: feature", "Feature-Branch: other")
                       if problem == "wrong-feature"
                       else dag.read_text().replace(f"{root}/feature", f"{root}/repo"))
    elif problem == "not-ignored":
        (root / "repo/.git/info/exclude").write_text(".agent-local/\n")
    elif problem == "path-collision":
        (root / "repo/.worktrees/example-b").mkdir(parents=True)
    elif problem == "branch-collision":
        todo.run(root / "repo", "branch", "feature-b", "feature")
    elif problem == "escape":
        b.write_text(b.read_text().replace("b.py", "../outside"))
    elif problem == "symlink":
        (root / "feature/escape").symlink_to(root / "other")
        b.write_text(b.read_text().replace("b.py", "escape/b.py"))
    else:
        (dag.parent / "base.log.exit").unlink()
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A", "B"]) == 1
    assert capsys.readouterr().err
    assert snapshot(root) == before and "Dispatched-At" not in a.read_text()


def test_dispatch_reuses_interrupted_creation_and_checks_active_returned_ownership(world, capsys):
    root, dag = prepare_dispatch(world)
    worker = root / "repo/.worktrees/example-a"
    todo.run(root / "repo", "worktree", "add", "-b", "feature-a", str(worker), "feature")
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    a = root / "repo/.agent-local/tickets/a.md"
    b = root / "repo/.agent-local/tickets/b.md"
    a.write_text(a.read_text().replace('Stage: "BUILD"', 'Stage: "BUILD"\nBuilder-Result: BUILD fix'))
    b.write_text(b.read_text().replace("b.py", "./a.py"))
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "B"]) == 1
    assert "overlapping Files" in capsys.readouterr().err
    assert snapshot(root) == before


@pytest.mark.slow
@pytest.mark.parametrize("stale_registration", [False, True])
def test_dispatch_recovers_missing_owned_worker_preserving_commit_and_archive(world, capsys, stale_registration):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    worker = root / "repo/.worktrees/example-a"
    todo.run(worker, "commit", "--allow-empty", "-qm", "builder")
    sha = todo.run(worker, "rev-parse", "HEAD").strip()
    a = root / "repo/.agent-local/tickets/a.md"
    archive = dag.parent / "reports/A-1-report.md"
    archive.parent.mkdir()
    archive.write_text("kept evidence\n")
    a.write_text(a.read_text().replace('Stage: "BUILD"', f'Stage: "BUILD"\nBuilder-Result: COMPLETE {sha}\n'
                                      f'Review: DRIFT-DETECTED\nReport: {worker}/.agent-local/reviews/A-report.md'))
    if stale_registration:
        shutil.rmtree(worker)
    else:
        todo.run(root / "repo", "worktree", "remove", str(worker))
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 0
    output = capsys.readouterr().out
    assert "**Re-scope:** no" in output
    assert todo.run(worker, "rev-parse", "HEAD").strip() == sha
    fields = todo.parse_ticket(a.read_text())
    assert fields["Dispatches"] == "2" and "Builder-Result" not in fields and "Report" not in fields
    assert archive.read_text() == "kept evidence\n"
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    assert capsys.readouterr().out == output and snapshot(root) == before
    report = worker / ".agent-local/reviews/A-report.md"
    report.parent.mkdir(parents=True)
    report.write_text("resumed evidence\n")
    assert todo.main(["record", str(dag), f"RESULT: A COMPLETE {sha}"]) == 0
    capsys.readouterr()
    assert todo.parse_ticket(a.read_text())["Builder-Result"].startswith(f"COMPLETE {sha} (")
    assert archive.read_text() == "kept evidence\n"


def test_dispatch_gone_rescopes_and_archives_report_without_overwrite(world, capsys, monkeypatch):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    worker = root / "repo/.worktrees/example-a"
    a = root / "repo/.agent-local/tickets/a.md"
    report = worker / ".agent-local/reviews/A-report.md"
    report.parent.mkdir(parents=True)
    report.write_text("original report")
    a.write_text(a.read_text().replace('Stage: "BUILD"', f'Stage: "BUILD"\nBuilder-Result: BUILD fix\n'
                                      f'Report: {report}').replace("Test\n", "New scope\n"))
    monkeypatch.chdir(worker)
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 1
    assert "caller is inside" in capsys.readouterr().err and snapshot(root) == before
    monkeypatch.chdir(root / "feature")
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 0
    assert "**Re-scope:** yes" in capsys.readouterr().out
    assert (dag.parent / "reports/A-1-report.md").read_text() == "original report"


def test_inflight_reprint_allows_builder_work_but_redispatch_refuses_dirty_worker(world, capsys):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    original = capsys.readouterr().out
    worker = root / "repo/.worktrees/example-a"
    (worker / "dirty").write_text("builder still running")
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    assert capsys.readouterr().out == original and snapshot(root) == before
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 1
    assert "dirty" in capsys.readouterr().err and snapshot(root) == before


@pytest.mark.parametrize("problem", [
    "locked", "foreign-registration", "missing-branch", "missing-report", "missing-log",
    "archive-collision", "landed", "foreign-path",
])
def test_dispatch_refuses_unsafe_resume_without_mutation(world, capsys, problem):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    worker = root / "repo/.worktrees/example-a"
    a = root / "repo/.agent-local/tickets/a.md"
    report = worker / ".agent-local/reviews/A-report.md"
    report.parent.mkdir(parents=True)
    report.write_text("report")
    a.write_text(a.read_text().replace('Stage: "BUILD"', f'Stage: "BUILD"\nBuilder-Result: BUILD fix\n'
                                      f'Report: {report}'))
    if problem == "locked":
        todo.run(root / "repo", "worktree", "lock", str(worker))
    elif problem == "foreign-registration":
        shutil.rmtree(worker)
        todo.run(root / "repo", "worktree", "remove", str(worker))
        todo.run(root / "repo", "worktree", "add", str(root / "foreign"), "feature-a")
    elif problem == "missing-branch":
        shutil.rmtree(worker)
        todo.run(root / "repo", "worktree", "remove", str(worker))
        todo.run(root / "repo", "branch", "-D", "feature-a")
    elif problem == "missing-report":
        report.unlink()
    elif problem == "missing-log":
        a.write_text(a.read_text().replace('Stage: "BUILD"', f'Stage: "BUILD"\nLanding-Log: {dag.parent}/reports/lost'))
    elif problem == "archive-collision":
        archive = dag.parent / "reports/A-1-report.md"
        archive.parent.mkdir()
        archive.write_text("different evidence")
    elif problem == "landed":
        a.write_text(a.read_text().replace('Stage: "BUILD"', 'Stage: "BUILD"\nLanded: already'))
    else:
        a.write_text(a.read_text().replace(str(worker), str(root / "other")))
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 1
    assert capsys.readouterr().err and snapshot(root) == before


@pytest.mark.slow
@pytest.mark.parametrize("changed_patch", [False, True])
def test_ejected_rebased_worker_resumes_only_with_matching_patch_and_failure_evidence(world, capsys, changed_patch):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    worker = root / "repo/.worktrees/example-a"
    (worker / "a.py").write_text("builder change\n")
    todo.run(worker, "add", "a.py")
    todo.run(worker, "commit", "-qm", "builder")
    sha = todo.run(worker, "rev-parse", "HEAD").strip()
    archive = dag.parent / "reports/A-1-report.md"
    archive.parent.mkdir()
    archive.write_text("report")
    log = archive.parent / "A-1-candidate.log"
    log.write_text("state=candidate\nfailed\n")
    Path(str(log) + ".exit").write_text("1\n")
    a = root / "repo/.agent-local/tickets/a.md"
    a.write_text(a.read_text().replace('Stage: "BUILD"', f'Stage: "BUILD"\nBuilder-Result: COMPLETE {sha}\n'
                                      f'Review: VERIFIED\nReport: {archive}\nLanding-Log: {log}'))
    feature = root / "feature"
    (feature / "other.py").write_text("previous wave\n")
    todo.run(feature, "add", "other.py")
    todo.run(feature, "commit", "-qm", "previous wave")
    tip = todo.run(feature, "rev-parse", "HEAD").strip()
    todo.run(worker, "rebase", "feature")
    if changed_patch:
        (worker / "a.py").write_text("different patch\n")
        todo.run(worker, "add", "a.py")
        todo.run(worker, "commit", "--amend", "--no-edit", "-q")
        before = snapshot(root)
        assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 1
        assert "patch" in capsys.readouterr().err and snapshot(root) == before
        return
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 0
    output = capsys.readouterr().out
    assert f"**Base:** {tip}" in output and f"**Landing failure (if landing ejected it):** {log}" in output
    assert todo.parse_ticket(a.read_text())["Base"] == tip
    assert archive.read_text() == "report" and log.read_text().endswith("failed\n")


def complete_worker(root, ticket_id="A"):
    worker = root / f"repo/.worktrees/example-{ticket_id.lower()}"
    todo.run(worker, "commit", "--allow-empty", "-qm", f"builder {ticket_id}")
    report = worker / f".agent-local/reviews/{ticket_id}-report.md"
    report.parent.mkdir(parents=True)
    report.write_text("AC evidence\n")
    return worker, todo.run(worker, "rev-parse", "HEAD").strip(), report


@pytest.mark.slow
def test_record_complete_validates_disk_and_is_idempotent(world, capsys):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    worker, sha, report = complete_worker(root)
    line = f"RESULT: A COMPLETE {sha}"
    assert todo.main(["record", str(dag), line]) == 0
    assert line in capsys.readouterr().out
    ticket = root / "repo/.agent-local/tickets/a.md"
    fields = todo.parse_ticket(ticket.read_text())
    assert fields["Builder-Result"].startswith(f"COMPLETE {sha} (")
    assert fields["Report"] == str(report) and fields["Stage"] == "BUILD"
    assert fields["Worktree"] == str(worker)
    before = snapshot(root)
    assert todo.main(["record", str(dag), line]) == 0
    assert "unchanged" in capsys.readouterr().out and snapshot(root) == before


@pytest.mark.parametrize("problem", [
    "sha", "zero", "two", "dirty", "branch", "base", "invalid-base", "report", "hash", "ownership",
    "foreign-log", "symlink-exit",
])
def test_record_complete_refuses_disk_contradiction_with_build_line(world, capsys, problem):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    worker, sha, report = complete_worker(root)
    ticket = root / "repo/.agent-local/tickets/a.md"
    if problem == "sha":
        sha = "f" * 40
    elif problem == "zero":
        todo.run(worker, "reset", "--hard", "HEAD^")
        sha = todo.run(worker, "rev-parse", "HEAD").strip()
    elif problem == "two":
        todo.run(worker, "commit", "--allow-empty", "-qm", "extra")
        sha = todo.run(worker, "rev-parse", "HEAD").strip()
    elif problem == "dirty":
        (worker / "dirty").write_text("dirty")
    elif problem == "branch":
        todo.run(worker, "checkout", "--detach", "-q")
    elif problem == "base":
        ticket.write_text(ticket.read_text().replace(
            todo.parse_ticket(ticket.read_text())["Base"], sha))
    elif problem == "invalid-base":
        ticket.write_text(ticket.read_text().replace(
            todo.parse_ticket(ticket.read_text())["Base"], "invalid"))
    elif problem == "report":
        report.unlink()
    elif problem == "hash":
        ticket.write_text(ticket.read_text().replace("Test\n", "changed Scope\n"))
    elif problem in {"foreign-log", "symlink-exit"}:
        log = dag.parent / "reports" / ("B-1-failed.log" if problem == "foreign-log" else "A-1-failed.log")
        log.parent.mkdir()
        log.write_text("state=failed\n")
        sidecar = Path(str(log) + ".exit")
        if problem == "foreign-log":
            sidecar.write_text("1\n")
        else:
            (root / "outside.exit").write_text("1\n")
            sidecar.symlink_to(root / "outside.exit")
        ticket.write_text(ticket.read_text().replace('Stage: "BUILD"', f'Stage: "BUILD"\nLanding-Log: {log}'))
    else:
        ticket.write_text(ticket.read_text().replace("feature-a", "other"))
    before = snapshot(root)
    assert todo.main(["record", str(dag), f"RESULT: A COMPLETE {sha}"]) == 1
    assert "RESULT: A BUILD " in capsys.readouterr().err
    assert snapshot(root) == before and "Builder-Result:" not in ticket.read_text()
    assert todo.main(["record", str(dag), "RESULT: A BUILD disk evidence needs repair"]) == 0
    capsys.readouterr()
    assert todo.parse_ticket(ticket.read_text())["Builder-Result"].startswith("BUILD disk evidence needs repair (")


@pytest.mark.slow
def test_record_review_batch_from_stdin_is_atomic_and_requires_earlier_complete(world, capsys, monkeypatch):
    root, dag = prepare_dispatch(world)
    tickets = root / "repo/.agent-local/tickets"
    for name in ("C", "D"):
        path = tickets / f"{name.lower()}.md"
        path.write_text((tickets / "b.md").read_text().replace("id: B", f"id: {name}")
                        .replace("b.py", f"{name.lower()}.py"))
    dag.write_text(dag.read_text() + "| C | - |\n| D | - |\n")
    assert todo.main(["dispatch", str(dag), "A", "B", "C", "D"]) == 0
    capsys.readouterr()
    results = []
    for name in ("A", "B", "C", "D"):
        _, sha, _ = complete_worker(root, name)
        results.append(f"RESULT: {name} COMPLETE {sha}")
    before = snapshot(root)
    assert todo.main(["record", str(dag), "# VERDICT A: VERIFIED"]) == 1
    assert "earlier COMPLETE" in capsys.readouterr().err and snapshot(root) == before
    assert todo.main(["record", str(dag), *results]) == 0
    capsys.readouterr()
    text = "# VERDICT not-in-dag: VERIFIED\nExplanation.\n" + "\n".join(
        f"# VERDICT {name}: VERIFIED" for name in ("A", "B", "C", "D"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    assert todo.main(["record", str(dag)]) == 0
    capsys.readouterr()
    assert all(todo.parse_ticket((tickets / f"{name}.md").read_text())["Review"].startswith("VERIFIED (")
               for name in ("a", "b", "c", "d"))
    before = snapshot(root)
    assert todo.main(["record", str(dag), "# VERDICT A: VERIFIED", "# VERDICT B: DRIFT-DETECTED"]) == 1
    assert "away from VERIFIED" in capsys.readouterr().err and snapshot(root) == before


@pytest.mark.slow
def test_record_gate_failure_can_pass_but_never_regress_and_dependencies_are_required(world, capsys):
    root, dag = prepare_dispatch(world)
    a = root / "repo/.agent-local/tickets/a.md"
    b = root / "repo/.agent-local/tickets/b.md"
    b.write_text(b.read_text().replace("Stage: NEW", "Stage: NEW\nType: integration-gate")
                 .replace("Depends-On: []", "Depends-On: [A]"))
    before = snapshot(root)
    assert todo.main(["record", str(dag), "GATE B: PASS"]) == 1
    assert "COMPLETE dependencies" in capsys.readouterr().err and snapshot(root) == before
    assert todo.main(["record", str(dag), "GATE A: PASS"]) == 1
    assert "gate ticket" in capsys.readouterr().err and snapshot(root) == before
    a.write_text(a.read_text().replace("Stage: NEW", "Stage: COMPLETE"))
    for outcome in ("FAIL", "FAIL", "PASS"):
        assert todo.main(["record", str(dag), f"GATE B: {outcome}"]) == 0
        capsys.readouterr()
        fields = todo.parse_ticket(b.read_text())
        assert fields["Stage"] == ("COMPLETE" if outcome == "PASS" else "NEW")
        assert fields["Review"].startswith(outcome + " (")
    assert "Completed-At" in fields
    before = snapshot(root)
    assert todo.main(["record", str(dag), "GATE B: FAIL"]) == 1
    assert "away from PASS" in capsys.readouterr().err and snapshot(root) == before
    assert todo.main(["record", str(dag), "GATE B: PASS"]) == 0
    assert "unchanged" in capsys.readouterr().out and snapshot(root) == before


@pytest.mark.slow
def test_record_quotes_failures_and_supports_legacy_hashless_ticket(world, capsys):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    ticket = root / "repo/.agent-local/tickets/a.md"
    for outcome in ("BUILD", "FAILED"):
        assert todo.main(["record", str(dag), f"RESULT: A {outcome} blocked: build # failed"]) == 0
        capsys.readouterr()
        assert todo.parse_ticket(ticket.read_text())["Builder-Result"].startswith(f"{outcome} blocked: build # failed (")
    _, sha, _ = complete_worker(root)
    ticket.write_text("".join(line for line in ticket.read_text().splitlines(keepends=True)
                             if not line.startswith("Ticket-Hash:")))
    assert todo.main(["record", str(dag), f"RESULT: A COMPLETE {sha}"]) == 0
    assert "Ticket-Hash absent: comparison skipped" in capsys.readouterr().out
    for outcome in ("DRIFT-DETECTED", "EVIDENCE-INSUFFICIENT", "VERIFIED"):
        assert todo.main(["record", str(dag), f"# VERDICT A: {outcome}"]) == 0
        capsys.readouterr()
    before = snapshot(root)
    assert todo.main(["record", str(dag), "# VERDICT A: VERIFIED"]) == 0
    assert "unchanged" in capsys.readouterr().out and snapshot(root) == before


@pytest.mark.parametrize("line", [
    "RESULT: A BUILD failed: build # blocked", "RESULT: A FAILED failed: build # blocked",
    "STAGE A: FAILED failed: build # blocked",
    "STAGE A: BLOCKED upstream: build # blocked UNBLOCK-CHECK test -f ready",
])
@pytest.mark.parametrize("boundary", ["worker-caller", "dirty-feature", "wrong-feature"])
def test_record_failure_actions_obey_feature_identity_and_one_writer(world, capsys, monkeypatch, line, boundary):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    if boundary == "worker-caller":
        monkeypatch.chdir(root / "repo/.worktrees/example-a")
    elif boundary == "dirty-feature":
        (root / "feature/dirty").write_text("dirty")
    else:
        dag.write_text(dag.read_text().replace("Feature-Branch: feature", "Feature-Branch: other"))
    before = snapshot(root)
    assert todo.main(["record", str(dag), line]) == 1
    error = capsys.readouterr().err
    assert ("caller is inside" if boundary == "worker-caller" else "Feature-") in error
    assert snapshot(root) == before


@pytest.mark.slow
def test_record_stage_transitions_and_atomic_replace_failure_preserve_ticket(world, capsys, monkeypatch):
    root, dag = prepare_dispatch(world)
    ticket = root / "repo/.agent-local/tickets/a.md"
    line = "STAGE A: BLOCKED upstream: build # blocked UNBLOCK-CHECK test -f 'ready: yes # now'"
    original = ticket.read_bytes()
    replace = todo.os.replace

    def refuse_replace(source, destination):
        assert Path(destination) == ticket
        assert Path(source).parent == ticket.parent
        parsed = todo.parse_ticket(Path(source).read_text())
        assert parsed["Stage"] == "BLOCKED"
        raise OSError("simulated replacement failure")

    monkeypatch.setattr(todo.os, "replace", refuse_replace)
    assert todo.main(["record", str(dag), line]) == 1
    assert "simulated replacement failure" in capsys.readouterr().err
    assert ticket.read_bytes() == original
    assert not list(ticket.parent.glob(".a.md.*"))
    monkeypatch.setattr(todo.os, "replace", replace)
    assert todo.main(["record", str(dag), line]) == 0
    capsys.readouterr()
    fields = todo.parse_ticket(ticket.read_text())
    assert fields["Blocked-By"] == "upstream: build # blocked"
    assert fields["Unblock-Check"] == "test -f 'ready: yes # now'"
    before = snapshot(root)
    assert todo.main(["record", str(dag), line]) == 0
    assert "unchanged" in capsys.readouterr().out and snapshot(root) == before
    assert todo.main(["record", str(dag), "STAGE A: FAILED stop: broken # upstream"]) == 0
    assert "stop: broken # upstream" in capsys.readouterr().out
    fields = todo.parse_ticket(ticket.read_text())
    assert fields["Stage"] == "FAILED" and "Blocked-By" not in fields and "Unblock-Check" not in fields


def test_record_preflights_all_results_and_uses_read_only_git(world, capsys, monkeypatch):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A", "B"]) == 0
    capsys.readouterr()
    _, a_sha, _ = complete_worker(root, "A")
    worker, b_sha, _ = complete_worker(root, "B")
    (worker / "dirty").write_text("dirty")
    calls = []
    real = todo.run

    def recording(cwd, *args, **kwargs):
        calls.append(args)
        return real(cwd, *args, **kwargs)

    monkeypatch.setattr(todo, "run", recording)
    before = snapshot(root)
    assert todo.main(["record", str(dag), f"RESULT: A COMPLETE {a_sha}", f"RESULT: B COMPLETE {b_sha}"]) == 1
    assert "RESULT: B BUILD" in capsys.readouterr().err and snapshot(root) == before
    assert {args[0] for args in calls} <= {
        "worktree", "rev-parse", "symbolic-ref", "status", "check-ignore", "rev-list",
    }
    assert all(args[:2] == ("worktree", "list") for args in calls if args[0] == "worktree")
    assert todo.main(["record", str(dag), "no builder result"]) == 1
    assert "RESULT: A BUILD no recognized" in capsys.readouterr().err
    assert snapshot(root) == before


@pytest.mark.slow
def test_prior_landing_failure_does_not_authorize_redispatch_of_new_complete(world, capsys):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    _, sha, _ = complete_worker(root)
    ticket = root / "repo/.agent-local/tickets/a.md"
    log = dag.parent / "reports/A-1-failed.log"
    log.parent.mkdir()
    log.write_text("state=old-candidate\nfailed")
    Path(str(log) + ".exit").write_text("1")
    ticket.write_text(ticket.read_text().replace('Dispatches: "1"', 'Dispatches: "2"')
                      .replace('Stage: "BUILD"', f'Stage: "BUILD"\nLanding-Log: {log}'))
    assert todo.main(["record", str(dag), f"RESULT: A COMPLETE {sha}"]) == 0
    capsys.readouterr()
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 1
    assert "returned ticket needs" in capsys.readouterr().err and snapshot(root) == before


@pytest.mark.slow
def test_dispatch_refuses_files_symlink_that_would_write_back_to_feature(world, capsys):
    root, dag = prepare_dispatch(world)
    feature = root / "feature"
    (feature / "target.py").write_text("owned by feature\n")
    (feature / "link.py").symlink_to(feature / "target.py")
    todo.run(feature, "add", "link.py", "target.py")
    todo.run(feature, "commit", "-qm", "absolute symlink")
    ticket = root / "repo/.agent-local/tickets/b.md"
    ticket.write_text(ticket.read_text().replace("b.py", "link.py"))
    assert not todo.run(feature, "status", "--porcelain").strip()
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A", "B"]) == 1
    assert "symlink" in capsys.readouterr().err and snapshot(root) == before
