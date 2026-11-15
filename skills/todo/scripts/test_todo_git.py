"""todo.py against real Git: the contract the rule tests rest on.

The rules run on records built by hand (hand_built.py and the test_todo_*.py files beside this one).
What only a repository shows is here: the observers return those records, each Git command todo.py
writes with does what the rules assume, an act looks again before it writes, and main refuses one way.
One repository is built per session and ticket A is driven through it once per module (`drive`); each
test works in a copy of the world after the step it needs, so little starts beyond todo.py's own commands.
"""

import contextlib
import importlib
import io
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")

# One slow unit: each test works in a copy of the repository the module drives once, which takes over a
# second to build, so --fast leaves the whole file out.
pytestmark = pytest.mark.slow

REPORT, LATER = hand_built.REPORT, hand_built.LATER
# The Git commands todo.py reads with; any other may change the repository.
READS = {"rev-parse", "rev-list", "log", "status", "symbolic-ref", "check-ignore", "diff", "merge-base", "patch-id"}
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}\+00:00")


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


def enter_world(env, monkeypatch):
    """The process state a test world needs: no caller git config, the built env, and no lsof over the
    whole machine (1.5 s a call, three a landing)."""
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    for key, item in env.items():
        monkeypatch.setenv(key, item)
    monkeypatch.setattr(todo, "lsof_output", lambda: "")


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


def snapshot(root):
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def fields(ticket):
    return todo.parse_ticket(ticket.read_text())


def edit(path, old, new):
    """Replace text that must be there, so a changed fixture cannot turn a case into a no-op."""
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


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

    monkeypatch.setattr(todo, "run", recording)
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
        patch.setattr(todo, "process_run", asked)
        yield


def observed(dag, log=None, answers=None, landing=False):
    """What the observers return for ticket A now, by the record's name: the feature, the facts a write
    verb gathers (put together as gather and gather_write do, with the feature record kept), the worker
    as read and as judged, the ticket's fields, and for a landing its record and the step that names."""
    with remembered({} if answers is None else answers):
        header, entries = todo.parse_dag(todo.read(dag))
        worktrees, feature = todo.observe_drive(dag, header)
        facts = todo.drive_facts(dag, header, entries, worktrees, feature)
        todo.gather_write(facts, ["A"])
        ticket, worker = facts.tickets[0], facts.workers["A"]
        records = {"feature": feature, "worktrees": facts.worktrees, "worker read": facts.workers_seen["A"],
                   "worker": worker, "ticket": ticket.fields, "write errors": facts.write_errors,
                   "paths": facts.paths, "covering gaps": facts.covering_gaps}
        if landing:
            seen = todo.observe_landing(facts, ticket, worker, None, log)
            records["step"] = str(todo.landing_step(facts, ticket, worker, seen, log))
            if seen.reviewed_diff:
                # The stand-in for the patch is one text; the real one is whatever Git prints for a.py,
                # the same bytes for the reviewed commit and for its pick.
                assert seen.reviewed_diff == seen.candidate_diff
                seen = replace(seen, reviewed_diff=hand_built.DIFF, candidate_diff=hand_built.DIFF)
            records["landing"] = seen
    return records


def plain(records, root, ids):
    """Records as text that two worlds can be compared in: ROOT for the world's root (casefolded too, as
    the declared paths are), the hand_built stand-in for each real commit in ids (TIP for "tip", and so
    on), and hand_built.NOW for a time."""
    text = {}
    for name, record in records.items():
        rooted = repr(record).replace(str(root), "ROOT").replace(str(root).casefold(), "ROOT")
        text[name] = STAMP.sub(hand_built.NOW, rooted)
        for commit, real in ids.items():
            text[name] = text[name].replace(real, getattr(hand_built, commit.upper()))
    return text


def by_hand(moment, root, step=None, **differs):
    """The records observed() returns, as hand_built.py has them for a moment of ticket A's drive, in an
    example drive it writes under root. step is the landing step the caller expects there."""
    if moment in hand_built.LANDING_STATES:
        state = hand_built.landing_state(moment, root, **differs)
        facts, landing = state.facts, {"step": step, "landing": state.seen}
    else:
        facts, landing = hand_built.drive_state(moment, root), {}
    feature = hand_built.feature_state("healthy", root, feature_tip=facts.feature_tip).seen
    return plain({"feature": feature, "worktrees": facts.worktrees, "worker read": facts.workers_seen["A"],
                  "worker": facts.workers["A"], "ticket": facts.tickets[0].fields,
                  "write errors": facts.write_errors, "paths": facts.paths,
                  "covering gaps": facts.covering_gaps, **landing}, root, {})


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
        for boundary in ("process_run", "atomic_write"):
            patch.setattr(todo, boundary, watched(boundary, getattr(todo, boundary)))
        yield


class Watch:
    """The observers' records of one world, kept as they are read: by the hand_built moment's name, what
    they returned for ticket A there. ids holds the world's real commits, by hand_built's name for each."""

    def __init__(self, root, ids):
        self.root, self.dag, self.ids = root, root / hand_built.DAG, ids
        self.records: dict[str, dict[str, Any]] = {}
        self.answers: dict[Any, Any] = {}

    def look(self, moment, log=None, written=True):
        """Keep what the observers return now. A landing moment is observed as hand_built.py has it: with
        the log named only where its --log is. written says the repository may have changed since the
        last look. A write to a file under .agent-local changes nothing Git answers, so after one alone
        the observers' Git reads are answered from that look, and Git is asked only what it was not."""
        if written:
            self.answers.clear()
        state = hand_built.LANDING_STATES.get(moment)
        named = log if state is not None and {**hand_built.UNLANDED, **state}["supplied"] else None
        before = snapshot(self.root)
        self.records[moment] = observed(self.dag, named, self.answers, landing=state is not None)
        # The observers only read, also in the middle of a land call.
        assert snapshot(self.root) == before, moment

    @contextlib.contextmanager
    def landing(self, moments, log=None, lost=()):
        """Inside, look right after each write of the landing that moments names, at the moment that
        write leaves, and let the land call that made it go on. lost is landing_writes()'s."""
        def after(write):
            if write in LANDING_COMMANDS:
                self.answers.clear()
            if write in moments:
                self.look(moments[write], log, written=False)

        with landing_writes(self.root, after, lost):
            yield

    def plain(self):
        return {moment: plain(records, self.root, self.ids) for moment, records in self.records.items()}


@dataclass
class Drive:
    """One real drive of ticket A as far as its first land call: what the tests read of it."""
    root: Path  # where it ran; the paths in printed and ran are under it
    after: Path  # a copy of the world after each step, by the step's name
    env: dict[str, str]
    ids: dict[str, str] = field(default_factory=dict)  # the real commits and trees, by hand_built's name for each
    printed: dict[str, str] = field(default_factory=dict)  # what dispatch, brief, record and land printed
    briefs: dict[str, str] = field(default_factory=dict)  # the brief files --out wrote, by name
    ran: dict[str, list[Any]] = field(default_factory=dict)  # the Git commands dispatch and land ran
    seen: dict[str, dict[str, str]] = field(default_factory=dict)  # Watch.plain() of each moment so far


@pytest.fixture(scope="module")
def drive(built, tmp_path_factory):
    """Ticket A driven for real, once, as far as its first land call: dispatched, built as one commit,
    recorded, VERIFIED, and picked onto the feature tip. Each brief goes to a file (--out), and each
    agent's final message is recorded from the file its brief names (record --file). The other tests
    start from a copy of the world after the step they need; the full-drive test checks what this half
    printed, ran and left."""
    source, env = built
    base = tmp_path_factory.mktemp("drive").resolve()
    root = base / "world"
    drive = Drive(root, base / "after", env)
    worker, dag = hand_built.worker_path(root), root / hand_built.DAG
    reviews, out = worker / ".agent-local/reviews", ["--out", str(base / "briefs")]
    with pytest.MonkeyPatch.context() as patch:
        enter_world(env, patch)
        relocate(source, root)
        hand_built.drive_files(root)
        hand_built.prepare_dispatch(root)
        patch.chdir(root)
        drive.ids["tip"], drive.ids["tip_tree"] = setup_git(root / "repo", "rev-parse", "HEAD", "HEAD^{tree}").split()
        relocate(root, drive.after / "new")
        watch, calls = Watch(root, drive.ids), recorded(patch)
        drive.printed["dispatch"] = said(["dispatch", str(dag), "A", *out])
        drive.ran["dispatch"] = list(calls)
        watch.look("dispatched")
        relocate(root, drive.after / "dispatched")
        (worker / "a.py").write_text("value = 1\n")
        setup_git(worker, "add", "a.py")
        setup_git(worker, "commit", "-qm", hand_built.MESSAGE.strip())
        reviews.mkdir(parents=True)
        (reviews / "A-report.md").write_bytes(REPORT)
        drive.ids["sha"] = setup_git(worker, "rev-parse", "HEAD").strip()
        watch.look("built")
        relocate(root, drive.after / "built")
        (reviews / "A-1-result.md").write_text(f"Built it.\nRESULT: A COMPLETE {drive.ids['sha']}\n")
        drive.printed["record"] = said(["record", str(dag), "--file", str(reviews / "A-1-result.md")])
        watch.look("recorded", written=False)
        drive.printed["brief"] = said(["brief", str(dag), "review", "A", *out])
        verdict = dag.parent / "reports/review-A-1-result.md"
        verdict.parent.mkdir()
        verdict.write_text(review(("A", "VERIFIED")))
        said(["record", str(dag), "--file", str(verdict)])
        watch.look("verified", written=False)
        relocate(root, drive.after / "verified")
        # A pick made in the builder commit's own second would get that commit's id.
        patch.setenv("GIT_COMMITTER_DATE", "2030-01-01T00:00:00+00:00")
        del calls[:]
        with watch.landing({"scratch-add": "scratch-added", "pick": "picked"}):
            drive.printed["land"] = said(["land", str(dag), "A"])
        drive.ran["land"] = list(calls)
        drive.ids["candidate"], drive.ids["tree"] = setup_git(f"{worker}-land", "rev-parse", "HEAD", "HEAD^{tree}").split()
        relocate(root, drive.after / "picked")
        drive.seen = watch.plain()
        drive.briefs = {path.name: path.read_text() for path in (base / "briefs").iterdir()}
    return drive


@pytest.fixture
def world_at(drive, tmp_path, monkeypatch):
    """A private copy of the real drive as it stood after a step ("new": before the dispatch), as its
    root and its DAG."""
    def copy(step):
        root = tmp_path.resolve() / "world"
        enter_world(drive.env, monkeypatch)
        relocate(drive.after / step, root)
        return root, root / hand_built.DAG

    return copy


# Each moment of ticket A's drive to COMPLETE, in order, by its hand_built name; from VERIFIED on, with
# the landing step due there.
PASSING = {
    "dispatched": None, "built": None, "recorded": None,
    "verified": "create the scratch",
    "scratch-added": "pick",
    "picked": "ask for the test run",
    "log-supplied": "archive the evidence",
    "log-copied": "archive the evidence",
    "evidence-archived": "promote",
    "promoted": "record Landed",
    "promoted-then-advanced": "record Landed",
    "landed": "archive the report",
    "report-copied": "archive the report",
    "report-archived": "remove the scratch",
    "scratch-removed": "remove the worker",
    "worker-removed": "delete the branch",
    "branch-deleted": "complete",
    "completed": "complete",
}
# The moment each write of the landing leaves, once the candidate's test run has passed.
AFTER = {"log-copy": "log-copied", "exit-copy": "evidence-archived", "promotion": "promoted", "Landed": "landed",
         "report-copy": "report-copied", "Report": "report-archived", "scratch-remove": "scratch-removed",
         "worker-remove": "worker-removed", "branch-delete": "branch-deleted", "COMPLETE": "completed"}
# The same for a test run that failed: the moments, then the writes that leave them.
FAILING = {
    "failing-log-supplied": "archive the evidence",
    "failing-evidence-archived": "record the failed log",
    "failure-recorded": "archive the report",
    "failure-report-archived": "remove the scratch",
    "ejected": "keep the ejected worker",
}
AFTER_FAILING = {"exit-copy": "failing-evidence-archived", "Landing-Log": "failure-recorded",
                 "Report": "failure-report-archived", "scratch-remove": "ejected"}


def test_a_full_drive_leaves_the_records_the_rule_tests_build_by_hand(drive, world_at, tmp_path, monkeypatch):
    tip, sha, candidate, tree = (drive.ids[name] for name in ("tip", "sha", "candidate", "tree"))
    # The first half ran once for this file. Dispatch cut the worker from the feature tip with one Git
    # write and left the ticket's body alone.
    primary, worker = drive.root / "repo", hand_built.worker_path(drive.root)
    plan, briefs = (drive.root / hand_built.DAG).parent, drive.root.parent / "briefs"
    assert git_writes(drive.ran["dispatch"]) == [(primary, ("worktree", "add", "-b", "feature-a", str(worker), tip))]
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
    assert git_writes(drive.ran["land"]) == [
        (primary, ("worktree", "add", "--detach", f"{worker}-land", tip)), (Path(f"{worker}-land"), ("cherry-pick", sha))]
    assert drive.printed["land"] == (
        f"Scratch: {worker}-land\nRun external wave-covering tests through longrun.sh with --dir "
        f"{plan}/reports.\nNext: python3 {Path(str(todo.__file__)).resolve()} "
        f"land {drive.root / hand_built.DAG} A --log <log>\n")
    assert candidate != sha and (drive.after / "picked/repo/.worktrees/example-a-land/a.py").read_text() == "value = 1\n"

    # The second half, here: the test run passed, and its log is given to land.
    root, dag = world_at("picked")
    monkeypatch.chdir(root)
    primary, feature, worker = root / "repo", root / "feature", hand_built.worker_path(root)
    watch, log = Watch(root, dict(drive.ids)), run_log(dag, tree)
    watch.look("log-supplied", log)
    calls, command = recorded(monkeypatch), ["land", str(dag), "A", "--log", str(log)]
    # The write of Landed is lost once the feature is fast-forwarded: main reports it as any refusal.
    with watch.landing(AFTER, log, lost=["Landed"]):
        assert refused(command) == "the Landed write is lost"
    # The feature holds the candidate, one commit past origin's default branch, and nothing was written to
    # the repository since the look at "promoted": what gather reads is answered from that look, so status
    # starts only its own command. The drive's baseline log names no tree at all, and status says so.
    baseline, left = dag.parent / "base.log", drive.ids["tip_tree"]
    with remembered(watch.answers):
        assert ("WARNING: Baseline-Log is stale: its first line is 'state=base', the tree of neither the feature "
                f"tip (state={tree}) nor an earlier commit the branch holds; ") in said(["status", str(dag)])
        # What status reads of the log, for each first line it may have: asked, Git lists the candidate's tree
        # and the tree of the commit where the feature left the default branch.
        facts = todo.gather(dag)
        for state, (line, _) in hand_built.baseline_states(tree, left).items():
            baseline.unlink(missing_ok=True)
            if line is not None:
                baseline.write_text(f"{line}\nsuite output\n")
            assert todo.observe_baseline(facts) == hand_built.baseline_seen(state, tree=tree, left=left), state
    baseline.write_text("state=base\n")
    # The feature moved to the tested candidate, and then other work landed on top of it.
    setup_git(feature, "commit", "--allow-empty", "-qm", "later feature work")
    watch.ids["later"], under = setup_git(feature, "rev-parse", "HEAD", "HEAD~1").split()
    assert under == candidate and log.read_text().startswith(f"state={tree}\n")
    watch.look("promoted-then-advanced")
    # The same command again finishes the landing, though the feature moved on.
    with watch.landing(AFTER, log):
        assert said(command) == f"A: COMPLETE; {candidate} on feature\n"

    seen = {**drive.seen, **watch.plain()}
    assert list(seen) == list(PASSING)
    moved = list(PASSING).index("promoted-then-advanced")
    for number, (moment, step) in enumerate(PASSING.items()):
        differs = {"feature": LATER} if number >= moved else {}
        assert seen[moment] == by_hand(moment, tmp_path / f"by-hand-{number}", step, **differs), moment
    # One fast-forward, to the candidate, and each removal once, over both calls.
    assert git_writes(calls) == [
        (feature, ("merge", "--ff-only", candidate)), (primary, ("worktree", "remove", f"{worker}-land")),
        (primary, ("worktree", "remove", str(worker))), (primary, ("branch", "-D", "feature-a"))]
    landed = fields(root / hand_built.TICKETS / "a.md")
    assert landed["Stage"] == "COMPLETE" and landed["Landed"] == f"{candidate} on feature" and "Landing-Log" not in landed
    assert Path(landed["Report"]).read_bytes() == REPORT
    assert (dag.parent / f"reports/A-1-{candidate}.log.exit").read_text() == "0\n"
    assert not worker.exists() and not Path(f"{worker}-land").exists()
    # Landing a COMPLETE ticket again changes nothing.
    before = snapshot(root)
    assert said(["land", str(dag), "A"]) == "A: COMPLETE (unchanged)\n" and snapshot(root) == before


def drive_and_worker(dag):
    """What observe_drive and observe_worker return for ticket A, and the worker judged from it: Git's
    worktree records, the feature record, the worker as read and the worker as judged."""
    header, entries = todo.parse_dag(todo.read(dag))
    worktrees, feature = todo.observe_drive(dag, header)
    facts = todo.drive_facts(dag, header, entries, worktrees, feature)
    seen = todo.observe_worker(facts, facts.tickets[0])
    return worktrees, feature, seen, todo.judge_worker(facts, facts.tickets[0], seen)


def by_hand_drive_and_worker(root, feature, worker, tip, tree, feature_tip="", **worker_facts):
    """The same four as hand_built.py has them for a feature state and a worker state of the drive under
    root. tree is the feature tip's tree."""
    state = hand_built.worker_state(worker, root, tip=tip, **worker_facts)
    facts = hand_built.write_facts(root, ["A"], {"A": state}, feature=feature, tip=tip, feature_tip=feature_tip)
    return (facts.worktrees, hand_built.feature_state(feature, root, tip, feature_tip, tree).seen,
            facts.workers_seen["A"], facts.workers["A"])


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
FEATURE_PROBES = [("symbolic-ref", "--quiet", "--short", "HEAD"), ("rev-parse", "--verify", "HEAD"),
                  ("rev-parse", "HEAD^{tree}"), ("status", "--porcelain=v1", "--untracked-files=all")]


@pytest.mark.parametrize("state", [*OFF_PATH, "unwritable", "ejected"])
def test_observed_records_off_the_passing_path_match_the_hand_built_ones(drive, world_at, tmp_path, monkeypatch, state):
    assert {row[0] for row in OFF_PATH.values()} == set(hand_built.FEATURE_STATES)
    assert {row[1] for row in OFF_PATH.values()} | ELSEWHERE == set(hand_built.WORKER_STATES)
    if state == "unwritable":
        root, dag = world_at("new")
        return drive_wide_records_match(root, todo.gather(dag), monkeypatch)
    if state == "ejected":
        root, dag = world_at("picked")
        return a_failed_landing_and_its_rebase_match(drive, root, dag, tmp_path, monkeypatch)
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
    assert drive_and_worker(dag) == by_hand_drive_and_worker(
        root, named, worker_state, tip, drive.ids["tip_tree"], **commits)
    assert snapshot(root) == before
    # Nothing runs inside a feature path that is not a registered directory.
    named_path = Path(expected.header["Feature-Worktree"])
    assert calls[:2] == [(dag.parent, ("worktree", "list", "--porcelain", "-z")),
                         (primary, ("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"))]
    assert [args for cwd, args in calls if cwd == named_path and args in FEATURE_PROBES] == (
        FEATURE_PROBES if expected.seen.tip else [])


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


def a_failed_landing_and_its_rebase_match(drive, root, dag, tmp_path, monkeypatch):
    """The candidate's test run failed: the records at each moment of the landing that ejects the ticket,
    then the worker's once the agent has rebased it onto a feature that moved on."""
    primary, feature, worker = root / "repo", root / "feature", hand_built.worker_path(root)
    tip, sha, candidate, tree = (drive.ids[name] for name in ("tip", "sha", "candidate", "tree"))
    empty = drive.ids["tip_tree"]
    monkeypatch.chdir(root)
    watch, log = Watch(root, dict(drive.ids)), run_log(dag, tree, code=1)
    watch.look("failing-log-supplied", log)
    calls = recorded(monkeypatch)
    with watch.landing(AFTER_FAILING, log):
        assert said(["land", str(dag), "A", "--log", str(log)]) == (
            f"A: landing failed; retained {dag.parent}/reports/A-1-{candidate}.log; after-wave rebase then dispatch --gone\n")
    seen = watch.plain()
    assert list(seen) == list(FAILING)
    for number, (moment, step) in enumerate(FAILING.items()):
        assert seen[moment] == by_hand(moment, tmp_path / f"by-hand-{number}", step), moment
    # Only the scratch went: the feature was never moved, and the worker waits for its redispatch.
    assert git_writes(calls) == [(primary, ("worktree", "remove", f"{worker}-land"))] and worker.exists()
    # Another ticket lands and the agent rebases the worker onto the new feature tip. A branch that left
    # Base after a failed landing is asked which patch it carries: the same one, by its patch id.
    setup_git(feature, "commit", "--allow-empty", "-qm", "another ticket landed")
    setup_git(worker, "rebase", "-q", "feature")
    moved, rebased = setup_git(worker, "rev-parse", "feature", "HEAD").split()
    commits = {"sha": sha, "moved": moved, "rebased": rebased, "patch": patch_id(primary, tip, sha),
               "current_report": REPORT, "archived_report": REPORT, "landing_exit": "1\n"}
    # The commit that landed is empty, so the feature keeps its tree. The rebased commit carries the reviewed
    # patch and counts as the one commit: its message, kept by the rebase, is read.
    assert drive_and_worker(dag) == by_hand_drive_and_worker(root, "healthy", "rebased", tip, empty, moved, **commits)
    # The agent changes the commit on the way: another patch id.
    (worker / "a.py").write_text("another change\n")
    setup_git(worker, "commit", "-qa", "--amend", "--no-edit")
    commits["rebased"] = setup_git(worker, "rev-parse", "HEAD").strip()
    commits["changed"] = patch_id(primary, moved, commits["rebased"])
    assert drive_and_worker(dag) == by_hand_drive_and_worker(
        root, "healthy", "rebased-changed", tip, empty, moved, **commits)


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
    commits = {"tip": tip, "sha": sha, "moved": moved, "rebased": rebased, "current_report": REPORT}
    facts = todo.gather(dag)
    unasked = todo.observe_worker(facts, facts.tickets[0])
    assert unasked == hand_built.worker_state("rebased-unasked", root, **commits).seen
    # The message is not read with the patch ids: only a branch judged to be one commit has its message read.
    assert todo.observe_rebase(facts, facts.tickets[0], unasked) == replace(hand_built.worker_state(
        "rebased", root, patch=patch_id(primary, tip, sha), **commits).seen, message=None)
    assert not marker.exists()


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
    # Git registers the worker path to another branch: the observer asks for the ticket's branch, only then
    # looks for the path's .git file, and runs nothing inside the path. The file is held back until Git is
    # asked, so a look made before the question would not find it.
    setup_git(primary, "worktree", "add", "-qb", "someone-else", str(worker), "feature")
    taken = hand_built.worker_state("taken-path", root, tip=tip)
    facts = todo.gather(dag)
    git_file, ask = worker / ".git", todo.process_run
    git_file.rename(worker / "held-back")

    def asked(cwd, argv, input=None):
        (worker / "held-back").rename(git_file)
        return ask(cwd, argv, input)

    monkeypatch.setattr(todo, "process_run", asked)
    calls = recorded(monkeypatch)
    assert todo.observe_worker(facts, facts.tickets[0]) == taken.seen
    assert calls == [(primary, ("rev-parse", "--verify", "refs/heads/feature-a"))]
    assert facts.worktrees == hand_built.write_facts(root, ["A"], {"A": taken}, tip=tip).worktrees


# A moment of a todo.py call, as just_before() takes one: the words a Git command begins with, and which start
# of that command is meant. A land call lists the worktrees as it starts. It lists them a second time when the
# promotion gathers its own facts or, with nothing to promote, when cleanup begins.
SECOND_LISTING = (("worktree", "list"), 2)


@contextlib.contextmanager
def just_before(moment, change):
    """Inside, change() is made once, just before todo.py starts the Git command the moment names."""
    (command, number), real, starts = moment, todo.process_run, []

    def started(cwd, argv, input=None):
        starts.append(tuple(argv[6:6 + len(command)]) == command)
        if starts[-1] and sum(starts) == number:
            change()
        return real(cwd, argv, input)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(todo, "process_run", started)
        yield


@pytest.mark.parametrize("act", ["dispatch", "promotion", "cleanup"])
def test_an_act_refuses_when_its_facts_moved_since_the_plan(drive, world_at, act):
    # red-first: exempt preservation; the acts' second look is unchanged; merges the three act tests
    root, dag = world_at("built" if act == "dispatch" else "picked")
    primary, feature, worker = root / "repo", root / "feature", hand_built.worker_path(root)
    ticket, report = root / hand_built.TICKETS / "a.md", worker / ".agent-local/reviews/A-report.md"
    archive, candidate = dag.parent / "reports/A-1-report.md", drive.ids["candidate"]
    sidecar = dag.parent / "base.log.exit"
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
                with just_before(SECOND_LISTING, change):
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
# The log is of a test run that failed, so land has no promotion to make and lists the worktrees a second time
# when cleanup begins: what appears just before that listing is there when cleanup first looks, and the
# scratch is the one worktree cleanup would remove. The first check-ignore follows land's read of the ticket.
EDITED = "A: ticket changed during landing"
REFUSED_LANDINGS: dict[str, tuple[str, str | None, tuple[tuple[str, ...], int] | None, str]] = {
    "dirty-scratch": ("picked", None, None, "dirty scratch: {scratch}"),
    "comparison-failed": ("verified", None, None, "scratch has no picked candidate for supplied log"),
    "unlanded-commit": ("picked", None, SECOND_LISTING, "unlanded commits at {scratch}"),
    "durable-state": ("picked", None, SECOND_LISTING, "durable local state at {scratch}: plan/"),
    "live-process": ("picked", None, SECOND_LISTING, "live process under {scratch}"),
    "edited-during-cleanup": ("picked", "report-copy", (("check-ignore",), 1), EDITED),
    "edited-with-the-report-archived": ("picked", "scratch-remove", SECOND_LISTING, EDITED),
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

            def timed_out(cwd, argv, input=None):
                if argv[6:10] == ["rev-list", "--parents", "-n", "1"]:
                    raise todo.TodoError(f"command failed in {cwd}: timed out")
                return ask(cwd, argv, input)

            monkeypatch.setattr(todo, "process_run", timed_out)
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
