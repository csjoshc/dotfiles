import contextlib
import importlib
import io
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")


def setup_git(cwd, *args, input=None):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=10, input=input)
    assert result.returncode == 0, result.stderr
    return result.stdout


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
        setup_git(origin, "init", "-q", "--bare", "--template=", "--initial-branch=main")
        setup_git(origin, "fast-import", "--quiet", "--done", input=(
            "commit refs/heads/main\ncommitter Test <test@example.invalid> 1700000000 +0000\n"
            "data 4\nbase\n\ndone\n"
        ))
        primary = root / "repo"
        setup_git(root, "clone", "-q", "--local", "--no-hardlinks", "--template=", str(origin), str(primary))
        (primary / ".git/info").mkdir(exist_ok=True)
        (primary / ".git/info/exclude").write_text(".agent-local/\n.worktrees/\n")
        setup_git(primary, "worktree", "add", "-qb", "feature", str(root / "feature"))
        setup_git(primary, "worktree", "add", "-qb", "other", str(root / "other"))
    return root, env


def enter_world(source, env, monkeypatch):
    """The process state a test world needs: no caller git config, the built env, and no lsof over the
    whole machine (1.5 s a call, three a landing); the live-process guard test injects its own list."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    for key, item in env.items():
        monkeypatch.setenv(key, item)
    monkeypatch.setattr(todo, "lsof_output", lambda: "")


def relocate(source, root, worktrees):
    """A copy of a built world at a new root: git's worktree pointers and every absolute path the plan,
    tickets and reports hold move with it, so two copies never share a worker."""
    shutil.copytree(source, root)
    primary = root / "repo"
    for name in worktrees:
        (root / name / ".git").write_text(f"gitdir: {primary}/.git/worktrees/{Path(name).name}\n")
        (primary / f".git/worktrees/{Path(name).name}/gitdir").write_text(f"{root}/{name}/.git\n")
    for path in (primary / ".agent-local").rglob("*"):
        if path.is_file() and not path.is_symlink():
            text = path.read_bytes()
            if str(source).encode() in text:
                path.write_bytes(text.replace(str(source).encode(), str(root).encode()))


@pytest.fixture
def world(built, tmp_path, monkeypatch):
    source, env = built
    root = tmp_path / "world"
    enter_world(source, env, monkeypatch)
    relocate(source, root, ("feature", "other"))
    return root, _plan_files(root)


def _plan_files(root):
    """The example plan and tickets A, B, C under the copied primary; returns the dag path."""
    primary = root / "repo"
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
    return plan / "task-sequence.md"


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


def test_status_warns_while_the_baseline_log_is_of_no_commit_on_the_feature_branch(world, capsys):
    # The DAG's Baseline-Log header is updated by hand, so after a rebase it can keep naming a run of a
    # tree the branch no longer holds.
    root, dag = world
    feature = root / "feature"
    log = dag.parent / "base.log"

    def warning():
        assert todo.main(["status", str(dag)]) == 0
        lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("WARNING: ")]
        assert len(lines) <= 1
        return lines[0] if lines else ""

    assert f"missing Baseline-Log: {log}" in warning()
    log.write_text(f"state={'0' * 40}\nsuite output\n")
    tree = todo.run(feature, "rev-parse", "HEAD^{tree}").strip()
    stale = warning()
    assert "Baseline-Log is stale" in stale and f"state={'0' * 40}" in stale and f"state={tree}" in stale
    log.write_text(f"state={tree}\nsuite output\n")
    assert warning() == ""
    # A landing adds a commit on top of the tested tree, so the log is still this branch's baseline:
    # the drive runs it before the first wave and again only after a rebase.
    (feature / "landed.py").write_text("value = 1\n")
    setup_git(feature, "add", "landed.py")
    setup_git(feature, "commit", "-qm", "landed work")
    assert warning() == ""
    # The default branch moving changes nothing until the feature is rebased onto it.
    primary = root / "repo"
    (primary / "moved.py").write_text("value = 2\n")
    setup_git(primary, "add", "moved.py")
    setup_git(primary, "commit", "-qm", "default moved")
    setup_git(primary, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert warning() == ""
    # The rebase rewrites the branch's commits: the tested tree is no longer one of them.
    setup_git(feature, "rebase", "-q", "origin/main")
    stale = warning()
    assert "Baseline-Log is stale" in stale and f"state={tree}" in stale
    log.write_text(f"state={todo.run(feature, 'rev-parse', 'HEAD^{tree}').strip()}\nsuite output\n")
    assert warning() == ""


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
        setup_git(root / "repo", "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feature")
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


def review(*pairs):
    """A well-formed evidence reviewer message for (ticket id, verdict) pairs."""
    sections = "".join(
        f"# Evidence Review - {name}\n\n| AC | Verdict | Evidence |\n|---|---|---|\n"
        f"| AC-1 | {'PASS' if outcome == 'VERIFIED' else 'FAIL'} | state=abc, .exit 0 |\n\n"
        for name, outcome in pairs)
    return sections + "".join(f"# VERDICT {name}: {outcome}\n" for name, outcome in pairs)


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


@pytest.mark.slow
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
    "overlap", "parent-path", "case-alias", "high", "dependency", "gate", "foreign-branch",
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
    elif problem == "high":
        b.write_text(b.read_text().replace("Risk: low", "Risk: high"))
    elif problem in {"dependency", "gate", "foreign-branch"}:
        b.write_text(b.read_text().replace("Depends-On: []", "Depends-On: [A]") if problem == "dependency"
                     else b.read_text().replace("Stage: NEW", "Stage: NEW\n" + (
                         "Type: integration-gate" if problem == "gate" else "Branch: someone-else")))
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
        setup_git(root / "repo", "branch", "feature-b", "feature")
    elif problem == "escape":
        b.write_text(b.read_text().replace("b.py", "../outside"))
    elif problem == "symlink":
        (root / "feature/escape").symlink_to(root / "other")
        b.write_text(b.read_text().replace("b.py", "escape/b.py"))
    else:
        (dag.parent / "base.log.exit").unlink()
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A", "B"]) == 1
    err = capsys.readouterr().err
    assert err and (problem != "foreign-branch" or "ownership differs" in err)
    assert problem != "high" or "high Risk ticket runs solo" in err
    assert problem not in {"overlap", "parent-path", "case-alias"} or "overlapping Files" in err
    assert snapshot(root) == before and "Dispatched-At" not in a.read_text()


@pytest.mark.slow
def test_dispatch_puts_disjoint_medium_risk_tickets_in_one_wave(world, capsys):
    # Medium risk used to run solo, so tickets on different files built one at a time; only high does now.
    root, dag = prepare_dispatch(world)
    tickets = root / "repo/.agent-local/tickets"
    (tickets / "b.md").write_text((tickets / "b.md").read_text().replace("Risk: low", "Risk: medium"))
    (tickets / "c.md").write_text((tickets / "b.md").read_text().replace("id: B", "id: C").replace("b.py", "c.py"))
    dag.write_text(dag.read_text() + "| C | - |\n")
    assert todo.main(["dispatch", str(dag), "A", "B", "C"]) == 0
    capsys.readouterr()
    for name in ("a", "b", "c"):
        assert todo.parse_ticket((tickets / f"{name}.md").read_text())["Stage"] == "BUILD"
        assert (root / f"repo/.worktrees/example-{name}/.git").is_file()


def fake_scope(root, pytest_line, skills_line="", note=""):
    scope = root / "feature/tests/scope.py"
    scope.parent.mkdir(exist_ok=True)
    scope.write_text(
        "import sys\n"
        f"print({note!r}, file=sys.stderr)\n"
        f"print('suites: skills')\nprint({'pytest: ' + pytest_line!r})\nprint({'skills: ' + skills_line!r})\n"
    )
    exclude = root / "repo/.git/info/exclude"
    exclude.write_text(exclude.read_text() + "tests/\n")


@pytest.mark.parametrize("covered", [False, True])
def test_dispatch_refuses_files_that_miss_the_covering_tests(world, capsys, covered):
    root, dag = prepare_dispatch(world)
    fake_scope(root, "suite/a_test.py", "skills/x/test_a.py skills/y/test_b.py")
    a = root / "repo/.agent-local/tickets/a.md"
    if covered:
        a.write_text(a.read_text().replace(
            "    path: a.py\n", "    path: a.py\n  - action: VERIFY\n    path: suite/a_test.py\n"
            "  - action: VERIFY\n    path: skills/x/test_a.py\n  - action: MODIFY\n    path: skills/y/test_b.py\n"))
    assert todo.main(["dispatch", str(dag), "A"]) == (0 if covered else 1)
    err = capsys.readouterr().err
    assert covered or ("suite/a_test.py" in err and "skills/y/test_b.py" in err and "Files" in err)
    assert covered or "Dispatched-At" not in a.read_text()


def test_dispatch_skips_the_covering_check_when_scope_runs_everything(world, capsys):
    root, dag = prepare_dispatch(world)
    fake_scope(root, "suite other", "all", note="a.py: no group covers it; running everything")
    assert todo.main(["dispatch", str(dag), "A"]) == 0


@pytest.mark.slow
def test_dispatch_reuses_interrupted_creation_and_checks_active_returned_ownership(world, capsys):
    root, dag = prepare_dispatch(world)
    worker = root / "repo/.worktrees/example-a"
    setup_git(root / "repo", "worktree", "add", "-b", "feature-a", str(worker), "feature")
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
    setup_git(worker, "commit", "--allow-empty", "-qm", "builder")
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


@pytest.mark.slow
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


@pytest.mark.slow
def test_confirmed_gone_resume_preserves_dirty_builder_bytes(world, capsys):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    original = capsys.readouterr().out
    worker = root / "repo/.worktrees/example-a"
    (worker / "tracked").write_bytes(b"committed\n")
    setup_git(worker, "add", "tracked")
    setup_git(worker, "commit", "-qm", "partial work")
    (worker / "tracked").write_bytes(b"unfinished\x00tracked\n")
    (worker / "dirty").write_text("builder still running")
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    assert capsys.readouterr().out == original and snapshot(root) == before
    tip = todo.run(worker, "rev-parse", "HEAD")
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 0
    assert "**Re-scope:** no" in capsys.readouterr().out
    assert (worker / "tracked").read_bytes() == b"unfinished\x00tracked\n"
    assert (worker / "dirty").read_bytes() == b"builder still running"
    assert todo.run(worker, "rev-parse", "HEAD") == tip
    assert todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())["Dispatches"] == "2"


@pytest.mark.slow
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
        setup_git(root / "repo", "worktree", "lock", str(worker))
    elif problem == "foreign-registration":
        shutil.rmtree(worker)
        todo.run(root / "repo", "worktree", "remove", str(worker))
        setup_git(root / "repo", "worktree", "add", str(root / "foreign"), "feature-a")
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
    setup_git(worker, "add", "a.py")
    setup_git(worker, "commit", "-qm", "builder")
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
    setup_git(feature, "add", "other.py")
    setup_git(feature, "commit", "-qm", "previous wave")
    tip = todo.run(feature, "rev-parse", "HEAD").strip()
    setup_git(worker, "rebase", "feature")
    if changed_patch:
        (worker / "a.py").write_text("different patch\n")
        setup_git(worker, "add", "a.py")
        setup_git(worker, "commit", "--amend", "--no-edit", "-q")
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
    setup_git(worker, "commit", "--allow-empty", "-qm", "feat: builder work")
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


@pytest.mark.slow
@pytest.mark.parametrize("problem", [
    "sha", "zero", "two", "dirty", "branch", "base", "invalid-base", "report", "hash", "ownership",
    "foreign-log", "symlink-exit", "planning-id",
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
        setup_git(worker, "reset", "--hard", "HEAD^")
        sha = todo.run(worker, "rev-parse", "HEAD").strip()
    elif problem == "two":
        setup_git(worker, "commit", "--allow-empty", "-qm", "extra")
        sha = todo.run(worker, "rev-parse", "HEAD").strip()
    elif problem == "dirty":
        (worker / "dirty").write_text("dirty")
    elif problem == "branch":
        setup_git(worker, "checkout", "--detach", "-q")
    elif problem == "base":
        ticket.write_text(ticket.read_text().replace(
            todo.parse_ticket(ticket.read_text())["Base"], sha))
    elif problem == "invalid-base":
        ticket.write_text(ticket.read_text().replace(
            todo.parse_ticket(ticket.read_text())["Base"], "invalid"))
    elif problem == "report":
        report.unlink()
    elif problem == "planning-id":
        setup_git(worker, "commit", "--amend", "--allow-empty", "-qm", "A: builder work\n\nImplements ADR-7.")
        sha = todo.run(worker, "rev-parse", "HEAD").strip()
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
    err = capsys.readouterr().err
    assert "RESULT: A BUILD " in err
    assert problem != "planning-id" or "names planning ids (A, ADR-7)" in err and "amend" in err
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
    assert todo.main(["record", str(dag), review(("A", "VERIFIED"))]) == 1
    assert "earlier COMPLETE" in capsys.readouterr().err and snapshot(root) == before
    assert todo.main(["record", str(dag), *results]) == 0
    capsys.readouterr()
    text = review(("not-in-dag", "VERIFIED")) + "Explanation.\n" + review(*((name, "VERIFIED") for name in "ABCD"))
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))
    assert todo.main(["record", str(dag)]) == 0
    capsys.readouterr()
    assert all(todo.parse_ticket((tickets / f"{name}.md").read_text())["Review"].startswith("VERIFIED (")
               for name in ("a", "b", "c", "d"))
    before = snapshot(root)
    assert todo.main(["record", str(dag), review(("A", "VERIFIED"), ("B", "DRIFT-DETECTED"))]) == 1
    assert "away from VERIFIED" in capsys.readouterr().err and snapshot(root) == before


@pytest.mark.slow
def test_briefs_go_to_files_and_results_are_recorded_from_the_file_each_brief_names(world, capsys, tmp_path):
    root, dag = prepare_dispatch(world)
    out = tmp_path / "briefs"
    assert todo.main(["dispatch", str(dag), "A", "B", "--out", str(out)]) == 0
    assert capsys.readouterr().out.splitlines() == [str(out / "build-A.md"), str(out / "build-B.md")]
    for name in ("A", "B"):
        # The file holds the brief stdout prints, and names where its builder leaves the final message.
        assert todo.main(["dispatch", str(dag), name]) == 0
        assert (out / f"build-{name}.md").read_text() == capsys.readouterr().out
        worker, sha, _ = complete_worker(root, name)
        result = worker / f".agent-local/reviews/{name}-1-result.md"
        assert f"`{result}`" in (out / f"build-{name}.md").read_text()
        result.write_text(f"Built it.\nRESULT: {name} COMPLETE {sha}\n")
        assert todo.main(["record", str(dag), "--file", str(result)]) == 0
        assert f"RESULT: {name} COMPLETE {sha}: recorded" in capsys.readouterr().out
    assert todo.main(["brief", str(dag), "review", "A", "B", "--out", str(out)]) == 0
    assert capsys.readouterr().out == f"{out / 'review-A+B.md'}\n"
    result = dag.parent / "reports/review-A-1+B-1-result.md"
    assert f"`{result}`" in (out / "review-A+B.md").read_text()
    result.parent.mkdir()
    result.write_text(review(("A", "VERIFIED"), ("B", "VERIFIED")))
    assert todo.main(["record", str(dag), "--file", str(result)]) == 0
    capsys.readouterr()
    tickets = root / "repo/.agent-local/tickets"
    assert all(todo.parse_ticket((tickets / f"{name}.md").read_text())["Review"].startswith("VERIFIED (")
               for name in ("a", "b"))
    before = snapshot(root)
    assert todo.main(["record", str(dag), "--file", str(result), "# VERDICT A: VERIFIED"]) == 1
    assert "not both" in capsys.readouterr().err
    assert todo.main(["record", str(dag), "--file", str(out / "missing.md")]) == 1
    assert "cannot read" in capsys.readouterr().err and snapshot(root) == before


@pytest.mark.slow
@pytest.mark.slow
@pytest.mark.parametrize("message", [
    "# VERDICT A: VERIFIED",
    "# Evidence Review - A\n| AC | Verdict | Evidence |\n|---|---|---|\n| AC-1 | PASS | it passed |\n# VERDICT A: VERIFIED",
])
def test_record_refuses_a_verdict_without_a_well_formed_review(world, capsys, message):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    _, sha, _ = complete_worker(root, "A")
    assert todo.main(["record", str(dag), f"RESULT: A COMPLETE {sha}"]) == 0
    capsys.readouterr()
    before = snapshot(root)
    assert todo.main(["record", str(dag), message]) == 1
    assert "evidence review" in capsys.readouterr().err and snapshot(root) == before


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
        assert todo.main(["record", str(dag), review(("A", outcome))]) == 0
        capsys.readouterr()
    before = snapshot(root)
    assert todo.main(["record", str(dag), review(("A", "VERIFIED"))]) == 0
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


@pytest.mark.slow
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
        "worktree", "rev-parse", "symbolic-ref", "status", "check-ignore", "rev-list", "log",
    }
    assert all(args[:2] == ("worktree", "list") for args in calls if args[0] == "worktree")
    assert todo.main(["record", str(dag), "no builder result"]) == 1
    err = capsys.readouterr().err
    assert "RESULT: A BUILD no recognized" in err and "RESULT: B BUILD no recognized" in err
    # Two builders are in flight; recording both lines would mark a live builder as returned.
    assert "record only the line for the builder that sent this message" in err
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
    setup_git(feature, "add", "link.py", "target.py")
    setup_git(feature, "commit", "-qm", "absolute symlink")
    ticket = root / "repo/.agent-local/tickets/b.md"
    ticket.write_text(ticket.read_text().replace("b.py", "link.py"))
    assert not todo.run(feature, "status", "--porcelain").strip()
    before = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A", "B"]) == 1
    assert "symlink" in capsys.readouterr().err and snapshot(root) == before


def reviewed_worker(world, capsys, ticket_id="A", content="value = 1\n"):
    root, dag = world
    assert todo.main(["dispatch", str(dag), ticket_id]) == 0
    worker = root / f"repo/.worktrees/example-{ticket_id.lower()}"
    (worker / f"{ticket_id.lower()}.py").write_text(content)
    setup_git(worker, "add", ".")
    worker, sha, report = complete_worker(root, ticket_id)
    assert todo.main(["record", str(dag), f"RESULT: {ticket_id} COMPLETE {sha}"]) == 0
    assert todo.main(["record", str(dag), review((ticket_id, "VERIFIED"))]) == 0
    capsys.readouterr()
    return worker, sha, report


@pytest.fixture(scope="module")
def reviewed_source(built, tmp_path_factory):
    """A world with ticket A dispatched, built, recorded COMPLETE and VERIFIED, made once: the 150 git
    calls that take are the same for every landing test, so each copies this instead of repeating them."""
    source, env = built
    root = tmp_path_factory.mktemp("reviewed").resolve() / "world"
    with pytest.MonkeyPatch.context() as patch:
        enter_world(source, env, patch)
        relocate(source, root, ("feature", "other"))
        world_dag = _plan_files(root)
        prepare_dispatch((root, world_dag))
        with contextlib.redirect_stdout(io.StringIO()):
            assert todo.main(["dispatch", str(world_dag), "A"]) == 0
            worker = root / "repo/.worktrees/example-a"
            (worker / "a.py").write_text("value = 1\n")
            setup_git(worker, "add", ".")
            _, sha, _ = complete_worker(root, "A")
            assert todo.main(["record", str(world_dag), f"RESULT: A COMPLETE {sha}"]) == 0
            assert todo.main(["record", str(world_dag), review(("A", "VERIFIED"))]) == 0
    return root, env


@pytest.fixture
def reviewed(reviewed_source, tmp_path, monkeypatch):
    """(root, dag, worker, sha, report) for a landing test: ticket A reviewed, as reviewed_worker leaves it."""
    source, env = reviewed_source
    root = tmp_path / "world"
    enter_world(source, env, monkeypatch)
    relocate(source, root, ("feature", "other", "repo/.worktrees/example-a"))
    worker = root / "repo/.worktrees/example-a"
    sha = todo.run(worker, "rev-parse", "HEAD").strip()
    return root, root / "repo/.agent-local/plan/example/task-sequence.md", worker, sha, worker / ".agent-local/reviews/A-report.md"


def landing_log(dag, scratch, code=0, name="wave"):
    archive = dag.parent / "reports"
    archive.mkdir(exist_ok=True)
    log = archive / f"{name}.log"
    log.write_text(f"state={todo.run(scratch, 'rev-parse', 'HEAD^{tree}').strip()}\nexternal check\n")
    Path(str(log) + ".exit").write_text(f"{code}\n")
    return log


def test_status_ignores_malformed_ids_outside_the_drive(world, capsys):
    root, dag = world
    (root / "repo/.agent-local/tickets/foreign.md").write_text("---\nid: [broken\n---\n")
    assert todo.main(["status", str(dag)]) == 0
    rows = [line.split("\t")[0] for line in capsys.readouterr().out.splitlines() if "\tStage=" in line]
    assert rows == ["A", "B"]


@pytest.mark.slow
def test_land_requires_finishing_the_existing_candidate_before_another(world, capsys):
    root, dag = prepare_dispatch(world)
    reviewed_worker(world, capsys, "A")
    reviewed_worker(world, capsys, "B")
    assert todo.main(["land", str(dag), "A"]) == 0
    before = todo.run(root / "feature", "rev-parse", "HEAD")
    assert todo.main(["land", str(dag), "B"]) == 1
    assert "finish landing A" in capsys.readouterr().err
    assert todo.run(root / "feature", "rev-parse", "HEAD") == before
    assert not (root / "repo/.worktrees/example-b-land").exists()
    scratch = root / "repo/.worktrees/example-a-land"
    assert todo.main(["land", str(dag), "A", "--log", str(landing_log(dag, scratch))]) == 0
    assert todo.main(["land", str(dag), "B"]) == 0


@pytest.mark.slow
def test_land_prepares_only_scratch_then_promotes_and_completes(reviewed, capsys):
    root, dag, worker, sha, report = reviewed
    feature = root / "feature"
    before = todo.run(feature, "rev-parse", "HEAD")
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch = root / "repo/.worktrees/example-a-land"
    output = capsys.readouterr().out
    assert str(scratch) in output and "external" in output and "--log" in output
    assert f"Next: python3 {Path(cast(str, todo.__file__)).resolve()} land " in output
    assert todo.run(feature, "rev-parse", "HEAD") == before
    assert (scratch / "a.py").read_text() == "value = 1\n"
    candidate = todo.run(scratch, "rev-parse", "HEAD").strip()
    log = landing_log(dag, scratch)
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 0
    fields = todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())
    assert todo.run(feature, "rev-parse", "HEAD").strip() == candidate
    assert fields["Stage"] == "COMPLETE" and fields["Landed"] == f"{candidate} on feature"
    assert Path(fields["Report"]).read_text() == "AC evidence\n"
    assert not worker.exists() and not scratch.exists()
    assert not todo.run(root / "repo", "branch", "--list", "feature-a").strip()
    assert (dag.parent / f"reports/A-1-{candidate}.log.exit").read_text() == "0\n"
    assert "Landing-Log" not in fields
    assert todo.main(["land", str(dag), "A"]) == 0


@pytest.mark.slow
def test_land_refuses_a_commit_message_naming_planning_ids_until_a_redispatch_amends_it(reviewed, capsys):
    root, dag, worker, sha, _ = reviewed
    ticket = root / "repo/.agent-local/tickets/a.md"
    # A commit recorded and VERIFIED before the check existed: only its message differs.
    for message, named in (("feat: add value\n\nUnblocks B, per ADR-12.", "ADR-12, B"), ("AP-3: add value", "AP-3"),
                           ("A: add value", "A")):
        setup_git(worker, "commit", "--amend", "-qm", message)
        amended = todo.run(worker, "rev-parse", "HEAD").strip()
        ticket.write_text(ticket.read_text().replace(sha, amended))
        sha = amended
        before = snapshot(root)
        assert todo.main(["land", str(dag), "A"]) == 1
        err = capsys.readouterr().err
        assert f"names planning ids ({named})" in err and "amend" in err and "dispatch" in err
        assert snapshot(root) == before
    # The refusal is not a dead end: the ticket may be redispatched, amended, reviewed again and landed.
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 0
    assert "You are resuming a ticket" in capsys.readouterr().out
    setup_git(worker, "commit", "--amend", "-qm", "feat: add value")
    sha = todo.run(worker, "rev-parse", "HEAD").strip()
    assert todo.main(["record", str(dag), f"RESULT: A COMPLETE {sha}"]) == 0
    assert todo.main(["record", str(dag), review(("A", "VERIFIED"))]) == 0
    assert todo.main(["land", str(dag), "A"]) == 0
    assert (root / "repo/.worktrees/example-a-land/a.py").read_text() == "value = 1\n"


@pytest.mark.slow
@pytest.mark.parametrize("fault, boundary, matches", [
    ("scratch-add", "process_run", lambda root, cwd, argv: argv[6:9] == ["worktree", "add", "--detach"]),
    ("pick", "process_run", lambda root, cwd, argv: argv[6:7] == ["cherry-pick"] and argv[7] != "--abort"),
    ("log-copy", "atomic_write", lambda root, path, data: path.name.startswith("A-1-") and path.suffix == ".log"),
    ("exit-copy", "atomic_write", lambda root, path, data: path.name.startswith("A-1-") and path.suffix == ".exit"),
    ("ff", "process_run", lambda root, cwd, argv: argv[6:8] == ["merge", "--ff-only"]),
    ("ff-advanced", "process_run", lambda root, cwd, argv: argv[6:8] == ["merge", "--ff-only"]),
    ("report-copy", "atomic_write", lambda root, path, data: path.name == "A-1-report.md"),
    ("report-repoint", "atomic_write",
     lambda root, path, data: path == root / "repo/.agent-local/tickets/a.md" and b"A-1-report.md" in data),
    ("scratch-remove", "process_run",
     lambda root, cwd, argv: argv[6:] == ["worktree", "remove", str(root / "repo/.worktrees/example-a-land")]),
    ("worker-remove", "process_run",
     lambda root, cwd, argv: argv[6:] == ["worktree", "remove", str(root / "repo/.worktrees/example-a")]),
    ("branch-delete", "process_run", lambda root, cwd, argv: argv[6:] == ["branch", "-D", "feature-a"]),
])
def test_land_recovers_each_interruption_without_duplicate_pick_or_promotion(
    reviewed, capsys, monkeypatch, fault, boundary, matches,
):
    root, dag, worker, sha, report = reviewed
    scratch = root / "repo/.worktrees/example-a-land"
    ticket = root / "repo/.agent-local/tickets/a.md"
    real_run = todo.process_run
    calls = []
    fired = False

    def run(cwd, argv, input=None):
        calls.append((cwd, argv))
        return real_run(cwd, argv, input)

    monkeypatch.setattr(todo, "process_run", run)
    real_boundary = getattr(todo, boundary)

    def interrupt(*args, **kwargs):
        nonlocal fired
        result = real_boundary(*args, **kwargs)
        if not fired and matches(root, *args[:2]):
            fired = True
            if fault == "ff-advanced":
                setup_git(root / "feature", "commit", "--allow-empty", "-qm", "later feature work")
            raise OSError(f"interrupted after {fault}")
        return result

    monkeypatch.setattr(todo, boundary, interrupt)
    preparation_fault = fault in {"scratch-add", "pick"}
    first = todo.main(["land", str(dag), "A"])
    if preparation_fault:
        assert first == 1 and fired
        assert todo.main(["land", str(dag), "A"]) == 0
    else:
        assert first == 0
    candidate = todo.run(scratch, "rev-parse", "HEAD").strip()
    log = landing_log(dag, scratch)
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == (0 if preparation_fault else 1)
    assert fired
    resume = ["land", str(dag), "A"]
    if fault == "log-copy":
        resume.extend(["--log", str(log)])
    assert todo.main(resume) == 0
    fields = todo.parse_ticket(ticket.read_text())
    assert fields["Stage"] == "COMPLETE" and fields["Landed"] == f"{candidate} on feature"
    assert Path(fields["Report"]).read_text() == "AC evidence\n"
    assert not worker.exists() and not scratch.exists()
    picks = [argv for _, argv in calls if argv[6:7] == ["cherry-pick"] and argv[-1] != "--abort"]
    merges = [argv for _, argv in calls if argv[6:8] == ["merge", "--ff-only"]]
    assert len(picks) == len(merges) == 1
    for cwd, argv in calls:
        if argv[0] == "lsof":
            assert argv == ["lsof", "-d", "cwd", "-FpRcn"] and cwd == Path.cwd().resolve()
            continue
        assert argv[:6] == ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(cwd)]
        assert cwd in {root / "repo", root / "feature", dag.parent, worker, scratch}
        args = argv[6:]
        assert args[0] in {"worktree", "symbolic-ref", "rev-parse", "status", "check-ignore", "rev-list", "log",
                           "diff", "merge-base", "cherry-pick", "merge", "branch"}
        if args[:2] in (["worktree", "add"], ["worktree", "remove"], ["branch", "-D"]):
            assert cwd == root / "repo"
        if args[0] == "cherry-pick":
            assert cwd == scratch
        if args[0] == "merge":
            assert args == ["merge", "--ff-only", candidate] and cwd == root / "feature"


@pytest.mark.slow
@pytest.mark.parametrize("bad", ["missing-log", "missing-exit", "unknown", "stale", "dirty", "moved-feature",
                                "changed-patch", "foreign-log", "archive-collision"])
def test_land_rejects_untrusted_evidence_without_feature_mutation(reviewed, capsys, bad):
    root, dag, *_ = reviewed
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch = root / "repo/.worktrees/example-a-land"
    log = landing_log(dag, scratch)
    if bad == "missing-log":
        log.unlink()
    elif bad == "missing-exit":
        Path(str(log) + ".exit").unlink()
    elif bad in {"unknown", "stale"}:
        log.write_text(f"state={'unknown-123' if bad == 'unknown' else 'a' * 40}\n")
    elif bad == "dirty":
        (scratch / "a.py").write_text("dirty\n")
    elif bad == "moved-feature":
        setup_git(root / "feature", "commit", "--allow-empty", "-qm", "feature advanced")
    elif bad == "changed-patch":
        (scratch / "a.py").write_text("unreviewed\n")
        setup_git(scratch, "add", ".")
        setup_git(scratch, "commit", "--amend", "--no-edit", "-q")
        log = landing_log(dag, scratch)
    elif bad == "foreign-log":
        log = root / "foreign.log"
        log.write_text("state=foreign\n")
    else:
        sha = todo.run(scratch, "rev-parse", "HEAD").strip()
        (dag.parent / f"reports/A-1-{sha}.log").write_text("collision\n")
    before = todo.run(root / "feature", "rev-parse", "HEAD")
    fields_before = (root / "repo/.agent-local/tickets/a.md").read_bytes()
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 1
    assert todo.run(root / "feature", "rev-parse", "HEAD") == before
    assert (root / "repo/.agent-local/tickets/a.md").read_bytes() == fields_before
    assert scratch.exists()


@pytest.mark.slow
@pytest.mark.parametrize("guard", ["durable", "live", "nested", "dirty", "foreign", "unlanded"])
def test_landing_cleanup_preserves_unsafe_worker_state(reviewed, capsys, monkeypatch, guard):
    root, dag, worker, sha, report = reviewed
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch = root / "repo/.worktrees/example-a-land"
    log = landing_log(dag, scratch)
    sentinel = worker / ".agent-local/memory.md"
    if guard == "durable":
        sentinel.write_bytes(b"never delete this durable state\n")
    elif guard == "live":
        safety = todo.tidy_safety()
        monkeypatch.setattr(safety, "processes", lambda lsof: {7: safety.Process(7, 1, "builder", str(worker))})
    elif guard == "nested":
        setup_git(root / "repo", "worktree", "add", "--detach", str(worker / ".worktrees/inner"), sha)
    elif guard == "dirty":
        (worker / "a.py").write_bytes(b"uncommitted WIP\n")
    elif guard == "foreign":
        setup_git(root / "repo", "worktree", "lock", str(worker))
    else:
        setup_git(worker, "commit", "--allow-empty", "-qm", "unlanded work")
    before = {str(path.relative_to(worker)): path.read_bytes() for path in worker.rglob("*") if path.is_file()}
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 1
    assert worker.exists()
    after = {str(path.relative_to(worker)): path.read_bytes() for path in worker.rglob("*") if path.is_file()}
    assert after == before
    assert todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())["Stage"] == "BUILD"


def external_wave_check(root, dag, cwd, name):
    longrun = Path(__file__).resolve().parents[2] / "shared/scripts/longrun.sh"
    env = {**os.environ, "XDG_STATE_HOME": str(root / "longrun-state")}
    command = ("from pathlib import Path; "
               "values=[int(p.read_text().split('=')[1]) for p in Path('.').glob('[ab].py')]; "
               "assert sum(values) <= 1, 'combined changes exceed capacity'")
    if name.startswith("alone-") or name == "final-gate":
        result = subprocess.run([sys.executable, "-c", command], cwd=cwd, env=env,
                                capture_output=True, text=True, timeout=10)
        return None, result.returncode
    state = subprocess.run([str(longrun), "state"], cwd=cwd, env=env,
                           capture_output=True, text=True, timeout=10)
    assert state.returncode == 0, state.stderr
    result = subprocess.run([sys.executable, "-c", command], cwd=cwd, env=env,
                            capture_output=True, text=True, timeout=10)
    log = dag.parent / "reports" / f"{name}.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text(state.stdout + result.stdout + result.stderr)
    Path(str(log) + ".exit").write_text(f"{result.returncode}\n")
    return log, result.returncode


@pytest.mark.slow
def test_two_changes_pass_alone_fail_together_then_correct_without_feature_revert(world, capsys, monkeypatch):
    monkeypatch.setattr(todo.tidy_safety(), "processes", lambda lsof: {})
    root, dag = prepare_dispatch(world)
    first, _, _ = reviewed_worker(world, capsys, "A")
    second, _, _ = reviewed_worker(world, capsys, "B")
    for worker, name in ((first, "alone-a"), (second, "alone-b")):
        _, code = external_wave_check(root, dag, worker, name)
        assert code == 0
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch_a = root / "repo/.worktrees/example-a-land"
    log, code = external_wave_check(root, dag, scratch_a, "combined-a")
    assert code == 0
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 0
    first_tip = todo.run(root / "feature", "rev-parse", "HEAD")
    assert todo.main(["land", str(dag), "B"]) == 0
    scratch_b = root / "repo/.worktrees/example-b-land"
    log, code = external_wave_check(root, dag, scratch_b, "combined-b")
    assert code == 1
    real = todo.process_run

    def interrupt(cwd, argv, input=None):
        if argv[6:] == ["worktree", "remove", str(scratch_b)]:
            raise OSError("interrupted before failed scratch removal")
        return real(cwd, argv, input)

    monkeypatch.setattr(todo, "process_run", interrupt)
    assert todo.main(["land", str(dag), "B", "--log", str(log)]) == 1
    monkeypatch.setattr(todo, "process_run", real)
    assert todo.run(root / "feature", "rev-parse", "HEAD") == first_tip
    assert todo.main(["land", str(dag), "B"]) == 0
    assert not scratch_b.exists() and second.exists()
    ticket = root / "repo/.agent-local/tickets/b.md"
    failed = todo.parse_ticket(ticket.read_text())
    assert failed["Stage"] == "BUILD" and "Landed" not in failed
    failure_log = Path(failed["Landing-Log"])
    assert "combined changes exceed capacity" in failure_log.read_text()
    assert Path(str(failure_log) + ".exit").read_text() == "1\n"
    assert Path(failed["Report"]).read_text() == "AC evidence\n"
    before_rebase = ticket.read_bytes()
    assert todo.main(["dispatch", str(dag), "B", "--gone"]) == 1
    assert "after-wave rebase" in capsys.readouterr().err
    assert ticket.read_bytes() == before_rebase
    setup_git(second, "rebase", "feature")
    assert todo.main(["dispatch", str(dag), "B", "--gone"]) == 0
    assert str(failure_log) in capsys.readouterr().out
    (second / "b.py").write_text("value = 0\n")
    setup_git(second, "add", ".")
    setup_git(second, "commit", "--amend", "--no-edit", "-q")
    corrected = todo.run(second, "rev-parse", "HEAD").strip()
    assert todo.main(["record", str(dag), f"RESULT: B COMPLETE {corrected}"]) == 0
    assert todo.main(["record", str(dag), review(("B", "VERIFIED"))]) == 0
    assert todo.main(["land", str(dag), "B"]) == 0
    log, code = external_wave_check(root, dag, scratch_b, "corrected-b")
    assert code == 0
    assert todo.main(["land", str(dag), "B", "--log", str(log)]) == 0
    final = todo.parse_ticket(ticket.read_text())
    assert final["Stage"] == "COMPLETE" and final["Landing-Log"] == str(failure_log)
    assert not second.exists() and not scratch_b.exists()
    assert Path(final["Report"]).name == "B-2-report.md"
    _, code = external_wave_check(root, dag, root / "feature", "final-gate")
    assert code == 0
    assert todo.run(root / "feature", "rev-list", "--count", f"{first_tip.strip()}..HEAD").strip() == "1"


@pytest.mark.slow
def test_land_missing_worker_recovers_surviving_branch_with_report_archive(reviewed, capsys, monkeypatch):
    root, dag, worker, sha, report = reviewed
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch = root / "repo/.worktrees/example-a-land"
    log = landing_log(dag, scratch)
    real = todo.process_run

    def interrupt(cwd, argv, input=None):
        if argv[6:] == ["worktree", "remove", str(worker)]:
            raise OSError("interrupted before worker removal")
        return real(cwd, argv, input)

    monkeypatch.setattr(todo, "process_run", interrupt)
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 1
    monkeypatch.setattr(todo, "process_run", real)
    shutil.rmtree(worker)
    assert todo.run(root / "repo", "rev-parse", "feature-a").strip() == sha
    assert todo.main(["land", str(dag), "A"]) == 0
    fields = todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())
    assert fields["Stage"] == "COMPLETE" and Path(fields["Report"]).is_file()
    assert not todo.run(root / "repo", "branch", "--list", "feature-a").strip()


@pytest.mark.slow
@pytest.mark.parametrize("boundary", ["review", "foreign-branch", "ownership", "hash", "feature", "caller",
                                     "missing-report", "foreign-scratch"])
def test_land_refuses_preconditions_before_any_write(reviewed, capsys, monkeypatch, boundary):
    root, dag, worker, sha, report = reviewed
    ticket = root / "repo/.agent-local/tickets/a.md"
    fields = todo.parse_ticket(ticket.read_text())
    if boundary == "review":
        ticket.write_text(ticket.read_text().replace("VERIFIED", "EVIDENCE-INSUFFICIENT"))
    elif boundary == "foreign-branch":
        ticket.write_text(ticket.read_text().replace('"feature-a"', '"someone-else"'))
    elif boundary == "ownership":
        ticket.write_text(ticket.read_text().replace(str(worker), str(root / "foreign")))
    elif boundary == "hash":
        ticket.write_text(ticket.read_text().replace("## Scope\nTest", "## Scope\nChanged"))
    elif boundary == "feature":
        (root / "feature/untracked").write_text("feature WIP\n")
    elif boundary == "caller":
        monkeypatch.chdir(worker)
    elif boundary == "missing-report":
        report.unlink()
    else:
        scratch = root / "repo/.worktrees/example-a-land"
        scratch.mkdir()
        (scratch / "sentinel").write_bytes(b"foreign directory\n")
    before = snapshot(root)
    assert todo.main(["land", str(dag), "A"]) == 1
    assert snapshot(root) == before and fields["Stage"] == "BUILD"


@pytest.mark.slow
def test_conflicting_pick_aborts_only_scratch_and_keeps_feature_clean(reviewed, capsys):
    root, dag, *_ = reviewed
    feature = root / "feature"
    (feature / "a.py").write_text("conflicting feature change\n")
    setup_git(feature, "add", ".")
    setup_git(feature, "commit", "-qm", "conflict")
    tip = todo.run(feature, "rev-parse", "HEAD")
    assert todo.main(["land", str(dag), "A"]) == 1
    scratch = root / "repo/.worktrees/example-a-land"
    assert todo.run(scratch, "rev-parse", "HEAD") == tip == todo.run(feature, "rev-parse", "HEAD")
    assert not todo.run(scratch, "status", "--porcelain").strip()
    assert "Landed" not in todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())


@pytest.mark.slow
def test_post_ff_missing_evidence_halts_without_another_pick(reviewed, capsys, monkeypatch):
    root, dag, *_ = reviewed
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch = root / "repo/.worktrees/example-a-land"
    candidate = todo.run(scratch, "rev-parse", "HEAD").strip()
    log = landing_log(dag, scratch)
    real = todo.process_run
    calls = []

    def interrupt(cwd, argv, input=None):
        calls.append(argv[6:])
        result = real(cwd, argv, input)
        if argv[6:8] == ["merge", "--ff-only"]:
            raise OSError("ff before Landed")
        return result

    monkeypatch.setattr(todo, "process_run", interrupt)
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 1
    (dag.parent / f"reports/A-1-{candidate}.log").unlink()
    assert todo.main(["land", str(dag), "A"]) == 1
    assert "evidence" in capsys.readouterr().err
    assert not any(args[:1] == ["cherry-pick"] for args in calls)
    assert todo.run(root / "feature", "rev-parse", "HEAD").strip() == candidate


@pytest.mark.slow
def test_failed_scratch_with_durable_state_is_retained_with_failure_evidence(reviewed, capsys):
    root, dag, *_ = reviewed
    before = todo.run(root / "feature", "rev-parse", "HEAD")
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch = root / "repo/.worktrees/example-a-land"
    sentinel = scratch / ".agent-local/plan/user.md"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b"durable planning state\n")
    log = landing_log(dag, scratch, code=1)
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 1
    assert "durable local state" in capsys.readouterr().err
    fields = todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())
    assert fields["Stage"] == "BUILD" and Path(fields["Landing-Log"]).is_file()
    assert sentinel.read_bytes() == b"durable planning state\n"
    assert todo.run(root / "feature", "rev-parse", "HEAD") == before
    state = snapshot(root)
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 1
    assert "retained scratch" in capsys.readouterr().err and snapshot(root) == state


@pytest.mark.slow
def test_report_archive_race_never_overwrites_different_bytes(reviewed, capsys, monkeypatch):
    root, dag, worker, _, _ = reviewed
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch = root / "repo/.worktrees/example-a-land"
    log = landing_log(dag, scratch)
    archive = dag.parent / "reports/A-1-report.md"
    link = todo.os.link

    def raced_link(source, destination):
        if destination == archive:
            archive.write_bytes(b"existing user evidence\n")
        return link(source, destination)

    monkeypatch.setattr(todo.os, "link", raced_link)
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 1
    assert "archive collision" in capsys.readouterr().err
    assert archive.read_bytes() == b"existing user evidence\n" and worker.exists() and scratch.exists()
    assert todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())["Stage"] == "BUILD"


@pytest.mark.slow
def test_landing_never_executes_textconv_and_compares_the_raw_reviewed_patch(world, capsys):
    root, dag = prepare_dispatch(world)
    feature = root / "feature"
    (root / "repo/.gitattributes").write_text("a.py diff=custom\n")
    (feature / ".gitattributes").write_text("a.py diff=custom\n")
    (feature / "a.py").write_text("value = 0\n")
    setup_git(feature, "add", ".")
    setup_git(feature, "commit", "-qm", "custom diff attribute")
    marker = root / "converter-ran"
    converter = root / "converter.py"
    converter.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\nprint('converted')\n")
    setup_git(root / "repo", "config", "diff.custom.textconv", f"{sys.executable} {converter}")
    reviewed_worker(world, capsys)
    result = todo.main(["land", str(dag), "A"])
    assert not marker.exists(), "landing ran an arbitrary configured text converter"
    assert result == 0
    scratch = root / "repo/.worktrees/example-a-land"
    assert (scratch / "a.py").read_text() == "value = 1\n"


@pytest.mark.slow
def test_legacy_landing_failure_uses_existing_zero_attempt_archive_and_can_resume(reviewed, capsys):
    root, dag, *_ = reviewed
    ticket = root / "repo/.agent-local/tickets/a.md"
    fields = todo.parse_ticket(ticket.read_text())
    ticket.write_text(ticket.read_text().replace('Dispatches: "1"\n', "")
                      .replace(f'Ticket-Hash: "{fields["Ticket-Hash"]}"\n', ""))
    assert todo.main(["land", str(dag), "A"]) == 0
    scratch = root / "repo/.worktrees/example-a-land"
    log = landing_log(dag, scratch, code=1)
    assert todo.main(["land", str(dag), "A", "--log", str(log)]) == 0
    failed = todo.parse_ticket(ticket.read_text())
    assert Path(failed["Landing-Log"]).name.startswith("A-0-")
    assert Path(failed["Report"]).name == "A-0-report.md" and "Dispatches" not in failed
    assert todo.main(["dispatch", str(dag), "A", "--gone"]) == 0
    resumed = todo.parse_ticket(ticket.read_text())
    assert resumed["Dispatches"] == "1" and resumed["Landing-Log"] == failed["Landing-Log"]
