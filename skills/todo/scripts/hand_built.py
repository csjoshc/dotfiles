"""The records the /todo rule tests build by hand, for one small repository and one small drive.

The repository is the one test_todo_git.py builds for real: a primary `repo` on main and two linked
worktrees, `feature` and `other`, each on a branch of its own name, all at one commit.
The pure test files give these records to the rules. test_todo_git.py puts the real repository into
each state and requires the rules to conclude the same from what the observers read there.
Imported by the tests beside it, which put this directory on sys.path first.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import drive_ops
import todo

DAG = "repo/.agent-local/plan/example/task-sequence.md"
TICKETS = "repo/.agent-local/tickets"
TEMPLATES = (Path(__file__).resolve().parents[1] / "references/execution-templates.md").read_text()
# Stands in for the repository's one commit; the record check passes the real one.
TIP = "a" * 40
# And for that commit's tree.
TIP_TREE = "4" * 40
# Stand-ins for the commits of a drive in flight: the builder's commit on TIP, a second one on top of it,
# the feature tip once another ticket landed, the builder's commit rebased onto that, the patch id of the
# builder's commit, and the patch id of a rebased commit that no longer carries the same change.
SHA, EXTRA, MOVED, REBASED, PATCH, CHANGED = "b" * 40, "c" * 40, "d" * 40, "e" * 40, "f" * 40, "9" * 40
NOW = "2026-11-05T12:00:00.000000+00:00"
# The builder's commit message as Git holds it: the text it was made with, and a newline.
MESSAGE = "feat: add value\n"

ON_FEATURE = {"branch": "refs/heads/feature"}
# None is a value the observer did not read: nothing inside a path that is not a registered directory,
# and not whether it is a directory either when Git does not list it.
NOT_ENTERED = {"branch": None, "tip": None, "dirty": None}
UNREGISTERED = {"registered": False, "is_dir": None, **NOT_ENTERED}
# state: the directory the DAG names as Feature-Worktree, what `git worktree list` adds to the feature
# worktree's path and HEAD, and the FeatureSeen fields that differ from the healthy record.
FEATURE_STATES: dict[str, tuple[str, dict[str, str], dict[str, Any]]] = {
    "healthy": ("feature", ON_FEATURE, {}),
    "primary-as-feature": ("repo", ON_FEATURE, UNREGISTERED),
    "another-branch": ("feature", {"branch": "refs/heads/elsewhere"}, {"branch": "elsewhere"}),
    "detached": ("feature", {"detached": ""}, {"branch": ""}),
    "dirty": ("feature", ON_FEATURE, {"dirty": True}),
    "default-branch": ("feature", ON_FEATURE, {"default": "refs/remotes/origin/feature"}),
    "never-added": ("absent", ON_FEATURE, UNREGISTERED),
    "directory-gone": ("feature", {**ON_FEATURE, "prunable": "gitdir file points to non-existent location"},
                       {"is_dir": False, **NOT_ENTERED}),
}


@dataclass(frozen=True)
class FeatureState:
    """One state of the feature worktree: the DAG header that names it, and what the observer returns."""
    header: dict[str, str]
    worktrees: list[dict[str, str]]
    seen: Any  # todo.FeatureSeen


def feature_state(name: str, root: Path, tip: str = TIP, feature_tip: str = "") -> FeatureState:
    """The records of one FEATURE_STATES entry, for the repository under root whose one commit is tip;
    feature_tip is the feature branch's commit once it has moved on from there."""
    directory, listed, differs = FEATURE_STATES[name]
    header = {"Feature-Worktree": f"{root}/{directory}", "Feature-Branch": "feature",
              "Baseline-Log": f"{(root / DAG).parent}/base.log"}
    worktrees = [{"worktree": f"{root}/repo", "HEAD": tip, "branch": "refs/heads/main"},
                 {"worktree": f"{root}/feature", "HEAD": feature_tip or tip, **listed},
                 {"worktree": f"{root}/other", "HEAD": tip, "branch": "refs/heads/other"}]
    healthy = {"default": "refs/remotes/origin/main", "registered": True, "is_dir": True, "branch": "feature",
               "tip": feature_tip or tip, "dirty": False}
    return FeatureState(header, worktrees, todo.FeatureSeen(**{**healthy, **differs}))


def drive_files(root: Path, state: str = "healthy") -> Path:
    """Write the example drive into the primary under root and return its DAG, whose header names the
    feature worktree of `state`. The DAG lists ticket A by path and B by id; C is on disk for no drive."""
    dag = root / DAG
    tickets = root / TICKETS
    dag.parent.mkdir(parents=True)
    tickets.mkdir(parents=True)
    header = feature_state(state, root).header
    dag.write_text(
        "".join(f"{key}: {item}\n" for key, item in header.items())
        + "| Ticket | Path |\n|---|---|\n| A | .agent-local/tickets/a.md |\n| B | - |\n"
    )
    for ticket_id in ("A", "B", "C"):
        (tickets / f"{ticket_id.lower()}.md").write_text(
            f"---\nid: {ticket_id}\ntitle: {ticket_id}\nStage: NEW\nDepends-On: []\n"
            "Files:\n  - action: MODIFY\n    path: source.py\n---\n## Scope\nTest\n"
        )
    return dag


def prepare_dispatch(root: Path) -> None:
    """Make the example drive dispatchable: a finished baseline log, and for tickets A and B low Risk,
    a file of their own and the sections the ticket hash covers."""
    plan = (root / DAG).parent
    (plan / "base.log").write_text("state=base\n")
    (plan / "base.log.exit").write_text("0\n")
    for name in ("a", "b"):
        path = root / TICKETS / f"{name}.md"
        path.write_text(path.read_text().replace("Stage: NEW", "Stage: NEW\nRisk: low")
                        .replace("source.py", f"{name}.py")
                        + "\n## Acceptance Criteria → Tests\nWorks\n\n## Verify\ntrue\n")


# What the observer leaves unread in a worker path it may not enter: ownership did not hold.
OUTSIDE = {"branch": None, "dirty": None}


def worker_path(root: Path, ticket_id: str = "A") -> Path:
    return root / f"repo/.worktrees/example-{ticket_id.lower()}"


def worker_states(root: Path, ticket_id: str = "A", tip: str = TIP, sha: str = SHA, extra: str = EXTRA,
                  moved: str = MOVED, rebased: str = REBASED, patch: str = PATCH, changed: str = CHANGED,
                  message: str = MESSAGE) -> dict[str, tuple[list[dict[str, str]], dict[str, Any]]]:
    """state: what `git worktree list` holds for the ticket's worker path and branch, and the WorkerSeen
    fields the observers fill from Git. The file fields (reports, landing log) are the caller's to add.
    The message is that of the newest commit past Base, and a .git file is looked for only in a path
    that exists and that Git registers, by the path or by the branch."""
    path, branch = str(worker_path(root, ticket_id)), f"feature-{ticket_id.lower()}"
    ref = {"branch": f"refs/heads/{branch}"}
    here = {"worktree": path, "HEAD": tip, **ref}
    built_here = {**here, "HEAD": sha}
    none = {"exists": False, "git_file": None, "tip": ""}
    fresh = {"exists": True, "git_file": True, "tip": tip, "branch": branch, "dirty": False, "commits": ()}
    built = {**fresh, "tip": sha, "commits": (f"{sha} {tip}",), "message": message}
    moved_on = {**fresh, "tip": rebased, "commits": (f"{rebased} {moved}", f"{moved} {tip}"), "message": message,
                "reviewed": (f"{sha} {tip}",), "rebased": (f"{rebased} {moved}",)}
    return {
        "absent": ([], none),
        "fresh": ([here], fresh),
        "one-commit": ([built_here], built),
        "dirty": ([built_here], {**built, "dirty": True}),
        "two-commits": ([{**here, "HEAD": extra}],
                        {**built, "tip": extra, "commits": (f"{extra} {sha}", f"{sha} {tip}")}),
        "locked": ([{**here, "locked": ""}], {**fresh, **OUTSIDE}),
        "detached": ([{"worktree": path, "HEAD": sha, "detached": ""}], {**built, **OUTSIDE}),
        "foreign-registration": ([{"worktree": f"{root}/foreign", "HEAD": tip, **ref}],
                                 {**none, "tip": tip, "commits": ()}),
        "path-only": ([], {**none, "exists": True}),
        "branch-only": ([], {**none, "tip": tip, "commits": ()}),
        "taken-path": ([{"worktree": path, "HEAD": tip, "branch": "refs/heads/someone-else"}],
                       {**none, "exists": True, "git_file": True}),
        # The rebased commit carries the reviewed patch, so it counts as the one commit.
        "rebased": ([{**here, "HEAD": rebased}], {**moved_on, "patch_ids": (patch, patch)}),
        "rebased-changed": ([{**here, "HEAD": rebased}], {**moved_on, "patch_ids": (patch, changed)}),
        # The same branch on a ticket whose landing did not fail: nothing asks which patch it carries.
        "rebased-unasked": ([{**here, "HEAD": rebased}], {**moved_on, "reviewed": None, "rebased": None}),
        # Only a checkout between the worktree listing and the probe gives this one; no real state does.
        "another-branch": ([here], {**fresh, "branch": "someone-else"}),
    }


WORKER_STATES = tuple(worker_states(Path("/")))


@dataclass(frozen=True)
class WorkerState:
    """One state of a ticket's worker: what `git worktree list` holds for it, and what the observer returns."""
    listed: list[dict[str, str]]
    seen: Any  # todo.WorkerSeen


def worker_state(name: str, root: Path, ticket_id: str = "A", *, entered: bool = True,
                 current_report: bytes | None = None, archived_report: bytes | None = None,
                 landing_exit: str | None = None, **commits: str) -> WorkerState:
    """The records of one worker_states() entry, with the files the observers read beside Git.
    entered=False is the same worker on a ticket whose own fields already show a problem, so that
    no command ran inside the path. commits are worker_states()'s: the real commits, and the message."""
    listed, fields = worker_states(root, ticket_id, **commits)[name]
    if not entered:
        fields = {**fields, **OUTSIDE}
    return WorkerState(listed, todo.WorkerSeen(
        **fields, current_report=current_report, archived_report=archived_report, landing_exit=landing_exit))


# state: the WriteSeen fields that differ from a drive that may be written. The caller is a path under root.
WRITE_STATES: dict[str, dict[str, Any]] = {
    "healthy": {},
    "inside-worker": {"caller": "repo/.worktrees/example-a/src"},
    "agent-local-tracked": {"ignored": frozenset({".worktrees"})},
    "worktrees-tracked": {"ignored": frozenset({".agent-local"})},
    "baseline-unfinished": {"baseline_exit": None},
    "sidecar-invalid": {"baseline_exit": "running\n"},
}


def write_seen(name: str, root: Path) -> Any:
    """The todo.WriteSeen of one WRITE_STATES entry, for a caller standing in the repository's parent."""
    healthy = {"caller": "", "ignored": frozenset({".agent-local", ".worktrees"}), "baseline_exit": "0\n"}
    fields = {**healthy, **WRITE_STATES[name]}
    return todo.WriteSeen(**{**fields, "caller": root / fields["caller"]})


def write_states(monkeypatch: Any, root: Path) -> Callable[[str], None]:
    """Answer drive_ops.observe_write with the healthy WRITE_STATES entry, for a verb run on the hand-built
    drive; the function returned answers with another entry by name."""

    def use(name: str) -> None:
        monkeypatch.setattr(drive_ops, "observe_write", lambda facts: write_seen(name, root))

    use("healthy")
    return use


# What a feature's tests/scope.py prints for ticket A's Files, as (stdout, stderr): three tests it selects,
# and its answer for a path no group covers.
SCOPE = {
    "selects": ("suites: skills\npytest: suite/a_test.py\nskills: skills/x/test_a.py skills/y/test_b.py\n", "\n"),
    "everything": ("suites: skills\npytest: suite other\nskills: all\n",
                   "a.py: no group covers it; running everything\n"),
}


def scope_file(root: Path, answer: tuple[str, str]) -> None:
    """Give the feature worktree a tests/scope.py that prints answer when asked about ticket A's Files."""
    scope = root / "feature/tests/scope.py"
    scope.parent.mkdir(exist_ok=True)
    scope.write_text("import sys\nassert sys.argv[1:] == ['--paths', 'a.py'], sys.argv\n"
                     f"sys.stdout.write({answer[0]!r})\nsys.stderr.write({answer[1]!r})\n")


def write_facts(root: Path, ids: list[str], workers: dict[str, WorkerState], *, feature: str = "healthy",
                tip: str = TIP, feature_tip: str = "", write: str = "healthy",
                scope: dict[str, tuple[str, str]] | None = None, records: list[Any] | None = None,
                scratch: tuple[dict[str, str], ...] = ()) -> Any:
    """Facts as gather() and gather_write() leave them for a write verb, from the drive on disk and the
    hand-built records of one repository state. workers maps ticket ids to the state of their worker and
    scope to what the feature's tests/scope.py printed for their Files (none: the feature has no scope.py);
    with records, only a COMPLETE result's worker is judged, as record does. scratch is what Git lists for
    a landing's scratch worktree."""
    dag = root / DAG
    state = feature_state(feature, root, tip, feature_tip)
    header, entries = todo.parse_dag(dag.read_text())
    # Git lists the primary first and the linked worktrees by path.
    linked = [*state.worktrees[1:], *scratch, *(item for worker in workers.values() for item in worker.listed)]
    worktrees = [state.worktrees[0], *sorted(linked, key=lambda item: item["worktree"])]
    facts = todo.drive_facts(dag, header, entries, worktrees, state.seen)
    facts.templates = TEMPLATES
    facts.now = NOW
    # The composition is todo.py's own, the one gather_write() runs: only what each observer returns is by hand.
    # A worker's record holds both looks, so the second one adds nothing.
    todo.write_facts(facts, ids, records, lambda _: write_seen(write, root),
                     lambda _, ticket: (scope or {}).get(ticket.id), lambda _, ticket: workers[ticket.id].seen,
                     lambda _, ticket, worker, seen: seen)
    return facts


def dispatch(root: Path, ticket_id: str = "A", tip: str = TIP) -> None:
    """Leave the ticket as `dispatch` writes it for a worker cut new from tip: the change the planner
    gives for an absent worker, applied to the ticket file."""
    facts = write_facts(root, [ticket_id], {ticket_id: worker_state("absent", root, ticket_id)}, tip=tip)
    (change,) = todo.plan_dispatch(facts, [ticket_id])
    change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))


def record(root: Path, line: str, worker: WorkerState | None = None) -> None:
    """Leave ticket A as `record` writes it for one returned line: the planner's change, applied to the
    ticket file. worker is the state of the worker a COMPLETE result is checked against."""
    records = todo.parse_records(line)
    facts = write_facts(root, ["A"], {"A": worker} if worker else {}, records=records)
    for change in todo.plan_record(facts, records):
        if change.updates:
            change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))


def reviewed_drive(root: Path) -> None:
    """Ticket A's drive as far as landing_state() starts from, in an example drive this writes under root:
    dispatched to a new worker, built there as one commit with its report, recorded COMPLETE, then VERIFIED."""
    drive_files(root)
    prepare_dispatch(root)
    dispatch(root)
    record(root, f"RESULT: A COMPLETE {SHA}", worker_state("one-commit", root, current_report=REPORT))
    record(root, "# VERDICT A: VERIFIED")


# Stand-ins for a landing: the reviewed commit picked onto the feature tip, that candidate's tree, a commit
# the feature gained after the promotion, the diff the reviewed commit and its pick both make, the builder's
# report, and the finished log of the agent's test run on the candidate (its exit sidecar holds the code).
# test_todo_git.py walks a real landing through each moment of its passing and of its failing path.
CANDIDATE, TREE, LATER = "1" * 40, "2" * 40, "3" * 40
DIFF = "diff --git a/a.py b/a.py\n+value = 1\n"
REPORT = b"AC evidence\n"
LOG = f"state={TREE}\nexternal check\n".encode()
# The groups of a LandingSeen in the order the observer reads them. It stops after the group whose rule
# names a step or refuses, so a record holds every group up to one of these and None past it.
READS = ("scratch", "patch", "promotion", "evidence", "cleanup", "branch")
# Ticket A VERIFIED and not yet landed, as the facts every landing moment below starts from:
#   scratch: the commit the scratch worktree sits at; "" when there is none
#   feature: the feature tip; archived: which of the candidate's log and exit sidecar are in reports/
#   code: the test run's exit code, which the failed log's sidecar holds too; supplied: whether --log names
#     that run's log
#   landed, failed, complete: the Landed and Landing-Log fields and Stage COMPLETE, once land wrote them
#   report: where the builder's report is: "worker", "copied" to the archive too, "archived" (Report repointed)
#     or "missing" (the worker lost it and nothing was archived)
#   worker: a worker_states() name, "branch" (worktree removed), "absent" (branch deleted too) or "directory-gone"
#     (the worktree deleted by hand: Git still lists it); entered: whether the observer ran inside it
#   read: the last of READS in the record
#   parent: the feature tip the candidate was picked onto; MOVED when another ticket landed after the dispatch
#   attempt: the dispatch count in the archive names; "0" for a ticket from before Dispatches and Ticket-Hash
#   message: what Git prints for the builder's commit message
#   edits: (old, new) texts replaced in the ticket file once land's fields are in it
#   observed: the feature and write states write_facts() takes, when the drive is not a healthy one
UNLANDED: dict[str, Any] = {
    "scratch": "", "feature": TIP, "archived": (), "code": 0, "supplied": False, "landed": False, "failed": False,
    "complete": False, "report": "worker", "worker": "one-commit", "entered": True, "read": "scratch",
    "parent": TIP, "attempt": "1", "message": MESSAGE, "edits": (), "observed": {}}
_PICKED = {"scratch": CANDIDATE, "read": "promotion"}
_TESTED = {**_PICKED, "supplied": True, "read": "evidence"}
_ARCHIVED = {**_PICKED, "archived": ("log", "exit"), "read": "evidence"}
_PROMOTED = {**_ARCHIVED, "feature": CANDIDATE}
_LANDED = {**_PROMOTED, "landed": True, "read": "cleanup"}
_NO_SCRATCH = {**_LANDED, "report": "archived", "scratch": ""}
_FAILED = {**_ARCHIVED, "code": 1, "failed": True, "read": "cleanup"}
# moment: the UNLANDED facts that differ once a landing has come this far.
LANDING_STATES: dict[str, dict[str, Any]] = {
    "verified": {},
    "scratch-added": {"scratch": TIP, "read": "patch"},
    "picked": _PICKED,
    "log-supplied": _TESTED,
    "log-copied": {**_TESTED, "archived": ("log",)},
    "evidence-archived": _ARCHIVED,
    "promoted": _PROMOTED,
    # The feature was fast-forwarded and the archived log is gone: nothing vouches for the candidate.
    "promoted-unevidenced": {**_PROMOTED, "archived": (), "read": "patch"},
    "landed": _LANDED,
    "report-copied": {**_LANDED, "report": "copied"},
    "report-archived": {**_LANDED, "report": "archived"},
    "scratch-removed": _NO_SCRATCH,
    # Nothing is left to remove but the branch, so its tip is read again.
    "worker-removed": {**_NO_SCRATCH, "worker": "branch", "read": "branch"},
    "branch-deleted": {**_NO_SCRATCH, "worker": "absent", "read": "branch"},
    "completed": {**_NO_SCRATCH, "worker": "absent", "complete": True, "read": "evidence"},
    # The same landing when the test run on the candidate failed.
    "failing-log-supplied": {**_TESTED, "code": 1},
    "failing-evidence-archived": {**_ARCHIVED, "code": 1},
    "failure-recorded": _FAILED,
    "failure-report-archived": {**_FAILED, "report": "archived"},
    "ejected": {**_FAILED, "report": "archived", "scratch": ""},
}


@dataclass(frozen=True)
class LandingState:
    """One moment of ticket A's landing: what the landing decision is given."""
    facts: Any  # todo.Facts
    ticket: Any  # todo.Ticket
    worker: Any  # todo.Worker, as judged
    seen: Any  # todo.LandingSeen
    log: Path | None  # the --log argument


def landing_state(name: str, root: Path, **differs: Any) -> LandingState:
    """The records of one LANDING_STATES entry, in an example drive this writes under root: ticket A
    dispatched, built as one commit, recorded COMPLETE and VERIFIED, then landed as far as the entry says.
    differs changes single facts of the entry."""
    world = {**UNLANDED, **LANDING_STATES[name], **differs}
    reviewed_drive(root)
    reports, path, attempt = (root / DAG).parent / "reports", root / TICKETS / "a.md", world["attempt"]
    scratch, archive = worker_path(root).with_name("example-a-land"), reports / f"A-{attempt}-{CANDIDATE}.log"
    if attempt == "0":
        path.write_text("".join(line for line in path.read_text().splitlines(keepends=True)
                                if not line.startswith(("Dispatches:", "Ticket-Hash:"))))
    # The fields land has written by this moment, put in the way land_fields writes them.
    updates = {"Landing-Log": str(archive) if world["failed"] else None,
               "Landed": f"{CANDIDATE} on feature" if world["landed"] else None,
               "Report": str(reports / f"A-{attempt}-report.md") if world["report"] == "archived" else None,
               "Stage": "COMPLETE" if world["complete"] else None, "Completed-At": NOW if world["complete"] else None}
    ticket = todo.Ticket("A", path, todo.parse_ticket(path.read_text()), text=path.read_text())
    text = todo.updated_text(ticket, {key: item for key, item in updates.items() if item})
    for old, new in world["edits"]:
        assert old in text, old
        text = text.replace(old, new)
    path.write_text(text)
    # The worker as the observers read it: its report leaves with the worktree, and the archive stays.
    files: dict[str, Any] = {"archived_report": REPORT if world["report"] in {"copied", "archived"} else None,
                             "landing_exit": f"{world['code']}\n" if world["failed"] else None}
    registered = {"worktree": str(worker_path(root)), "HEAD": SHA, "branch": "refs/heads/feature-a"}
    if world["worker"] in {"branch", "directory-gone"}:
        stale = [{**registered, "prunable": "gitdir file points to non-existent location"}]
        worker = WorkerState(stale if world["worker"] == "directory-gone" else [], todo.WorkerSeen(
            exists=False, git_file=None, tip=SHA, commits=(f"{SHA} {TIP}",), message=world["message"], **files))
    elif world["worker"] == "absent":
        worker = worker_state("absent", root, **files)
    else:
        worker = worker_state(world["worker"], root, entered=world["entered"], message=world["message"],
                              current_report=None if world["report"] == "missing" else REPORT, **files)
    listed = ({"worktree": str(scratch), "HEAD": world["scratch"], "detached": ""},) if world["scratch"] else ()
    facts = write_facts(root, ["A"], {"A": worker}, scratch=listed,
                        feature_tip="" if world["feature"] == TIP else world["feature"], **world["observed"])
    # The candidate is the scratch's commit; once the scratch is gone, the one Landed or the failed log names.
    picked = (world["scratch"] or CANDIDATE) == CANDIDATE
    # The scratch carries the patch at the feature tip with nothing recorded: promoted, and the Landed write lost.
    lost_landed = world["scratch"] == world["feature"] == CANDIDATE and not world["landed"] and not world["failed"]
    exit_code = f"{world['code']}\n".encode()
    # What the archive holds for the log and for its exit sidecar: a plain path, and the bytes when the file is there.
    log_copy = todo.CopySeen(outside=False, linked=False, data=LOG if "log" in world["archived"] else None)
    exit_copy = todo.CopySeen(outside=False, linked=False, data=exit_code if "exit" in world["archived"] else None)
    groups: dict[str, dict[str, Any]] = {
        # A .git file is looked for only in a scratch Git lists as land's own.
        "scratch": {"listed": listed, "exists": bool(listed), "git_file": True if listed else None,
                    "dirty": False if listed else None, "tip": world["scratch"] or None},
        # The feature tip is the repository's first commit: no parent, so no diff is read for a scratch still there.
        # The archived log is looked for with the patch only under a scratch at the feature tip that carries it.
        "patch": {"reviewed_parents": (TIP,), "candidate_parents": (world["parent"],) if picked else (),
                  "reviewed_diff": DIFF if picked else None, "candidate_diff": DIFF if picked else None,
                  "patch_archived": "log" in world["archived"] if lost_landed else None},
        # And again once the promotion is read, only when no log is named.
        "promotion": {"promoted": world["feature"] in {CANDIDATE, LATER},
                      "archived": None if world["supplied"] else "log" in world["archived"]},
        # The sidecar's copy is looked at only beside the log's copy.
        "evidence": {"tree": TREE, "log": LOG, "log_exit": exit_code,
                     "copies": (log_copy, exit_copy if "log" in world["archived"] else None)},
        # The worker branch, read again once the scratch and the worker are gone.
        "branch": {"branch_after": "" if world["worker"] == "absent" else SHA},
    }
    # What cleanup reads of a worktree it may remove, when nothing is in the way and no process is listed.
    safe = {"caller": root, "exists": True, "git_file": True, "dirty": False, "durable": (), "live": ()}
    gone = todo.RemovalSeen(caller=root, exists=False, git_file=None)  # nothing is looked for in a path that is gone
    # The ticket file is read again only where land would record a field it already holds.
    groups["cleanup"] = {
        "worktrees": tuple(facts.worktrees),
        "failure_edited": False if world["failed"] else None,
        "report_copy": REPORT if world["report"] in {"copied", "archived"} else None,
        "report_edited": False if world["report"] == "archived" else None,
        "scratch_removal": todo.RemovalSeen(head=world["scratch"], **safe) if listed else gone}
    if not world["code"]:
        # The worker and its branch are read only for a landing that passed.
        groups["cleanup"] |= {
            "worker_removal": gone if world["worker"] in {"branch", "absent", "directory-gone"}
            else todo.RemovalSeen(head=SHA, **safe),
            "branch_tip": "" if world["worker"] == "absent" else SHA}
    fields = {key: item for group in READS[:READS.index(world["read"]) + 1] for key, item in groups[group].items()}
    return LandingState(facts, facts.tickets[0], facts.workers["A"], todo.LandingSeen(**fields),
                        reports / "wave.log" if world["supplied"] else None)


def baseline_states(tree: str = TREE, left: str = TIP_TREE) -> dict[str, tuple[str | None, dict[str, Any]]]:
    """state: the Baseline-Log's first line (None: there is no log), and the BaselineSeen fields status reads
    beside it, for a feature that holds the candidate as its one commit past the default branch. tree is
    that commit's tree and left the tree of the commit where the feature left the default branch. Git is
    asked for the tip's tree only when there is a log, and for the trees the branch holds only when the
    log's line names another tree than the tip's."""
    held = {"tree": tree, "held": (tree, left)}
    return {
        "tip": (f"state={tree}", {"tree": tree}),
        "earlier-commit": (f"state={left}", held),
        "another-tree": ("state=base", held),
        "no-log": (None, {}),
    }


def baseline_seen(name: str, **trees: str) -> Any:
    """The todo.BaselineSeen of one baseline_states() entry."""
    line, fields = baseline_states(**trees)[name]
    return todo.BaselineSeen(first=line, **fields)


# What the test files beside this one do to a drive on disk, and the names their expected texts use.

def edit(path: Path, old: str, new: str) -> None:
    """Replace text that must be there, so a changed fixture cannot turn a case into a no-op."""
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new))


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


def ticket(root: Path, name: str = "a") -> Path:
    return root / TICKETS / f"{name}.md"


def paths(root: Path) -> dict[str, Path]:
    """The names the expected texts are written with."""
    return {"root": root, "worker": worker_path(root), "plan": (root / DAG).parent, "reports": (root / DAG).parent / "reports"}
