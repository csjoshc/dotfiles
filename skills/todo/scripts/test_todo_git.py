"""todo.py against real Git: the contract the rule tests rest on.

The rules run on records built by hand (hand_built.py and the test_todo_*.py files beside this one).
What only a repository shows is here: a full drive through main, the rules concluding the same from a
real state as from its hand-built record, each Git command todo.py writes with doing what the rules
assume, an act looking again before it writes, and main refusing one way.
One repository is built and ticket A driven through it once per run (`drive`), however many xdist
workers run this file; each test works in a copy of the world after the step it needs, so little starts
beyond todo.py's own commands.
"""

import contextlib
import importlib
import io
import json
import os
import pickle
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
beads_steps = importlib.import_module("beads")
plan_io = importlib.import_module("plan_io")
drive_ops = importlib.import_module("drive_ops")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
fake_beads = importlib.import_module("fake_beads")
edit, snapshot = hand_built.edit, hand_built.snapshot
# What todo.py reaches `bd` with when no test replaced it, and what starts a process for it.
REAL_TRACKER, REAL_RUN = sync.tracker, subprocess.run
# The lock that makes a tree once per run, however many xdist workers ask for it.
sys.path.append(str(Path(__file__).resolve().parents[3] / "tests"))
built_once = importlib.import_module("shared_tree").built_once

# One slow unit: each test works in a copy of the repository the run drives once, which takes over a
# second to build, so --fast leaves the whole file out.
pytestmark = pytest.mark.slow

REPORT = hand_built.REPORT
# The Git commands todo.py reads with; any other may change the repository.
READS = {"rev-parse", "rev-list", "log", "status", "symbolic-ref", "check-ignore", "diff", "merge-base", "patch-id"}


def setup_git(cwd, *args, input=None):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=10, input=input)
    assert result.returncode == 0, result.stderr
    return result.stdout


def build_repository(root):
    """A primary `repo` cloned from a bare origin, and two linked worktrees, `feature` and `other`, each
    on a branch of its own name, all at one commit."""
    origin = root / "origin.git"
    origin.mkdir(parents=True)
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


def enter_world(env, monkeypatch):
    """The process state a test world needs: no caller git config, the drive's env, no lsof over the
    whole machine (1.5 s a call, three a landing), and no beads tracker: `bd` is never started, and a world
    drives as a repository without one does, with a warning on stderr. tracked() gives a test one."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    for key, item in env.items():
        monkeypatch.setenv(key, item)
    monkeypatch.setattr(drive_ops, "lsof_output", lambda: "")
    monkeypatch.setattr(sync, "tracker", lambda project: lambda args: (False, "this world has no tracker"))


def relocate(source, root):
    """A copy of a world at a new root: Git's worktree pointers and every absolute path the plan, tickets
    and reports hold move with it, so two copies never share a worker."""
    shutil.copytree(source, root)
    for pointer in (root / "repo/.git/worktrees").glob("*/gitdir"):
        linked = Path(pointer.read_text().strip().replace(str(source), str(root)))
        pointer.write_text(f"{linked}\n")
        linked.write_text(f"gitdir: {pointer.parent}\n")
    for path in (root / "repo/.agent-local").rglob("*"):
        if path.is_file() and not path.is_symlink():
            text = path.read_bytes()
            if str(source).encode() in text:
                path.write_bytes(text.replace(str(source).encode(), str(root).encode()))


def fields(ticket):
    return todo.parse_ticket(ticket.read_text())


def said(argv):
    """What todo.main prints when it accepts argv."""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert todo.main(argv) == 0, argv
    return out.getvalue()


def refused(argv):
    """The reason todo.main refuses argv with: exit 1, nothing on stdout, the reason on stderr after `todo: `."""
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
        assert todo.main(argv) == 1, argv
    assert out.getvalue() == "" and err.getvalue().startswith("todo: ") and err.getvalue().endswith("\n")
    return err.getvalue()[len("todo: "):-1]


def recorded(monkeypatch, answers=None):
    """Every Git command todo.py runs from here on, as (directory, arguments); answers, when given, gets
    what Git printed for each."""
    calls = []
    real = todo.run

    def recording(cwd, *args, **kwargs):
        calls.append((cwd, args))
        output = real(cwd, *args, **kwargs)
        if answers is not None:
            answers.append(output)
        return output

    monkeypatch.setattr(drive_ops, "run", recording)
    return calls


def git_writes(calls):
    """The commands among calls that may change the repository: every one that is not a read."""
    return [(cwd, args) for cwd, args in calls
            if args[0] not in READS and args[:2] not in {("worktree", "list"), ("branch", "--list")}]


def review(*pairs):
    """A well-formed evidence reviewer message for (ticket id, verdict) pairs."""
    sections = "".join(
        f"# Evidence Review - {name}\n\n| AC | Verdict | Evidence |\n|---|---|---|\n"
        f"| AC-1 | {'PASS' if outcome == 'VERIFIED' else 'FAIL'} | state=abc, .exit 0 |\n\n"
        for name, outcome in pairs)
    return sections + "".join(f"# VERDICT {name}: {outcome}\n" for name, outcome in pairs)


def patch_id(primary, old, new):
    diff = setup_git(primary, "diff", "--no-ext-diff", "--no-textconv", "--binary", old, new)
    return setup_git(primary, "patch-id", "--stable", input=diff).split()[0]


def run_log(dag, tree, code=0):
    """The finished log of the agent's test run on a candidate: its tree on the first line, and the run's
    exit code in the sidecar."""
    log = dag.parent / "reports/wave.log"
    log.parent.mkdir(exist_ok=True)
    log.write_text(f"state={tree}\nexternal check\n")
    Path(f"{log}.exit").write_text(f"{code}\n")
    return log


@contextlib.contextmanager
def remembered(answers):
    """Inside, a command todo.py starts a second time is answered from answers, which keeps each first
    answer. Only for reads of a repository nothing has written to since the first one."""
    real = todo.process_run

    def asked(cwd, argv, input=None):
        key = (cwd, tuple(argv), input)
        if key not in answers:
            answers[key] = real(cwd, argv, input)
        return answers[key]

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(drive_ops, "process_run", asked)
        yield


# The Git commands a landing of ticket A writes with, by the name these tests give each write.
LANDING_COMMANDS = {
    "scratch-add": ("worktree", "add", "--detach"), "pick": ("cherry-pick",), "promotion": ("merge", "--ff-only"),
    "scratch-remove": ("worktree", "remove", "{worker}-land"), "worker-remove": ("worktree", "remove", "{worker}"),
    "branch-delete": ("branch", "-D", "feature-a"),
}
# And its writes of the ticket, by what the text holds once written; the later a write, the earlier its row.
TICKET_WRITES = (("COMPLETE", b'Stage: "COMPLETE"'), ("Report", b"A-1-report.md"), ("Landed", b"\nLanded: "),
                 ("Landing-Log", b"\nLanding-Log: "))


def landing_write(root, boundary, target, content):
    """The name of the write of ticket A's landing that one call of todo.process_run or todo.atomic_write
    makes: a Git command, a ticket field, or a copy in the plan's reports/. None for any other call."""
    worker = str(hand_built.worker_path(root))
    if boundary == "process_run":
        command = tuple(content[6:])
        return next((name for name, shape in LANDING_COMMANDS.items()
                     if command[:len(shape)] == tuple(word.format(worker=worker) for word in shape)), None)
    if target == root / hand_built.TICKETS / "a.md":
        return next((name for name, mark in TICKET_WRITES if mark in content), None)
    copies = {".log": "log-copy", ".exit": "exit-copy", ".md": "report-copy"}
    return copies.get(target.suffix) if target.name.startswith("A-1-") else None


@contextlib.contextmanager
def landing_writes(root, after, lost=()):
    """Inside, call after(name) right after each write of ticket A's landing, within the land call that
    makes it. A write named in lost is not made: once, it fails with an OSError."""
    lost = list(lost)

    def watched(boundary, real):
        def call(*args, **kwargs):
            write = landing_write(root, boundary, *args[:2])
            if write in lost:
                lost.remove(write)
                raise OSError(f"the {write} write is lost")
            result = real(*args, **kwargs)
            if write:
                after(write)
            return result
        return call

    with pytest.MonkeyPatch.context() as patch:
        for mod, boundary in ((drive_ops, "process_run"), (plan_io, "atomic_write")):
            patch.setattr(mod, boundary, watched(boundary, getattr(mod, boundary)))
        yield


@dataclass
class Drive:
    """One real drive of ticket A: what the tests read of it."""
    root: Path  # where it ran; the paths in printed and ran are under it
    after: Path  # a copy of the world after each step, by the step's name
    env: dict[str, str]  # what a test world sets: an empty home and Git's identity
    ids: dict[str, str] = field(default_factory=dict)  # the real commits and trees, by hand_built's name for each
    printed: dict[str, str] = field(default_factory=dict)  # what dispatch, brief, record and land printed
    briefs: dict[str, str] = field(default_factory=dict)  # the brief files --out wrote, by name
    ran: dict[str, list[Any]] = field(default_factory=dict)  # the Git commands dispatch and land ran


def drive_once(base):
    """Ticket A driven for real as far as its first land call: dispatched, built as one commit, recorded,
    VERIFIED, and picked onto the feature tip. Each brief goes to a file (--out), and each agent's final
    message is recorded from the file its brief names (record --file)."""
    root, home = base / "world", base / "home"
    home.mkdir()
    drive = Drive(root, base / "after", {
        "HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"})
    worker, dag = hand_built.worker_path(root), root / hand_built.DAG
    reviews, out = worker / ".agent-local/reviews", ["--out", str(base / "briefs")]
    with pytest.MonkeyPatch.context() as patch:
        enter_world(drive.env, patch)
        build_repository(root)
        hand_built.drive_files(root)
        hand_built.prepare_dispatch(root)
        patch.chdir(root)
        drive.ids["tip"], drive.ids["tip_tree"] = setup_git(root / "repo", "rev-parse", "HEAD", "HEAD^{tree}").split()
        relocate(root, drive.after / "new")
        calls = recorded(patch)
        drive.printed["dispatch"] = said(["dispatch", str(dag), "A", *out])
        drive.ran["dispatch"] = list(calls)
        relocate(root, drive.after / "dispatched")
        (worker / "a.py").write_text("value = 1\n")
        setup_git(worker, "add", "a.py")
        setup_git(worker, "commit", "-qm", hand_built.MESSAGE.strip())
        reviews.mkdir(parents=True)
        (reviews / "A-report.md").write_bytes(REPORT)
        drive.ids["sha"] = setup_git(worker, "rev-parse", "HEAD").strip()
        relocate(root, drive.after / "built")
        (reviews / "A-1-result.md").write_text(f"Built it.\nRESULT: A COMPLETE {drive.ids['sha']}\n")
        drive.printed["record"] = said(["record", str(dag), "--file", str(reviews / "A-1-result.md")])
        drive.printed["brief"] = said(["brief", str(dag), "review", "A", *out])
        verdict = dag.parent / "reports/review-A-1-result.md"
        verdict.parent.mkdir()
        verdict.write_text(review(("A", "VERIFIED")))
        said(["record", str(dag), "--file", str(verdict)])
        relocate(root, drive.after / "verified")
        # A pick made in the builder commit's own second would get that commit's id.
        patch.setenv("GIT_COMMITTER_DATE", "2030-01-01T00:00:00+00:00")
        del calls[:]
        drive.printed["land"] = said(["land", str(dag), "A"])
        drive.ran["land"] = list(calls)
        drive.ids["candidate"], drive.ids["tree"] = setup_git(f"{worker}-land", "rev-parse", "HEAD", "HEAD^{tree}").split()
        relocate(root, drive.after / "picked")
        drive.briefs = {path.name: path.read_text() for path in (base / "briefs").iterdir()}
    return drive


def drive_again(drive, base):
    """The drive continued from its first land call, past a failed landing: the candidate's test run failed
    and the ticket was ejected ("ejected"); another ticket landed and the agent rebased the worker
    ("rebased"); the ticket was dispatched again, its commit corrected, recorded and VERIFIED, and picked
    a second time ("picked")."""
    root = base / "world"
    again = Drive(root, base / "after", drive.env, dict(drive.ids))
    feature, worker, dag = root / "feature", hand_built.worker_path(root), root / hand_built.DAG
    with pytest.MonkeyPatch.context() as patch:
        enter_world(drive.env, patch)
        relocate(drive.after / "picked", root)
        patch.chdir(root)
        calls = recorded(patch)
        again.printed["ejected"] = said(["land", str(dag), "A", "--log", str(run_log(dag, drive.ids["tree"], code=1))])
        again.ran["ejected"] = list(calls)
        relocate(root, again.after / "ejected")
        # The commit that landed names a ticket id; it is not the builder's commit, and its message is not judged.
        setup_git(feature, "commit", "--allow-empty", "-qm", "B: another ticket landed")
        again.printed["unrebased"] = refused(["dispatch", str(dag), "A", "--gone"])
        setup_git(worker, "rebase", "-q", "feature")
        relocate(root, again.after / "rebased")
        again.printed["dispatch"] = said(["dispatch", str(dag), "A", "--gone"])
        (worker / "a.py").write_text("value = 2\n")
        setup_git(worker, "commit", "-qa", "--amend", "--no-edit")
        again.ids["corrected"] = setup_git(worker, "rev-parse", "HEAD").strip()
        said(["record", str(dag), f"RESULT: A COMPLETE {again.ids['corrected']}"])
        said(["record", str(dag), review(("A", "VERIFIED"))])
        patch.setenv("GIT_COMMITTER_DATE", "2031-01-01T00:00:00+00:00")
        again.printed["land"] = said(["land", str(dag), "A"])
        again.ids["candidate"], again.ids["tree"] = setup_git(f"{worker}-land", "rev-parse", "HEAD", "HEAD^{tree}").split()
        relocate(root, again.after / "picked")
    return again


def driven_once(tmp_path_factory, name, build):
    """The Drive `build(base)` returns, made once per run: the first xdist worker to ask drives under a lock
    and saves it, and every worker reads what was saved."""
    base = tmp_path_factory.getbasetemp().resolve()
    # Under xdist each worker's basetemp is a child of the run's.
    shared = base.parent if os.environ.get("PYTEST_XDIST_WORKER") else base
    saved = built_once(shared, name, lambda tree: (tree / "drive.pickle").write_bytes(pickle.dumps(asdict(build(tree)))))
    return Drive(**pickle.loads((saved / "drive.pickle").read_bytes()))


@pytest.fixture(scope="session")
def drive(tmp_path_factory):
    """drive_once(), once per run. The other tests start from a copy of the world after the step they need;
    the full-drive test checks what this half printed, ran and left."""
    return driven_once(tmp_path_factory, "todo-drive", drive_once)


@pytest.fixture(scope="session")
def again(drive, tmp_path_factory):
    """drive_again(), once per run: the worlds after a failed landing and its correction."""
    return driven_once(tmp_path_factory, "todo-drive-again", lambda base: drive_again(drive, base))


@pytest.fixture
def world_at(drive, tmp_path, monkeypatch):
    """A private copy of a real drive as it stood after a step ("new": before the dispatch), as its root
    and its DAG. `of` is the drive, when it is not the first one."""
    def copy(step, of=drive):
        root = tmp_path.resolve() / "world"
        enter_world(of.env, monkeypatch)
        relocate(of.after / step, root)
        return root, root / hand_built.DAG

    return copy


def test_a_full_drive_lands_the_ticket_and_a_rerun_finishes_an_interrupted_landing(drive, world_at, monkeypatch):
    # red-first: exempt preservation; the drive prints, runs and leaves what it did; status now reads the
    # feature's tree itself, and warns as before
    tip, sha, candidate, tree = (drive.ids[name] for name in ("tip", "sha", "candidate", "tree"))
    # The first half ran once for this file. Dispatch cut the worker from the feature tip with one Git
    # write and left the ticket's body alone.
    primary, worker = drive.root / "repo", hand_built.worker_path(drive.root)
    plan, briefs = (drive.root / hand_built.DAG).parent, drive.root.parent / "briefs"
    dispatched = drive.after / "dispatched/repo"
    assert setup_git(dispatched / ".worktrees/example-a", "rev-parse", "--abbrev-ref", "HEAD").strip() == "feature-a"
    assert setup_git(dispatched, "rev-parse", "feature-a").strip() == tip
    assert [args[:2] for _, args in git_writes(drive.ran["dispatch"])] == [("worktree", "add")]
    # Each brief went to a file of its own, and stdout named the file. Each names the file its agent leaves
    # its final message in: the builder's in its worker, the reviewer's in the plan's reports/.
    assert (drive.printed["dispatch"], drive.printed["brief"]) == (f"{briefs}/build-A.md\n", f"{briefs}/review-A.md\n")
    assert set(drive.briefs) == {"build-A.md", "review-A.md"}
    brief = drive.briefs["build-A.md"]
    assert f"`{worker}/.agent-local/reviews/A-1-result.md`" in brief
    assert f"`{plan}/reports/review-A-1-result.md`" in drive.briefs["review-A.md"]
    # The build brief has only the builder's own slots open.
    for line in (f"**Worktree:** {worker}\n", "**Branch:** feature-a\n", f"**Base:** {tip}\n",
                 "RESULT: A COMPLETE <full commit sha>"):
        assert line in brief
    assert "<absolute" not in brief
    bodies = [(drive.after / step / hand_built.TICKETS / "a.md").read_text().split("---\n", 2)[2]
              for step in ("new", "dispatched")]
    assert bodies[0] == bodies[1]
    assert f"RESULT: A COMPLETE {sha}" in drive.printed["record"]
    # The first land call added the scratch at the feature tip, picked the reviewed commit there as a
    # new commit, and asked for the test run.
    picked = drive.after / "picked/repo/.worktrees/example-a-land"
    assert setup_git(picked, "rev-parse", "--abbrev-ref", "HEAD").strip() == "HEAD"
    assert setup_git(picked, "rev-parse", "HEAD", "HEAD~1").split() == [candidate, tip]
    assert [args[0] for _, args in git_writes(drive.ran["land"])] == ["worktree", "cherry-pick"]
    assert drive.printed["land"] == (
        f"Scratch: {worker}-land\nRun external wave-covering tests through longrun.sh with --dir "
        f"{plan}/reports.\nNext: python3 {Path(str(todo.__file__)).resolve()} "
        f"land {drive.root / hand_built.DAG} A --log <log>\n")
    assert candidate != sha and (drive.after / "picked/repo/.worktrees/example-a-land/a.py").read_text() == "value = 1\n"

    # The second half, here: the test run passed, and its log is given to land.
    root, dag = world_at("picked")
    monkeypatch.chdir(root)
    primary, feature, worker = root / "repo", root / "feature", hand_built.worker_path(root)
    log = run_log(dag, tree)
    calls, command = recorded(monkeypatch), ["land", str(dag), "A", "--log", str(log)]
    # The write of Landed is lost once the feature is fast-forwarded: main reports it as any refusal.
    with landing_writes(root, lambda write: None, lost=["Landed"]):
        assert refused(command) == "the Landed write is lost"
    assert setup_git(feature, "rev-parse", "HEAD").strip() == candidate
    # The drive's baseline log names no tree at all, and status says so. For each first line the log may
    # have, status warns as the rule does on the hand-built record of that log.
    baseline, left = dag.parent / "base.log", drive.ids["tip_tree"]
    assert ("WARNING: Baseline-Log is stale: its first line is 'state=base', the tree of neither the feature "
            f"tip (state={tree}) nor an earlier commit the branch holds; ") in said(["status", str(dag)])
    facts = todo.gather(dag)
    for state, (line, _) in hand_built.baseline_states(tree, left).items():
        baseline.unlink(missing_ok=True)
        if line is not None:
            baseline.write_text(f"{line}\nsuite output\n")
        assert todo.baseline_warning(facts, todo.observe_baseline(facts)) == todo.baseline_warning(
            facts, hand_built.baseline_seen(state, tree=tree, left=left)), state
    # Without origin/HEAD the commit where the feature left the default branch is unknown: a log of that
    # commit's tree is then of no tree status can vouch for.
    baseline.write_text(f"state={left}\n")
    adrift = replace(facts, default_ref="")
    assert todo.baseline_warning(adrift, todo.observe_baseline(adrift)).startswith(
        f"Baseline-Log is stale: its first line is 'state={left}', the tree of neither the feature tip (state={tree}) ")
    baseline.write_text("state=base\n")
    # The feature moved to the tested candidate, and then other work landed on top of it.
    setup_git(feature, "commit", "--allow-empty", "-qm", "later feature work")
    assert setup_git(feature, "rev-parse", "HEAD~1").strip() == candidate
    # The same command again finishes the landing, though the feature moved on.
    assert said(command) == f"A: COMPLETE; {candidate} on feature\n"
    # One fast-forward and each removal once, over both calls.
    assert [args[:2] for _, args in git_writes(calls)] == [
        ("merge", "--ff-only"), ("worktree", "remove"), ("worktree", "remove"), ("branch", "-D")]
    assert setup_git(primary, "branch", "--list", "feature-a") == ""
    landed = fields(root / hand_built.TICKETS / "a.md")
    assert landed["Stage"] == "COMPLETE" and landed["Landed"] == f"{candidate} on feature" and "Landing-Log" not in landed
    assert Path(landed["Report"]).read_bytes() == REPORT
    assert (dag.parent / f"reports/A-1-{candidate}.log.exit").read_text() == "0\n"
    assert not worker.exists() and not Path(f"{worker}-land").exists()
    # Landing a COMPLETE ticket again changes nothing.
    before = snapshot(root)
    assert said(["land", str(dag), "A"]) == "A: COMPLETE (unchanged)\n" and snapshot(root) == before


def drive_and_worker(dag):
    """What the rules conclude for ticket A from what the observers read now: the feature's errors and
    the worker as judged. How each value was read is not compared."""
    facts = todo.gather(dag)
    todo.gather_write(facts, ["A"])
    return facts.feature_errors, facts.workers["A"]


def by_hand_drive_and_worker(root, feature, worker, tip, feature_tip="", **worker_facts):
    """The same two, concluded from hand_built.py's records of a feature state and a worker state."""
    state = hand_built.worker_state(worker, root, tip=tip, **worker_facts)
    facts = hand_built.write_facts(root, ["A"], {"A": state}, feature=feature, tip=tip, feature_tip=feature_tip)
    return facts.feature_errors, facts.workers["A"]


# The states the full drive never passes through. A world holds one of the feature and one of the worker:
# the two observers read different things, and one worktree listing serves both. Each row is the feature's
# state, the worker's, and the step of the real drive the world is copied at.
OFF_PATH = {f"{feature}+{worker}": (feature, worker, step) for feature, worker, step in (
    ("primary-as-feature", "absent", "new"),
    ("never-added", "path-only", "new"),
    ("directory-gone", "branch-only", "new"),
    ("default-branch", "foreign-registration", "new"),
    ("another-branch", "locked", "dispatched"),
    ("detached", "detached", "built"),
    ("dirty", "dirty", "built"),
    ("healthy", "two-commits", "built"),
)}
# Where the worker states that are not in OFF_PATH are observed: the full drive, the refusal test, the
# failed landing below and the rebase test. Git shows another-branch only if a checkout happens between
# the worktree listing and the probe.
ELSEWHERE = {"fresh", "one-commit", "taken-path", "rebased", "rebased-changed", "rebased-unasked", "another-branch"}


@pytest.mark.parametrize("state", [*OFF_PATH, "unwritable", "ejected"])
def test_the_rules_conclude_the_same_from_a_real_state_as_from_its_hand_built_record(
        drive, world_at, monkeypatch, request, state):
    # red-first: exempt preservation; the rules conclude what they did from each state; the worker is now
    # read in two looks, and the failed landing runs once for the file
    assert {row[0] for row in OFF_PATH.values()} == set(hand_built.FEATURE_STATES)
    assert {row[1] for row in OFF_PATH.values()} | ELSEWHERE == set(hand_built.WORKER_STATES)
    if state == "unwritable":
        root, dag = world_at("new")
        return drive_wide_conclusions_match(root, todo.gather(dag), monkeypatch)
    if state == "ejected":
        return a_failed_landing_and_its_rebase_match(drive, request.getfixturevalue("again"), world_at, monkeypatch)
    named, worker_state, step = OFF_PATH[state]
    root, dag = world_at(step)
    primary, feature, worker, tip = root / "repo", root / "feature", hand_built.worker_path(root), drive.ids["tip"]
    commits = {"sha": drive.ids["sha"], **({"current_report": REPORT} if step == "built" else {})}
    if step == "new":
        hand_built.dispatch(root, tip=tip)
    if worker_state == "path-only":
        worker.mkdir(parents=True)
    elif worker_state == "branch-only":
        setup_git(primary, "branch", "feature-a", "feature")
    elif worker_state == "foreign-registration":
        setup_git(primary, "worktree", "add", "-qb", "feature-a", str(root / "foreign"), "feature")
    elif worker_state == "locked":
        setup_git(primary, "worktree", "lock", str(worker))
    elif worker_state == "detached":
        setup_git(worker, "checkout", "-q", "--detach")
    elif worker_state == "dirty":
        (worker / "untracked").write_text("dirty")
    elif worker_state == "two-commits":
        (worker / "more.py").write_text("more\n")
        setup_git(worker, "add", "more.py")
        setup_git(worker, "commit", "-qm", "more")
        commits["extra"] = setup_git(worker, "rev-parse", "HEAD").strip()
    expected = hand_built.feature_state(named, root, tip)
    if named in {"primary-as-feature", "never-added"}:
        edit(dag, f"Feature-Worktree: {feature}\n", f"Feature-Worktree: {expected.header['Feature-Worktree']}\n")
    elif named == "another-branch":
        setup_git(feature, "checkout", "-q", "-b", "elsewhere")
    elif named == "detached":
        setup_git(feature, "checkout", "-q", "--detach")
    elif named == "dirty":
        (feature / "untracked").write_text("dirty")
    elif named == "default-branch":
        setup_git(primary, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/feature")
    elif named == "directory-gone":
        shutil.rmtree(feature)
    # The primary is the worktree Git lists first, wherever the caller stands.
    monkeypatch.chdir(root / "other")
    calls, before = recorded(monkeypatch), snapshot(root)
    assert drive_and_worker(dag) == by_hand_drive_and_worker(root, named, worker_state, tip, **commits)
    assert snapshot(root) == before
    # Nothing runs inside a feature path that is not a registered directory.
    named_path = Path(expected.header["Feature-Worktree"])
    assert any(cwd == named_path and args[0] == "status" for cwd, args in calls) == bool(expected.seen.tip)


def drive_wide_conclusions_match(root, facts, monkeypatch):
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
        assert todo.drive_write_errors(facts, drive_ops.observe_write(facts)) == todo.drive_write_errors(facts, seen), write
    ticket = facts.tickets[0]
    # The feature holds no test-impact.toml, so no covering check is asked of it.
    assert todo.observe_scope(facts, ticket) is None


def a_failed_landing_and_its_rebase_match(drive, again, world_at, monkeypatch):
    """The candidate's test run failed and the ticket is ejected; then the worker as judged once the
    agent has rebased it onto a feature that moved on."""
    tip, sha, candidate = (drive.ids[name] for name in ("tip", "sha", "candidate"))
    ejected, plan = again.after / "ejected", (again.root / hand_built.DAG).parent
    assert again.printed["ejected"] == (
        f"A: landing failed; retained {plan}/reports/A-1-{candidate}.log; after-wave rebase then dispatch --gone\n")
    # Only the scratch went: the feature was never moved, and the worker waits for its redispatch.
    assert [args[:2] for _, args in git_writes(again.ran["ejected"])] == [("worktree", "remove")]
    worker = hand_built.worker_path(ejected)
    assert worker.exists() and not Path(f"{worker}-land").exists()
    assert setup_git(ejected / "feature", "rev-parse", "HEAD").strip() == tip
    # Another ticket landed and the agent rebased the worker onto the new feature tip. A branch that left
    # Base after a failed landing is asked which patch it carries: the same one, by its patch id.
    root, dag = world_at("rebased", again)
    monkeypatch.chdir(root)
    primary, worker = root / "repo", hand_built.worker_path(root)
    moved, rebased = setup_git(worker, "rev-parse", "feature", "HEAD").split()
    commits = {"sha": sha, "moved": moved, "rebased": rebased, "patch": patch_id(primary, tip, sha),
               "current_report": REPORT, "archived_report": REPORT, "landing_exit": "1\n"}
    # The commit that landed is empty, so the feature keeps its tree. The rebased commit carries the reviewed
    # patch and counts as the one commit: its message, kept by the rebase, is the one judged.
    assert drive_and_worker(dag) == by_hand_drive_and_worker(root, "healthy", "rebased", tip, moved, **commits)
    # The agent changes the commit on the way: another patch id.
    (worker / "a.py").write_text("another change\n")
    setup_git(worker, "commit", "-qa", "--amend", "--no-edit")
    commits["rebased"] = setup_git(worker, "rev-parse", "HEAD").strip()
    commits["changed"] = patch_id(primary, moved, commits["rebased"])
    assert drive_and_worker(dag) == by_hand_drive_and_worker(root, "healthy", "rebased-changed", tip, moved, **commits)


@pytest.mark.parametrize("second_run", ["passes", "fails"])
def test_a_ticket_whose_landing_failed_is_corrected_dispatched_again_and_landed(drive, again, world_at, monkeypatch, second_run):
    # red-first: exempt preservation; main's failed-landing case, restored: a break of either rule that
    # tells this attempt's Landing-Log from an earlier attempt's fails it
    # The first half ran once for this file. The candidate's test run failed and the ticket was ejected.
    # Another ticket landed, and the worker was dispatched again only once it was rebased onto the new tip.
    # Its builder corrected the commit and returned, and the ticket was reviewed again. The first attempt's
    # log was still recorded then; it is not this attempt's failure, so land started over.
    plan, ejected = (again.root / hand_built.DAG).parent, hand_built.worker_path(again.root)
    first = f"{plan}/reports/A-1-{drive.ids['candidate']}.log"
    assert again.printed["ejected"] == f"A: landing failed; retained {first}; after-wave rebase then dispatch --gone\n"
    assert again.printed["unrebased"] == "A: after-wave rebase onto the feature tip is required before dispatch"
    assert first in again.printed["dispatch"]
    assert again.printed["land"].startswith(f"Scratch: {ejected}-land\n")
    # The second half, here: the test run of the corrected candidate.
    root, dag = world_at("picked", again)
    monkeypatch.chdir(root)
    feature, worker = root / "feature", hand_built.worker_path(root)
    ticket, scratch, reports = root / hand_built.TICKETS / "a.md", Path(f"{worker}-land"), dag.parent / "reports"
    first_log, candidate, tree = reports / f"A-1-{drive.ids['candidate']}.log", again.ids["candidate"], again.ids["tree"]
    log = run_log(dag, tree, code=0 if second_run == "passes" else 1)
    if second_run == "fails":
        # A second failure replaces the recorded log with this attempt's.
        second_log = reports / f"A-2-{candidate}.log"
        assert said(["land", str(dag), "A", "--log", str(log)]) == (
            f"A: landing failed; retained {second_log}; after-wave rebase then dispatch --gone\n")
        assert fields(ticket)["Landing-Log"] == str(second_log) and worker.exists() and not scratch.exists()
        return
    assert said(["land", str(dag), "A", "--log", str(log)]) == f"A: COMPLETE; {candidate} on feature\n"
    final = fields(ticket)
    assert (final["Stage"], final["Landing-Log"], Path(final["Report"]).name) == (
        "COMPLETE", str(first_log), "A-2-report.md")
    assert not worker.exists() and not scratch.exists()
    assert setup_git(feature, "rev-parse", "HEAD").strip() == candidate
    assert (feature / "a.py").read_text() == "value = 2\n"


@pytest.mark.parametrize("case", ["removed", "deleted", "dirty", "re-scoped", "half-created"])
def test_a_redispatch_recovers_the_worker_and_keeps_its_work(drive, world_at, monkeypatch, case):
    # red-first: exempt preservation; dispatch is unchanged; merges the five redispatch tests
    root, dag = world_at("new" if case == "half-created" else "built")
    primary, worker, sha = root / "repo", hand_built.worker_path(root), drive.ids["sha"]
    ticket, report = root / hand_built.TICKETS / "a.md", worker / ".agent-local/reviews/A-report.md"
    archive = dag.parent / "reports/A-1-report.md"
    monkeypatch.chdir(root / "feature")
    calls = recorded(monkeypatch)
    if case == "half-created":
        # `worktree add` ran and the ticket write was lost: dispatch, run again, takes the worker as it is.
        setup_git(primary, "worktree", "add", "-qb", "feature-a", str(worker), "feature")
        said(["dispatch", str(dag), "A"])
        assert git_writes(calls) == [] and fields(ticket)["Dispatches"] == "1"
        # Its builder returned and is due a redispatch: ticket B may not run beside it on the same file.
        edit(ticket, 'Stage: "BUILD"', 'Stage: "BUILD"\nBuilder-Result: BUILD fix')
        edit(root / hand_built.TICKETS / "b.md", "b.py", "./a.py")
        before = snapshot(root)
        assert refused(["dispatch", str(dag), "B"]) == "A, B: overlapping Files" and snapshot(root) == before
        return
    if case in {"removed", "deleted"}:
        # The builder's commit failed its review, an earlier report is archived, and the worker is gone:
        # removed through Git, or deleted by hand, which leaves it registered.
        archive.parent.mkdir()
        archive.write_text("kept evidence\n")
        edit(ticket, 'Stage: "BUILD"',
             f'Stage: "BUILD"\nBuilder-Result: COMPLETE {sha}\nReview: DRIFT-DETECTED\nReport: {report}')
        if case == "removed":
            setup_git(primary, "worktree", "remove", str(worker))
        else:
            shutil.rmtree(worker)
    elif case == "dirty":
        # The builder stopped mid-edit. Until the agent says it is gone, dispatch prints its brief again
        # and changes nothing: on stdout, the text --out wrote to the brief's file.
        (worker / "a.py").write_bytes(b"unfinished\x00tracked\n")
        (worker / "untracked").write_text("builder still running")
        before = snapshot(root)
        assert said(["dispatch", str(dag), "A"]) == drive.briefs["build-A.md"].replace(str(drive.root), str(root))
        assert snapshot(root) == before
    else:
        # The builder returned with a report, and the ticket's scope changed since its dispatch.
        edit(ticket, 'Stage: "BUILD"', f'Stage: "BUILD"\nBuilder-Result: BUILD fix\nReport: {report}')
        edit(ticket, "## Scope\nTest\n", "## Scope\nNew scope\n")
    before = snapshot(root)
    assert f"**Re-scope:** {'yes' if case == 're-scoped' else 'no'}\n" in said(["dispatch", str(dag), "A", "--gone"])
    after, again = snapshot(root), fields(ticket)
    assert again["Dispatches"] == "2" and not {"Builder-Result", "Report", "Review"} & set(again)
    changed = {Path(name) for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
    if case in {"removed", "deleted"}:
        # Recut from its branch, at the builder's commit; a stale registration goes first. The archive stays.
        stale = [(primary, ("worktree", "remove", str(worker)))] if case == "deleted" else []
        assert git_writes(calls) == [*stale, (primary, ("worktree", "add", str(worker), "feature-a"))]
        assert setup_git(worker, "rev-parse", "HEAD").strip() == sha and (worker / "a.py").read_text() == "value = 1\n"
        assert archive.read_text() == "kept evidence\n"
    elif case == "dirty":
        # Resumed in place: nothing but the ticket changed, so the unfinished bytes and the branch are as they were.
        assert changed == {ticket.relative_to(root)} and git_writes(calls) == []
    else:
        # The report of the old scope is archived as a new file, and the worker still holds its own.
        assert changed == {ticket.relative_to(root), archive.relative_to(root)} and git_writes(calls) == []
        assert archive.read_bytes() == REPORT


def test_a_conflicting_pick_is_aborted_and_the_feature_is_unchanged(drive, world_at):
    # red-first: exempt preservation; the pick and its abort are unchanged
    root, dag = world_at("verified")
    feature, scratch = root / "feature", hand_built.worker_path(root).with_name("example-a-land")
    (feature / "a.py").write_text("conflicting feature change\n")
    setup_git(feature, "add", "a.py")
    setup_git(feature, "commit", "-qm", "conflict")
    tip = setup_git(feature, "rev-parse", "HEAD").strip()
    assert refused(["land", str(dag), "A"]).startswith(f"git cherry-pick exited 1 in {scratch}: ")
    # The scratch is back at the feature tip with nothing of the pick left in it.
    assert setup_git(scratch, "rev-parse", "HEAD", "feature").split() == [tip, tip]
    assert not setup_git(scratch, "status", "--porcelain").strip()
    assert "Landed" not in fields(root / hand_built.TICKETS / "a.md")


def test_git_compares_raw_patches_and_keeps_a_patch_id_across_a_rebase(drive, world_at, monkeypatch):
    # red-first: exempt preservation; the diff and patch-id commands are unchanged
    root, dag = world_at("verified")
    primary, feature, worker = root / "repo", root / "feature", hand_built.worker_path(root)
    tip, sha = drive.ids["tip"], drive.ids["sha"]
    # A text converter for a.py that leaves a marker when Git runs it, and Git does run it for a plain diff.
    marker, converter = root / "converter-ran", root / "converter.py"
    converter.write_text(f"from pathlib import Path\nPath({str(marker)!r}).touch()\nprint('converted')\n")
    (primary / ".git/info/attributes").write_text("a.py diff=custom\n")
    with (primary / ".git/config").open("a") as config:
        config.write(f'[diff "custom"]\n\ttextconv = {sys.executable} {converter}\n')
    assert "+converted" in setup_git(primary, "diff", tip, sha) and marker.exists()
    marker.unlink()
    # The landing compares the reviewed commit with its pick on the bytes of the patch, not on what the
    # converter makes of them.
    printed: list[str] = []
    calls = recorded(monkeypatch, printed)
    said(["land", str(dag), "A"])
    diffs = [output for (_, args), output in zip(calls, printed, strict=True) if args[0] == "diff"]
    assert len(diffs) == 2 and diffs[0] == diffs[1] and "+value = 1\n" in diffs[0] and not marker.exists()
    assert (worker.with_name("example-a-land") / "a.py").read_text() == "value = 1\n"
    # Another ticket lands and the worker is rebased onto the new feature tip. No landing failed, so
    # nothing asks which patch the branch carries; asked, the rebased commit has the reviewed one's patch id.
    setup_git(feature, "commit", "--allow-empty", "-qm", "another ticket landed")
    setup_git(worker, "rebase", "-q", "feature")
    moved, rebased = setup_git(worker, "rev-parse", "feature", "HEAD").split()
    commits = {"sha": sha, "moved": moved, "rebased": rebased, "current_report": REPORT}
    assert drive_and_worker(dag) == by_hand_drive_and_worker(root, "healthy", "rebased-unasked", tip, moved, **commits)
    facts = todo.gather(dag)
    asked = todo.observe_rebase(facts, facts.tickets[0], todo.observe_worker(facts, facts.tickets[0]))
    assert asked.patch_ids == (patch_id(primary, tip, sha),) * 2 and not marker.exists()


def test_a_refusal_writes_nothing_and_probes_nothing_it_does_not_own(drive, world_at, monkeypatch):
    # red-first: exempt preservation; main's refusal and the worker probes are unchanged
    root, dag = world_at("new")
    primary, worker, tip = root / "repo", hand_built.worker_path(root), drive.ids["tip"]
    # A drive no write verb may touch stops land before anything of the ticket is judged.
    (root / "feature/untracked").write_text("feature WIP\n")
    before = snapshot(root)
    assert refused(["land", str(dag), "A"]) == f"Feature-Worktree {root}/feature is not clean"
    assert snapshot(root) == before
    (root / "feature/untracked").unlink()
    # Every verb refuses a drive the same way: here a DAG that is no plan of the repository Git lists.
    stray = primary / "task-sequence.md"
    stray.write_text(dag.read_text())
    before = snapshot(root)
    for argv in (["status", str(stray)], ["brief", str(stray), "review", "A"], ["dispatch", str(stray), "A"],
                 ["record", str(stray), "RESULT: A BUILD stopped"], ["land", str(stray), "A"]):
        assert refused(argv) == f"DAG must stay under {primary}/.agent-local/plan: {stray}"
    assert snapshot(root) == before
    # Git registers the worker path to another branch: the path is not the ticket's own, and no command
    # runs inside it.
    setup_git(primary, "worktree", "add", "-qb", "someone-else", str(worker), "feature")
    taken = hand_built.write_facts(root, ["A"], {"A": hand_built.worker_state("taken-path", root, tip=tip)}, tip=tip)
    facts, calls = todo.gather(dag), recorded(monkeypatch)
    todo.gather_write(facts, ["A"])
    assert (facts.worktrees, facts.workers["A"]) == (taken.worktrees, taken.workers["A"])
    assert facts.workers["A"].errors == [f"foreign, locked or ambiguous registration: {worker} / feature-a"]
    assert calls and not [args for cwd, args in calls if cwd.is_relative_to(worker)]


# A moment of a todo.py call, as just_before() takes one: one of its observers by name, and which of its
# runs is meant. An observer is named, not the Git command it reads with, so the reads can be batched or
# reordered inside it without a change here (skills/AGENTS.md, Notes).
# observe_drive is the look at the repository every gather starts with. A land call gathers as it starts,
# and a second time when the promotion gathers its own facts or, with nothing to promote, when cleanup begins.
# observe_write is what a write verb reads once the tickets are read: whether Git ignores the owned directories.
SECOND_LOOK = ("observe_drive", 2)
FIRST_WRITE_LOOK, SECOND_WRITE_LOOK = ("observe_write", 1), ("observe_write", 2)


@contextlib.contextmanager
def just_before(moment, change):
    """Inside, change() is made once, just before the run of the todo.py observer the moment names."""
    (name, number), real, runs = moment, getattr(drive_ops, moment[0]), []

    def observed(*args, **given):
        runs.append(name)
        if len(runs) == number:
            change()
        return real(*args, **given)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(drive_ops, name, observed)
        yield


@pytest.mark.parametrize("act", ["dispatch", "record", "promotion", "cleanup"])
def test_an_act_refuses_when_its_facts_moved_since_the_plan(drive, world_at, act):
    # red-first: exempt preservation; the acts' second look is unchanged; merges the three act tests, and
    # holds record's two refusals, which no test did
    root, dag = world_at("built" if act in {"dispatch", "record"} else "picked")
    primary, feature, worker = root / "repo", root / "feature", hand_built.worker_path(root)
    ticket, report = root / hand_built.TICKETS / "a.md", worker / ".agent-local/reviews/A-report.md"
    archive, candidate = dag.parent / "reports/A-1-report.md", drive.ids["candidate"]
    sidecar = dag.parent / "base.log.exit"
    if act == "record":
        # Record plans, gathers its facts a second time and writes only where both looks agree. Another
        # writer edits the ticket before that second look, then after it has read the ticket: the second
        # look observes the drive, reads the tickets and then observes what a write needs.
        def edited():
            ticket.write_text(ticket.read_text() + "\nedited\n")

        for moment, reason in ((SECOND_LOOK, "facts changed before recording"),
                               (SECOND_WRITE_LOOK, "A: ticket changed before recording")):
            kept = ticket.read_text() + "\nedited\n"
            with just_before(moment, edited):
                assert refused(["record", str(dag), "STAGE A: FAILED stop"]) == reason
            assert ticket.read_text() == kept
        return
    if act == "cleanup":
        # The worker was clean when land judged it and when cleanup began. The builder writes to it while
        # the scratch is removed: the guard that runs again just before the worker's removal reads it from Git.
        log, kept = run_log(dag, drive.ids["tree"]), {}

        def builder_writes(write):
            if write == "scratch-remove":
                (worker / "a.py").write_bytes(b"uncommitted WIP\n")
                kept.update(snapshot(worker))

        with landing_writes(root, builder_writes):
            assert refused(["land", str(dag), "A", "--log", str(log)]) == f"dirty cleanup path: {worker}"
        assert kept and snapshot(worker) == kept
        landed = fields(ticket)
        assert (landed["Stage"], landed["Landed"]) == ("BUILD", f"{candidate} on feature")
        assert not worker.with_name("example-a-land").exists()
        # The work is discarded by hand, directory and all. Git still lists the worktree; land removes that
        # registration and the branch, and completes with the report it archived.
        shutil.rmtree(worker)
        said(["land", str(dag), "A"])
        landed = fields(ticket)
        assert landed["Stage"] == "COMPLETE" and Path(landed["Report"]).read_bytes() == REPORT
        assert str(worker) not in setup_git(primary, "worktree", "list", "--porcelain")
        assert not setup_git(primary, "branch", "--list", "feature-a").strip()
        return

    def archived():
        archive.parent.mkdir(exist_ok=True)
        archive.write_bytes(report.read_bytes())

    def committed():
        setup_git(worker if act == "dispatch" else feature, "commit", "--allow-empty", "-qm", "after the plan")

    # The second look refuses what the first would have: a drive no write verb may touch, here one whose
    # baseline log lost its exit sidecar since the plan. And what was read is compared as well as what was
    # concluded from it: the report's own bytes appearing in the archive leave the judged worker as
    # planned, and stop the act as the commit does.
    # Git sees only the commit: until it is made, what the acts ask Git again is answered as it was before.
    unfinished = f"missing finished Baseline-Log: {dag.parent}/base.log"
    answers: dict[Any, Any] = {}
    if act == "promotion":
        # Land plans on the facts it gathers as it starts. Each change comes once it has decided to promote
        # the tested candidate: just before the promotion gathers its own facts.
        log, moved = run_log(dag, drive.ids["tree"]), "identities changed before promotion"
        for change, reason in ((sidecar.unlink, unfinished), (archived, moved), (committed, moved)):
            with remembered(answers) if change is not committed else contextlib.nullcontext():
                with just_before(SECOND_LOOK, change):
                    assert refused(["land", str(dag), "A", "--log", str(log)]) == reason
            assert "Landed" not in fields(ticket) and worker.exists() and Path(f"{worker}-land").exists()
            sidecar.write_text("0\n")
        # The feature was not fast-forwarded: the commit made here sits on the candidate's parent.
        assert setup_git(feature, "rev-parse", "HEAD~1").strip() == drive.ids["tip"]
        return
    # A returned ticket is planned for its redispatch; each change comes between the plan and the act.
    edit(ticket, 'Stage: "BUILD"', f'Stage: "BUILD"\nBuilder-Result: BUILD fix\nReport: {report}')
    with remembered(answers):
        facts = todo.gather(dag)
        facts.templates = hand_built.TEMPLATES
        todo.gather_write(facts, ["A"])
    changes = todo.plan_dispatch(facts, ["A"], gone=True)
    assert [change.updates["Dispatches"] for change in changes] == ["2"]
    moved = "A: git facts changed before dispatch"
    for change, reason in ((sidecar.unlink, unfinished), (archived, moved), (committed, moved)):
        change()
        before = snapshot(root)
        with remembered(answers) if change is not committed else contextlib.nullcontext():
            with pytest.raises(todo.TodoError) as stopped:
                todo.act_dispatch(facts, changes)
        assert str(stopped.value) == reason and snapshot(root) == before
        shutil.rmtree(archive.parent, ignore_errors=True)
        sidecar.write_text("0\n")


# Each landing state that land refuses and that only a repository shows. A row is the step the real drive is
# copied at; the write a first land call loses, which leaves the landing unfinished for the call that is
# refused (None: there is one call); the moment of that call the state appears just before, as just_before()
# takes one (None: the state is there before the call); and the refusal.
# The log is of a test run that failed, so land has no promotion to make and looks at the drive a second time
# when cleanup begins: what appears just before that look is there when cleanup first looks, and the
# scratch is the one worktree cleanup would remove. The first write look follows land's read of the ticket.
EDITED = "A: ticket changed during landing"
REFUSED_LANDINGS: dict[str, tuple[str, str | None, tuple[str, int] | None, str]] = {
    "dirty-scratch": ("picked", None, None, "dirty scratch: {scratch}"),
    "comparison-failed": ("verified", None, None, "scratch has no picked candidate for supplied log"),
    "unlanded-commit": ("picked", None, SECOND_LOOK, "unlanded commits at {scratch}"),
    "durable-state": ("picked", None, SECOND_LOOK, "durable local state at {scratch}: plan/"),
    "live-process": ("picked", None, SECOND_LOOK, "live process under {scratch}: builder (pid 7); todo.py reap ends them"),
    "edited-during-cleanup": ("picked", "report-copy", FIRST_WRITE_LOOK, EDITED),
    "edited-with-the-report-archived": ("picked", "scratch-remove", SECOND_LOOK, EDITED),
}


@pytest.mark.parametrize("state", REFUSED_LANDINGS)
def test_landing_refuses_on_a_repository_what_the_rules_refuse(drive, world_at, monkeypatch, state):
    # red-first: exempt preservation; the refusals are unchanged; no test observed these states on a repository
    step, lost, moment, reason = REFUSED_LANDINGS[state]
    root, dag = world_at(step)
    ticket, scratch = root / hand_built.TICKETS / "a.md", hand_built.worker_path(root).with_name("example-a-land")
    log = run_log(dag, drive.ids["tree"], code=1)
    command = ["land", str(dag), "A", "--log", str(log)]
    kept: dict[str, bytes] = {}

    def appear():
        if state == "dirty-scratch":
            # A file of the candidate was changed in the scratch: what the log speaks for is not the commit.
            (scratch / "a.py").write_text("dirty\n")
        elif state == "comparison-failed":
            # An earlier call added the scratch and stopped before the pick. Git does not answer in time when
            # asked for a commit's parents, which fails the command: that counts as no pick, not as a refusal
            # of its own, and a log cannot be the test run of a candidate that was never picked.
            setup_git(root / "repo", "worktree", "add", "-q", "--detach", str(scratch), "feature")
            ask = todo.process_run

            # This one names a Git command, where just_before() names an observer: the case is that one
            # command failing, and the observer that reads it goes on to its other reads.
            def timed_out(cwd, argv, input=None):
                if argv[6:10] == ["rev-list", "--parents", "-n", "1"]:
                    raise todo.TodoError(f"command failed in {cwd}: timed out")
                return ask(cwd, argv, input)

            monkeypatch.setattr(drive_ops, "process_run", timed_out)
        elif state == "unlanded-commit":
            setup_git(scratch, "commit", "--allow-empty", "-qm", "unlanded work")
        elif state == "durable-state":
            (scratch / ".agent-local/plan").mkdir(parents=True)
            (scratch / ".agent-local/plan/user.md").write_text("durable planning state\n")
        elif state == "live-process":
            safety = todo.tidy_safety()
            monkeypatch.setattr(safety, "processes", lambda lsof: {7: safety.Process(7, 1, "builder", str(scratch))})
        else:
            # Another writer edits the ticket under land: before cleanup reads it where the failed log is
            # already recorded, or before it reads it again where the Report already names the archive.
            ticket.write_text(ticket.read_text() + "\nedited\n")
        kept.update(snapshot(root))

    # A first call that loses a write changes nothing Git answers, so the second call's reads are answered
    # from the first's.
    with remembered({}) if lost else contextlib.nullcontext():
        if lost:
            with landing_writes(root, lambda write: None, lost=[lost]):
                assert refused(command) == f"the {lost} write is lost"
        if moment is None:
            appear()
        with just_before(moment, appear) if moment else contextlib.nullcontext():
            assert refused(command) == reason.format(scratch=scratch)
    # Nothing was written, and nothing removed, once the state was there.
    assert kept and snapshot(root) == kept


def test_record_is_idempotent_and_starts_no_git_write(drive, world_at, monkeypatch):
    # red-first: exempt preservation; record is unchanged; merges the two record tests
    root, dag = world_at("built")
    tickets, second = root / hand_built.TICKETS, hand_built.worker_path(root, "B")
    # Ticket B is built beside A, as one commit and its report: both builders return in one message.
    hand_built.dispatch(root, "B", tip=drive.ids["tip"])
    dispatched = (tickets / "b.md").read_text()
    setup_git(root / "repo", "worktree", "add", "-qb", "feature-b", str(second), "feature")
    (second / "b.py").write_text("value = 2\n")
    setup_git(second, "add", "b.py")
    setup_git(second, "commit", "-qm", "feat: add another value")
    (second / ".agent-local/reviews").mkdir(parents=True)
    (second / ".agent-local/reviews/B-report.md").write_bytes(REPORT)
    shas = {"A": drive.ids["sha"], "B": setup_git(second, "rev-parse", "HEAD").strip()}
    lines = [f"RESULT: {name} COMPLETE {sha}" for name, sha in shas.items()]
    calls = recorded(monkeypatch)
    # Every worker the message names is inspected before a ticket is written. B's worker holds a file its
    # builder did not commit: neither result is recorded, and each builder gets the BUILD line to record instead.
    (second / "untracked").write_text("builder still running")
    before, dirty = snapshot(root), f"Worktree is not clean: {second}"
    assert refused(["record", str(dag), *lines]) == (
        f"B: {dirty}\nRESULT: B BUILD {dirty}\nRESULT: A BUILD B: {dirty}; RESULT: B BUILD {dirty}")
    assert snapshot(root) == before
    (second / "untracked").unlink()
    assert said(["record", str(dag), *lines]) == "".join(f"{line}: recorded\n" for line in lines)
    for name, sha in shas.items():
        worker, returned = hand_built.worker_path(root, name), fields(tickets / f"{name.lower()}.md")
        assert returned["Builder-Result"].startswith(f"COMPLETE {sha} (") and returned["Stage"] == "BUILD"
        assert (returned["Report"], returned["Worktree"]) == (
            str(worker / f".agent-local/reviews/{name}-report.md"), str(worker))
    before = snapshot(root)
    # Without lines on the command line, the message is read from standard input.
    monkeypatch.setattr(sys, "stdin", io.StringIO(lines[0]))
    assert "unchanged" in said(["record", str(dag)]) and snapshot(root) == before
    assert calls and git_writes(calls) == []
    # A message without a result line cannot say which builder sent it. B's ticket is put back as its dispatch
    # wrote it: A's builder has returned and B's has not, so a BUILD line recorded for both would mark a live
    # builder as returned.
    (tickets / "b.md").write_text(dispatched)
    before, lost = snapshot(root), root / "lost.md"
    # This refusal and the two after it are of the message alone: Git is read once for the three.
    with remembered({}):
        reason = refused(["record", str(dag), "no builder result"])
        # A message comes from a file or from the arguments, not both, and a file that cannot be read is refused.
        assert refused(["record", str(dag), "--file", str(tickets / "b.md"), lines[0]]) == (
            "pass the message as --file or as arguments, not both")
        assert refused(["record", str(dag), "--file", str(lost)]) == (
            f"cannot read {lost}: [Errno 2] No such file or directory: '{lost}'")
    assert "RESULT: A BUILD no recognized" in reason and "RESULT: B BUILD no recognized" in reason
    assert "record only the line for the builder that sent this message" in reason and snapshot(root) == before


def tracked(monkeypatch, primary=None):
    """Give the world a beads tracker in memory, in place of the `bd` of its primary checkout."""
    bd = fake_beads.FakeBeads(datetime(2030, 1, 1, tzinfo=UTC))

    def tracker(project):
        assert primary in (None, project)
        return bd

    monkeypatch.setattr(sync, "tracker", tracker)
    return bd


def board(bd):
    return {bead["id"]: bead for bead in map(json.loads, bd.export().splitlines())}


def test_a_drive_keeps_its_beads_in_step_from_dispatch_to_landing(world_at, monkeypatch, capsys):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    bd = tracked(monkeypatch, root / "repo")
    worker, ticket = hand_built.worker_path(root), root / hand_built.TICKETS / "a.md"
    said(["dispatch", str(dag), "A"])
    bead = fields(ticket)["Bead"]
    (epic,) = [item for item in board(bd).values() if item["issue_type"] == "epic"]
    assert (epic["spec_id"], epic["title"]) == (".agent-local/plan/example/task-sequence.md", "example")
    assert board(bd)[bead]["dependencies"][0]["depends_on_id"] == epic["id"]
    assert (board(bd)[bead]["spec_id"], board(bd)[bead]["title"]) == (".agent-local/tickets/a.md", "A: A")

    def held():
        return board(bd)[bead]["status"] == "in_progress" and bool(board(bd)[bead].get("assignee"))

    assert held()
    # Built, recorded and reviewed: the bead stays as dispatch left it.
    (worker / "a.py").write_text("value = 1\n")
    setup_git(worker, "add", "a.py")
    setup_git(worker, "commit", "-qm", hand_built.MESSAGE.strip())
    (worker / ".agent-local/reviews").mkdir(parents=True)
    (worker / ".agent-local/reviews/A-report.md").write_bytes(REPORT)
    said(["record", str(dag), f"RESULT: A COMPLETE {setup_git(worker, 'rev-parse', 'HEAD').strip()}"])
    said(["record", str(dag), review(("A", "VERIFIED"))])
    said(["status", str(dag)])
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2030-01-01T00:00:00+00:00")
    said(["land", str(dag), "A"])
    candidate, tree = setup_git(f"{worker}-land", "rev-parse", "HEAD", "HEAD^{tree}").split()
    assert held()
    assert said(["land", str(dag), "A", "--log", str(run_log(dag, tree))]) == f"A: COMPLETE; {candidate} on feature\n"
    closed = board(bd)[bead]
    assert (closed["status"], closed["close_reason"]) == ("closed", f"landed {candidate} on feature")
    assert fields(ticket)["Bead"] == bead and len(board(bd)) == 3  # epic, A's bead, B's undispatched one
    # A close the tracker does not hold (bd refused it, or it was taken back) is made up by the next status.
    assert bd(["reopen", bead])[0] and board(bd)[bead]["status"] == "open"
    said(["status", str(dag)])
    assert (board(bd)[bead]["status"], board(bd)[bead]["close_reason"]) == ("closed", f"landed {candidate} on feature")
    assert capsys.readouterr().err == ""


def test_reap_ends_what_runs_in_a_returned_tickets_worktrees_and_nothing_else(world_at, monkeypatch):
    root, dag = world_at("picked")
    monkeypatch.chdir(root)
    worker, safety = hand_built.worker_path(root), todo.tidy_safety()
    ended: list[int] = []
    listed = {7: safety.Process(7, 1, "node", f"{worker}/src"), 8: safety.Process(8, 1, "esbuild", f"{worker}-land"),
              9: safety.Process(9, 1, "zsh", str(root / "feature"))}
    monkeypatch.setattr(safety, "processes", lambda lsof: listed)
    monkeypatch.setattr(todo, "end_process", ended.append)
    before = snapshot(root)
    assert said(["reap", str(dag), "A"]) == (
        f"ended node (pid 7) in {worker}/src\nended esbuild (pid 8) in {worker}-land\n")
    assert ended == [7, 8] and snapshot(root) == before
    # A ticket whose builder may still be at work in its worktree is refused, and nothing is ended.
    shutil.rmtree(root)
    root, dag = world_at("dispatched")
    monkeypatch.chdir(root)
    assert refused(["reap", str(dag), "A"]) == "A: the builder has not returned; reap would end it"
    assert refused(["reap", str(dag), "B"]) == "B: no recorded Worktree; reap ends processes only in a dispatched ticket's worktrees"
    assert ended == [7, 8]


LAND_SH = Path(__file__).resolve().parent / "land.sh"


def land_sh(root, *args):
    """land.sh run for real in a world, with a `bd` that is not the installed one: (exit status, stdout, stderr)."""
    (root / "bin").mkdir(exist_ok=True)
    (root / "bin/bd").write_text("#!/bin/sh\nexit 1\n")
    (root / "bin/bd").chmod(0o755)
    env = {**os.environ, "PATH": f"{root}/bin{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run([str(LAND_SH), *map(str, args)], cwd=root, env=env, capture_output=True, text=True, timeout=120)
    return done.returncode, done.stdout, done.stderr


def test_land_sh_lands_a_verified_ticket_in_one_command_and_again_changes_nothing(world_at, monkeypatch):
    root, dag = world_at("verified")
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2030-01-01T00:00:00+00:00")
    worker, ran = hand_built.worker_path(root), root / "ran here"
    # The check is an argv: its words reach it whole, and it runs inside the scratch.
    check = ["sh", "-c", 'pwd >>"$1"', "check", ran]
    code, out, err = land_sh(root, dag, "A", "--", *check)
    candidate = setup_git(root / "feature", "rev-parse", "HEAD").strip()
    assert (code, out) == (0, f"A: COMPLETE; {candidate} on feature\n"), err
    assert ran.read_text() == f"{worker}-land\n"
    assert fields(root / hand_built.TICKETS / "a.md")["Stage"] == "COMPLETE" and not worker.exists()
    (log,) = (dag.parent / "reports").glob("land-A-*.log")
    assert Path(f"{log}.exit").read_text() == "0\n"
    # Again: the ticket is COMPLETE, and no second check runs.
    assert land_sh(root, dag, "A", "--", *check)[:2] == (0, "A: COMPLETE (unchanged)\n")
    assert ran.read_text() == f"{worker}-land\n"


def test_land_sh_keeps_a_candidate_and_a_finished_check_and_fails_with_a_failed_check(world_at, drive):
    root, dag = world_at("picked")
    feature, ran = setup_git(root / "feature", "rev-parse", "HEAD").strip(), root / "ran"
    check = ["sh", "-c", 'echo run >>"$1"; exit 3', "check", ran]
    code, out, err = land_sh(root, dag, "A", "--", *check)
    assert code == 1 and out.startswith("A: landing failed; retained ") and ran.read_text() == "run\n", err
    assert f"A-1-{drive.ids['candidate']}.log" in out and setup_git(root / "feature", "rev-parse", "HEAD").strip() == feature
    # Again: the ejection stands, and nothing is tested a second time.
    again = land_sh(root, dag, "A", "--", *check)
    assert again[:2] == (1, out) and ran.read_text() == "run\n"


def test_land_sh_recovers_a_check_that_left_no_exit_record(world_at, drive):
    root, dag = world_at("picked")
    reports = dag.parent / "reports"
    abandoned = reports / "land-A-20000101-000000.log"
    abandoned.write_text(f"state={drive.ids['tree']}\n")
    # A reboot can reuse the PID but cannot preserve its original process start time.
    Path(f"{abandoned}.pid").write_text(f"{os.getpid()} 1 land-A before reboot\n")
    ran = root / "ran"
    check = ["sh", "-c", 'echo run >>"$1"', "check", ran]

    code, out, err = land_sh(root, dag, "A", "--", *check)

    assert (code, out) == (0, f"A: COMPLETE; {drive.ids['candidate']} on feature\n"), err
    assert ran.read_text() == "run\n"
    assert abandoned.is_file() and not Path(f"{abandoned}.exit").exists()
    assert land_sh(root, dag, "A", "--", *check)[:2] == (0, "A: COMPLETE (unchanged)\n")
    assert ran.read_text() == "run\n"


def test_land_sh_refuses_with_the_steps_own_message(world_at):
    root, dag = world_at("dispatched")
    before = snapshot(root)
    for args in ([dag, "A"], [dag, "A", "--"], [dag, "A", "true"], [dag, "a b", "--", "true"]):
        code, out, err = land_sh(root, *args)
        assert (code, out, err) == (2, "", "usage: land.sh <dag> <id> -- <check command...>\n"), args
    assert land_sh(root, root / "none.md", "A", "--", "true") == (1, "", f"land.sh: no DAG at {root}/none.md\n")
    # The helper's refusal is the script's: ticket A has no VERIFIED review yet.
    code, out, err = land_sh(root, dag, "A", "--", "touch", root / "ran")
    assert (code, out) == (1, "") and err.startswith("todo: ") and not (root / "ran").exists()
    assert {name: data for name, data in snapshot(root).items() if name != "bin/bd"} == before


def outcome(argv):
    """What todo.main leaves of one call: its exit status, its stdout and its stderr lines."""
    with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
        code = todo.main(argv)
    return code, out.getvalue(), err.getvalue().splitlines()


def failing_bd(how):
    """subprocess.run, with `bd` failing one way: it is not installed, it refuses the call, or it gives no answer."""
    def run(argv, **kwargs):
        if argv[0] != "bd":
            return REAL_RUN(argv, **kwargs)
        if how == "missing":
            raise FileNotFoundError(2, "No such file or directory", "bd")
        if how == "times out":
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])
        if how == "answers in bytes that are no text":
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        return subprocess.CompletedProcess(argv, 1, "", "Error: no beads database found\n")
    return run


@pytest.mark.parametrize("how", ["missing", "refuses", "times out", "answers in bytes that are no text"])
def test_a_tracker_that_fails_changes_no_verbs_result(drive, world_at, monkeypatch, how):
    """Each verb runs twice in the same world, at the same path: with a tracker that works, and through
    todo.py's own runner with a `bd` that fails. The ticket's bead is recorded by hand where the verb is
    not dispatch, so every verb has a step to lose."""
    ticket = hand_built.TICKETS + "/a.md"
    timed = {"Bead", "Dispatched-At", "Completed-At"}

    def drive_with(working):
        seen = {}

        def world(step, bead):
            root, dag = world_at(step)
            monkeypatch.chdir(root)
            if working:
                bd = tracked(monkeypatch, root / "repo")
            else:
                monkeypatch.setattr(sync, "tracker", REAL_TRACKER)
                monkeypatch.setattr(subprocess, "run", failing_bd(how))
            if bead:
                if working:
                    steps = beads_steps
                    made = steps.ticket(bd, steps.epic(bd, ".agent-local/plan/example/task-sequence.md", "example").bead,
                                        ".agent-local/tickets/a.md", "A: A").bead
                    assert made == "t-1.1" and steps.claim(bd, made).happened
                edit(root / ticket, "\nBranch: ", '\nBead: "t-1.1"\nBranch: ')
            return root, str(dag)

        def call(name, root, argv):
            code, out, err = outcome(argv)
            left = {key: item for key, item in fields(root / ticket).items() if key not in timed}
            seen[name] = (code, out, left)
            return err

        warnings = {}
        root, dag = world("new", bead=False)
        warnings["dispatch"] = call("dispatch", root, ["dispatch", dag, "A"])
        warnings["link"] = call("link", root, ["link", dag, "7"])
        shutil.rmtree(root)
        root, dag = world("dispatched", bead=True)
        warnings["status"] = call("status", root, ["status", dag])
        warnings["record"] = call("record", root, ["record", dag, "STAGE A: FAILED the builder halted"])
        shutil.rmtree(root)
        root, dag = world("picked", bead=True)
        log = str(run_log(Path(dag), drive.ids["tree"]))
        warnings["land"] = call("land", root, ["land", dag, "A", "--log", log])
        shutil.rmtree(root)
        monkeypatch.setattr(subprocess, "run", REAL_RUN)
        return seen, warnings

    working, quiet = drive_with(working=True)
    failing, warned = drive_with(working=False)
    assert quiet == dict.fromkeys(quiet, [])
    assert [code for code, _, _ in working.values()] == [0] * 5 and working["land"][2]["Stage"] == "COMPLETE"
    assert failing == working
    reason = {"missing": "bd did not start: [Errno 2] No such file or directory: 'bd'",
              "refuses": "Error: no beads database found", "times out": "bd gave no answer in 15 s",
              "answers in bytes that are no text": "bd's answer was not text"}[how]
    plan = ".agent-local/plan/example/task-sequence.md"
    assert warned == {verb: [f"todo: warning: {who}: bead step '{step}' did not happen: {reason}"]
                      for verb, who, step in (("dispatch", "A", "epic"), ("link", plan, "link"), ("status", plan, "look"),
                                              ("record", "A", "note"), ("land", "A", "close"))}


@pytest.mark.parametrize("verb", ["dispatch", "status", "record", "link"])
def test_a_bead_step_that_raises_changes_no_verbs_result(world_at, monkeypatch, verb):
    """Whatever goes wrong in the bead steps, a fault of their own code included, the verb has done its
    work by then: it prints what it would have and exits as it would have, with one warning line."""
    step = "new" if verb in ("dispatch", "link") else "dispatched"
    argv = {"dispatch": ["dispatch", "A"], "status": ["status"], "link": ["link", "7"],
            "record": ["record", "STAGE A: FAILED the builder halted"]}[verb]

    def run(broken):
        root, dag = world_at(step)
        monkeypatch.chdir(root)
        bd = tracked(monkeypatch, root / "repo")
        if step == "dispatched":
            edit(root / (hand_built.TICKETS + "/a.md"), "\nBranch: ", '\nBead: "t-1.1"\nBranch: ')
        if broken:
            def tracker(project):
                raise RuntimeError("a fault in the bead code")
            monkeypatch.setattr(sync, "tracker", tracker)
        code, out, err = outcome([argv[0], str(dag), *argv[1:]])
        shutil.rmtree(root)
        del bd
        return code, out, err

    code, out, quiet = run(broken=False)
    assert code == 0
    again, same, warned = run(broken=True)
    assert (again, same) == (code, out)
    [line] = [w for w in warned if w not in quiet]
    assert line.startswith("todo: warning: ") and line.endswith("RuntimeError: a fault in the bead code")


def test_link_puts_the_pull_request_on_the_plans_epic(world_at, monkeypatch, capsys):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    bd = tracked(monkeypatch, root / "repo")
    said(["dispatch", str(dag), "A"])
    assert said(["link", str(dag), "7"]) == ""
    (epic,) = [item for item in board(bd).values() if item["issue_type"] == "epic"]
    assert epic["external_ref"] == "gh-7" and len(board(bd)) == 3  # epic, A's bead, B's undispatched one
    head = setup_git(root / "feature", "rev-parse", "HEAD").strip()
    assert epic["metadata"]["todo_pr_head"].startswith(f"gh-7:{head}:")
    assert all("external_ref" not in item for item in board(bd).values() if item["id"] != epic["id"])
    assert capsys.readouterr().err == ""


def test_link_refuses_a_bad_number_and_makes_no_epic_of_its_own(world_at, monkeypatch, capsys):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    bd = tracked(monkeypatch, root / "repo")
    for number in ("0", "seven", "7.5", "07"):
        assert refused(["link", str(dag), number]) == f"link: the pull request must be a positive number: {number}"
    # No ticket of the plan was dispatched, so it has no epic, and link is not what makes one.
    assert said(["link", str(dag), "7"]) == ""
    assert capsys.readouterr().err == (
        "todo: warning: .agent-local/plan/example/task-sequence.md: bead step 'link' did not happen: "
        "the plan has no epic; dispatching a ticket makes it\n")
    assert board(bd) == {}


def test_dispatch_refuses_a_bare_primary_naming_the_fix(world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    setup_git(root / "repo", "config", "core.bare", "true")
    reason = refused(["dispatch", str(dag), "A"])
    assert "bare" in reason and "config core.bare false" in reason
    assert not hand_built.worker_path(root).exists()


def test_dispatch_check_validates_without_dispatching(world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    assert said(["dispatch", str(dag), "A", "--check"]) == "A: OK"
    assert not hand_built.worker_path(root).exists()
    assert "Stage: NEW" in (root / hand_built.TICKETS / "a.md").read_text()


def test_dispatch_on_a_detached_feature_names_the_checkout_fix(world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    setup_git(root / "feature", "checkout", "-q", "--detach", "HEAD")
    reason = refused(["dispatch", str(dag), "A"])
    assert "detached HEAD" in reason and "checkout feature" in reason


def test_status_warns_when_the_feature_branch_diverged_from_its_remote(world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    primary = root / "repo"
    tree = setup_git(primary, "rev-parse", "HEAD^{tree}").strip()
    orphan = setup_git(primary, "commit-tree", tree, input="elsewhere\n").strip()
    setup_git(primary, "update-ref", "refs/remotes/origin/feature", orphan)
    assert "diverged" in said(["status", str(dag)])


def test_status_warns_when_the_feature_branch_is_behind_its_remote(world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    primary = root / "repo"
    tip = setup_git(root / "feature", "rev-parse", "HEAD").strip()
    tree = setup_git(primary, "rev-parse", "HEAD^{tree}").strip()
    descendant = setup_git(primary, "commit-tree", tree, "-p", tip, input="remote ahead\n").strip()
    setup_git(primary, "update-ref", "refs/remotes/origin/feature", descendant)
    assert "behind its remote" in said(["status", str(dag)])


def test_status_is_silent_when_the_feature_branch_is_ahead_of_its_remote(world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    primary = root / "repo"
    tip = setup_git(root / "feature", "rev-parse", "HEAD").strip()
    setup_git(root / "feature", "commit", "--allow-empty", "-qm", "local ahead")
    setup_git(primary, "update-ref", "refs/remotes/origin/feature", tip)
    out = said(["status", str(dag)])
    assert "behind its remote" not in out and "diverged from its remote" not in out


def test_status_warns_when_the_diverged_remote_ref_is_only_packed(world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    primary = root / "repo"
    tree = setup_git(primary, "rev-parse", "HEAD^{tree}").strip()
    orphan = setup_git(primary, "commit-tree", tree, input="elsewhere\n").strip()
    setup_git(primary, "update-ref", "refs/remotes/origin/feature", orphan)
    setup_git(primary, "pack-refs", "--all")
    assert not (primary / ".git/refs/remotes/origin/feature").exists()
    assert "diverged" in said(["status", str(dag)])


def test_status_warns_of_no_divergence_when_a_detached_feature_differs_but_its_branch_matches_its_remote(
        world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    primary = root / "repo"
    branch_tip = setup_git(root / "feature", "rev-parse", "HEAD").strip()
    tree = setup_git(primary, "rev-parse", "HEAD^{tree}").strip()
    orphan = setup_git(primary, "commit-tree", tree, input="older elsewhere\n").strip()
    setup_git(primary, "update-ref", "refs/remotes/origin/feature", branch_tip)
    setup_git(root / "feature", "checkout", "-q", "--detach", orphan)
    out = said(["status", str(dag)])
    assert "detached HEAD" in out
    assert "diverged from its remote" not in out and "behind its remote" not in out


def test_dispatch_names_the_holding_worktree_when_a_detached_features_branch_is_checked_out_there(
        world_at, monkeypatch):
    root, dag = world_at("new")
    monkeypatch.chdir(root)
    setup_git(root / "feature", "checkout", "-q", "--detach", "HEAD")
    setup_git(root / "other", "checkout", "-q", "feature")
    reason = refused(["dispatch", str(dag), "A"])
    assert f"free feature at {root / 'other'}" in reason
    assert f"fix: git -C {root / 'feature'} checkout feature" not in reason
