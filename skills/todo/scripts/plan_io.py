"""Pure /todo plan and ticket model, parsing, validation, state derivation, and local file I/O.

Leaf module imported by drive_ops.py, sync.py, append.py, cancel.py, and todo.py. Starts no
subprocess and imports no other module in skills/todo/scripts/.
"""

import hashlib
import json
import os
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class TodoError(ValueError):
    pass


HEADER_KEYS = ("Feature-Worktree", "Feature-Branch", "Baseline-Log")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
KEY_VALUE = re.compile(r"([A-Za-z][A-Za-z0-9-]*):(?: (.*))?\Z")
SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
OWNED_KEYS = {
    "Stage", "Worktree", "Branch", "Base", "Dispatched-At", "Dispatches", "Ticket-Hash",
    "Builder-Result", "Report", "Review", "Completed-At", "Blocked-By", "Unblock-Check",
    "Landed", "Landing-Log", "Bead",
    "Added-At", "Added-Reason", "Cancelled-At", "Cancelled-Reason",
}
# The primary's directories this script owns: tickets and plans in one, worker trees in the other.
OWNED_DIRS = (".agent-local", ".worktrees")


def identifier(value: str) -> str:
    if not ID.fullmatch(value):
        raise TodoError(f"invalid ticket id: {value!r}")
    return value


def is_fence(line: str) -> bool:
    """Whether a line opens or closes a fenced block. A fence may sit indented inside a list, and one
    missed there swallows the rest of the plan: every read of a plan's tables asks this."""
    return line.lstrip().startswith("```")


# Ticket frontmatter is read with a small, strict YAML subset rather than PyYAML: the script runs on
# whatever python3 an agent finds, with no packages, and anything outside the subset is refused.
def scalar(raw: str) -> str:
    raw = raw.strip()
    if not raw or any(ord(char) < 32 for char in raw):
        raise TodoError("empty or control-containing scalar")
    if raw.startswith('"'):
        try:
            item = json.loads(raw)
        except ValueError as exc:
            raise TodoError(f"invalid quoted scalar: {raw}") from exc
        if not isinstance(item, str) or not item or any(ord(char) < 32 for char in item):
            raise TodoError("expected a nonempty single-line string")
        return item
    if raw.startswith("'"):
        if not re.fullmatch(r"'(?:[^']|'')*'", raw):
            raise TodoError(f"invalid quoted scalar: {raw}")
        return raw[1:-1].replace("''", "'")
    if raw[0] in "&*!|>{[\"'`" or ": " in raw or " #" in raw or raw.startswith("#"):
        raise TodoError(f"unsupported scalar; quote the value: {raw}")
    return raw


def value(raw: str) -> Any:
    raw = raw.strip()
    if not raw.startswith("["):
        return scalar(raw)
    if not raw.endswith("]"):
        raise TodoError(f"unclosed inline list: {raw}")
    inner = raw[1:-1].strip()
    result = []
    while inner:
        match = re.match(r"""("(?:\\.|[^"\\])*"|'(?:''|[^'])*'|[^,\[\]{}'"]+)\s*(,|$)""", inner)
        if not match:
            raise TodoError(f"unsupported inline list: {raw}")
        result.append(scalar(match[1]))
        inner = inner[match.end():].strip()
        if match[2] and not inner:
            raise TodoError(f"trailing comma in inline list: {raw}")
    return result


def pair(line: str) -> tuple[str, str]:
    match = KEY_VALUE.fullmatch(line)
    if not match:
        raise TodoError(f"unsupported field: {line}")
    return match[1], match[2] or ""


def put(fields: dict[str, Any], key: str, item: Any) -> None:
    if key in fields:
        raise TodoError(f"duplicate field: {key}")
    fields[key] = item


def frontmatter(text: str) -> list[str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise TodoError("ticket needs closed --- frontmatter")
    return lines[1:lines.index("---", 1)]


def _parse_frontmatter_fields(lines: list[str]) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    active: list[Any] | None = None
    for line in lines:
        if not line.strip():
            continue
        if "\t" in line:
            raise TodoError("tabs in frontmatter are unsupported")
        if not line.startswith(" "):
            key, raw = pair(line)
            item = value(raw) if raw else []
            put(fields, key, item)
            active = item if isinstance(item, list) and not raw else None
        elif line.startswith("  - ") and active is not None:
            raw = line[4:]
            if KEY_VALUE.fullmatch(raw):
                key, raw = pair(raw)
                active.append({key: value(raw)})
            else:
                active.append(value(raw))
        elif line.startswith("    ") and not line.startswith("     ") and active and isinstance(active[-1], dict):
            key, raw = pair(line[4:])
            put(active[-1], key, value(raw))
        else:
            raise TodoError(f"unsupported indentation or nested value: {line}")
    return fields


def _validate_ticket_fields(fields: dict[str, Any]) -> None:
    ticket_id = identifier(required(fields, "id"))
    list_keys = {"Depends-On", "Blocks", "Files", "Read-First", "Validates",
                 "Assumptions-Validated", "Regression-Baseline"}
    for key, item in fields.items():
        if key in list_keys:
            if not isinstance(item, list):
                raise TodoError(f"{key} must be a list")
            if key != "Files" and any(not isinstance(entry, str) for entry in item):
                raise TodoError(f"{key} must contain scalars")
        elif not isinstance(item, str):
            raise TodoError(f"{key} must be a scalar")
    deps = fields.get("Depends-On", [])
    if any(not ID.fullmatch(dep) for dep in deps) or len(deps) != len(set(deps)) or ticket_id in deps:
        raise TodoError("invalid or duplicate Depends-On ids")
    for entry in fields.get("Files", []):
        if (
            not isinstance(entry, dict)
            or any(not isinstance(item, str) for item in entry.values())
            or entry.get("action") not in {"CREATE", "MODIFY", "VERIFY", "DELETE"}
            or not isinstance(entry.get("path"), str)
        ):
            raise TodoError("Files entries need scalar action and path fields")


def parse_ticket(text: str) -> dict[str, Any]:
    fields = _parse_frontmatter_fields(frontmatter(text))
    _validate_ticket_fields(fields)
    return fields


def required(fields: dict[str, Any], key: str) -> str:
    item = fields.get(key)
    if not isinstance(item, str) or not item:
        raise TodoError(f"missing {key}")
    return item


def outcome(raw: str) -> str:
    """The leading word of a recorded line such as Review or Builder-Result: "VERIFIED (time)"."""
    return raw.split(" ", 1)[0]


def without_time(raw: str) -> str:
    return re.sub(r" \(\d{4}-\d\d-\d\dT[^()]+\)$", "", raw)


def absolute(raw: str, label: str) -> Path:
    path = Path(raw)
    if not path.is_absolute() or ".." in path.parts:
        raise TodoError(f"{label} must be an absolute path without '..': {raw}")
    return path


def branch_name(raw: str) -> str:
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", raw)
        or any(part in raw for part in ("..", "//", "@{"))
        or any(part.startswith(".") or part.endswith((".", ".lock")) for part in raw.split("/"))
        or raw.endswith("/")
    ):
        raise TodoError(f"invalid Feature-Branch: {raw}")
    return raw


def _scan_dag_row(cells: list[str], columns: list[str],
                  entries: list[tuple[str, str | None]]) -> tuple[str, str | None]:
    if len(cells) != len(columns):
        raise TodoError("malformed DAG ticket row")
    token = cells[0].strip("`")
    link = re.fullmatch(r"\[([^\]]+)\]\(([^)]+)\)", token)
    path = None
    if link:
        token, path = link.groups()
    if "path" in columns:
        explicit = cells[columns.index("path")].strip("`")
        if explicit not in {"", "-"}:
            if path and path != explicit:
                raise TodoError(f"conflicting ticket paths: {token}")
            path = explicit
    identifier(token)
    if any(ticket_id.lower() == token.lower() for ticket_id, _ in entries):
        raise TodoError(f"duplicate DAG ticket id: {token}")
    return token, path


def _scan_dag_header_line(line: str, header: dict[str, str]) -> None:
    for key in HEADER_KEYS:
        if line.startswith(f"{key}:"):
            put(header, key, scalar(pair(line)[1]))


def scan_dag(text: str) -> tuple[dict[str, str], list[tuple[str, str | None]]]:
    """The DAG's header lines and ticket rows as written; parse_dag adds the drive's validation."""
    header: dict[str, str] = {}
    entries: list[tuple[str, str | None]] = []
    columns: list[str] = []
    fenced = False
    for line in text.splitlines():
        if is_fence(line):
            fenced = not fenced
        if fenced:
            continue
        _scan_dag_header_line(line, header)
        if not line.startswith("|"):
            columns = []
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if cells[0].lower() in {"ticket", "id"}:
            if columns or entries:
                raise TodoError("duplicate DAG ticket table")
            columns = [cell.lower() for cell in cells]
            if len(columns) != len(set(columns)):
                raise TodoError("duplicate DAG table column")
            continue
        if not columns or all(re.fullmatch(r":?-+:?", cell) for cell in cells):
            continue
        entries.append(_scan_dag_row(cells, columns, entries))
    return header, entries


def parse_dag(text: str) -> tuple[dict[str, str], list[tuple[str, str | None]]]:
    header, entries = scan_dag(text)
    missing = [key for key in HEADER_KEYS if key not in header]
    if missing:
        raise TodoError("DAG header missing; add lines:\n" + "\n".join(
            f"{key}: <{'branch name' if key == 'Feature-Branch' else 'absolute path'}>" for key in missing
        ))
    absolute(header["Feature-Worktree"], "Feature-Worktree")
    absolute(header["Baseline-Log"], "Baseline-Log")
    branch_name(header["Feature-Branch"])
    if not entries:
        raise TodoError("DAG needs a Markdown table with a Ticket or ID column")
    return header, entries


class Stage(StrEnum):
    """A ticket's Stage field. Spec writes NEW; only this script moves it on."""
    NEW = "NEW"
    BUILD = "BUILD"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    BLOCKED = "BLOCKED"
    CANCELLED = "CANCELLED"


class Result(StrEnum):
    """A builder's RESULT line outcome, kept in Builder-Result."""
    COMPLETE = "COMPLETE"
    BUILD = "BUILD"
    FAILED = "FAILED"


class Verdict(StrEnum):
    """An evidence reviewer's verdict on a ticket, kept in Review."""
    VERIFIED = "VERIFIED"
    DRIFT_DETECTED = "DRIFT-DETECTED"
    EVIDENCE_INSUFFICIENT = "EVIDENCE-INSUFFICIENT"


class Gate(StrEnum):
    """A gate review's outcome, kept in the gate ticket's Review."""
    PASS = "PASS"
    FAIL = "FAIL"


FAILED_VERDICTS = frozenset({Verdict.DRIFT_DETECTED, Verdict.EVIDENCE_INSUFFICIENT})


class TicketState(StrEnum):
    """What plan() derives from a ticket's fields and its worker on disk; status prints it."""
    WAITING = "waiting"
    READY = "ready"
    GATE_PENDING = "gate-pending"
    GATE_FAILED = "gate-failed"
    IN_FLIGHT = "in-flight"
    RETURNED_BUILD = "returned-build"
    RETURNED_FAILED = "returned-failed"
    AWAITING_REVIEW = "awaiting-review"
    REVIEW_FAILED = "review-failed"
    VERIFIED = "verified"
    LANDING_PENDING = "landing-pending"
    LANDING_FAILED = "landing-failed"
    LANDING = "landing"
    COMPLETE = "complete"
    FAILED = "failed"
    BLOCKED = "blocked"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Action:
    """The next step out of a state: a todo.py command, or a halt for the agent or user to resolve."""
    command: str = ""
    halt: str = ""


# The one table of what moves each state on. status prints it as Next:, and the contract test
# requires auto-driver.md's State to action table to list exactly these states.
ACTIONS: dict[TicketState, Action] = {
    TicketState.WAITING: Action(halt="dependencies are not COMPLETE"),
    TicketState.READY: Action("dispatch {dag} {id}"),
    TicketState.GATE_PENDING: Action("brief {dag} gate {id}"),
    TicketState.GATE_FAILED: Action(halt="gate failed; agent reviews evidence"),
    TicketState.IN_FLIGHT: Action(halt="builder outcome unknown; confirm gone before dispatch --gone"),
    TicketState.RETURNED_BUILD: Action("dispatch {dag} {id} --gone"),
    TicketState.RETURNED_FAILED: Action(halt="builder failed; agent decides whether to resume"),
    TicketState.AWAITING_REVIEW: Action("brief {dag} review {id}"),
    TicketState.REVIEW_FAILED: Action(halt="review failed; user's decision required"),
    TicketState.VERIFIED: Action("land {dag} {id}"),
    TicketState.LANDING_PENDING: Action("land {dag} {id}"),
    TicketState.LANDING_FAILED: Action("land {dag} {id}"),
    TicketState.LANDING: Action("land {dag} {id}"),
    TicketState.COMPLETE: Action(halt="already COMPLETE; no action"),
    TicketState.FAILED: Action(halt="FAILED; user's decision required"),
    TicketState.BLOCKED: Action(halt="BLOCKED; satisfy Unblock-Check"),
    TicketState.CANCELLED: Action(halt="CANCELLED; no action"),
    TicketState.UNKNOWN: Action(halt="unsupported or missing ticket facts"),
}
REVIEWABLE = frozenset({TicketState.AWAITING_REVIEW, TicketState.REVIEW_FAILED, TicketState.VERIFIED})
GATEABLE = frozenset({TicketState.GATE_PENDING, TicketState.GATE_FAILED})


@dataclass
class Ticket:
    id: str
    path: Path
    fields: dict[str, Any]
    worktree_present: bool = False
    text: str = ""
    scratch_present: bool = False

    @property
    def gate(self) -> bool:
        return (
            self.fields.get("Type") == "integration-gate"
            or self.fields.get("gate") == "true"
            or self.id in {"0G", "1G", "2G", "3G"}
        )

    @property
    def spike(self) -> bool:
        """A spike is time-boxed, reads only and ends in a note: never built, reviewed or landed."""
        return self.fields.get("Type") == "spike"


@dataclass(frozen=True)
class FeatureSeen:
    """What Git and the disk show of the feature worktree and of origin's default branch; feature_errors()
    judges it. None: not read, because the path is not a registered directory."""
    default: str  # the ref origin/HEAD points at; "" when origin has none
    registered: bool  # Git lists the path as a linked worktree
    is_dir: bool | None = None
    branch: str | None = None  # "" when HEAD is detached
    tip: str | None = None
    dirty: bool | None = None
    divergence: str = ""  # why status warns the branch moved against its remote, or "" when it has not


@dataclass(frozen=True)
class BaselineSeen:
    """What status read of the Baseline-Log and of the trees it may name; baseline_warning() judges it."""
    first: str | None  # the log's first line; None when the log cannot be read
    tree: str | None = None  # the feature tip's tree; not read without a log
    # The trees of the commits the feature added, and of the commit where it left the default branch.
    held: tuple[str, ...] | None = None


@dataclass(frozen=True)
class WorkerSeen:
    """What Git and the disk show of one ticket's worker path and branch. observe_worker() fills what
    judge_ownership() judges, and observe_work() the rest, for judge_worker(). None: not read."""
    exists: bool  # the worker path is on disk
    tip: str  # the ticket branch's commit; "" when there is no such branch
    git_file: bool | None = None  # the path holds a .git file, as a linked worktree does
    branch: str | None = None  # checked out in the worker path; "" when HEAD is detached
    dirty: bool | None = None
    commits: tuple[str, ...] | None = None  # the commits past Base, each followed by its parents
    message: str | None = None  # the newest of those commits' message; None when there is none
    reviewed: tuple[str, ...] | None = None  # the returned commit, followed by its parents
    rebased: tuple[str, ...] | None = None  # the commits past the feature tip, each followed by its parents
    patch_ids: tuple[str, str] | None = None  # of the reviewed and the rebased commit; "" for an empty patch
    current_report: bytes | None = None  # the report in the worker; None when it has none
    archived_report: bytes | None = None  # this attempt's archived report, read when a Report is recorded
    landing_exit: str | None = None  # the recorded Landing-Log's exit sidecar; None unless both files exist


@dataclass(frozen=True)
class WriteSeen:
    """What the drive-wide write check read; drive_write_errors() judges it."""
    caller: Path  # the directory the command runs from
    ignored: frozenset[str]  # which of OWNED_DIRS Git ignores in the primary
    baseline_exit: str | None  # the Baseline-Log's exit sidecar; None unless both files exist


@dataclass(frozen=True)
class RemovalSeen:
    """What Git and the disk show of a worktree cleanup may remove; cleanup_guard() judges it.
    None: not read, because an earlier value already refuses the removal."""
    caller: Path  # the directory the command runs from, read each time a worktree is looked at
    exists: bool  # the path is on disk
    git_file: bool | None = None  # and holds a .git file, as a linked worktree does
    head: str | None = None
    dirty: bool | None = None
    durable: tuple[str, ...] | None = None  # the .agent-local entries git tidy keeps a worktree for
    live: tuple[tuple[int, str, str], ...] | None = None  # each live process: its pid, command and directory


@dataclass(frozen=True)
class CopySeen:
    """What the disk shows at one path under the plan's reports/ that land archives evidence to.
    outside and linked are None for a promoted candidate's copy that is refused on its bytes alone."""
    outside: bool | None  # the path resolves to a place outside reports/
    linked: bool | None  # the path, or a directory above it up to reports/, is a symlink
    data: bytes | None  # the file's bytes; None when no file is there, or the path was not read


@dataclass(frozen=True)
class LandingSeen:
    """What Git and the disk show of one ticket's landing; the rules in STAGES name the next step from it.
    None: not read yet. A step leaves in the record what its command or write made."""
    # The scratch.
    listed: tuple[dict[str, str], ...]  # what Git's worktree list holds for the scratch path
    exists: bool  # the scratch path is on disk
    git_file: bool | None = None  # and holds a .git file
    dirty: bool | None = None  # read only inside a scratch that is land's own; None in one land just added
    tip: str | None = None  # the scratch's commit; kept when land removes the scratch, as the commit it held
    # Land's pick ran in this call, and tip is the commit read right after it. That commit is the candidate
    # wherever it sits: found back at the feature tip, it is compared and not picked a second time.
    picked: bool = False
    # The patch, once a commit is the candidate. The diffs are read only for two single-parent commits.
    reviewed_parents: tuple[str, ...] | None = None
    candidate_parents: tuple[str, ...] | None = None
    reviewed_diff: str | None = None
    candidate_diff: str | None = None
    # Whether the plan's reports/ holds a log under the candidate's archive name, looked for with the patch
    # and only under a scratch at the feature tip that carries it: that log says the promotion was tested.
    patch_archived: bool | None = None
    promoted: bool | None = None  # the feature tip contains the candidate
    # The same question once the promotion is read, asked only when no log is named: a rerun rests on the
    # archived log. With a log named the archive is next looked at where its copies are read.
    archived: bool | None = None
    # The evidence: the log this landing rests on, its exit sidecar, and the tree the log must name.
    tree: str | None = None
    log: bytes | None = None
    log_exit: bytes | None = None
    # The archive's copies of that log and of its exit sidecar. The sidecar's is looked at only beside a
    # log copy that is this log, and is None until then.
    copies: tuple[CopySeen, CopySeen | None] | None = None
    # Cleanup. The worker and its branch are read only for a landing that passed.
    failure_edited: bool | None = None  # the ticket file changed under land; read where it already records the failure
    worktrees: tuple[dict[str, str], ...] | None = None  # Git's worktree records, listed again
    scratch_removal: RemovalSeen | None = None
    worker_removal: RemovalSeen | None = None
    branch_tip: str | None = None  # the worker branch's commit when cleanup begins; "" when the branch is gone
    report_copy: bytes | None = None  # the archive's copy of the builder's report; None when reports/ has none
    report_edited: bool | None = None  # as failure_edited; read where the Report already names the archive
    # The worker branch's commit read again, once the scratch and the worker are gone: the branch may have
    # moved, or come back, while they were removed. "" when it is gone, as after land deleted it.
    branch_after: str | None = None


@dataclass
class Facts:
    tickets: list[Ticket] = field(default_factory=list)
    primary: Path = Path()
    dag: Path = Path()
    header: dict[str, str] = field(default_factory=dict)
    feature_errors: tuple[str, ...] = ()
    feature_tip: str = ""
    divergence: str = ""
    default_ref: str = ""
    prd: Path | None = None
    templates: str = ""
    worktrees: list[dict[str, str]] = field(default_factory=list)
    workers: dict[str, "Worker"] = field(default_factory=dict)
    workers_seen: dict[str, WorkerSeen] = field(default_factory=dict)
    write_errors: list[str] = field(default_factory=list)
    paths: dict[str, tuple[str, ...]] = field(default_factory=dict)
    covering_gaps: dict[str, list[str]] = field(default_factory=dict)
    spike_notes: dict[str, tuple[Path, bytes | None]] = field(default_factory=dict)
    now: str = ""


@dataclass
class Worker:
    """What judge_ownership() and judge_worker() conclude about a ticket's worker from a WorkerSeen; the
    planners read this."""
    path: Path
    branch: str
    exists: bool = False
    registered: bool = False
    owned: bool = False  # the path is the ticket's own worktree: a Git command may run inside it
    tip: str = ""
    count: int = 0
    errors: list[str] = field(default_factory=list)
    report: bytes | None = None
    archive: Path | None = None
    dirty: bool = False
    base: str = ""
    current_report: bytes | None = None
    current_failure: bool = False
    planning_ids: tuple[str, ...] = ()


@dataclass
class Change:
    ticket: Ticket
    updates: dict[str, str | None]
    operation: str = ""
    output: str = ""


@dataclass(frozen=True)
class Record:
    role: str
    id: str
    outcome: str
    detail: str
    line: str


@dataclass(frozen=True)
class State:
    id: str
    state: TicketState


def ticket_state(ticket: Ticket, stages: dict[str, str | None]) -> TicketState:
    fields = ticket.fields
    stage = fields.get("Stage")
    if stage in {Stage.COMPLETE, Stage.FAILED, Stage.BLOCKED, Stage.CANCELLED}:
        return TicketState(stage.lower())
    if stage == Stage.NEW and "Depends-On" in fields:
        # A gate waits only on live dependencies: a cancelled one releases it instead of holding it.
        if not all((dep_stage := stages.get(dep)) == Stage.COMPLETE
                   or ticket.gate and dep_stage == Stage.CANCELLED
                   for dep in fields["Depends-On"]):
            return TicketState.WAITING
        if not ticket.gate:
            return TicketState.READY
        return TicketState.GATE_FAILED if outcome(fields.get("Review", "")) == Gate.FAIL else TicketState.GATE_PENDING
    if stage != Stage.BUILD or not (fields.get("Worktree") or ticket.spike):
        return TicketState.UNKNOWN
    return build_state(ticket)


def build_state(ticket: Ticket) -> TicketState:
    """What a dispatched ticket's fields say. A spike is the one kind a dispatch leaves with no
    worktree: it is in flight until a line returns it, and a COMPLETE one never reaches here - record
    writes its Stage COMPLETE with the answer."""
    fields = ticket.fields
    if ticket.spike:
        return {"": TicketState.IN_FLIGHT, Result.BUILD: TicketState.RETURNED_BUILD,
                Result.FAILED: TicketState.RETURNED_FAILED}.get(
                    outcome(fields.get("Builder-Result", "")), TicketState.UNKNOWN)
    result = outcome(fields.get("Builder-Result", ""))
    review = outcome(fields.get("Review", ""))
    if fields.get("Landed"):
        return TicketState.LANDING
    if result == Result.COMPLETE:
        if not review:
            return TicketState.AWAITING_REVIEW
        if review in FAILED_VERDICTS:
            return TicketState.REVIEW_FAILED
        if review != Verdict.VERIFIED:
            return TicketState.UNKNOWN
        # A Landing-Log named for the current attempt means this dispatch's candidate failed.
        if Path(fields.get("Landing-Log", "")).name.startswith(f"{ticket.id}-{fields.get('Dispatches', '0')}-"):
            return TicketState.LANDING_FAILED
        return TicketState.LANDING_PENDING if ticket.scratch_present else TicketState.VERIFIED
    if review:
        return TicketState.UNKNOWN
    return {"": TicketState.IN_FLIGHT, Result.BUILD: TicketState.RETURNED_BUILD,
            Result.FAILED: TicketState.RETURNED_FAILED}.get(result, TicketState.UNKNOWN)


def plan(facts: Facts) -> list[State]:
    stages = {ticket.id: ticket.fields.get("Stage") for ticket in facts.tickets}
    return [State(ticket.id, ticket_state(ticket, stages)) for ticket in facts.tickets]


def growth(tickets: list[Ticket]) -> dict[str, int]:
    """The plan's three counts: original tickets have no Added-At, added ones have it, cancelled ones
    hold Stage CANCELLED. Gates count in none, and a ticket written before Added-At is original."""
    return {"original": sum("Added-At" not in ticket.fields for ticket in tickets if not ticket.gate),
            "added": sum("Added-At" in ticket.fields for ticket in tickets if not ticket.gate),
            "cancelled": sum(ticket.fields.get("Stage") == Stage.CANCELLED
                             for ticket in tickets if not ticket.gate)}


def next_action(facts: Facts, ticket: Ticket, state: TicketState) -> str:
    command = f"python3 {shlex.quote(str(Path(__file__).resolve().with_name('todo.py')))}"
    dag = shlex.quote(str(facts.dag))
    if facts.feature_errors:
        return "HALT: " + "; ".join(facts.feature_errors)
    # Its scratch is gone, so land has nothing left to do until the agent rebases the worker branch.
    if state == TicketState.LANDING_FAILED and not ticket.scratch_present:
        return f"HALT: after-wave external rebase required, then {command} dispatch {dag} {ticket.id} --gone"
    action = ACTIONS[state]
    if action.halt:
        return f"HALT: {action.halt}"
    return f"{command} {action.command.format(dag=dag, id=ticket.id)}"


def contained(path: Path, root: Path, label: str) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise TodoError(f"{label} must stay under {root}: {path}")
    return resolved


def read(path: Path) -> str:
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError) as exc:
        raise TodoError(f"cannot read {path}: {exc}") from exc


def safe_ticket_path(path: Path, root: Path) -> None:
    if not path.is_relative_to(root) or "tdd" in path.relative_to(root).parts:
        raise TodoError(f"ticket path must stay under {root}, outside scratch tdd: {path}")
    if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise TodoError(f"symlink ticket path: {path}")


def no_symlinks(path: Path, root: Path) -> Path:
    contained(path, root, "owned path")
    if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise TodoError(f"symlink in owned path: {path}")
    return path


def explicit_ticket_path(primary: Path, root: Path, ticket_id: str, explicit: str) -> Path:
    raw = Path(explicit)
    if ".." in raw.parts or raw.suffix != ".md":
        raise TodoError(f"{ticket_id}: invalid ticket path: {explicit}")
    path = raw if raw.is_absolute() else primary / raw
    safe_ticket_path(path, root)
    return contained(path, root, "ticket path")


def find_ticket_by_id(root: Path, ticket_id: str) -> Path:
    """The one ticket file under root whose frontmatter id matches. Builders' tdd/ scratch and symlinks
    are skipped, and unparseable files are ignored, since they cannot be this drive's ticket."""
    matches = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name != "tdd" and not (Path(directory) / name).is_symlink())
        for name in sorted(files):
            candidate = Path(directory) / name
            if candidate.suffix != ".md" or candidate.is_symlink():
                continue
            text = read(contained(candidate, root, "ticket path"))
            try:
                lines = frontmatter(text)
            except TodoError:
                continue
            for raw in re.findall(r"^id: (.+)$", "\n".join(lines), re.M):
                try:
                    if scalar(raw) == ticket_id:
                        matches.append(candidate)
                        break
                except TodoError:
                    continue
    if len(matches) != 1:
        raise TodoError(f"{ticket_id}: expected one ticket by id, found {len(matches)}; add an explicit Path")
    return matches[0].resolve()


def check_dependencies(tickets: list[Ticket]) -> None:
    """Every Depends-On names a ticket in this DAG, with no cycle."""
    dependencies = {ticket.id: ticket.fields.get("Depends-On", []) for ticket in tickets}
    visited: set[str] = set()

    def visit(ticket_id: str, stack: set[str]) -> None:
        if ticket_id in stack:
            raise TodoError(f"dependency cycle at {ticket_id}")
        if ticket_id in visited:
            return
        if ticket_id not in dependencies:
            raise TodoError(f"dependency {ticket_id} is not in this DAG")
        for dep in dependencies[ticket_id]:
            visit(dep, stack | {ticket_id})
        visited.add(ticket_id)

    for ticket_id in dependencies:
        visit(ticket_id, set())


def load_tickets(primary: Path, entries: list[tuple[str, str | None]]) -> list[Ticket]:
    root = no_symlinks(primary / ".agent-local/tickets", primary)
    tickets = []
    paths: set[Path] = set()
    for ticket_id, explicit in entries:
        path = (explicit_ticket_path(primary, root, ticket_id, explicit) if explicit
                else find_ticket_by_id(root, ticket_id))
        if path in paths:
            raise TodoError(f"duplicate ticket path: {path}")
        paths.add(path)
        text = read(path)
        fields = parse_ticket(text)
        if fields["id"] != ticket_id:
            raise TodoError(f"{path}: expected id {ticket_id}, found {fields['id']}")
        worktree = fields.get("Worktree")
        present = absolute(worktree, f"{ticket_id} Worktree").is_dir() if worktree else False
        tickets.append(Ticket(ticket_id, path, fields, present, text))
    check_dependencies(tickets)
    return tickets


def primary_checkout(dag: Path, worktrees: list[dict[str, str]]) -> Path:
    """The primary checkout, which Git lists first; the DAG must be one of its plans."""
    if not worktrees:
        raise TodoError("DAG repository has no primary worktree")
    primary = Path(worktrees[0]["worktree"]).resolve()
    contained(dag, primary / ".agent-local/plan", "DAG")
    return primary


def _holding_worktree(worktrees: list[dict[str, str]], branch: str, feature: Path) -> Path | None:
    """The listed worktree holding branch, when another worktree has it checked out."""
    for item in worktrees:
        path = Path(item.get("worktree", "")).resolve()
        if item.get("branch") == f"refs/heads/{branch}" and path != feature:
            return path
    return None


def feature_errors(header: dict[str, str], primary: Path, seen: FeatureSeen,
                   worktrees: list[dict[str, str]] | None = None) -> tuple[str, ...]:
    """Why the feature worktree is not the one the DAG names. status prints these; write verbs refuse on them."""
    branch = header["Feature-Branch"]
    feature = absolute(header["Feature-Worktree"], "Feature-Worktree").resolve()
    errors = []
    if branch in {"main", "master", "trunk", "dev", seen.default.removeprefix("refs/remotes/origin/")}:
        errors.append(f"Feature-Branch {branch} is a default branch")
    if not seen.registered or not seen.is_dir:
        errors.append(f"Feature-Worktree {feature} is not a linked worktree of {primary}")
    else:
        if seen.branch != branch:
            holder = _holding_worktree(worktrees or [], branch, feature)
            fix = (f"fix: free {branch} at {holder} first (switch that worktree to another branch or remove it), "
                   f"then git -C {feature} checkout {branch}") if holder is not None else \
                f"fix: git -C {feature} checkout {branch}"
            errors.append(
                f"Feature-Branch {branch} is not checked out at {feature} (found {seen.branch or 'detached HEAD'}); "
                f"{fix}")
        if seen.dirty:
            errors.append(f"Feature-Worktree {feature} is not clean")
    return tuple(errors)


def worker_identity(facts: Facts, ticket: Ticket) -> tuple[Path, str]:
    """The worktree and branch a ticket's builder owns, derived from names alone so a rerun finds them."""
    slug = identifier(facts.dag.parent.name) + "-" + ticket.id.lower()
    path = no_symlinks(facts.primary / ".worktrees" / slug, facts.primary)
    return path, branch_name(facts.header["Feature-Branch"] + "-" + ticket.id.lower())


def scratch_beside(worker: Path) -> Path:
    """Where a worker's scratch goes, by name alone."""
    return worker.with_name(worker.name + "-land")


def scratch_path(facts: Facts, ticket: Ticket) -> Path:
    """The disposable worktree where land picks and the agent tests a candidate, beside the worker."""
    worker, _ = worker_identity(facts, ticket)
    return no_symlinks(scratch_beside(worker), facts.primary)


def drive_facts(dag: Path, header: dict[str, str], entries: list[tuple[str, str | None]],
                worktrees: list[dict[str, str]], seen: FeatureSeen) -> Facts:
    """Facts from the parsed DAG, the tickets on disk and what observe_drive returned; starts no process."""
    primary = primary_checkout(dag, worktrees)
    prd = dag.parent / "PRD.md"
    facts = Facts(
        tickets=load_tickets(primary, entries), primary=primary, dag=dag, header=header,
        feature_errors=feature_errors(header, primary, seen, worktrees), feature_tip=seen.tip or "",
        divergence=seen.divergence,
        default_ref=seen.default,
        prd=prd if prd.is_file() else None, worktrees=worktrees,
    )
    for ticket in facts.tickets:
        path = scratch_path(facts, ticket)
        ticket.scratch_present = path.exists() or any(item["worktree"] == str(path) for item in worktrees)
    return facts


def ticket_sections(ticket: Ticket) -> dict[str, str]:
    """The ticket's three definition sections, each found exactly once."""
    sections = {}
    for name in ("Scope", "Acceptance Criteria → Tests", "Verify"):
        matches = re.findall(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", ticket.text, re.M | re.S)
        if len(matches) != 1:
            raise TodoError(f"{ticket.id}: expected one ## {name} section")
        sections[name] = matches[0].rstrip()
    return sections


def ticket_hash(ticket: Ticket) -> str:
    """The ticket's scope as dispatched: a change after dispatch means the builder built something else."""
    definition = {key: ticket.fields.get(key) for key in ("Files", "Depends-On")}
    return hashlib.sha256(json.dumps([definition, ticket_sections(ticket)], sort_keys=True).encode()).hexdigest()


def updated_text(ticket: Ticket, updates: dict[str, str | None]) -> str:
    """The ticket text with only orchestrator-owned keys changed (None deletes one). The result is
    reparsed and compared, so a write can never alter a field spec or a builder relies on."""
    if set(updates) - OWNED_KEYS:
        raise TodoError("attempt to write a non-orchestrator field")
    lines = ticket.text.splitlines(keepends=True)
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    remaining = dict(updates)
    result = [lines[0]]
    for line in lines[1:end]:
        match = KEY_VALUE.fullmatch(line.rstrip("\r\n"))
        if match and match[1] in updates:
            key = match[1]
            item = remaining.pop(key)
            if item is not None:
                result.append(f"{key}: {json.dumps(item, ensure_ascii=False)}\n")
        else:
            result.append(line)
    result.extend(f"{key}: {json.dumps(item, ensure_ascii=False)}\n"
                  for key, item in remaining.items() if item is not None)
    text = "".join([*result, *lines[end:]])
    expected = {**ticket.fields, **updates}
    expected = {key: item for key, item in expected.items() if item is not None}
    if parse_ticket(text) != expected:
        raise TodoError(f"{ticket.id}: replacement changed unrelated fields")
    return text


def atomic_write(path: Path, data: bytes, *, exclusive: bool = False) -> None:
    """Write via a synced temp file. exclusive uses a hard link, which fails if path already exists,
    so two writers of an archive cannot overwrite each other's evidence."""
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if exclusive:
            os.link(name, path)
        else:
            os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def selected_tickets(facts: Facts, ids: list[str]) -> list[Ticket]:
    if not ids or len(ids) != len(set(ids)):
        raise TodoError("expected distinct DAG ticket ids")
    missing = set(ids) - {ticket.id for ticket in facts.tickets}
    if missing:
        raise TodoError(f"ids not in this DAG: {', '.join(sorted(missing))}")
    return [ticket for ticket in facts.tickets if ticket.id in ids]


def recorded_worktrees(facts: Facts) -> list[tuple[str, Path]]:
    """Each recorded Worktree as written and as a resolved path; a relative one is refused."""
    return [(recorded, absolute(recorded, "Worktree").resolve())
            for ticket in facts.tickets if (recorded := ticket.fields.get("Worktree"))]


def drive_write_errors(facts: Facts, seen: WriteSeen) -> list[str]:
    """Why no write verb may run on this drive, from what observe_write() read."""
    errors = []
    # A write from inside a worker could remove the caller's own cwd during cleanup.
    for recorded, path in recorded_worktrees(facts):
        if seen.caller.is_relative_to(path):
            errors.append(f"caller is inside recorded worker {recorded}")
    # Tickets and worker trees must never be committed, so refuse a repo that would track them.
    for name in OWNED_DIRS:
        if name not in seen.ignored:
            errors.append(f"{name}/ must be ignored")
    baseline = absolute(facts.header["Baseline-Log"], "Baseline-Log")
    if seen.baseline_exit is None:
        errors.append(f"missing finished Baseline-Log: {baseline}")
    elif not re.fullmatch(r"\d+\s*", seen.baseline_exit):
        errors.append(f"invalid Baseline-Log exit sidecar: {baseline}")
    return errors


def write_guard(facts: Facts) -> None:
    errors = [*facts.feature_errors, *facts.write_errors]
    if errors:
        raise TodoError("; ".join(errors))


def safe_files_path(ticket: Ticket, raw: Path) -> Path:
    """A Files path is relative, has no '..' parts and holds no glob characters."""
    if raw.is_absolute() or ".." in raw.parts or not raw.parts or any(c in str(raw) for c in "*?[]\\"):
        raise TodoError(f"{ticket.id}: unsafe Files path: {raw}")
    return raw


def written_paths(facts: Facts) -> dict[str, tuple[str, ...]]:
    """The Files each ticket writes (every action but VERIFY) as casefolded feature paths, for the overlap
    check that gates parallel work. A path the ticket only reads must stay inside the feature all the same."""
    feature = absolute(facts.header["Feature-Worktree"], "Feature-Worktree")
    result = {}
    for ticket in facts.tickets:
        paths = []
        for entry in ticket.fields.get("Files", []):
            raw = safe_files_path(ticket, Path(entry["path"]))
            path = str(no_symlinks(feature / raw, feature)).casefold()
            if entry["action"] != "VERIFY":
                paths.append(path)
        result[ticket.id] = tuple(paths)
    return result


def check_form(ticket: Ticket) -> None:
    """What a ticket's form must hold before it can join a wave: Depends-On present, Files and Risk,
    each of the three sections once, and Files paths that are safe. dispatch and append both ask it."""
    fields = ticket.fields
    if "Depends-On" not in fields:
        raise TodoError(f"{ticket.id}: Depends-On is required")
    if not fields.get("Files") or fields.get("Risk", "").lower() not in {"low", "medium", "high"}:
        raise TodoError(f"{ticket.id}: Files and Risk are required")
    ticket_sections(ticket)
    for entry in fields["Files"]:
        safe_files_path(ticket, Path(entry["path"]))
    check_spike_form(ticket)


def check_spike_form(ticket: Ticket) -> None:
    """A spike's own form rules; a no-op for every other kind. Its Files only read, and it names how
    long the question may take."""
    fields = ticket.fields
    if not ticket.spike:
        return
    for entry in fields["Files"]:
        if entry["action"] != "VERIFY":
            raise TodoError(f"{ticket.id}: a spike's Files only read; {entry['path']} is written")
    if not re.fullmatch(r"[1-9]\d*[mhd]", fields.get("Time-Box", "")):
        raise TodoError(f"{ticket.id}: a spike needs a Time-Box of <n>m, <n>h or <n>d")
