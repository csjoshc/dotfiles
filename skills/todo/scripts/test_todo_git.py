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
