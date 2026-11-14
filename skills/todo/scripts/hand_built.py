"""The records the /todo rule tests build by hand, for one small repository and one small drive.

The repository is the one test_todo_git.py builds for real: a primary `repo` on main and two linked
worktrees, `feature` and `other`, each on a branch of its own name, all at one commit.
The pure test files give these records to the rules. test_todo_git.py puts the real repository into
each state and requires the observer to return the same record, so a record Git can never produce fails there.
Imported by the tests beside it, which put this directory on sys.path first.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import todo

DAG = "repo/.agent-local/plan/example/task-sequence.md"
TICKETS = "repo/.agent-local/tickets"
TEMPLATES = (Path(__file__).resolve().parents[1] / "references/execution-templates.md").read_text()
# Stands in for the repository's one commit; the record check passes the real one.
TIP = "a" * 40
# Stand-ins for the commits of a drive in flight: the builder's commit on TIP, a second one on top of it,
# the feature tip once another ticket landed, the builder's commit rebased onto that, the patch id of the
# builder's commit, and the patch id of a rebased commit that no longer carries the same change.
SHA, EXTRA, MOVED, REBASED, PATCH, CHANGED = "b" * 40, "c" * 40, "d" * 40, "e" * 40, "f" * 40, "9" * 40
NOW = "2026-11-05T12:00:00.000000+00:00"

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
    "default-branch": ("feature", ON_FEATURE, {"default": "feature"}),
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
    healthy = {"default": "main", "registered": True, "is_dir": True, "branch": "feature",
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
                  moved: str = MOVED, rebased: str = REBASED, patch: str = PATCH,
                  changed: str = CHANGED) -> dict[str, tuple[list[dict[str, str]], dict[str, Any]]]:
    """state: what `git worktree list` holds for the ticket's worker path and branch, and the WorkerSeen
    fields the observer fills from Git. The file fields (reports, landing log) are the caller's to add."""
    path, branch = str(worker_path(root, ticket_id)), f"feature-{ticket_id.lower()}"
    ref = {"branch": f"refs/heads/{branch}"}
    here = {"worktree": path, "HEAD": tip, **ref}
    built_here = {**here, "HEAD": sha}
    none = {"exists": False, "git_file": False, "tip": ""}
    fresh = {"exists": True, "git_file": True, "tip": tip, "branch": branch, "dirty": False, "commits": ()}
    built = {**fresh, "tip": sha, "commits": (f"{sha} {tip}",)}
    moved_on = {**fresh, "tip": rebased, "commits": (f"{rebased} {moved}", f"{moved} {tip}"),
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
    """The records of one worker_states() entry, with the files the observer read beside Git.
    entered=False is the same worker on a ticket whose own fields already show a problem, so that
    no command ran inside the path."""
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
                scope: dict[str, tuple[str, str]] | None = None, records: list[Any] | None = None) -> Any:
    """Facts as gather() and gather_write() leave them for a write verb, from the drive on disk and the
    hand-built records of one repository state. workers maps ticket ids to the state of their worker and
    scope to what the feature's tests/scope.py printed for their Files (none: the feature has no scope.py);
    with records, only a COMPLETE result's worker is judged, as record does."""
    dag = root / DAG
    state = feature_state(feature, root, tip, feature_tip)
    header, entries = todo.parse_dag(dag.read_text())
    # Git lists the primary first and the linked worktrees by path.
    linked = [*state.worktrees[1:], *(item for worker in workers.values() for item in worker.listed)]
    worktrees = [state.worktrees[0], *sorted(linked, key=lambda item: item["worktree"])]
    facts = todo.drive_facts(dag, header, entries, worktrees, state.seen)
    facts.templates = TEMPLATES
    selected = todo.selected_tickets(facts, ids)
    facts.now = NOW
    facts.write_errors.extend(todo.drive_write_errors(facts, write_seen(write, root)))
    if records is None:
        facts.paths.update(todo.declared_paths(facts))
        facts.covering_gaps.update({t.id: todo.covering_gaps(t, (scope or {}).get(t.id)) for t in selected
                                    if not t.gate and t.fields.get("Files") and not t.fields.get("Landed")})
    outcomes = {record.id: record.outcome for record in records or [] if record.role == "RESULT"}
    for ticket in selected:
        if records is None or outcomes.get(ticket.id) == "COMPLETE":
            facts.workers_seen[ticket.id] = workers[ticket.id].seen
            facts.workers[ticket.id] = todo.judge_worker(facts, ticket, workers[ticket.id].seen)
        elif ticket.id in outcomes:
            facts.workers[ticket.id] = todo.returned_worker(facts, ticket)
    return facts


def dispatch(root: Path, ticket_id: str = "A", tip: str = TIP) -> None:
    """Leave the ticket as `dispatch` writes it for a worker cut new from tip: the change the planner
    gives for an absent worker, applied to the ticket file."""
    facts = write_facts(root, [ticket_id], {ticket_id: worker_state("absent", root, ticket_id)}, tip=tip)
    (change,) = todo.plan_dispatch(facts, [ticket_id])
    change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
