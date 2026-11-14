import contextlib
import importlib
import io
import os
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")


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
    return root, hand_built.drive_files(root)


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def refused(capsys, argv):
    """The reason todo.main refuses argv with: exit 1, nothing on stdout, one line on stderr."""
    capsys.readouterr()
    assert todo.main(argv) == 1
    output = capsys.readouterr()
    assert output.out == "" and output.err.startswith("todo: ") and output.err.count("\n") == 1
    return output.err[len("todo: "):-1]


@pytest.mark.parametrize("state", hand_built.FEATURE_STATES)
def test_observed_feature_records_match_the_hand_built_ones(world, monkeypatch, state):
    root, dag = world
    primary, feature = root / "repo", root / "feature"
    expected = hand_built.feature_state(state, root, setup_git(primary, "rev-parse", "HEAD").strip())
    if state == "another-branch":
        setup_git(feature, "checkout", "-q", "-b", "elsewhere")
    elif state == "detached":
        setup_git(feature, "checkout", "-q", "--detach")
    elif state == "dirty":
        (feature / "untracked").write_text("dirty")
    elif state == "default-branch":
        setup_git(primary, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feature")
    elif state == "directory-gone":
        shutil.rmtree(feature)
    # The primary is the worktree Git lists first, wherever the caller stands.
    monkeypatch.chdir(root / "other")
    calls = []
    real = todo.run

    def recording(cwd, *args, **kwargs):
        calls.append((cwd, args))
        return real(cwd, *args, **kwargs)

    monkeypatch.setattr(todo, "run", recording)
    before = snapshot(root)
    assert todo.observe_drive(dag, expected.header) == (expected.worktrees, expected.seen)
    # Nothing runs inside a feature path that is not a registered directory.
    probes = [(feature, ("symbolic-ref", "--quiet", "--short", "HEAD")), (feature, ("rev-parse", "--verify", "HEAD")),
              (feature, ("status", "--porcelain=v1", "--untracked-files=all"))]
    assert calls == [(dag.parent, ("worktree", "list", "--porcelain", "-z")),
                     (primary, ("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD")),
                     *(probes if expected.seen.tip else [])]
    assert snapshot(root) == before


def test_a_refusal_exits_1_with_the_reason_on_stderr_and_writes_nothing(world, capsys):
    # red-first: exempt preservation; main's refusal is unchanged, and the cases that showed it now run without Git
    root, dag = world
    # A drive no write verb may touch stops land before anything of the ticket is judged.
    (root / "feature/untracked").write_text("feature WIP\n")
    before = snapshot(root)
    assert refused(capsys, ["land", str(dag), "A"]) == (
        f"Feature-Worktree {root}/feature is not clean; missing finished Baseline-Log: {dag.parent}/base.log")
    assert snapshot(root) == before
    (root / "feature/untracked").unlink()
    for name, dependency in (("a", "B"), ("b", "A")):
        path = root / f"repo/.agent-local/tickets/{name}.md"
        path.write_text(path.read_text().replace("Depends-On: []", f"Depends-On: [{dependency}]"))
    before = snapshot(root)
    for argv in (["status", str(dag)], ["brief", str(dag), "review", "A"], ["dispatch", str(dag), "A"],
                 ["record", str(dag), "RESULT: A BUILD stopped"], ["land", str(dag), "A"]):
        assert todo.main(argv) == 1
        output = capsys.readouterr()
        assert (output.out, output.err) == ("", "todo: dependency cycle at A\n")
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
    hand_built.prepare_dispatch(root)
    return root, dag


def recorded(monkeypatch):
    """Every Git command todo.py runs from here on, as (directory, arguments)."""
    calls = []
    real = todo.run

    def recording(cwd, *args, **kwargs):
        calls.append((cwd, args))
        return real(cwd, *args, **kwargs)

    monkeypatch.setattr(todo, "run", recording)
    return calls


def patch_id(primary, old, new):
    diff = setup_git(primary, "diff", "--no-ext-diff", "--no-textconv", "--binary", old, new)
    return setup_git(primary, "patch-id", "--stable", input=diff).split()[0]


@pytest.mark.parametrize("state", [name for name in hand_built.WORKER_STATES if name != "another-branch"])
def test_observed_worker_records_match_the_hand_built_ones(world, monkeypatch, state):
    root, dag = prepare_dispatch(world)
    primary, feature, worker = root / "repo", root / "feature", hand_built.worker_path(root)
    reports, ticket = dag.parent / "reports", root / "repo/.agent-local/tickets/a.md"

    def head(cwd):
        return setup_git(cwd, "rev-parse", "HEAD").strip()

    def commit(cwd, name):
        (cwd / name).write_text(f"{name}\n")
        setup_git(cwd, "add", name)
        setup_git(cwd, "commit", "-qm", name)
        return head(cwd)

    commits = {"tip": head(primary)}
    files = {}
    hand_built.dispatch(root, tip=commits["tip"])
    moved_on = state.startswith("rebased")
    if moved_on or state in {"fresh", "one-commit", "dirty", "two-commits", "locked", "detached"}:
        setup_git(primary, "worktree", "add", "-qb", "feature-a", str(worker), "feature")
    if moved_on or state in {"one-commit", "dirty", "two-commits", "detached"}:
        commits["sha"] = commit(worker, "a.py")
    if state == "dirty":
        (worker / "untracked").write_text("dirty")
    elif state == "two-commits":
        commits["extra"] = commit(worker, "more.py")
    elif state == "locked":
        setup_git(primary, "worktree", "lock", str(worker))
    elif state == "detached":
        setup_git(worker, "checkout", "-q", "--detach")
    elif state == "foreign-registration":
        setup_git(primary, "worktree", "add", "-qb", "feature-a", str(root / "foreign"), "feature")
    elif state == "path-only":
        worker.mkdir(parents=True)
    elif state == "branch-only":
        setup_git(primary, "branch", "feature-a", "feature")
    elif state == "taken-path":
        setup_git(primary, "worktree", "add", "-qb", "someone-else", str(worker), "feature")
    elif moved_on:
        # The reviewed commit and its archived report are recorded, another ticket has landed since, and
        # the worker was rebased onto the new feature tip. In every state but rebased-unasked the landing
        # had failed first, and its log is recorded too.
        reports.mkdir()
        (reports / "A-1-report.md").write_bytes(b"report")
        (reports / "A-1-candidate.log").write_text("state=candidate\nfailed\n")
        (reports / "A-1-candidate.log.exit").write_text("1\n")
        ejected = state != "rebased-unasked"
        files = {"archived_report": b"report", **({"landing_exit": "1\n"} if ejected else {})}
        ticket.write_text(ticket.read_text().replace('Stage: "BUILD"', (
            f'Stage: "BUILD"\nBuilder-Result: COMPLETE {commits["sha"]}\nReview: VERIFIED\n'
            f'Report: {reports}/A-1-report.md'
            + (f"\nLanding-Log: {reports}/A-1-candidate.log" if ejected else ""))))
        commits["moved"] = commit(feature, "other.py")
        if state == "rebased":
            # Until the rebase the branch is still one commit on Base: nothing asks which patch it carries.
            waiting, unmoved = hand_built.worker_state("one-commit", root, **commits, **files), todo.gather(dag)
            assert todo.observe_worker(unmoved, unmoved.tickets[0]) == waiting.seen
        setup_git(worker, "rebase", "-q", "feature")
        if state == "rebased-changed":
            (worker / "a.py").write_text("another change\n")
            setup_git(worker, "commit", "-qa", "--amend", "--no-edit")
        commits["rebased"] = head(worker)
        commits["patch"] = patch_id(primary, commits["tip"], commits["sha"])
        commits["changed"] = patch_id(primary, commits["moved"], commits["rebased"])
    expected = hand_built.write_facts(
        root, ["A"], {"A": hand_built.worker_state(state, root, **commits, **files)},
        tip=commits["tip"], feature_tip=commits.get("moved", ""))
    monkeypatch.chdir(root)
    before = snapshot(root)
    facts = todo.gather(dag)
    todo.gather_write(facts, ["A"])
    # The judged worker is compared too: the hand-built facts must be put together the way gather_write does.
    for name in ("worktrees", "feature_tip", "workers_seen", "workers", "write_errors", "paths", "covering_gaps"):
        assert getattr(facts, name) == getattr(expected, name), name
    assert snapshot(root) == before
    if state == "absent":
        drive_wide_records_match(root, facts, monkeypatch)


def drive_wide_records_match(root, facts, monkeypatch):
    """The two observers that look at the drive, not at a worker, in a real repository without one."""
    primary, plan = root / "repo", (root / hand_built.DAG).parent
    both = ".agent-local/\n.worktrees/\n"
    # How a real drive gets into each hand_built.WRITE_STATES entry: what Git is told to ignore, the
    # baseline log's exit sidecar, and whether the log itself is there.
    drives = [("healthy", both, "0\n", True), ("inside-worker", both, "0\n", True),
              ("agent-local-tracked", ".worktrees/\n", "0\n", True), ("worktrees-tracked", ".agent-local/\n", "0\n", True),
              ("baseline-unfinished", both, None, True), ("baseline-unfinished", both, "0\n", False),
              ("sidecar-invalid", both, "running\n", True)]
    assert {write for write, *_ in drives} == set(hand_built.WRITE_STATES)
    for write, ignored, exit_text, log in drives:
        (primary / ".git/info/exclude").write_text(ignored)
        for path, text in ((plan / "base.log", "state=base\n" if log else None), (plan / "base.log.exit", exit_text)):
            path.unlink(missing_ok=True)
            if text is not None:
                path.write_text(text)
        seen = hand_built.write_seen(write, root)
        seen.caller.mkdir(parents=True, exist_ok=True)
        monkeypatch.chdir(seen.caller)
        assert todo.observe_write(facts) == seen, write
    ticket = facts.tickets[0]
    assert todo.observe_scope(facts, ticket) is None
    for answer in hand_built.SCOPE.values():
        hand_built.scope_file(root, answer)
        assert todo.observe_scope(facts, ticket) == answer


def test_no_command_runs_inside_a_worker_path_before_ownership_holds(world, monkeypatch):
    root, dag = prepare_dispatch(world)
    primary, worker = root / "repo", hand_built.worker_path(root)
    setup_git(primary, "worktree", "add", "-qb", "someone-else", str(worker), "feature")
    facts = todo.gather(dag)
    calls = recorded(monkeypatch)
    seen = todo.observe_worker(facts, facts.tickets[0])
    assert (seen.exists, seen.git_file, seen.branch, seen.dirty) == (True, True, None, None)
    assert calls == [(primary, ("rev-parse", "--verify", "refs/heads/feature-a"))]


def test_a_worker_that_changes_between_plan_and_act_refuses_the_dispatch(world, capsys):
    root, dag = prepare_dispatch(world)
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    worker, ticket = hand_built.worker_path(root), root / "repo/.agent-local/tickets/a.md"
    report = worker / ".agent-local/reviews/A-report.md"
    report.parent.mkdir(parents=True)
    report.write_text("report")
    ticket.write_text(ticket.read_text().replace(
        'Stage: "BUILD"', f'Stage: "BUILD"\nBuilder-Result: BUILD fix\nReport: {report}'))
    facts = todo.gather(dag)
    facts.templates = hand_built.TEMPLATES
    todo.gather_write(facts, ["A"])
    changes = todo.plan_dispatch(facts, ["A"], gone=True)
    assert [change.updates["Dispatches"] for change in changes] == ["2"]
    setup_git(worker, "commit", "--allow-empty", "-qm", "after the plan")
    before = snapshot(root)
    with pytest.raises(todo.TodoError) as refused:
        todo.act_dispatch(facts, changes)
    assert str(refused.value) == "A: git facts changed before dispatch"
    assert snapshot(root) == before
    # What was read is compared as well as what was concluded from it: an archive that appears with the
    # report's own bytes leaves the judged worker as planned.
    facts = todo.gather(dag)
    facts.templates = hand_built.TEMPLATES
    todo.gather_write(facts, ["A"])
    changes = todo.plan_dispatch(facts, ["A"], gone=True)
    (dag.parent / "reports").mkdir()
    (dag.parent / "reports/A-1-report.md").write_text("report")
    before = snapshot(root)
    with pytest.raises(todo.TodoError) as refused:
        todo.act_dispatch(facts, changes)
    assert str(refused.value) == "A: git facts changed before dispatch"
    assert snapshot(root) == before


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


def complete_worker(root, ticket_id="A"):
    worker = root / f"repo/.worktrees/example-{ticket_id.lower()}"
    setup_git(worker, "commit", "--allow-empty", "-qm", "feat: builder work")
    report = worker / f".agent-local/reviews/{ticket_id}-report.md"
    report.parent.mkdir(parents=True)
    report.write_text("AC evidence\n")
    return worker, todo.run(worker, "rev-parse", "HEAD").strip(), report


@pytest.mark.slow
def test_record_complete_validates_disk_and_is_idempotent(world, capsys, monkeypatch):
    # red-first: exempt preservation; reading the message from standard input moved here from a retired case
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
    # Without lines on the command line, the message is read from standard input.
    monkeypatch.setattr(sys, "stdin", io.StringIO(line))
    assert todo.main(["record", str(dag)]) == 0
    assert "unchanged" in capsys.readouterr().out and snapshot(root) == before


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
        world_dag = hand_built.drive_files(root)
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


def after(patch, boundary, matches, change=None, fail=None):
    """Once, right after the first todo.<boundary> call that matches: change the drive, then fail if asked,
    as another writer or an interruption would at that point of one land call. The list it returns is
    empty until that call came."""
    real = getattr(todo, boundary)
    fired: list[bool] = []

    def hooked(*args, **kwargs):
        result = real(*args, **kwargs)
        if not fired and matches(*args[:2]):
            fired.append(True)
            if change:
                change()
            if fail:
                raise fail
        return result

    patch.setattr(todo, boundary, hooked)
    return fired


def landing_writes(root):
    """Each write of ticket A's landing: the todo boundary it goes through and what tells it from the others."""
    ticket, worker = root / "repo/.agent-local/tickets/a.md", root / "repo/.worktrees/example-a"

    def git(*shape):
        return "process_run", lambda cwd, argv: argv[6:6 + len(shape)] == list(shape)

    def file(matches):
        return "atomic_write", matches

    return {
        "scratch-add": git("worktree", "add", "--detach"),
        "log-copy": file(lambda path, data: path.name.startswith("A-1-") and path.suffix == ".log"),
        "exit-copy": file(lambda path, data: path.name.startswith("A-1-") and path.suffix == ".exit"),
        "promotion": git("merge", "--ff-only"),
        "Landed": file(lambda path, data: path == ticket and b"\nLanded: " in data),
        "Landing-Log": file(lambda path, data: path == ticket and b"\nLanding-Log: " in data),
        "report-copy": file(lambda path, data: path.name == "A-1-report.md"),
        "Report": file(lambda path, data: path == ticket and b"A-1-report.md" in data),
        "scratch-remove": git("worktree", "remove", f"{worker}-land"),
        "worker-remove": git("worktree", "remove", str(worker)),
        "branch-delete": git("branch", "-D", "feature-a"),
    }


# One real landing, rerun after an interruption behind each of its writes. Each row: what happens ("-" nothing,
# "run" a land call that ends by itself, "commit" the feature gains a commit, else the write a land call is
# interrupted after), the hand_built.LANDING_STATES moment the repository is then at, and the step due there.
WALKS = {
    "passing": [
        ("-", "verified", "create the scratch"),
        ("scratch-add", "scratch-added", "pick"),
        ("run", "picked", "ask for the test run"),
        ("-", "log-supplied", "archive the evidence"),
        ("log-copy", "log-copied", "archive the evidence"),
        ("exit-copy", "evidence-archived", "promote"),
        ("promotion", "promoted", "record Landed"),
        ("commit", "promoted-then-advanced", "record Landed"),
        ("Landed", "landed", "archive the report"),
        ("report-copy", "report-copied", "archive the report"),
        ("Report", "report-archived", "remove the scratch"),
        ("scratch-remove", "scratch-removed", "remove the worker"),
        ("worker-remove", "worker-removed", "delete the branch"),
        ("branch-delete", "branch-deleted", "complete"),
        ("run", "completed", "complete"),
    ],
    "failing": [
        ("run", "picked", "ask for the test run"),
        ("-", "failing-log-supplied", "archive the evidence"),
        ("exit-copy", "failing-evidence-archived", "record the failed log"),
        ("Landing-Log", "failure-recorded", "archive the report"),
        ("Report", "failure-report-archived", "remove the scratch"),
        ("run", "ejected", "keep the ejected worker"),
    ],
}
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}\+00:00")


@pytest.mark.slow
@pytest.mark.parametrize("outcome", WALKS)
def test_observed_landing_records_match_the_hand_built_ones(reviewed, tmp_path, monkeypatch, capsys, outcome):
    # red-first: exempt preservation; the observer is unchanged; the records were unchecked
    root, dag, worker, sha, _ = reviewed
    scratch, feature = root / "repo/.worktrees/example-a-land", root / "feature"
    monkeypatch.chdir(root)
    # A pick made in the builder commit's own second would get that commit's id.
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2030-01-01T00:00:00+00:00")
    calls = recorded(monkeypatch)
    # The real commits and the hand-built stand-ins for them, as each becomes known.
    names = {setup_git(root / "repo", "rev-parse", "HEAD").strip(): hand_built.TIP, sha: hand_built.SHA}
    differs: dict[str, str] = {}
    log = None

    def plain(record, base):
        text = repr(record).replace(str(base), "ROOT")
        for real, stand_in in names.items():
            text = text.replace(real, stand_in)
        return STAMP.sub(hand_built.NOW, text)

    for number, (event, moment, step) in enumerate(WALKS[outcome]):
        if event == "commit":
            setup_git(feature, "commit", "--allow-empty", "-qm", "later feature work")
            names[setup_git(feature, "rev-parse", "HEAD").strip()] = differs["feature"] = hand_built.LATER
        elif event != "-":
            argv = ["land", str(dag), "A", *(["--log", str(log)] if event in {"log-copy", "exit-copy"} else [])]
            capsys.readouterr()
            if event == "run":
                assert todo.main(argv) == 0
            else:
                # An interruption is an OSError out of the write: main reports it as any refusal.
                boundary, matches = landing_writes(root)[event]
                with pytest.MonkeyPatch.context() as patch:
                    fired = after(patch, boundary, matches, fail=OSError(f"interrupted after {event}"))
                    assert todo.main(argv) == 1 and fired
                output = capsys.readouterr()
                assert (output.out, output.err) == ("", f"todo: interrupted after {event}\n")
        if moment == "picked":
            candidate = setup_git(scratch, "rev-parse", "HEAD").strip()
            assert candidate != sha
            names[candidate] = hand_built.CANDIDATE
            names[setup_git(scratch, "rev-parse", "HEAD^{tree}").strip()] = hand_built.TREE
            log = landing_log(dag, scratch, code=int(outcome == "failing"))
        built_root = tmp_path / f"hand-built-{number}"
        expected = hand_built.landing_state(moment, built_root, **differs)
        named = log if expected.log else None
        facts = todo.gather(dag)
        todo.gather_write(facts, ["A"])
        before = snapshot(root)
        seen = todo.observe_landing(facts, facts.tickets[0], facts.workers["A"], None, named)
        assert snapshot(root) == before, moment
        if seen.reviewed_diff:
            # The stand-in for the patch is one text; the real one is whatever Git prints for a.py.
            assert seen.reviewed_diff == seen.candidate_diff
            seen = replace(seen, reviewed_diff=hand_built.DIFF, candidate_diff=hand_built.DIFF)
        for name, real, built_record in (
                ("landing", seen, expected.seen),
                ("worker read", facts.workers_seen["A"], expected.facts.workers_seen["A"]),
                ("worker", facts.workers["A"], expected.worker),
                ("worktrees", facts.worktrees, expected.facts.worktrees),
                ("feature tip", facts.feature_tip, expected.facts.feature_tip),
                ("ticket", facts.tickets[0].fields, expected.ticket.fields)):
            assert plain(real, root) == plain(built_record, built_root), f"{moment}: {name}"
        assert todo.landing_step(facts, facts.tickets[0], facts.workers["A"], seen, named) == step, moment
    fields = todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())
    picks = [args for _, args in calls if args[0] == "cherry-pick"]
    merges = [(cwd, args) for cwd, args in calls if args[0] == "merge"]
    if outcome == "passing":
        # Ten interruptions later the ticket is COMPLETE on one pick and one fast-forward, though the feature moved on.
        assert fields["Stage"] == "COMPLETE" and fields["Landed"] == f"{candidate} on feature"
        assert picks == [("cherry-pick", sha)] and merges == [(feature, ("merge", "--ff-only", candidate))]
        assert setup_git(feature, "rev-parse", "HEAD~1").strip() == candidate
        assert not worker.exists() and not scratch.exists()
        assert not setup_git(root / "repo", "branch", "--list", "feature-a").strip()
    else:
        assert fields["Stage"] == "BUILD" and "Landed" not in fields and picks == [("cherry-pick", sha)] and not merges
        assert Path(fields["Landing-Log"]).name == f"A-1-{candidate}.log" and worker.exists() and not scratch.exists()


@pytest.mark.slow
def test_cleanup_refuses_to_remove_a_real_dirty_worker(reviewed, capsys):
    # red-first: exempt preservation; the guard is unchanged; no case made the worker dirty during a call
    root, dag, worker, sha, _ = reviewed
    scratch, ticket = root / "repo/.worktrees/example-a-land", root / "repo/.agent-local/tickets/a.md"
    assert todo.main(["land", str(dag), "A"]) == 0
    log = landing_log(dag, scratch)
    kept = {}

    def builder_writes():
        (worker / "a.py").write_bytes(b"uncommitted WIP\n")
        kept.update(snapshot(worker))

    # The worker was clean when land judged it and when cleanup began. The builder writes to it while the
    # scratch is removed: the guard that runs again just before the worker's removal reads it from Git.
    boundary, matches = landing_writes(root)["scratch-remove"]
    with pytest.MonkeyPatch.context() as patch:
        after(patch, boundary, matches, change=builder_writes)
        assert refused(capsys, ["land", str(dag), "A", "--log", str(log)]) == f"dirty cleanup path: {worker}"
    assert kept and snapshot(worker) == kept
    fields = todo.parse_ticket(ticket.read_text())
    assert fields["Stage"] == "BUILD" and fields["Landed"].endswith(" on feature") and not scratch.exists()
    # A rerun judges the worker first and stops there.
    assert refused(capsys, ["land", str(dag), "A"]) == "worker is dirty or its reviewed commit changed"
    assert snapshot(worker) == kept and todo.parse_ticket(ticket.read_text())["Stage"] == "BUILD"
    # The work is discarded by hand, directory and all. Git still lists the worktree; land removes that
    # registration and the branch, and completes with the report it archived.
    shutil.rmtree(worker)
    assert todo.main(["land", str(dag), "A"]) == 0
    fields = todo.parse_ticket(ticket.read_text())
    assert fields["Stage"] == "COMPLETE" and Path(fields["Report"]).read_text() == "AC evidence\n"
    assert str(worker) not in setup_git(root / "repo", "worktree", "list", "--porcelain")
    assert not setup_git(root / "repo", "branch", "--list", "feature-a").strip()


@pytest.mark.slow
def test_a_feature_that_moves_before_promotion_is_not_fast_forwarded(reviewed, capsys):
    # red-first: exempt preservation; the promotion's check is unchanged and had no case
    root, dag, worker, sha, report = reviewed
    feature, scratch = root / "feature", root / "repo/.worktrees/example-a-land"
    assert todo.main(["land", str(dag), "A"]) == 0
    candidate, parent = setup_git(scratch, "rev-parse", "HEAD", "HEAD~1").split()
    log = landing_log(dag, scratch)
    archive = dag.parent / "reports/A-1-report.md"

    def promotion(change):
        """Land with the passing log, and `change` made once land has decided to promote: just before the
        promotion gathers its facts again, which is the second worktree listing of the call."""
        real, listings = todo.process_run, []

        def changed_before_the_second_listing(cwd, argv, input=None):
            listings.append(argv[6:8] == ["worktree", "list"])
            if listings[-1] and sum(listings) == 2:
                change()
            return real(cwd, argv, input)

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(todo, "process_run", changed_before_the_second_listing)
            return refused(capsys, ["land", str(dag), "A", "--log", str(log)])

    # What was read of the worker changes and what is concluded from it does not: the report's own bytes
    # appear in the archive. The promotion compares the read as well, so it refuses.
    assert promotion(lambda: archive.write_bytes(report.read_bytes())) == "identities changed before promotion"
    assert setup_git(feature, "rev-parse", "HEAD").strip() == parent
    # The feature gains a commit: it is not fast-forwarded, then or on a rerun that sees the commit from the start.
    assert promotion(lambda: setup_git(feature, "commit", "--allow-empty", "-qm", "later feature work")) == (
        "identities changed before promotion")
    moved = setup_git(feature, "rev-parse", "HEAD").strip()
    assert moved not in {candidate, parent} and setup_git(feature, "rev-parse", "HEAD~1").strip() == parent
    assert refused(capsys, ["land", str(dag), "A", "--log", str(log)]) == "feature moved from candidate parent"
    assert setup_git(feature, "rev-parse", "HEAD").strip() == moved
    assert "Landed" not in todo.parse_ticket((root / "repo/.agent-local/tickets/a.md").read_text())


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
