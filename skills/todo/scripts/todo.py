"""/todo bookkeeping: the one writer of a drive's ticket fields and the owner of its worker Git state.

Verbs: status (reads the drive), brief (review and gate prompts), dispatch (cut or resume ticket worktrees),
record (save builder, reviewer, gate and orchestrator lines), land (test-before-promote landing),
reap (end the processes left in a returned ticket's worktrees: the one signal this script sends),
link (the plan's pull request, on its epic bead) and
stats (read only gauges across plans: rework, landing failures, verdicts, times).
The DAG and tickets in the primary checkout's .agent-local/ are the only state; every verb re-derives
it from disk and Git, so an interrupted drive resumes by rerunning the same command.

This script never runs agents, test suites, waits or retries: the orchestrating agent does those and
passes the results in (skills/AGENTS.md). Each write verb plans from one snapshot of facts, gathers
them again just before mutating, and refuses if anything moved in between.

A drive shows on the beads board with no step of its own: once a verb's work is done it writes the
ticket's bead in the primary's tracker (beads.py). That is one-way and never decides anything here: a
bead step that does not happen leaves the verb's output and exit status alone and warns on stderr,
and the next status makes it up (settle_beads).
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shlex
import signal
import statistics
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from functools import cache, wraps
from pathlib import Path
from typing import Any, TypeVar

# Agents run this file as a command, so main() is the one production entry point. The other names are
# where the rule tests enter each area; a test that calls past them is tied to this file's layout.
__all__ = ["check_form", "dispatch_beads", "drive_facts", "growth", "landing_step", "main", "next_step",
           "plan_dispatch", "plan_record", "record_beads", "settle_beads", "verb_file", "write_facts"]


class TodoError(ValueError):
    pass


HEADER_KEYS = ("Feature-Worktree", "Feature-Branch", "Baseline-Log")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
KEY_VALUE = re.compile(r"([A-Za-z][A-Za-z0-9-]*):(?: (.*))?\Z")


def identifier(value: str) -> str:
    if not ID.fullmatch(value):
        raise TodoError(f"invalid ticket id: {value!r}")
    return value


# Ticket frontmatter is read with a small, strict YAML subset rather than PyYAML: the script runs on
# whatever python3 an agent finds, with no packages, and anything outside the subset is refused.
def scalar(raw: str) -> str:
    raw = raw.strip()
    if not raw or any(ord(char) < 32 for char in raw):
        raise TodoError("empty or control-containing scalar")
    if raw.startswith('"'):
        try:
            value = json.loads(raw)
        except ValueError as exc:
            raise TodoError(f"invalid quoted scalar: {raw}") from exc
        if not isinstance(value, str) or not value or any(ord(char) < 32 for char in value):
            raise TodoError("expected a nonempty single-line string")
        return value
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


def parse_ticket(text: str) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    active: list[Any] | None = None
    for line in frontmatter(text):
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


def scan_dag(text: str) -> tuple[dict[str, str], list[tuple[str, str | None]]]:
    """The DAG's header lines and ticket rows as written; parse_dag adds the drive's validation."""
    header: dict[str, str] = {}
    entries: list[tuple[str, str | None]] = []
    columns: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        if fenced:
            continue
        for key in HEADER_KEYS:
            if line.startswith(f"{key}:"):
                put(header, key, scalar(pair(line)[1]))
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
        entries.append((token, path))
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


# The **Label:** lines each brief template in references/execution-templates.md must carry. A template
# edit that adds or drops one fails here, so the fill code below and the prose cannot drift apart.
LABELS = {
    "build": {"Ticket", "PRD (if present)", "DAG (if present)", "Exploration notes (if present)",
              "Worktree", "Branch", "Base", "Baseline log", "Report"},
    "resume": {"Ticket", "Worktree", "Branch", "Base", "Baseline log",
               "Landing failure (if landing ejected it)", "Report", "PRD / DAG (if present)", "Re-scope"},
    "review": {"Ticket", "Worktree", "Base", "Commit", "Report", "Result line", "Baseline log"},
    "gate": {"Gate ticket", "Slice tickets", "Feature worktree", "Baseline log", "PRD parity / demo policy"},
    "spike": {"Ticket", "Feature worktree", "Note", "Time box", "PRD / DAG (if present)"},
}
TEMPLATE_NAMES = {"review": "evidence-review", "gate": "slice-gate-review",
                  "build": "build-ticket", "resume": "build-ticket-resume", "spike": "spike-ticket"}
# The reference files main() joins into facts.templates; template() finds each brief's section in the
# combined text. The spike brief is a companion: the spike agent is the one reader that reaches it,
# and the context budgets count execution-templates.md whole, so a new section there fits no role.
TEMPLATE_FILES = ("execution-templates.md", "spike-templates.md")
LABEL = re.compile(r"^\*\*(.+?):\*\*.*$", re.M)
SHA = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")


def template(text: str, kind: str) -> str:
    name = TEMPLATE_NAMES.get(kind)
    if name is None:
        raise TodoError(f"unsupported brief: {kind}")
    matches = re.findall(rf"^## {name}\n\n```\n(.*?)\n```", text, re.M | re.S)
    if len(matches) != 1:
        raise TodoError(f"expected exactly one {name} template")
    labels = LABEL.findall(matches[0])
    if set(labels) != LABELS[kind] or len(labels) != len(set(labels)):
        raise TodoError(f"{name} template labels changed; update the fill/drop contract")
    # Point every skill path at this checkout, so a builder testing a branch never reads main's skills.
    skills = Path(__file__).resolve().parents[2]
    binding = (
        f"Skills root: `{skills}`.\n"
        "Use it for all skill documents and skill scripts, including references inside linked instructions.\n"
        "Do not substitute installed or default-checkout copies.\n\n"
    )
    return binding + matches[0].replace("~/dotfiles/skills/", f"{skills}/")


def fill_labels(text: str, values: dict[str, str | None]) -> str:
    lines = []
    for line in text.splitlines():
        match = LABEL.fullmatch(line)
        if match:
            item = values[match[1]]
            if item is None:
                continue
            line = f"**{match[1]}:** {item}"
        lines.append(line)
    return "\n".join(lines)


def commit_sha(raw: str, label: str) -> str:
    if not SHA.fullmatch(raw):
        raise TodoError(f"{label} needs a full commit sha")
    return raw


def reviewed_commit(ticket: Ticket) -> str:
    """The commit the builder returned, which review checks and land picks."""
    match = re.fullmatch(rf"{Result.COMPLETE} ([0-9a-f]+)", without_time(required(ticket.fields, "Builder-Result")))
    if not match:
        raise TodoError(f"{ticket.id}: Builder-Result must be COMPLETE <full sha>")
    return commit_sha(match[1], "Builder-Result")


def review_values(facts: Facts, ticket: Ticket) -> dict[str, str | None]:
    fields = ticket.fields
    required(fields, "Branch")
    commit = reviewed_commit(ticket)
    return {
        "Ticket": str(ticket.path),
        "Worktree": str(absolute(required(fields, "Worktree"), "Worktree")),
        "Base": commit_sha(required(fields, "Base"), "Base"),
        "Commit": commit,
        "Report": str(absolute(required(fields, "Report"), "Report")),
        "Result line": f"RESULT: {ticket.id} COMPLETE {commit}",
        "Baseline log": str(absolute(required(facts.header, "Baseline-Log"), "Baseline-Log")),
    }


def require_filled(output: str, allowed: set[str]) -> str:
    """Refuse a brief that still holds a <slot> the template expects the helper to fill."""
    unexpected = set(re.findall(r"<[^>]+>", output)) - allowed
    if unexpected:
        raise TodoError("unfilled template slots: " + ", ".join(sorted(unexpected)))
    return output + "\n"


def review_block(facts: Facts, ticket: Ticket, states: dict[str, TicketState], inputs: str) -> str:
    """One ticket's label block for a shared review brief; a spike is never reviewed."""
    if ticket.spike:
        raise TodoError(f"{ticket.id}: a spike ends in a note; it is never reviewed")
    values = review_values(facts, ticket)
    if ticket.gate or states[ticket.id] not in REVIEWABLE:
        raise TodoError(f"{ticket.id}: review requires a returned COMPLETE build")
    return fill_labels(inputs, values)


def briefs(facts: Facts, kind: str, ids: list[str]) -> list[tuple[str, str]]:
    """Each brief's file name and text: one review brief covers all its tickets, a gate brief one gate.
    Every brief names a result file under the plan's reports/ for its agent's final message."""
    selected = selected_tickets(facts, ids)
    source = template(facts.templates, kind)
    states = {row.id: row.state for row in plan(facts)}
    reports = facts.dag.parent / "reports"
    if kind == "review":
        # One review covers several tickets: repeat the label block per ticket, keep the rest once.
        matches = list(LABEL.finditer(source))
        start, end = matches[0].start(), matches[-1].end()
        inputs = source[start:end]
        blocks = [review_block(facts, ticket, states, inputs) for ticket in selected]
        # Named by attempt, so a second review of a redispatched ticket never finds the first one's file.
        attempts = "+".join(f"{ticket.id}-{ticket.fields.get('Dispatches', '1')}" for ticket in selected)
        output = (source[:start] + "\n\n".join(blocks) + source[end:]).replace(
            "<result-file>", str(reports / f"review-{attempts}-result.md"))
        name = f"review-{'+'.join(ticket.id for ticket in selected)}.md"
        return [(name, require_filled(output, {"<id>", "<Worktree>"}))]
    if facts.feature_errors:
        raise TodoError("Feature worktree: " + "; ".join(facts.feature_errors))
    parts = []
    for ticket in selected:
        if not ticket.gate or states[ticket.id] not in GATEABLE:
            raise TodoError(f"{ticket.id}: gate needs NEW stage and COMPLETE dependencies")
        dependencies = ticket.fields.get("Depends-On", [])
        if not dependencies:
            raise TodoError(f"{ticket.id}: missing Depends-On for Slice tickets")
        values = {
            "Gate ticket": str(ticket.path),
            "Slice tickets": ", ".join(str(item.path) for item in facts.tickets
                                       if item.id in dependencies and item.fields.get("Stage") != Stage.CANCELLED),
            "Feature worktree": f"{required(facts.header, 'Feature-Worktree')} at "
                                f"{commit_sha(facts.feature_tip, 'Feature tip')}",
            "Baseline log": str(absolute(required(facts.header, "Baseline-Log"), "Baseline-Log")),
            "PRD parity / demo policy": str(facts.prd) if facts.prd else None,
        }
        result = reports / f"gate-{ticket.id}-{facts.feature_tip[:12]}-result.md"
        output = (fill_labels(source, values).replace("<slice-id>", ticket.id).replace("<gate-id>", ticket.id)
                  .replace("<result-file>", str(result)))
        parts.append((f"gate-{ticket.id}.md", require_filled(output, set())))
    return parts


def brief(facts: Facts, kind: str, ids: list[str]) -> str:
    return "\n".join(text for _, text in briefs(facts, kind, ids))


def brief_name(ticket: Ticket) -> str:
    """The brief file name write_briefs uses for a dispatch: a spike's brief is its own kind."""
    return f"{'spike' if ticket.spike else 'build'}-{ticket.id}.md"


def write_briefs(out: Path, parts: list[tuple[str, str]]) -> str:
    """Write each brief to its own file under out and list the paths, so an agent is pointed at a
    file and the orchestrator never pastes a brief."""
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    for name, text in parts:
        atomic_write(out / name, text.encode())
    return "".join(f"{out / name}\n" for name, _ in parts)


def any_ref(arg: str, cwd: Path) -> bool:
    return not arg.startswith("-")


def full_sha(arg: str, cwd: Path) -> bool:
    return SHA.fullmatch(arg) is not None


def owned_worktree(arg: str, cwd: Path) -> bool:
    return Path(arg).parent == cwd / ".worktrees"


# Every Git command this script may run, as exact argv shapes after GIT_PREFIX. A literal token must
# match exactly; a function token checks its argument. Anything else is refused, so a bug here cannot
# reach reset, checkout, push or a hook-running commit, and an agent can see exactly what may run.
GitToken = str | Callable[[str, Path], bool]
GIT_SHAPES: tuple[tuple[GitToken, ...], ...] = (
    ("rev-parse", any_ref),
    ("rev-parse", "--verify", any_ref),
    ("rev-list", "--parents", any_ref),
    ("rev-list", "--count", any_ref),
    ("rev-list", "--parents", "-n", "1", full_sha),
    ("log", "-z", "--format=%H %P%n%B", any_ref),
    ("log", "--boundary", "--format=%T", any_ref),
    ("status", "--porcelain"),
    ("status", "--porcelain=v2", "--branch", "--untracked-files=all"),
    ("patch-id", "--stable"),
    ("check-ignore", "--no-index", "--stdin", "-z"),
    ("diff", "--no-ext-diff", "--no-textconv", "--binary", full_sha, full_sha),
    ("merge-base", full_sha, full_sha),
    ("symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"),
    ("worktree", "list", "--porcelain", "-z"),
    ("worktree", "add", "-b", any_ref, owned_worktree, full_sha),
    ("worktree", "add", "--detach", owned_worktree, full_sha),
    ("worktree", "add", owned_worktree, any_ref),
    ("worktree", "remove", owned_worktree),
    ("branch", "-D", any_ref),
    ("branch", "--list", any_ref),
    ("merge", "--ff-only", full_sha),
    ("cherry-pick", full_sha),
    ("cherry-pick", "--abort"),
)
# Inspection must not take the index lock or start an fsmonitor daemon in a worktree a builder is using.
GIT_PREFIX = ("git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C")
LSOF = ["lsof", "-d", "cwd", "-FpRcn"]


def git_allowed(args: list[str], cwd: Path) -> bool:
    return any(
        len(shape) == len(args)
        and all(token == arg if isinstance(token, str) else token(arg, cwd) for token, arg in zip(shape, args, strict=True))
        for shape in GIT_SHAPES
    )


def process_run(cwd: Path, argv: list[str], input: str | None = None) -> subprocess.CompletedProcess[str]:
    """The only place this script starts a process; argv must be a GIT_SHAPES entry or a listed probe."""
    longrun = str(Path(__file__).resolve().parents[2] / "shared/scripts/longrun.sh")
    if not cwd.is_absolute() or not cwd.is_dir():
        raise TodoError(f"invalid command cwd: {cwd}")
    if argv[:6] == [*GIT_PREFIX, str(cwd)]:
        if not git_allowed(argv[6:], cwd):
            raise TodoError(f"unlisted git command: {argv[6:]}")
    elif argv[:4] == [sys.executable, "-B", str(cwd / "tests/scope.py"), "--paths"]:
        pass
    elif argv not in ([longrun, "state"], LSOF):
        raise TodoError(f"unlisted command: {argv}")
    # An inherited GIT_DIR (set inside hooks) would point every -C call at the wrong repository.
    env = {key: item for key, item in os.environ.items() if key not in {
        "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
    }}
    try:
        # Every listed command is local and quick; a hang means a lock or a stuck mount, so fail closed.
        return subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=10, check=False, env=env, input=input,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TodoError(f"command failed in {cwd}: {exc}") from exc


def run(cwd: Path, *args: str, allowed: tuple[int, ...] = (0,), input: str | None = None) -> str:
    result = process_run(cwd, [*GIT_PREFIX, str(cwd), *args], input)
    if result.returncode not in allowed:
        raise TodoError(f"git {args[0]} exited {result.returncode} in {cwd}: {result.stderr.strip()}")
    return result.stdout


def tree_state(path: Path) -> tuple[str, str, bool]:
    """A worktree's branch ("" when HEAD is detached), its commit and whether anything in it is changed
    or untracked, from one status call."""
    branch = tip = ""
    dirty = False
    for line in run(path, "status", "--porcelain=v2", "--branch", "--untracked-files=all").splitlines():
        if line.startswith("# branch.head "):
            branch = line.removeprefix("# branch.head ")
        elif line.startswith("# branch.oid "):
            tip = line.removeprefix("# branch.oid ")
        elif not line.startswith("# "):
            dirty = True
    # A branch with no commit yet has no id here; rev-parse refuses it in Git's own words.
    tip = tip if SHA.fullmatch(tip) else run(path, "rev-parse", "--verify", "HEAD").strip()
    return "" if branch == "(detached)" else branch, tip, dirty


def lsof_output() -> str:
    """lsof for git tidy's process probe, failing closed: git tidy treats no output as no processes."""
    result = process_run(Path.cwd().resolve(), LSOF)
    # lsof exits 1 when some processes were unreadable; that is fine only if it still listed others.
    if result.returncode not in (0, 1) or result.returncode == 1 and not result.stdout:
        raise TodoError("process probe failed; cleanup refused")
    return result.stdout


@cache
def tidy_safety() -> Any:
    """git tidy's worktree-removal guards (durable .agent-local state, live processes), loaded by
    path because git/ is not a package; cleanup must refuse exactly what git tidy refuses."""
    spec = importlib.util.spec_from_file_location("todo_tidy_safety", Path(__file__).resolve().parents[3] / "git/tidy.py")
    if spec is None or spec.loader is None:
        raise TodoError("cannot import git/tidy.py safety guards")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@cache
def review_validator() -> Any:
    """reviews/validate.py, loaded by path so the helper checks a reviewer's message in-process."""
    spec = importlib.util.spec_from_file_location("todo_review_validate", Path(__file__).resolve().parents[2] / "reviews/validate.py")
    if spec is None or spec.loader is None:
        raise TodoError("cannot import reviews/validate.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@cache
def projection() -> Any:
    """beads.py, the one place a `bd` call is built; loaded by path, as this file is by the golden evals."""
    spec = importlib.util.spec_from_file_location("todo_beads", Path(__file__).resolve().parent / "beads.py")
    if spec is None or spec.loader is None:
        raise TodoError("cannot import beads.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def tracker(project: Path) -> Any:
    """The runner every bead step reaches `bd` through, in the primary checkout. Tests replace this name
    with a tracker in memory; `bd` never goes through process_run()."""
    return projection().runner(project)


@cache
def verb_file(name: str) -> Any:
    """A verb in a file of its own beside this one - append.py, cancel.py or the sync hook - loaded by
    path as beads.py is, so the file imports nothing from here: run() gets this module handed in.
    Tests replace this name."""
    path = Path(__file__).resolve().parent / f"{name}.py"
    if not path.is_file():
        raise TodoError(f"missing verb file: {path}")
    spec = importlib.util.spec_from_file_location(f"todo_{name}", path)
    if spec is None or spec.loader is None:
        raise TodoError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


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


def safe_ticket_path(path: Path, root: Path) -> None:
    if not path.is_relative_to(root) or "tdd" in path.relative_to(root).parts:
        raise TodoError(f"ticket path must stay under {root}, outside scratch tdd: {path}")
    if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise TodoError(f"symlink ticket path: {path}")


def primary_checkout(dag: Path, worktrees: list[dict[str, str]]) -> Path:
    """The primary checkout, which Git lists first; the DAG must be one of its plans."""
    if not worktrees:
        raise TodoError("DAG repository has no primary worktree")
    primary = Path(worktrees[0]["worktree"]).resolve()
    contained(dag, primary / ".agent-local/plan", "DAG")
    return primary


def observe_drive(dag: Path, header: dict[str, str]) -> tuple[list[dict[str, str]], FeatureSeen]:
    """Read only: Git's worktree records and the feature worktree's state. Nothing runs inside the
    feature path unless it is registered and a directory."""
    listing = run(dag.parent, "worktree", "list", "--porcelain", "-z")
    worktrees = []
    for record in listing.split("\0\0"):
        fields = dict((line.split(" ", 1) + [""])[:2] for line in record.split("\0") if line)
        if "worktree" in fields:
            worktrees.append(fields)
    primary = primary_checkout(dag, worktrees)
    feature = absolute(header["Feature-Worktree"], "Feature-Worktree").resolve()
    registered = any(Path(item["worktree"]).resolve() == feature for item in worktrees[1:])
    default = run(primary, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", allowed=(0, 1)).strip()
    seen = FeatureSeen(default, registered, feature.is_dir() if registered else None)
    if not seen.is_dir:
        return worktrees, seen
    branch, tip, dirty = tree_state(feature)
    return worktrees, replace(seen, branch=branch, tip=tip, dirty=dirty)


def feature_errors(header: dict[str, str], primary: Path, seen: FeatureSeen) -> tuple[str, ...]:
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
            errors.append(
                f"Feature-Branch {branch} is not checked out at {feature} (found {seen.branch or 'detached HEAD'})")
        if seen.dirty:
            errors.append(f"Feature-Worktree {feature} is not clean")
    return tuple(errors)


def drive_facts(dag: Path, header: dict[str, str], entries: list[tuple[str, str | None]],
                worktrees: list[dict[str, str]], seen: FeatureSeen) -> Facts:
    """Facts from the parsed DAG, the tickets on disk and what observe_drive returned; starts no process."""
    primary = primary_checkout(dag, worktrees)
    prd = dag.parent / "PRD.md"
    facts = Facts(
        tickets=load_tickets(primary, entries), primary=primary, dag=dag, header=header,
        feature_errors=feature_errors(header, primary, seen), feature_tip=seen.tip or "", default_ref=seen.default,
        prd=prd if prd.is_file() else None, worktrees=worktrees,
    )
    for ticket in facts.tickets:
        path = scratch_path(facts, ticket)
        ticket.scratch_present = path.exists() or any(item["worktree"] == str(path) for item in worktrees)
    return facts


def gather(dag: Path) -> Facts:
    """Where every verb starts: read the DAG, observe the repository, build Facts."""
    dag = dag.resolve()
    header, entries = parse_dag(read(dag))
    worktrees, seen = observe_drive(dag, header)
    return drive_facts(dag, header, entries, worktrees, seen)


OWNED_KEYS = {
    "Stage", "Worktree", "Branch", "Base", "Dispatched-At", "Dispatches", "Ticket-Hash",
    "Builder-Result", "Report", "Review", "Completed-At", "Blocked-By", "Unblock-Check",
    "Landed", "Landing-Log", "Bead",
    "Added-At", "Added-Reason", "Cancelled-At", "Cancelled-Reason",
}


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


def no_symlinks(path: Path, root: Path) -> Path:
    contained(path, root, "owned path")
    if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise TodoError(f"symlink in owned path: {path}")
    return path


def worker_identity(facts: Facts, ticket: Ticket) -> tuple[Path, str]:
    """The worktree and branch a ticket's builder owns, derived from names alone so a rerun finds them."""
    slug = identifier(facts.dag.parent.name) + "-" + ticket.id.lower()
    path = no_symlinks(facts.primary / ".worktrees" / slug, facts.primary)
    return path, branch_name(facts.header["Feature-Branch"] + "-" + ticket.id.lower())


def one_commit_on(commits: tuple[str, ...] | None, parent: str) -> bool:
    """Whether `rev-list --parents` lines are exactly one commit whose only parent is `parent`."""
    return commits is not None and len(commits) == 1 and commits[0].split()[1:] == [parent]


def sits_on(seen: WorkerSeen, base: str) -> bool:
    """Whether the worker branch is at Base or exactly one commit past it."""
    return seen.tip == base or one_commit_on(seen.commits, base)


def returned_sha(ticket: Ticket) -> str:
    """The commit a recorded COMPLETE result names, or "": the patch a rebased worker must still carry."""
    result = ticket.fields.get("Builder-Result", "").split()
    if len(result) < 2 or result[0] != Result.COMPLETE or not SHA.fullmatch(result[1]):
        return ""
    return result[1]


def observe_rebase(facts: Facts, ticket: Ticket, seen: WorkerSeen) -> WorkerSeen:
    """Read only: what rebased_patch_matches() compares. The two diffs and their patch ids are read
    only for one commit on the feature tip that came from one commit on Base."""
    old = returned_sha(ticket)
    if not old:
        return seen
    base, primary = required(ticket.fields, "Base"), facts.primary
    seen = replace(
        seen, reviewed=tuple(run(primary, "rev-list", "--parents", "-n", "1", old).splitlines()),
        rebased=tuple(run(primary, "rev-list", "--parents", f"{facts.feature_tip}..{seen.tip}").splitlines()))
    if not one_commit_on(seen.reviewed, base) or not one_commit_on(seen.rebased, facts.feature_tip):
        return seen
    old_patch = run(primary, "diff", "--no-ext-diff", "--no-textconv", "--binary", base, old)
    new_patch = run(primary, "diff", "--no-ext-diff", "--no-textconv", "--binary", facts.feature_tip, seen.tip)
    old_id = run(primary, "patch-id", "--stable", input=old_patch).split()
    new_id = run(primary, "patch-id", "--stable", input=new_patch).split()
    return replace(seen, patch_ids=(old_id[0] if old_id else "", new_id[0] if new_id else ""))


def rebased_patch_matches(facts: Facts, ticket: Ticket, seen: WorkerSeen) -> bool:
    """After an ejected landing the agent rebases the worker onto the new feature tip. Accept that
    only when it is still one commit whose patch-id matches the reviewed commit's."""
    if not returned_sha(ticket):
        return False
    base = required(ticket.fields, "Base")
    if not one_commit_on(seen.reviewed, base) or not one_commit_on(seen.rebased, facts.feature_tip):
        return False
    old_id, new_id = seen.patch_ids or ("", "")
    return bool(old_id and old_id == new_id)


def worker_report(worktree: Path, ticket_id: str) -> Path:
    """Where a builder writes its report; it lives in the worker until land archives it."""
    return worktree / ".agent-local/reviews" / f"{ticket_id}-report.md"


def gather_write(facts: Facts, ids: list[str], records: list[Record] | None = None) -> None:
    """Add what a write verb needs to facts: the time, and what write_facts() composes from the observers."""
    facts.now = datetime.now(UTC).isoformat(timespec="microseconds")
    write_facts(facts, ids, records, observe_write, observe_scope, observe_worker, observe_work)


def write_facts(facts: Facts, ids: list[str], records: list[Record] | None,
                write_seen: Callable[[Facts], WriteSeen],
                scope_seen: Callable[[Facts, Ticket], tuple[str, str] | None],
                worker_seen: Callable[[Facts, Ticket], WorkerSeen],
                work_seen: Callable[[Facts, Ticket, Worker, WorkerSeen], WorkerSeen]) -> None:
    """Add to facts the drive-wide refusals, each ticket's written paths and each selected worker, judged from what
    the observers return. With records, only workers a RESULT line names; a non-COMPLETE one needs only its report.
    A worker is read in two looks: work_seen reads inside its path only once the first look shows it is owned."""
    selected = selected_tickets(facts, ids)
    outcomes = {record.id: record.outcome for record in records or [] if record.role == "RESULT"}
    facts.write_errors.extend(drive_write_errors(facts, write_seen(facts)))
    if records is None:
        facts.paths.update(written_paths(facts))
        facts.covering_gaps.update(covering(facts, selected, scope_seen))
    for ticket in selected:
        judge_selected(facts, ticket, records, outcomes, worker_seen, work_seen)


def covering(facts: Facts, selected: list[Ticket],
             scope_seen: Callable[[Facts, Ticket], tuple[str, str] | None]) -> dict[str, list[str]]:
    """The Files-coverage gaps of each selected ticket, judged from what the feature's tests/scope.py
    answered. A gate asks none, and a spike's reads are its answer, not its test, so it asks none either."""
    return {t.id: covering_gaps(t, scope_seen(facts, t)) for t in selected
            if not t.gate and not t.spike and t.fields.get("Files") and not t.fields.get("Landed")}


def spike_note_seen(facts: Facts, ticket: Ticket) -> tuple[Path, bytes | None]:
    """Read only: a spike's note under the plan's reports/, as its contained path and its bytes, or
    None when it is not a file. A spike's note is its report; this is its observer, read where the
    worker's record is filled, as a builder's report is."""
    note = no_symlinks(facts.dag.parent / "reports" / f"{ticket.id}-note.md", facts.primary)
    return note, note.read_bytes() if note.is_file() else None


def judge_selected(facts: Facts, ticket: Ticket, records: list[Record] | None,
                   outcomes: dict[str, str], worker_seen: Callable[[Facts, Ticket], WorkerSeen],
                   work_seen: Callable[[Facts, Ticket, Worker, WorkerSeen], WorkerSeen]) -> None:
    """The worker facts of one selected ticket, as write_facts() composes them. A spike's worker is its
    derived identity judged by no observer: it never exists, and nothing may run inside its path."""
    if ticket.spike:
        facts.workers[ticket.id] = Worker(*worker_identity(facts, ticket))
        facts.spike_notes[ticket.id] = spike_note_seen(facts, ticket)
        return
    if records is None or outcomes.get(ticket.id) == Result.COMPLETE:
        seen = worker_seen(facts, ticket)
        worker = judge_ownership(facts, ticket, seen)
        seen = facts.workers_seen[ticket.id] = work_seen(facts, ticket, worker, seen)
        facts.workers[ticket.id] = judge_worker(facts, ticket, worker, seen)
    elif ticket.id in outcomes:
        facts.workers[ticket.id] = returned_worker(facts, ticket)


# The primary's directories this script owns: tickets and plans in one, worker trees in the other.
OWNED_DIRS = (".agent-local", ".worktrees")


def recorded_worktrees(facts: Facts) -> list[tuple[str, Path]]:
    """Each recorded Worktree as written and as a resolved path; a relative one is refused."""
    return [(recorded, absolute(recorded, "Worktree").resolve())
            for ticket in facts.tickets if (recorded := ticket.fields.get("Worktree"))]


def observe_write(facts: Facts) -> WriteSeen:
    """Read only: where the caller stands, whether Git ignores the owned directories, and the
    baseline log's exit sidecar."""
    caller = Path.cwd().resolve()
    recorded_worktrees(facts)  # a relative recorded Worktree refuses before anything is probed
    probes = {str(facts.primary / name / "todo-ignore-probe"): name for name in OWNED_DIRS}
    listed = run(facts.primary, "check-ignore", "--no-index", "--stdin", "-z", allowed=(0, 1),
                 input="\0".join(probes)).split("\0")
    ignored = frozenset(name for probe, name in probes.items() if probe in listed)
    baseline = absolute(facts.header["Baseline-Log"], "Baseline-Log")
    sidecar = Path(str(baseline) + ".exit")
    return WriteSeen(caller, ignored, read(sidecar) if baseline.is_file() and sidecar.is_file() else None)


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


def returned_worker(facts: Facts, ticket: Ticket) -> Worker:
    """A builder that returned BUILD or FAILED: attach its report if it has one, never refuse."""
    path, branch = worker_identity(facts, ticket)
    worker = Worker(path, branch, exists=path.exists())
    try:
        if ticket.fields.get("Worktree") != str(path) or ticket.fields.get("Branch") != branch:
            raise TodoError("worker ownership differs; report not attached")
        current = no_symlinks(worker_report(path, ticket.id), facts.primary)
        if current.is_file():
            worker.current_report = current.read_bytes()
    except (TodoError, OSError) as exc:
        worker.errors.append(str(exc))
    return worker


def dispatch_attempt(ticket: Ticket) -> str:
    """The recorded dispatch count, which numbers this attempt's report archive and landing logs."""
    attempt = ticket.fields.get("Dispatches", "0")
    if not re.fullmatch(r"\d+", attempt):
        raise TodoError(f"{ticket.id}: invalid Dispatches")
    return attempt


def observe_worker(facts: Facts, ticket: Ticket) -> WorkerSeen:
    """Read only, the first look: what judge_ownership() needs to tell whose the worker path is. Nothing runs
    inside the path."""
    path, branch = worker_identity(facts, ticket)
    seen = WorkerSeen(
        exists=path.exists(),
        tip=run(facts.primary, "rev-parse", "--verify", f"refs/heads/{branch}", allowed=(0, 128)).strip())
    if seen.exists and worker_registrations(facts, path, branch):
        seen = replace(seen, git_file=(path / ".git").is_file())
    return seen


def judge_ownership(facts: Facts, ticket: Ticket, seen: WorkerSeen) -> Worker:
    """The worker rules that need only the first look: a recorded Landing-Log is of this ticket's attempts, and
    the path is the ticket's own worktree. Problems collect in worker.errors."""
    path, branch = worker_identity(facts, ticket)
    worker = Worker(path, branch, exists=seen.exists, tip=seen.tip)
    check_landing_attempt(ticket, worker, int(dispatch_attempt(ticket)))
    worker.owned = check_ownership(facts, ticket, worker, seen)
    return worker


def observe_work(facts: Facts, ticket: Ticket, worker: Worker, seen: WorkerSeen) -> WorkerSeen:
    """Read only, the second look: the rest of what judge_worker() judges. A Git command runs inside the path
    only when judge_ownership() found it owned, and the rebase is read only after this attempt's failed landing."""
    if worker.owned:
        inside, _, dirty = tree_state(worker.path)
        seen = replace(seen, branch=inside, dirty=dirty)
    base = ticket.fields.get("Base", facts.feature_tip)
    if seen.tip:
        commit_sha(base, "Base")
        history = run(facts.primary, "log", "-z", "--format=%H %P%n%B", f"{base}..{seen.tip}")
        commits = [commit.split("\n", 1) for commit in history.split("\0") if commit]
        seen = replace(seen, commits=tuple(commit[0].strip() for commit in commits),
                       message=commits[0][1] if commits else None)
        if not sits_on(seen, base) and worker.current_failure:
            seen = observe_rebase(facts, ticket, seen)
    current = no_symlinks(worker_report(worker.path, ticket.id), facts.primary)
    if current.is_file():
        seen = replace(seen, current_report=current.read_bytes())
    archive = report_archive(facts, ticket, dispatch_attempt(ticket))
    if ticket.fields.get("Report"):
        absolute(ticket.fields["Report"], "Report")
        if archive.is_file():
            seen = replace(seen, archived_report=archive.read_bytes())
    if ticket.fields.get("Landing-Log"):
        log, sidecar = landing_log_files(facts, ticket)
        if log.is_file() and sidecar.is_file():
            seen = replace(seen, landing_exit=read(sidecar))
    return seen


def judge_worker(facts: Facts, ticket: Ticket, worker: Worker, seen: WorkerSeen) -> Worker:
    """Everything else dispatch, record and land check about a ticket's worker, from the second look. The
    branch and dirty checks apply only to an owned worker, and a message counts only for a branch of one commit."""
    if worker.owned:
        if seen.branch != worker.branch:
            worker.errors.append(f"worker is on another branch: {worker.path}")
        worker.dirty = bool(seen.dirty)
    check_branch_shape(facts, ticket, worker, seen)
    worker.planning_ids = planning_ids(facts, seen.message or "") if worker.count == 1 else ()
    load_reports(facts, ticket, worker, dispatch_attempt(ticket), seen)
    check_landing_log_files(facts, ticket, worker, seen)
    return worker


def check_landing_attempt(ticket: Ticket, worker: Worker, attempt: int) -> None:
    """Landing logs are named <id>-<attempt>-<candidate>.log; one for this attempt means it failed."""
    if not ticket.fields.get("Landing-Log"):
        return
    log = absolute(ticket.fields["Landing-Log"], "Landing-Log")
    match = re.match(rf"{re.escape(ticket.id)}-(0|[1-9]\d*)-.+\.log\Z", log.name)
    if not match or int(match[1]) > attempt:
        worker.errors.append(f"foreign Landing-Log attempt: {log}")
    else:
        worker.current_failure = int(match[1]) == attempt


def worker_registrations(facts: Facts, path: Path, branch: str) -> list[dict[str, str]]:
    """What Git's worktree list holds for the worker's path or for its branch. Only a path one of them
    names is looked into for a .git file, so the observer asks here as check_ownership() does."""
    return [item for item in facts.worktrees if Path(item["worktree"]).resolve() == path
            or item.get("branch") == f"refs/heads/{branch}"]


def check_ownership(facts: Facts, ticket: Ticket, worker: Worker, seen: WorkerSeen) -> bool:
    """Any recorded Worktree or Branch is this ticket's, and Git registers exactly that pair. True only when
    the path on disk is that worktree and nothing is wrong so far: then a command may run inside it."""
    fields, path, branch = ticket.fields, worker.path, worker.branch
    if fields.get("Stage") != Stage.NEW or fields.get("Worktree") or fields.get("Branch"):
        if fields.get("Worktree") != str(path) or fields.get("Branch") != branch:
            worker.errors.append(f"worker ownership differs: expected {path} on {branch}")
    registrations = worker_registrations(facts, path, branch)
    if registrations:
        worker.registered = True
        if (len(registrations) != 1 or registrations[0]["worktree"] != str(path)
                or registrations[0].get("branch") != f"refs/heads/{branch}"
                or "locked" in registrations[0]):
            worker.errors.append(f"foreign, locked or ambiguous registration: {path} / {branch}")
    if not seen.exists:
        return False
    if not worker.registered or not seen.git_file:
        worker.errors.append(f"foreign worker path: {path}")
    return not worker.errors


def check_branch_shape(facts: Facts, ticket: Ticket, worker: Worker, seen: WorkerSeen) -> None:
    """A worker branch sits at Base or one commit past it. After a failed landing the agent rebases
    it onto the new feature tip; that is accepted only when the patch is unchanged."""
    base = ticket.fields.get("Base", facts.feature_tip)
    worker.base = base
    if not worker.tip:
        return
    commit_sha(base, "Base")
    worker.count = len(seen.commits or ())
    if sits_on(seen, base):
        return
    if worker.current_failure and rebased_patch_matches(facts, ticket, seen):
        worker.base = facts.feature_tip
        worker.count = 1
    else:
        worker.errors.append(
            f"branch must be Base or one commit past Base with matching rebased patch: {worker.branch}")


def planning_ids(facts: Facts, message: str) -> tuple[str, ...]:
    """The ticket ids of this DAG and the ADR-<n> / AP-<n> tokens a commit message names. They are local
    bookkeeping: a commit ends up on GitHub, where work is referred to by PR number only. A token after
    a slash is a file name (docs/ADR-12.md), the stable pointer a message may need, so it is not one."""
    tokens = [*(re.escape(ticket.id) for ticket in facts.tickets), r"(?:ADR|AP)-\d+"]
    found = re.findall(rf"(?<![A-Za-z0-9_/-])(?:{'|'.join(tokens)})(?![A-Za-z0-9_-])", message)
    return tuple(sorted(set(found)))


def planning_ids_fix(worker: Worker) -> str:
    return (f"commit message names planning ids ({', '.join(worker.planning_ids)}); they are local bookkeeping "
            "and stay off GitHub, so amend the message to drop them")


def report_archive(facts: Facts, ticket: Ticket, attempt: str) -> Path:
    """Where land archives the report of one dispatch attempt."""
    return no_symlinks(facts.dag.parent / "reports" / f"{ticket.id}-{attempt}-report.md", facts.primary)


def load_reports(facts: Facts, ticket: Ticket, worker: Worker, attempt: str, seen: WorkerSeen) -> None:
    """The builder's report as read from the worker, or from the plan's archive once land copied it."""
    fields = ticket.fields
    current = no_symlinks(worker_report(worker.path, ticket.id), facts.primary)
    worker.current_report = seen.current_report
    report_path = fields.get("Report")
    if fields.get("Builder-Result", "").startswith(f"{Result.COMPLETE} ") and not report_path:
        worker.errors.append("missing required Report for COMPLETE")
    archive = report_archive(facts, ticket, attempt)
    worker.archive = archive
    if not report_path:
        return
    report = absolute(report_path, "Report")
    recorded = seen.current_report if report == current else seen.archived_report
    if report not in (current, archive):
        worker.errors.append(f"foreign Report: {report}")
    elif recorded is not None:
        worker.report = recorded
    elif seen.archived_report is not None:
        worker.report = seen.archived_report
    else:
        worker.errors.append(f"missing required Report and archive: {report}")
    if seen.archived_report is not None and worker.report != seen.archived_report:
        worker.errors.append(f"report archive collision: {archive}")


def landing_log_files(facts: Facts, ticket: Ticket) -> tuple[Path, Path]:
    """The recorded Landing-Log and its exit sidecar, both kept in the plan's reports/ directory."""
    reports = facts.dag.parent / "reports"
    log = no_symlinks(absolute(ticket.fields["Landing-Log"], "Landing-Log"), reports)
    return log, no_symlinks(Path(str(log) + ".exit"), reports)


def check_landing_log_files(facts: Facts, ticket: Ticket, worker: Worker, seen: WorkerSeen) -> None:
    """A recorded Landing-Log is a finished failure kept in the plan's reports/ directory."""
    if not ticket.fields.get("Landing-Log"):
        return
    log, _ = landing_log_files(facts, ticket)
    if seen.landing_exit is None:
        worker.errors.append(f"missing required Landing-Log: {log}")
    elif not re.fullmatch(r"[1-9]\d*\s*", seen.landing_exit):
        worker.errors.append(f"Landing-Log is not a finished failure: {log}")


def write_guard(facts: Facts) -> None:
    errors = [*facts.feature_errors, *facts.write_errors]
    if errors:
        raise TodoError("; ".join(errors))


def drive_write_check(facts: Facts, worktree: bool = True) -> None:
    """The drive-wide refusals for a verb that writes the plan but takes no worker (append, cancel):
    what dispatch's write_facts() reads and write_guard() raises, a caller inside a recorded worker among them.
    worktree=False leaves out the broken feature worktree, for cancel: it is how such a plan is wound down."""
    facts.write_errors.extend(drive_write_errors(facts, observe_write(facts)))
    write_guard(facts if worktree else replace(facts, feature_errors=()))


def build_brief(facts: Facts, ticket: Ticket, fields: dict[str, Any], resume: bool, rescope: bool) -> str:
    kind = "resume" if resume else "build"
    values: dict[str, str | None] = {
        "Ticket": str(ticket.path), "Worktree": fields["Worktree"], "Branch": fields["Branch"],
        "Base": fields["Base"], "Baseline log": facts.header["Baseline-Log"],
        "Report": str(worker_report(Path(fields["Worktree"]), ticket.id)),
        "PRD (if present)": str(facts.prd) if facts.prd else None,
        "DAG (if present)": str(facts.dag), "Exploration notes (if present)": None,
        "PRD / DAG (if present)": " ".join(str(path) for path in (facts.prd, facts.dag) if path),
        "Landing failure (if landing ejected it)": fields.get("Landing-Log"),
        "Re-scope": "yes" if rescope else "no",
    }
    # Named by attempt, so a resumed builder that writes nothing cannot leave the last attempt's line to record.
    result = Path(fields["Worktree"]) / ".agent-local/reviews" / f"{ticket.id}-{fields.get('Dispatches', '1')}-result.md"
    output = (fill_labels(template(facts.templates, kind), values).replace("<id>", ticket.id)
              .replace("<result-file>", str(result)))
    # These slots are for the builder to fill in its RESULT line, not for the helper.
    return require_filled(output, {"<Worktree>", "<Base>", "<full commit sha>", "<one-line reason>", "<ticket title>"})


def check_wave(facts: Facts, ids: list[str], selected: list[Ticket]) -> None:
    """Tickets run at the same time unless one is high Risk or two write overlapping Files, counting
    workers already out from an earlier dispatch. A high Risk ticket runs solo. A path a ticket only reads
    (VERIFY) is no conflict in Git, and each landing tests the combination."""
    active = [ticket for ticket in facts.tickets if ticket.fields.get("Worktree")
              and not ticket.fields.get("Landed") and ticket.fields.get("Stage") != Stage.CANCELLED
              and ticket.id not in ids]
    together = [*active, *selected]
    for i, left in enumerate(together):
        for right in together[i + 1:]:
            if left.id not in ids and right.id not in ids:
                continue
            if any(ticket.fields.get("Risk", "").lower() == "high" for ticket in (left, right)):
                raise TodoError(f"{left.id}, {right.id}: a high Risk ticket runs solo")
            if any(a == b or a.startswith(b + "/") or b.startswith(a + "/")
                   for a in facts.paths[left.id] for b in facts.paths[right.id]):
                raise TodoError(f"{left.id}, {right.id}: overlapping Files")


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


def check_dispatchable(facts: Facts, ticket: Ticket, worker: Worker) -> None:
    fields = ticket.fields
    stages = {item.id: item.fields.get("Stage") for item in facts.tickets}
    if ticket.gate:
        raise TodoError(f"{ticket.id}: a gate is reviewed with brief gate, not dispatched")
    if fields.get("Landed") or fields.get("Stage") not in {Stage.NEW, Stage.BUILD}:
        raise TodoError(f"{ticket.id}: dispatch requires NEW or unlanded BUILD")
    if cancelled := [dep for dep in fields.get("Depends-On", []) if stages.get(dep) == Stage.CANCELLED]:
        raise TodoError(f"{ticket.id}: depends on cancelled {', '.join(cancelled)}; "
                        "change its Depends-On or cancel it")
    if "Depends-On" not in fields or any(stages.get(dep) != Stage.COMPLETE for dep in fields["Depends-On"]):
        raise TodoError(f"{ticket.id}: Depends-On must be COMPLETE")
    check_form(ticket)
    if worker.errors:
        raise TodoError(f"{ticket.id}: " + "; ".join(worker.errors))
    if worker.current_failure and worker.base != facts.feature_tip:
        raise TodoError(f"{ticket.id}: after-wave rebase onto the feature tip is required before dispatch")


def observe_scope(facts: Facts, ticket: Ticket) -> tuple[str, str] | None:
    """Read only: what the feature worktree's tests/scope.py prints for the ticket's Files, as (stdout, stderr);
    None when the feature has no scope.py. scope.py only reads a path-to-test map: a selector, not a suite."""
    feature = Path(facts.header["Feature-Worktree"]).resolve()
    paths = [entry["path"] for entry in ticket.fields["Files"]]
    if not (feature / "tests/scope.py").is_file():
        return None
    result = process_run(feature, [sys.executable, "-B", str(feature / "tests/scope.py"), "--paths", *paths])
    if result.returncode != 0:
        raise TodoError(f"{ticket.id}: tests/scope.py exited {result.returncode}: {result.stderr.strip()}")
    return result.stdout, result.stderr


def covering_gaps(ticket: Ticket, answer: tuple[str, str] | None) -> list[str]:
    """Test paths that tests/scope.py's answer selects for the ticket's Files and Files omits;
    no scope.py means no check."""
    if answer is None:
        return []
    stdout, stderr = answer
    paths = [entry["path"] for entry in ticket.fields["Files"]]
    # A path no group covers selects every group: nothing specific to demand of Files.
    if "running everything" in stderr:
        return []
    tokens = [token for line in stdout.splitlines() if line.split(":", 1)[0] in {"pytest", "skills"}
              for token in line.split(":", 1)[1].split() if token != "all"]
    return [token for token in tokens
            if not any(path == token or path.startswith(token.rstrip("/") + "/") for path in paths)]


def resume_operation(ticket: Ticket, worker: Worker, rescope: bool, gone: bool) -> str:
    """For a BUILD ticket being dispatched again: "recover" to recut a missing worker from its branch,
    or "" to reuse the worker as it is. --gone is the agent's word that no builder still runs there."""
    fields = ticket.fields
    if not worker.tip:
        raise TodoError(f"{ticket.id}: missing owned branch {worker.branch}")
    returned = bool(fields.get("Builder-Result"))
    failed_review = outcome(fields.get("Review", "")) in FAILED_VERDICTS
    if returned and not (failed_review or rescope or worker.current_failure or worker.planning_ids
                         or outcome(fields["Builder-Result"]) in {Result.BUILD, Result.FAILED}):
        raise TodoError(f"{ticket.id}: returned ticket needs failed review, changed hash or landing failure")
    if worker.exists:
        return ""
    if not gone:
        raise TodoError(f"{ticket.id}: missing worker recovery needs --gone")
    return "recover"


def plan_dispatch(facts: Facts, ids: list[str], gone: bool = False) -> list[Change]:
    """Decide every selected ticket's dispatch before act_dispatch touches anything, so one refusal
    leaves the whole wave undispatched."""
    write_guard(facts)
    selected = selected_tickets(facts, ids)
    check_wave(facts, ids, selected)
    return [plan_one_dispatch(facts, ticket, gone) for ticket in selected]


def plan_one_dispatch(facts: Facts, ticket: Ticket, gone: bool) -> Change:
    """One ticket's dispatch change. A spike takes none of the worker path: its change is ticket
    fields and a brief, never a worktree or a branch."""
    if ticket.spike:
        return plan_spike(facts, ticket, gone)
    return plan_builder(facts, ticket, gone)


def plan_builder(facts: Facts, ticket: Ticket, gone: bool) -> Change:
    """A build ticket's dispatch change: the worktree operation act_dispatch performs ("" for none),
    the ticket fields it writes, and the brief it prints."""
    fields = ticket.fields
    worker = facts.workers[ticket.id]
    check_dispatchable(facts, ticket, worker)
    if gaps := facts.covering_gaps.get(ticket.id):
        raise TodoError(f"{ticket.id}: Files omits the tests covering its paths: {', '.join(gaps)}; add them as VERIFY or MODIFY")
    digest = ticket_hash(ticket)
    resume = fields["Stage"] == Stage.BUILD
    rescope = bool(fields.get("Ticket-Hash") and fields["Ticket-Hash"] != digest)
    if resume and not fields.get("Builder-Result") and not gone:
        return reprint_brief(facts, ticket, worker, rescope)
    if resume:
        operation = resume_operation(ticket, worker, rescope, gone)
    elif not (worker.tip or worker.exists or worker.registered):
        operation = "create"
    elif worker.tip == facts.feature_tip and worker.exists and worker.registered:
        # A create that stopped after `worktree add` but before the ticket write.
        operation = ""
    else:
        raise TodoError(f"{ticket.id}: path or branch collision: {worker.path} / {worker.branch}")
    if ticket.scratch_present:
        raise TodoError(f"{ticket.id}: retained scratch candidate; finish land cleanup before dispatch")
    # Only a gone builder's uncommitted work on the same Base may be resumed in place.
    resumable_wip = (resume and gone and not fields.get("Builder-Result", "").startswith(f"{Result.COMPLETE} ")
                     and worker.base == fields.get("Base") and not operation)
    if worker.dirty and not resumable_wip:
        raise TodoError(f"{ticket.id}: worker is dirty: {worker.path}")
    updates: dict[str, str | None] = {
        "Stage": Stage.BUILD, "Worktree": str(worker.path), "Branch": worker.branch,
        "Base": worker.base if resume else facts.feature_tip, "Dispatched-At": facts.now,
        "Dispatches": str(int(fields.get("Dispatches", "0")) + 1), "Ticket-Hash": digest,
    }
    if resume:
        updates.update({"Builder-Result": None, "Report": None, "Review": None})
    updated_text(ticket, updates)
    output = build_brief(facts, ticket, {**fields, **updates}, resume, rescope)
    return Change(ticket, updates, operation, output)


def reprint_brief(facts: Facts, ticket: Ticket, worker: Worker, rescope: bool) -> Change:
    """The dispatch that changes nothing: the builder may still be running, so its brief prints again."""
    fields = ticket.fields
    if not worker.tip:
        raise TodoError(f"{ticket.id}: missing owned branch {worker.branch}")
    if not worker.exists:
        raise TodoError(f"{ticket.id}: missing worker; confirm builder gone with --gone")
    output = build_brief(facts, ticket, fields, int(fields.get("Dispatches", "1")) > 1, rescope)
    return Change(ticket, {}, output=output)


def plan_spike(facts: Facts, ticket: Ticket, gone: bool) -> Change:
    """A spike's dispatch: the same gates as a build's, but no worktree, branch or Base - the ticket's
    fields and the brief are the whole change. In flight it reprints its brief; --gone or a return
    starts it again with a new count and a fresh box."""
    fields = ticket.fields
    check_dispatchable(facts, ticket, facts.workers[ticket.id])
    if fields["Stage"] == Stage.BUILD and not fields.get("Builder-Result") and not gone:
        return Change(ticket, {}, output=spike_brief(facts, ticket, fields))
    updates: dict[str, str | None] = {
        "Stage": Stage.BUILD, "Dispatched-At": facts.now,
        "Dispatches": str(int(fields.get("Dispatches", "0")) + 1), "Ticket-Hash": ticket_hash(ticket),
    }
    if fields["Stage"] == Stage.BUILD:
        updates.update({"Builder-Result": None, "Report": None})
    updated_text(ticket, updates)
    return Change(ticket, updates, output=spike_brief(facts, ticket, {**fields, **updates}))


def spike_brief(facts: Facts, ticket: Ticket, fields: dict[str, Any]) -> str:
    """The brief a spike's dispatch prints: where to read, the note to write, its box and its result
    file, named by attempt as a gate's is."""
    reports = facts.dag.parent / "reports"
    values: dict[str, str | None] = {
        "Ticket": str(ticket.path),
        "Feature worktree": f"{required(facts.header, 'Feature-Worktree')} at "
                            f"{commit_sha(facts.feature_tip, 'Feature tip')}",
        "Note": str(reports / f"{ticket.id}-note.md"),
        "Time box": fields.get("Time-Box"),
        "PRD / DAG (if present)": " ".join(str(path) for path in (facts.prd, facts.dag) if path),
    }
    result = reports / f"{ticket.id}-{fields.get('Dispatches', '1')}-result.md"
    output = (fill_labels(template(facts.templates, "spike"), values).replace("<id>", ticket.id)
              .replace("<result-file>", str(result)))
    return require_filled(output, {"<one-line answer>", "<one-line reason>"})


def act_dispatch(facts: Facts, changes: list[Change]) -> str:
    """Apply planned dispatches one ticket at a time, re-gathering first so a moved branch or edited
    ticket refuses instead of being overwritten. Git changes come before the ticket write."""
    for change in changes:
        if not change.updates:
            continue
        ticket = change.ticket
        fresh = gather(facts.dag)
        gather_write(fresh, [ticket.id])
        write_guard(fresh)
        worker = fresh.workers[ticket.id]
        if (worker != facts.workers[ticket.id]
                or fresh.workers_seen.get(ticket.id) != facts.workers_seen.get(ticket.id)
                or fresh.feature_tip != facts.feature_tip):
            raise TodoError(f"{ticket.id}: git facts changed before dispatch")
        if read(ticket.path) != ticket.text:
            raise TodoError(f"{ticket.id}: ticket changed before dispatch")
        if worker.report is not None and worker.archive is not None:
            archive_bytes(worker.archive, worker.report, facts.dag.parent / "reports")
        if change.operation == "create":
            run(facts.primary, "worktree", "add", "-b", worker.branch, str(worker.path), facts.feature_tip)
        elif change.operation == "recover":
            if worker.registered:
                run(facts.primary, "worktree", "remove", str(worker.path))
            run(facts.primary, "worktree", "add", str(worker.path), worker.branch)
        atomic_write(ticket.path, updated_text(ticket, change.updates).encode())
    return "\n".join(change.output for change in changes)


def session_env() -> tuple[str, str]:
    """(harness, session) the drive's agent exported to the command it spawned, or ("", "") when none
    did: the record is then written without the agent's two fields. The same three names, in the same
    order, as av/av.py's session_env() reads them - link-ok: skills/ may not import av; the board's
    copy also falls back to the harness's process, which a bead step never starts."""
    for name, var in (("claude", "CLAUDE_CODE_SESSION_ID"), ("opencode", "OPENCODE_SESSION_ID"),
                      ("codex", "CODEX_THREAD_ID")):
        if os.environ.get(var):
            return name, os.environ[var]
    return "", ""


def bead_warning(who: str, step: str, reason: str) -> None:
    print(f"todo: warning: {who}: bead step '{step}' did not happen: {reason}", file=sys.stderr)


def after_the_verb(steps: Callable[..., None]) -> Callable[..., None]:
    """The bead steps of a verb run once its own work is written, and nothing in them may undo that:
    whatever they raise, a fault of this code included, becomes one warning line and the verb ends as it would have."""

    @wraps(steps)
    def run(*args: Any) -> None:
        try:
            steps(*args)
        except Exception as exc:  # noqa: BLE001 - the verb's result is already decided
            print(f"todo: warning: bead steps stopped: {type(exc).__name__}: {exc}", file=sys.stderr)

    return run


def bead_steps(facts: Facts, ticket: Ticket, bead: str, *steps: tuple[str, ...]) -> bool:
    """Run steps of beads.py on a ticket's bead, each given as its name and the texts it takes, in order
    up to the first that does not happen. That one gets the verb's one warning line for the ticket;
    nothing is raised, so the verb ends as it would have. Whether every step happened."""
    if not bead:
        bead_warning(ticket.id, steps[0][0], "the ticket records no Bead")
        return False
    run = tracker(facts.primary)
    if not_this_plans(facts, run, bead):
        bead_warning(ticket.id, steps[0][0], "the bead is not under this plan's epic")
        return False
    for name, *texts in steps:
        did = getattr(projection(), name)(run, bead, *texts)
        if not did.happened:
            bead_warning(ticket.id, name, did.reason)
            return False
    return True


def not_this_plans(facts: Facts, run: Any, bead: str) -> bool:
    """Whether the tracker holds `bead` under another plan's epic: a ticket file copied from a recut plan
    still names that plan's bead, and no verb writes to it. A bead the tracker does not hold, or one with
    no parent, is the step's own to answer for."""
    parent = projection().look(run, [bead]).beads.get(bead, {}).get("parent")
    held = projection().look(run, [parent]).beads.get(parent) if parent else None
    spec = os.path.relpath(facts.dag, facts.primary)
    return held is not None and (held.get("spec_id") != spec or held.get("issue_type") != "epic")


def plan_epic(run: Any, spec: str) -> Any:
    """The plan's epic as a step of beads.py, found and never made: only a dispatch makes one."""

    def find_only(args: list[str]) -> tuple[bool, str]:
        # epic() makes the epic it does not find; refused here, that create is its answer.
        return (False, "the plan has no epic; dispatching a ticket makes it") if args[:1] == ["create"] else run(args)

    return projection().epic(find_only, spec, "")


def new_bead(facts: Facts, run: Any, epic: str, ticket: Ticket) -> str:
    """A bead for a ticket that has none, under the plan's epic, and its id recorded on the ticket as a
    write of its own. Both specs are paths relative to the primary, which is how the board finds the files.
    "" when a step did not happen, after its warning."""
    made = projection().ticket(run, epic, os.path.relpath(ticket.path, facts.primary),
                               f"{ticket.id}: {ticket.fields.get('title', ticket.id)}")
    if not made.happened:
        bead_warning(ticket.id, "create", made.reason)
        return ""
    return record_bead(ticket, made.bead)


def record_bead(ticket: Ticket, bead: str) -> str:
    """Remember the tracker's id on the ticket after creating or recovering its bead."""
    try:
        text = read(ticket.path)
        written = replace(ticket, text=text, fields=parse_ticket(text))
        atomic_write(ticket.path, updated_text(written, {"Bead": bead}).encode())
    except (TodoError, OSError) as exc:
        bead_warning(ticket.id, "Bead field", f"{bead} is not on the ticket: {exc}")
        return ""
    return bead


def plan_beads(facts: Facts, run: Any) -> dict[str, str]:
    """ticket id -> its bead, for every non-gate ticket of the plan: the one its ticket names, or one
    made now under the plan's epic, which is found or made at the first ticket that needs it."""
    held: dict[str, str] = {}
    epic: Any = None
    for ticket in facts.tickets:
        if ticket.gate or ticket.fields.get("Stage") == Stage.CANCELLED:
            continue
        if bead := ticket.fields.get("Bead"):
            held[ticket.id] = bead
            continue
        if epic is None:
            epic = projection().epic(run, os.path.relpath(facts.dag, facts.primary),
                                     os.path.relpath(facts.dag.parent, facts.primary / ".agent-local/plan"))
            if not epic.happened:
                # No epic parents no bead: warn once for the ticket that asked, and let the
                # Depends-On wiring still try what it can.
                bead_warning(ticket.id, "epic", epic.reason)
        if epic.happened and (bead := new_bead(facts, run, epic.bead, ticket)):
            held[ticket.id] = bead
    return held


def wire_depends(facts: Facts, run: Any, held: dict[str, str]) -> None:
    """Each Depends-On pair of the plan as a `blocks` edge between the two tickets' beads (`held`)."""
    by_id = {ticket.id: ticket for ticket in facts.tickets}
    for ticket in facts.tickets:
        for dep in ticket.fields.get("Depends-On", []):
            if (ticket.gate or by_id[dep].gate
                    or Stage.CANCELLED in {ticket.fields.get("Stage"), by_id[dep].fields.get("Stage")}):
                continue  # a gate is never dispatched, and a cancelled ticket is out of the drive
            if ticket.id in held and dep in held:
                edge = projection().depend(run, held[ticket.id], held[dep])
                if not edge.happened:
                    bead_warning(ticket.id, "depend", edge.reason)
            else:
                missing = ticket.id if ticket.id not in held else dep
                bead_warning(ticket.id, "depend", f"{missing} records no Bead; retried at the next dispatch")


@after_the_verb
def dispatch_beads(facts: Facts, changes: list[Change]) -> None:
    """After dispatch wrote its tickets: the whole plan projected - the epic, a bead for every
    non-gate ticket that names none, and each Depends-On pair as a `blocks` edge - then the
    dispatched tickets' beads held, each with the drive's run record beside the claim: which
    worktree and branch the ticket's builder works in and the session that drives it, so the board
    names the agent that holds it. A reprinted brief changed no ticket and gets no claim."""
    run = tracker(facts.primary)
    held = plan_beads(facts, run)
    wire_depends(facts, run, held)
    harness, session = session_env()
    for change in changes:
        if change.updates and (bead := held.get(change.ticket.id)):
            fields = {**change.ticket.fields,
                      **{key: item for key, item in change.updates.items() if item is not None}}
            bead_steps(facts, change.ticket, bead, ("claim",), ("record_run",
                       fields.get("Worktree", ""), fields.get("Branch", ""),
                       facts.header["Feature-Branch"], harness, session))


def parse_records(message: str) -> list[Record]:
    """The record lines at the end of an agent's final message. Only trailing lines count, so a
    builder quoting an example RESULT line mid-report cannot record it."""
    records = []
    patterns = {
        "RESULT": rf"RESULT: ([A-Za-z0-9_-]+) ({'|'.join(Result)}) (.+)",
        "VERDICT": rf"# VERDICT ([A-Za-z0-9_-]+): ({'|'.join(Verdict)})",
        "GATE": rf"GATE ([A-Za-z0-9_-]+): ({'|'.join(Gate)})",
        "STAGE": rf"STAGE ([A-Za-z0-9_-]+): ({Stage.FAILED}|{Stage.BLOCKED}) (.+)",
    }
    for line in reversed(message.rstrip().splitlines()):
        found = [(role, match) for role, pattern in patterns.items()
                 if (match := re.fullmatch(pattern, line))]
        if not found:
            if line.startswith(("RESULT:", "# VERDICT ", "GATE ", "STAGE ")):
                raise TodoError(f"malformed record line: {line}")
            break
        role, match = found[0]
        ticket_id, outcome = match[1], match[2]
        detail = match[3] if match.lastindex == 3 else ""
        identifier(ticket_id)
        if any(ord(char) < 32 for char in detail) or (detail and not detail.strip()):
            raise TodoError("record detail must be a single line without controls")
        records.append(Record(role, ticket_id, outcome, detail, line))
    if not records:
        raise TodoError("no recognized trailing record line")
    records.reverse()
    if len({record.role for record in records}) != 1:
        raise TodoError("mixed record roles; record builder, reviewer, gate and orchestrator messages separately")
    unique: dict[str, Record] = {}
    for record in records:
        if record.id in unique and unique[record.id] != record:
            raise TodoError(f"{record.id}: conflicting trailing records")
        unique[record.id] = record
    return list(unique.values())


def result_updates(facts: Facts, ticket: Ticket, record: Record) -> tuple[dict[str, str | None], str]:
    fields = ticket.fields
    worker = facts.workers[record.id]
    updates: dict[str, str | None] = {}
    note = ""
    if ticket.gate or fields.get("Stage") != Stage.BUILD:
        raise TodoError(f"{ticket.id}: RESULT needs a dispatched builder")
    result = f"{record.outcome} {record.detail}"
    previous = without_time(fields.get("Builder-Result", ""))
    if previous.startswith(f"{Result.COMPLETE} ") and previous != result:
        raise TodoError(f"{ticket.id}: redispatch before replacing a recorded COMPLETE")
    if record.outcome == Result.COMPLETE:
        errors = list(worker.errors)
        if not SHA.fullmatch(record.detail) or record.detail != worker.tip:
            errors.append("COMPLETE sha is not the owned branch tip")
        if not worker.exists or not worker.registered or worker.count != 1 or worker.base != fields.get("Base"):
            errors.append("owned Worktree must contain exactly one commit past recorded Base")
        if worker.dirty:
            errors.append(f"Worktree is not clean: {worker.path}")
        if worker.current_report is None:
            errors.append("builder Report file is missing")
        if worker.planning_ids:
            errors.append(planning_ids_fix(worker))
        digest = fields.get("Ticket-Hash")
        if digest:
            if digest != ticket_hash(ticket):
                errors.append("Ticket-Hash changed since dispatch")
        else:
            note = "; Ticket-Hash absent: comparison skipped"
        if errors:
            reason = "; ".join(errors)
            raise TodoError(f"{ticket.id}: {reason}\nRESULT: {ticket.id} BUILD {reason}")
    elif worker.errors:
        note = "; " + "; ".join(worker.errors)
    if previous != result:
        updates["Builder-Result"] = f"{result} ({facts.now})"
        if worker.current_report is not None:
            updates["Report"] = str(worker_report(worker.path, ticket.id))
    return updates, note


def review_updates(facts: Facts, ticket: Ticket, record: Record) -> dict[str, str | None]:
    """A reviewer VERDICT or gate GATE line. A pass is final; a gate PASS also completes the gate."""
    fields = ticket.fields
    previous = without_time(fields.get("Review", ""))
    if previous in {Verdict.VERIFIED, Gate.PASS} and previous != record.outcome:
        raise TodoError(f"{ticket.id}: cannot change away from {previous}")
    updates: dict[str, str | None] = {}
    if record.role == "VERDICT":
        complete = without_time(fields.get("Builder-Result", "")).split()
        if (ticket.gate or fields.get("Stage") != Stage.BUILD or len(complete) != 2
                or complete[0] != Result.COMPLETE or not SHA.fullmatch(complete[1])):
            raise TodoError(f"{ticket.id}: verdict needs an earlier COMPLETE")
    else:
        if not ticket.gate:
            raise TodoError(f"{ticket.id}: GATE needs a gate ticket")
        stages = {item.id: item.fields.get("Stage") for item in facts.tickets}
        deps = [dep for dep in fields.get("Depends-On") or [] if stages[dep] != Stage.CANCELLED]
        if not deps or any(stages[dep] != Stage.COMPLETE for dep in deps):
            raise TodoError(f"{ticket.id}: gate needs COMPLETE dependencies")
        if fields.get("Stage") not in {Stage.NEW, Stage.COMPLETE}:
            raise TodoError(f"{ticket.id}: gate needs NEW or previously passed COMPLETE")
        if fields.get("Stage") == Stage.COMPLETE and previous != Gate.PASS:
            raise TodoError(f"{ticket.id}: COMPLETE gate has no recorded PASS")
        if previous != record.outcome:
            updates["Stage"] = Stage.COMPLETE if record.outcome == Gate.PASS else Stage.NEW
            if record.outcome == Gate.PASS:
                updates["Completed-At"] = facts.now
    if previous != record.outcome:
        updates["Review"] = f"{record.outcome} ({facts.now})"
    return updates


def stage_updates(ticket: Ticket, record: Record) -> dict[str, str | None]:
    """The orchestrator's own FAILED or BLOCKED decision; BLOCKED carries the command that unblocks it."""
    fields = ticket.fields
    if fields.get("Stage") == Stage.CANCELLED:
        raise TodoError(f"{ticket.id}: cannot change a cancelled ticket")
    if fields.get("Stage") == Stage.COMPLETE or fields.get("Landed"):
        raise TodoError(f"{ticket.id}: cannot change a completed or landed ticket")
    updates: dict[str, str | None] = {"Stage": record.outcome, "Blocked-By": None, "Unblock-Check": None}
    if record.outcome == Stage.BLOCKED:
        parts = record.detail.split(" UNBLOCK-CHECK ")
        if len(parts) != 2 or not all(part.strip() for part in parts):
            raise TodoError(f"{ticket.id}: BLOCKED needs reason UNBLOCK-CHECK command")
        updates.update({"Blocked-By": parts[0], "Unblock-Check": parts[1]})
    return {key: item for key, item in updates.items() if fields.get(key) != item}


def spike_result_updates(facts: Facts, ticket: Ticket, record: Record) -> tuple[dict[str, str | None], str]:
    """A spike's RESULT line: a COMPLETE one completes the ticket with its note as Report, but only
    while the note is written and not empty. A BUILD or FAILED line is recorded as a builder's is."""
    fields = ticket.fields
    result = f"{record.outcome} {record.detail}"
    if without_time(fields.get("Builder-Result", "")) == result:
        return {}, ""
    if fields.get("Stage") != Stage.BUILD:
        raise TodoError(f"{ticket.id}: RESULT needs a dispatched builder")
    if record.outcome != Result.COMPLETE:
        return {"Builder-Result": f"{result} ({facts.now})"}, ""
    digest = fields.get("Ticket-Hash")
    if digest and digest != ticket_hash(ticket):
        raise TodoError(f"{ticket.id}: Ticket-Hash changed since dispatch; dispatch the spike again")
    note, content = facts.spike_notes[ticket.id]
    if content is None or not content.strip():
        reason = f"the spike's note is missing or empty: {note}"
        raise TodoError(f"{ticket.id}: {reason}\nRESULT: {ticket.id} BUILD {reason}")
    return ({"Builder-Result": f"{result} ({facts.now})", "Report": str(note),
             "Stage": Stage.COMPLETE, "Completed-At": facts.now}, "")


def record_updates(facts: Facts, ticket: Ticket, record: Record) -> tuple[dict[str, str | None], str]:
    """The updates one record line makes of one ticket, with a note for record to print. A spike
    answers only RESULT: it ends in a note, so a review or a verdict on one is refused."""
    if ticket.spike and record.role in {"VERDICT", "GATE"}:
        raise TodoError(f"{ticket.id}: a spike ends in a note, not a review")
    if record.role == "RESULT":
        rule = spike_result_updates if ticket.spike else result_updates
        return rule(facts, ticket, record)
    if record.role in {"VERDICT", "GATE"}:
        return review_updates(facts, ticket, record), ""
    if record.role == "STAGE":
        return stage_updates(ticket, record), ""
    raise TodoError(f"unsupported record role: {record.role}")


def plan_record(facts: Facts, records: list[Record]) -> list[Change]:
    write_guard(facts)
    selected_tickets(facts, [record.id for record in records])
    tickets = {ticket.id: ticket for ticket in facts.tickets}
    changes = []
    for record in records:
        ticket = tickets[record.id]
        updates, note = record_updates(facts, ticket, record)
        updated_text(ticket, updates)
        output = f"{record.line}: {'recorded' if updates else 'unchanged'}{note}\n"
        changes.append(Change(ticket, updates, output=output))
    return changes


def act_record(facts: Facts, changes: list[Change], records: list[Record]) -> str:
    """Replan from fresh facts and write only if the plan is identical; nothing is written otherwise."""
    fresh = gather(facts.dag)
    gather_write(fresh, [record.id for record in records], records)
    fresh.now = facts.now
    confirmed = plan_record(fresh, records)
    if confirmed != changes or fresh.workers != facts.workers or fresh.feature_tip != facts.feature_tip:
        raise TodoError("facts changed before recording")
    for change in changes:
        if change.updates:
            if read(change.ticket.path) != change.ticket.text:
                raise TodoError(f"{change.ticket.id}: ticket changed before recording")
            atomic_write(change.ticket.path, updated_text(change.ticket, change.updates).encode())
    return "".join(change.output for change in changes)


@after_the_verb
def record_beads(facts: Facts, changes: list[Change], records: list[Record]) -> None:
    """After record wrote its tickets: a ticket the orchestrator's FAILED or BLOCKED line changed says so
    on its bead and lets it go, and a spike that answered has its bead closed with the answer.
    A gate has no bead: it is never dispatched."""
    for change, item in zip(changes, records, strict=True):
        bead_steps_for_record(facts, change, item)


def bead_steps_for_record(facts: Facts, change: Change, item: Record) -> None:
    """The bead steps one recorded line owes: a completed spike's close, a failed or blocked
    ticket's note and release."""
    if item.role == "RESULT" and item.outcome == Result.COMPLETE and change.ticket.spike:
        bead_steps(facts, change.ticket, change.ticket.fields.get("Bead", ""),
                   ("close", f"{SPIKE_ANSWERED}{item.detail}"))
    if item.role == "STAGE" and change.updates and not change.ticket.gate:
        bead_steps(facts, change.ticket, change.ticket.fields.get("Bead", ""),
                   ("note", f"{item.outcome}: {item.detail}"), ("release",))


def scratch_beside(worker: Path) -> Path:
    """Where a worker's scratch goes, by name alone."""
    return worker.with_name(worker.name + "-land")


def scratch_path(facts: Facts, ticket: Ticket) -> Path:
    """The disposable worktree where land picks and the agent tests a candidate, beside the worker."""
    worker, _ = worker_identity(facts, ticket)
    return no_symlinks(scratch_beside(worker), facts.primary)


def archive_bytes(path: Path, data: bytes, root: Path) -> None:
    no_symlinks(path, root)
    if path.exists():
        if path.read_bytes() != data:
            raise TodoError(f"archive collision: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        atomic_write(path, data, exclusive=True)
    except FileExistsError:
        no_symlinks(path, root)
        if path.read_bytes() != data:
            raise TodoError(f"archive collision: {path}") from None


def archive_beside(report: Path, archive: Path, root: Path) -> None:
    """Copy what the builder left beside its report (a screenshot the pull request needs, its result file)
    into the plan's reports/, under one folder for this attempt: land removes the worktree next, and a plan
    lost its screenshots that way. A link is neither followed nor copied: what it points at is not the
    builder's to hand over. Running again is safe: the same bytes are the archive already."""
    kept = archive.with_name(archive.name.removesuffix("-report.md") + "-files")
    for folder, _, names in sorted(os.walk(report.parent)):
        for name in sorted(names):
            path = Path(folder) / name
            if path != report and path.is_file() and not path.is_symlink():
                archive_bytes(kept / path.relative_to(report.parent), path.read_bytes(), root)


def land_fields(ticket: Ticket, updates: dict[str, str | None]) -> None:
    if read(ticket.path) != ticket.text:
        raise TodoError(f"{ticket.id}: ticket changed during landing")
    if all(ticket.fields.get(key) == item for key, item in updates.items()):
        return
    text = updated_text(ticket, updates)
    atomic_write(ticket.path, text.encode())
    ticket.text, ticket.fields = text, parse_ticket(text)


class Step(StrEnum):
    """One step of a landing; land runs the one the rules name and asks again. A passing landing takes them top
    to bottom; a failing log takes FAILED_LOG in place of PROMOTE and LANDED, and ends at EJECT."""
    SCRATCH = "create the scratch"
    PICK = "pick"
    TEST = "ask for the test run"
    EVIDENCE = "archive the evidence"
    FAILED_LOG = "record the failed log"
    PROMOTE = "promote"
    LANDED = "record Landed"
    REPORT = "archive the report"
    REMOVE_SCRATCH = "remove the scratch"
    EJECT = "keep the ejected worker"
    REMOVE_WORKER = "remove the worker"
    DELETE_BRANCH = "delete the branch"
    COMPLETE = "complete"


T = TypeVar("T")


def known(value: T | None) -> T:
    """A value the observer reads, or an earlier rule requires, before the code that asks for it runs.
    None here is a bug in this script, not a state of the landing, so it is not a refusal."""
    if value is None:
        raise AssertionError("landing value used before it was read")
    return value


def landing_failure(ticket: Ticket, worker: Worker) -> str | None:
    """The recorded Landing-Log when it is this dispatch attempt's failure, else None. The worker is judged
    once per land call, so a failure this call records does not change the answer."""
    return ticket.fields.get("Landing-Log") if worker.current_failure else None


def scratch_listed(scratch: Path, seen: LandingSeen) -> bool:
    """Whether Git lists the scratch, and nothing else at its path, as the detached, unlocked worktree
    land adds: the one case in which the path is looked into for a .git file."""
    return (len(seen.listed) == 1 and seen.listed[0]["worktree"] == str(scratch)
            and "detached" in seen.listed[0] and "locked" not in seen.listed[0])


def scratch_owned(scratch: Path, seen: LandingSeen) -> bool:
    """Whether the scratch is the detached, unlocked worktree land adds: the one case in which a
    command may run inside it."""
    return scratch_listed(scratch, seen) and bool(seen.git_file)


def scratch_tip(scratch: Path, seen: LandingSeen) -> str:
    """The retained scratch's commit, or "" when there is no scratch. A scratch land removed in this
    call still names the commit it held: the candidate does not change when its scratch goes."""
    if not seen.listed and not seen.exists:
        return seen.tip or ""
    if not scratch_owned(scratch, seen):
        raise TodoError(f"foreign, missing or locked scratch: {scratch}")
    if seen.dirty:
        raise TodoError(f"dirty scratch: {scratch}")
    return known(seen.tip)


def landing_candidate(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> str:
    """The commit to test and promote. A rerun finds it from the retained scratch, the Landed field or
    the failed log's name; "" when none of them has it, so a scratch must be added for the pick."""
    attempt = ticket.fields.get("Dispatches", "0")
    landed, failure = ticket.fields.get("Landed", ""), landing_failure(ticket, worker)
    candidate = scratch_tip(scratch_beside(worker.path), seen)
    if not candidate and landed:
        candidate = landed.split()[0]
    if not candidate and failure:
        match = re.fullmatch(rf"{re.escape(ticket.id)}-{attempt}-([0-9a-f]{{40,64}})\.log", Path(failure).name)
        if not match:
            raise TodoError("failed landing has no owned candidate identity")
        candidate = match[1]
    if not candidate:
        if log:
            raise TodoError("missing scratch candidate; refusing supplied log")
        if not worker.exists or not worker.tip:
            raise TodoError("missing worker; dispatch --gone before landing")
        if worker.planning_ids:
            raise TodoError(f"{planning_ids_fix(worker)}: dispatch --gone, then record and review the amended commit")
    return candidate


def landing_archive(facts: Facts, ticket: Ticket, candidate: str) -> Path:
    """Where a candidate's landing log is archived: one name per dispatch attempt and commit."""
    return facts.dag.parent / "reports" / f"{ticket.id}-{ticket.fields.get('Dispatches', '0')}-{candidate}.log"


def single_parent_patches(ticket: Ticket, seen: LandingSeen) -> bool:
    """Whether the reviewed commit sits on Base and the candidate on one parent: what a pick leaves,
    and the only shape whose diffs are read."""
    return seen.reviewed_parents == (ticket.fields["Base"],) and len(seen.candidate_parents or ()) == 1


def carries_reviewed_patch(ticket: Ticket, seen: LandingSeen) -> bool:
    """Whether the candidate's diff is byte-for-byte the reviewed commit's diff. Full diffs, not
    patch-ids, so whitespace the reviewer saw cannot change on the way to the feature branch."""
    return (single_parent_patches(ticket, seen) and bool(seen.reviewed_diff)
            and seen.reviewed_diff == seen.candidate_diff)


def candidate_patch(ticket: Ticket, seen: LandingSeen) -> str:
    """The candidate's parent, once the candidate is the reviewed patch on it."""
    if not single_parent_patches(ticket, seen):
        raise TodoError("candidate or reviewed commit is not a single-parent patch")
    if not carries_reviewed_patch(ticket, seen):
        raise TodoError("candidate does not contain the exact reviewed patch")
    return known(seen.candidate_parents)[0]


def evidence_log(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> Path | None:
    """The log this landing rests on: the one supplied, else on a rerun the evidence already archived
    or the recorded failure. None when the candidate still needs its test run."""
    if log is not None:
        return log
    if seen.archived:
        return landing_archive(facts, ticket, landing_candidate(facts, ticket, worker, seen, log))
    if failure := landing_failure(ticket, worker):
        return Path(failure)
    if seen.promoted:
        raise TodoError("promoted candidate lacks archived passing evidence")
    return None


def evidence_files(facts: Facts, log: Path) -> tuple[Path, Path]:
    """A landing log and its exit sidecar, which both stay in the plan's reports/ directory."""
    root = facts.dag.parent / "reports"
    no_symlinks(absolute(str(log), "landing log"), root)
    return log, no_symlinks(Path(str(log) + ".exit"), root)


def evidence_failed(seen: LandingSeen) -> bool:
    """Whether the test run failed, from a finished longrun.sh log of the candidate: its first line is
    state=<tree> for the tree it tested, and its .exit sidecar holds the exit code once the run ends."""
    data, exit_data = known(seen.log), known(seen.log_exit)
    if not data.splitlines() or data.splitlines()[0] != f"state={known(seen.tree)}".encode():
        raise TodoError("stale or unknown landing log state")
    if not re.fullmatch(rb"(?:0|[1-9]\d*)\n?", exit_data):
        raise TodoError("landing log needs a finished numeric exit sidecar")
    failed = bool(int(exit_data))
    if seen.promoted and failed:
        raise TodoError("promoted candidate requires archived passing evidence")
    return failed


def unedited(ticket: Ticket, edited: bool | None) -> None:
    """Refuse a ticket file that changed under land, where land is due to record a field in it."""
    if known(edited):
        raise TodoError(f"{ticket.id}: ticket changed during landing")


def cleanup_registered(caller: Path, worktrees: Sequence[dict[str, str]], path: Path, branch: str = "") -> bool:
    """Whether Git registers the owned worktree at path. Refuses the caller's own directory, a nested
    worktree, and a registration that is locked or not on branch (detached, for the scratch)."""
    safety = tidy_safety()
    if safety.inside(str(caller), str(path)):
        raise TodoError(f"caller is inside cleanup path: {path}")
    registrations = [item for item in worktrees if Path(item["worktree"]).resolve() == path]
    if any(safety.inside(item["worktree"], str(path)) and Path(item["worktree"]).resolve() != path
           for item in worktrees):
        raise TodoError(f"nested worktree under {path}")
    if registrations:
        item = registrations[0]
        if (len(registrations) != 1 or "locked" in item or item["worktree"] != str(path)
                or (item.get("branch") != f"refs/heads/{branch}" if branch else "detached" not in item)):
            raise TodoError(f"foreign or locked cleanup registration: {path}")
    return bool(registrations)


def cleanup_guard(worktrees: Sequence[dict[str, str]], removal: RemovalSeen, path: Path, expected: str,
                  branch: str = "") -> bool:
    """Whether an owned worktree exists to remove, refusing if removal could lose anything: commits
    past expected, dirty files, durable .agent-local state, a nested worktree or a process inside."""
    registered = cleanup_registered(removal.caller, worktrees, path, branch)
    if not removal.exists:
        return registered
    if not registered or not removal.git_file:
        raise TodoError(f"foreign cleanup path: {path}")
    if removal.head != expected:
        raise TodoError(f"unlanded commits at {path}")
    if removal.dirty:
        raise TodoError(f"dirty cleanup path: {path}")
    if removal.durable:
        raise TodoError(f"durable local state at {path}: {', '.join(removal.durable)}")
    inside = [f"{command} (pid {pid})" for pid, command, cwd in known(removal.live) if tidy_safety().inside(cwd, str(path))]
    if inside:
        raise TodoError(f"live process under {path}: {', '.join(inside)}; todo.py reap ends them")
    return True


def check_landable(facts: Facts, ticket: Ticket, worker: Worker) -> str:
    """Refuse anything but one VERIFIED ticket whose reviewed commit is still the worker's.
    Returns the recorded Landed value, which is set once the feature has been fast-forwarded."""
    fields = ticket.fields
    if worker.errors:
        raise TodoError("; ".join(worker.errors))
    if (ticket.gate or fields.get("Stage") not in {Stage.BUILD, Stage.COMPLETE}
            or outcome(fields.get("Review", "")) != Verdict.VERIFIED):
        raise TodoError("land requires a VERIFIED worker")
    if fields.get("Ticket-Hash") and fields["Ticket-Hash"] != ticket_hash(ticket):
        raise TodoError("Ticket-Hash changed; review the current scope")
    review_values(facts, ticket)
    reviewed = reviewed_commit(ticket)
    if worker.dirty or worker.tip and (worker.tip != reviewed or worker.count != 1):
        raise TodoError("worker is dirty or its reviewed commit changed")
    landed = fields.get("Landed", "")
    if not worker.tip and not landed:
        raise TodoError("missing owned worker branch before landing")
    if landed and not re.fullmatch(rf"[0-9a-f]{{40,64}} on {re.escape(facts.header['Feature-Branch'])}", landed):
        raise TodoError("invalid Landed identity")
    return landed


# The landing rules, in the order STAGES runs them. Each names its step, refuses, or returns None for the next rule.

def scratch_step(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> Step | None:
    return None if landing_candidate(facts, ticket, worker, seen, log) else Step.SCRATCH


def at_feature_tip(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, candidate: str) -> bool:
    """Whether the candidate is a scratch still at the feature tip with nothing landed or failed: either not
    picked yet, or promoted with the Landed write lost. Land's own pick is past that question."""
    return (not seen.picked and candidate == facts.feature_tip and not ticket.fields.get("Landed")
            and not landing_failure(ticket, worker))


def pick_step(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> Step | None:
    candidate = landing_candidate(facts, ticket, worker, seen, log)
    if at_feature_tip(facts, ticket, worker, seen, candidate):
        # A tip without the reviewed patch is picked; one that carries it was promoted, and then passing
        # evidence must exist.
        if not carries_reviewed_patch(ticket, seen):
            if log:
                raise TodoError("scratch has no picked candidate for supplied log")
            return Step.PICK
        if not seen.patch_archived:
            raise TodoError("promoted patch lacks archived passing evidence")
    candidate_patch(ticket, seen)
    return None


def ask_step(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> Step | None:
    candidate, landed = landing_candidate(facts, ticket, worker, seen, log), ticket.fields.get("Landed", "")
    if landed and (landed.split()[0] != candidate or not seen.promoted):
        raise TodoError("Landed candidate does not match feature")
    if (not seen.promoted and facts.feature_tip != candidate_patch(ticket, seen)
            and not landing_failure(ticket, worker)):
        raise TodoError("feature moved from candidate parent")
    return None if evidence_log(facts, ticket, worker, seen, log) else Step.TEST


def evidence_step(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> Step | None:
    """Archive the accepted log, then act on its exit code: 0 promotes, any other code ejects the ticket."""
    fields, reports = ticket.fields, facts.dag.parent / "reports"
    failed = evidence_failed(seen)
    archive = landing_archive(facts, ticket, landing_candidate(facts, ticket, worker, seen, log))
    copies = known(seen.copies)
    if seen.promoted and copies[0].data != seen.log:
        raise TodoError("promoted candidate requires archived passing evidence")
    # The log's copy comes before its sidecar's. Each is a plain file under reports/, and one that is
    # there must be this evidence. The refusals are no_symlinks()'s, from what was read of the path.
    for path, held, wanted in ((archive, copies[0], seen.log),
                               (Path(str(archive) + ".exit"), copies[1], seen.log_exit)):
        copy = known(held)
        if known(copy.outside):
            raise TodoError(f"owned path must stay under {reports}: {path}")
        if known(copy.linked):
            raise TodoError(f"symlink in owned path: {path}")
        if copy.data is None:
            return Step.EVIDENCE
        if copy.data != wanted:
            raise TodoError(f"archive collision: {path}")
    if failed:
        return None if fields.get("Landing-Log") == str(archive) else Step.FAILED_LOG
    if not seen.promoted:
        return Step.PROMOTE
    if not fields.get("Landed"):
        return Step.LANDED
    return Step.COMPLETE if fields.get("Stage") == Stage.COMPLETE else None


def removable(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> tuple[bool, bool]:
    """Whether the scratch and the worker are there to remove, refusing what cleanup must not go past.
    The worker and its branch stay after a failing log, so only a landing that passed judges them."""
    candidate, reviewed = landing_candidate(facts, ticket, worker, seen, log), reviewed_commit(ticket)
    worktrees = known(seen.worktrees)
    failed = evidence_failed(seen)
    scratch_exists = cleanup_guard(worktrees, known(seen.scratch_removal), scratch_beside(worker.path), candidate)
    worker_exists = False
    if not failed:
        worker_exists = cleanup_guard(worktrees, known(seen.worker_removal), worker.path, reviewed, worker.branch)
        if seen.branch_tip and seen.branch_tip != reviewed:
            raise TodoError("worker branch has unlanded commits")
        if any(item.get("branch") == f"refs/heads/{worker.branch}" and item["worktree"] != str(worker.path)
               for item in worktrees):
            raise TodoError("worker branch checked out at foreign path")
    if worker.report is None or worker.archive is None:
        raise TodoError("missing builder report and archive")
    return scratch_exists, worker_exists


def cleanup_step(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> Step | None:
    """After the log is accepted: archive the report, then remove only what the guards prove is safe.
    A pass also removes the worker; a failure keeps it and its branch for a corrected redispatch."""
    failed = evidence_failed(seen)
    if failed:
        unedited(ticket, seen.failure_edited)
    scratch_exists, worker_exists = removable(facts, ticket, worker, seen, log)
    if seen.report_copy is not None and seen.report_copy != worker.report:
        raise TodoError(f"archive collision: {worker.archive}")
    if seen.report_copy is None or ticket.fields.get("Report") != str(worker.archive):
        return Step.REPORT
    unedited(ticket, seen.report_edited)
    if scratch_exists:
        return Step.REMOVE_SCRATCH
    if failed:
        return Step.EJECT
    return Step.REMOVE_WORKER if worker_exists else None


def branch_step(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> Step:
    """Once the scratch and the worker are gone: delete the branch, then COMPLETE last, so a crash before it
    leaves a ticket land can finish. A branch that is there is deleted only at the reviewed commit."""
    tip = known(seen.branch_after)
    if not tip:
        return Step.COMPLETE
    if tip != reviewed_commit(ticket):
        raise TodoError("worker branch moved before deletion")
    return Step.DELETE_BRANCH


def observe_scratch(scratch: Path, worktrees: Sequence[dict[str, str]]) -> LandingSeen:
    """Read only: the scratch's registration among worktrees, its .git file when Git lists it as land's
    own, and inside a scratch that is land's own whether it is clean and, when it is, its commit."""
    seen = LandingSeen(listed=tuple(item for item in worktrees if Path(item["worktree"]).resolve() == scratch),
                       exists=scratch.exists())
    if scratch_listed(scratch, seen):
        seen = replace(seen, git_file=(scratch / ".git").is_file())
    if not scratch_owned(scratch, seen):
        return seen
    _, tip, dirty = tree_state(scratch)
    return replace(seen, dirty=dirty, tip=tip)


def observe_patch(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> LandingSeen:
    """Read only: the reviewed commit's and the candidate's parents, and their diffs when each has one parent.
    Under a scratch at the feature tip that carries the reviewed patch, also whether its log is archived."""
    primary, reviewed = facts.primary, reviewed_commit(ticket)
    candidate = landing_candidate(facts, ticket, worker, seen, log)
    parents, diff = ("rev-list", "--parents", "-n", "1"), ("diff", "--no-ext-diff", "--no-textconv", "--binary")
    try:
        if seen.reviewed_parents is None:
            seen = replace(seen, reviewed_parents=tuple(run(primary, *parents, reviewed).split()[1:]))
        if seen.candidate_parents is None:
            seen = replace(seen, candidate_parents=tuple(run(primary, *parents, candidate).split()[1:]))
        if single_parent_patches(ticket, seen):
            if seen.reviewed_diff is None:
                seen = replace(seen, reviewed_diff=run(primary, *diff, known(seen.reviewed_parents)[0], reviewed))
            if seen.candidate_diff is None:
                seen = replace(seen, candidate_diff=run(primary, *diff, known(seen.candidate_parents)[0], candidate))
    except TodoError:
        # For a scratch still at the feature tip, a comparison that fails for any reason counts as no pick:
        # the value stays unread, the pick rule finds no patch there, and the reads run again after the pick.
        if not at_feature_tip(facts, ticket, worker, seen, candidate):
            raise
    if (seen.patch_archived is None and at_feature_tip(facts, ticket, worker, seen, candidate)
            and carries_reviewed_patch(ticket, seen)):
        seen = replace(seen, patch_archived=landing_archive(facts, ticket, candidate).is_file())
    return seen


def observe_evidence(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> LandingSeen:
    """Read only, and once: the log this landing rests on, its exit sidecar and the candidate's tree.
    A log that is missing fails here as the file error it is."""
    if seen.log is not None:
        return seen
    candidate = landing_candidate(facts, ticket, worker, seen, log)
    source, sidecar = evidence_files(facts, known(evidence_log(facts, ticket, worker, seen, log)))
    data, exit_data = source.read_bytes(), sidecar.read_bytes()
    return replace(seen, log=data, log_exit=exit_data,
                   tree=run(facts.primary, "rev-parse", f"{candidate}^{{tree}}").strip())


def observe_copy(path: Path, root: Path, data: bytes | None = None) -> CopySeen:
    """Read only: whether one archive copy leaves root or passes a symlink, and its bytes (data when the
    caller already read them), read only at a path that stays under root and passes no symlink."""
    outside = not path.resolve().is_relative_to(root.resolve())
    linked = any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root))
    if data is None and not outside and not linked and path.is_file():
        data = path.read_bytes()
    return CopySeen(outside, linked, data)


def observe_copies(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> LandingSeen:
    """Read only, and once: the archive's copies of the accepted log and its exit sidecar. The sidecar's
    copy is read only beside a log copy that is this log."""
    if seen.copies is not None:
        return seen
    reports = facts.dag.parent / "reports"
    archive = landing_archive(facts, ticket, landing_candidate(facts, ticket, worker, seen, log))
    data = None
    if seen.promoted:
        data = archive.read_bytes() if archive.is_file() else None
        if data != seen.log:
            return replace(seen, copies=(CopySeen(outside=None, linked=None, data=data), None))
    held = observe_copy(archive, reports, data)
    if held.outside or held.linked or held.data != seen.log:
        return replace(seen, copies=(held, None))
    return replace(seen, copies=(held, observe_copy(Path(str(archive) + ".exit"), reports)))


def observe_removal(facts: Facts, worktrees: Sequence[dict[str, str]], path: Path, expected: str,
                    branch: str = "") -> RemovalSeen:
    """Read only: what cleanup_guard() judges of one owned worktree. Each later read waits for the one
    before it to leave the removal safe, so the process list is read last."""
    no_symlinks(path, facts.primary / ".worktrees")
    safety = tidy_safety()
    removal = RemovalSeen(Path.cwd().resolve(), path.exists())
    if not (cleanup_registered(removal.caller, worktrees, path, branch) and removal.exists):
        return removal
    removal = replace(removal, git_file=(path / ".git").is_file())
    if not removal.git_file:
        return removal
    _, head, dirty = tree_state(path)
    removal = replace(removal, head=head, dirty=dirty)
    if head != expected or dirty:
        return removal
    removal = replace(removal, durable=safety.durable_entries(str(path)))
    if removal.durable:
        return removal
    return replace(removal, live=tuple(
        (proc.pid, proc.command, proc.cwd) for proc in safety.processes(lsof_output).values() if proc.cwd))


def observe_cleanup(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> LandingSeen:
    """Read only, each part once: fresh worktree records, the removal facts of the scratch and (after a pass)
    the worker and its branch, the archived report, and whether the ticket file changed under land."""
    scratch, reviewed = scratch_beside(worker.path), reviewed_commit(ticket)
    candidate = landing_candidate(facts, ticket, worker, seen, log)
    failed = evidence_failed(seen)
    if failed:
        if seen.failure_edited is None:
            seen = replace(seen, failure_edited=read(ticket.path) != ticket.text)
        unedited(ticket, seen.failure_edited)
    if seen.worktrees is None:
        scratch_path(facts, ticket)  # a path that became a symlink since land began is refused before the gather
        seen = replace(seen, worktrees=tuple(gather(facts.dag).worktrees))
    worktrees = known(seen.worktrees)
    if seen.scratch_removal is None:
        seen = replace(seen, scratch_removal=observe_removal(facts, worktrees, scratch, candidate))
    cleanup_guard(worktrees, known(seen.scratch_removal), scratch, candidate)
    if not failed:
        if seen.worker_removal is None:
            seen = replace(seen, worker_removal=observe_removal(facts, worktrees, worker.path, reviewed, worker.branch))
        cleanup_guard(worktrees, known(seen.worker_removal), worker.path, reviewed, worker.branch)
        if seen.branch_tip is None:
            seen = replace(seen, branch_tip=run(
                facts.primary, "rev-parse", "--verify", f"refs/heads/{worker.branch}", allowed=(0, 128)).strip())
    removable(facts, ticket, worker, seen, log)
    if seen.report_edited is None:
        archive = no_symlinks(known(worker.archive), facts.dag.parent / "reports")
        seen = replace(seen, report_copy=archive.read_bytes() if archive.exists() else None)
        if seen.report_copy == worker.report and ticket.fields.get("Report") == str(archive):
            seen = replace(seen, report_edited=read(ticket.path) != ticket.text)
    return seen


def observe_promotion(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> LandingSeen:
    """Read only, and once: whether the feature holds the candidate, and with no log named whether the
    candidate's log is archived, which is the log a rerun rests on."""
    if seen.promoted is not None:
        return seen
    candidate = landing_candidate(facts, ticket, worker, seen, log)
    archive = no_symlinks(landing_archive(facts, ticket, candidate), facts.primary)
    contains = run(facts.primary, "merge-base", candidate, facts.feature_tip, allowed=(0, 1)).strip() == candidate
    return replace(seen, promoted=contains, archived=archive.is_file() if log is None else None)


def observe_accepted(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> LandingSeen:
    """Read only: the evidence, then the archive's copies of it. A log that is refused has no copy to read."""
    seen = observe_evidence(facts, ticket, worker, seen, log)
    evidence_failed(seen)
    return observe_copies(facts, ticket, worker, seen, log)


def observe_branch(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> LandingSeen:
    """Read only, and once: the worker branch's commit when nothing is left to remove but the branch."""
    if seen.branch_after is not None:
        return seen
    return replace(seen, branch_after=run(
        facts.primary, "rev-parse", "--verify", f"refs/heads/{worker.branch}", allowed=(0, 128)).strip())


def keep(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> LandingSeen:
    return seen


LandingRead = Callable[[Facts, Ticket, Worker, LandingSeen, Path | None], LandingSeen]
LandingRule = Callable[[Facts, Ticket, Worker, LandingSeen, Path | None], Step | None]
# A landing's rules in order, each beside the read that fills what it judges. A read runs only when every
# rule before it found nothing to do, so a refusal or a step ends the reads there.
STAGES: tuple[tuple[LandingRead, LandingRule], ...] = (
    (keep, scratch_step), (observe_patch, pick_step), (observe_promotion, ask_step),
    (observe_accepted, evidence_step), (observe_cleanup, cleanup_step), (observe_branch, branch_step),
)


def next_step(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen,
              log: Path | None) -> tuple[Step, LandingSeen]:
    """The one next step of a landing, or a refusal, and the record with what was read to name it. Each step
    is found undone from the record, so a rerun after an interruption is safe."""
    check_landable(facts, ticket, worker)
    for read_stage, rule in STAGES:
        seen = read_stage(facts, ticket, worker, seen, log)
        if step := rule(facts, ticket, worker, seen, log):
            return step, seen
    raise AssertionError("branch_step names a step for every record")


def landing_step(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None) -> Step:
    """next_step() for a record that already holds what the rules ask for: it starts no process."""
    check_landable(facts, ticket, worker)
    for _, rule in STAGES:
        if step := rule(facts, ticket, worker, seen, log):
            return step
    raise AssertionError("branch_step names a step for every record")


def promote(facts: Facts, ticket: Ticket, candidate: str, parent: str) -> None:
    """Fast-forward the feature to a tested candidate, after confirming nothing moved since planning:
    the feature tip, the worker as judged and as read, the ticket text and the scratch's commit."""
    fresh = gather(facts.dag)
    gather_write(fresh, [ticket.id])
    write_guard(fresh)
    scratch = scratch_beside(facts.workers[ticket.id].path)
    if (fresh.feature_tip != parent or fresh.workers[ticket.id] != facts.workers[ticket.id]
            or fresh.workers_seen[ticket.id] != facts.workers_seen.get(ticket.id)
            or read(ticket.path) != ticket.text
            or scratch_tip(scratch, observe_scratch(scratch, fresh.worktrees)) != candidate):
        raise TodoError("identities changed before promotion")
    run(Path(facts.header["Feature-Worktree"]), "merge", "--ff-only", candidate)


def act_landing(facts: Facts, ticket: Ticket, worker: Worker, seen: LandingSeen, log: Path | None,
                step: Step) -> LandingSeen:
    """Run the one step the rules named and return the record as that step left it. Promotion and the
    worker's removal first check again on freshly gathered facts."""
    primary, reports = facts.primary, facts.dag.parent / "reports"
    scratch, reviewed = scratch_beside(worker.path), reviewed_commit(ticket)
    candidate = landing_candidate(facts, ticket, worker, seen, log)
    archive = landing_archive(facts, ticket, candidate)
    match step:
        case Step.SCRATCH:
            run(primary, "worktree", "add", "--detach", str(scratch), facts.feature_tip)
            # Nothing is read inside the new scratch before the pick: it is clean unless Git itself wrote there.
            return LandingSeen(listed=({"worktree": str(scratch), "HEAD": facts.feature_tip, "detached": ""},),
                               exists=True, git_file=True, tip=facts.feature_tip)
        case Step.PICK:
            try:
                run(scratch, "cherry-pick", reviewed)
            except TodoError:
                run(scratch, "cherry-pick", "--abort", allowed=(0, 128))
                raise
            # The picked commit is a new candidate: its parents and diff are read next.
            return replace(seen, tip=run(scratch, "rev-parse", "HEAD").strip(), candidate_parents=None,
                           candidate_diff=None, picked=True)
        case Step.EVIDENCE:
            archive_bytes(archive, known(seen.log), reports)
            archive_bytes(Path(str(archive) + ".exit"), known(seen.log_exit), reports)
            # archive_bytes() refused any path that is not plain, and left these bytes at both.
            return replace(seen, copies=(
                CopySeen(outside=False, linked=False, data=seen.log),
                CopySeen(outside=False, linked=False, data=seen.log_exit)))
        case Step.FAILED_LOG:
            land_fields(ticket, {"Landing-Log": str(archive)})
            return replace(seen, failure_edited=False)
        case Step.PROMOTE:
            promote(facts, ticket, candidate, candidate_patch(ticket, seen))
            return replace(seen, promoted=True)
        case Step.LANDED:
            land_fields(ticket, {"Landed": f"{candidate} on {facts.header['Feature-Branch']}"})
            return seen
        case Step.REPORT:
            archive_bytes(known(worker.archive), known(worker.report), reports)
            archive_beside(worker_report(worker.path, ticket.id), known(worker.archive), reports)
            land_fields(ticket, {"Report": str(worker.archive)})
            return replace(seen, report_copy=worker.report, report_edited=False)
        case Step.REMOVE_SCRATCH:
            run(primary, "worktree", "remove", str(scratch))
            gone = RemovalSeen(known(seen.scratch_removal).caller, exists=False)
            return replace(seen, listed=(), exists=False, git_file=None, dirty=None, scratch_removal=gone,
                           worktrees=tuple(item for item in known(seen.worktrees) if item["worktree"] != str(scratch)))
        case Step.REMOVE_WORKER:
            # The guard again, on facts gathered just before the removal.
            fresh = gather(facts.dag).worktrees
            again = observe_removal(facts, fresh, worker.path, reviewed, worker.branch)
            cleanup_guard(fresh, again, worker.path, reviewed, worker.branch)
            run(primary, "worktree", "remove", str(worker.path))
            gone = RemovalSeen(again.caller, exists=False)
            return replace(seen, worker_removal=gone, worktrees=tuple(
                item for item in known(seen.worktrees) if item["worktree"] != str(worker.path)))
        case Step.DELETE_BRANCH:
            run(primary, "branch", "-D", worker.branch)
            return replace(seen, branch_after="")
    raise AssertionError(f"land ends at {step}; it is not a step to run")


def check_serial(facts: Facts, ticket: Ticket) -> None:
    """Landing is serial: another ticket's retained scratch or unfinished landing must finish first.
    A ticket already COMPLETE asks for nothing, so it skips the question."""
    if ticket.fields.get("Stage") == Stage.COMPLETE:
        return
    for other in facts.tickets:
        if (other.id != ticket.id and (other.scratch_present or other.fields.get("Landed")
                and other.fields.get("Stage") != Stage.COMPLETE)):
            raise TodoError(f"finish landing {other.id} before landing {ticket.id}")


def land(facts: Facts, ticket_id: str, log: Path | None) -> str:
    """Land one VERIFIED ticket so the feature branch only ever moves to a tested combination.
    Without --log: prepare the candidate and print the command for the agent's external test run.
    With --log: accept that run's log, then fast-forward (exit 0) or eject the ticket (nonzero).
    Every step is idempotent, so after an interruption the agent reruns the same command."""
    ticket = selected_tickets(facts, [ticket_id])[0]
    if ticket.spike:
        raise TodoError(f"{ticket.id}: a spike ends in a note; it is never landed")
    check_serial(facts, ticket)
    gather_write(facts, [ticket_id])
    write_guard(facts)
    worker = facts.workers[ticket_id]
    check_landable(facts, ticket, worker)
    seen = observe_scratch(scratch_path(facts, ticket), facts.worktrees)
    taken: set[Step] = set()
    while True:
        step, seen = next_step(facts, ticket, worker, seen, log)
        if step in taken:
            # No step is due twice in one call: named again, its act changed nothing, and asking again would not end.
            raise AssertionError(f"landing step named twice: {step}")
        taken.add(step)
        if step == Step.TEST:
            scratch, reports = scratch_beside(worker.path), facts.dag.parent / "reports"
            return (f"Scratch: {scratch}\nRun external wave-covering tests through longrun.sh with --dir "
                    f"{reports}.\nNext: python3 {shlex.quote(str(Path(__file__).resolve()))} "
                    f"land {shlex.quote(str(facts.dag))} {ticket_id} --log <log>\n")
        if step == Step.EJECT:
            return f"{ticket.id}: landing failed; retained {ticket.fields['Landing-Log']}; after-wave rebase then dispatch --gone\n"
        if step == Step.COMPLETE:
            if ticket.fields.get("Stage") == Stage.COMPLETE:
                return f"{ticket_id}: COMPLETE (unchanged)\n"
            candidate = landing_candidate(facts, ticket, worker, seen, log)
            land_fields(ticket, {"Stage": Stage.COMPLETE, "Completed-At": facts.now})
            return f"{ticket.id}: COMPLETE; {candidate} on {facts.header['Feature-Branch']}\n"
        seen = act_landing(facts, ticket, worker, seen, log, step)


@after_the_verb
def landed_bead(facts: Facts, ticket_id: str) -> None:
    """After land: a ticket it left COMPLETE has its bead closed, naming what landed. A rerun on a
    COMPLETE ticket closes it again, which is how a close that did not happen is made up.
    Once that close happened and every implementation ticket of the plan is COMPLETE, the epic closes too:
    link opens it again for the pull request."""
    ticket = next(ticket for ticket in facts.tickets if ticket.id == ticket_id)
    if ticket.fields.get("Stage") != Stage.COMPLETE or not bead_steps(
            facts, ticket, ticket.fields.get("Bead", ""), ("close", close_reason(ticket))):
        return
    if all(other.fields.get("Stage") in {Stage.COMPLETE, Stage.CANCELLED} for other in facts.tickets if not other.gate):
        steps, run, spec = projection(), tracker(facts.primary), os.path.relpath(facts.dag, facts.primary)
        epic = plan_epic(run, spec)
        did = steps.close(run, epic.bead, "every ticket landed") if epic.happened else epic
        if not did.happened:
            bead_warning(spec, "close", did.reason)


def end_process(pid: int) -> None:
    """The only signal this script sends: SIGTERM, from reap. Tests replace this name."""
    os.kill(pid, signal.SIGTERM)


def reap(facts: Facts, ticket_id: str) -> str:
    """End every process that runs inside the ticket's own worker worktree or its landing scratch, and
    name each: what a returned builder left there (a dev server, a watcher) stops land's cleanup.
    Refused while the builder may still be at work. The caller and its parents are never ended."""
    ticket = selected_tickets(facts, [ticket_id])[0]
    recorded = ticket.fields.get("Worktree")
    if not recorded:
        raise TodoError(f"{ticket.id}: no recorded Worktree; reap ends processes only in a dispatched ticket's worktrees")
    if ticket.fields.get("Stage") == Stage.BUILD and not ticket.fields.get("Builder-Result"):
        raise TodoError(f"{ticket.id}: the builder has not returned; reap would end it")
    worker, _ = worker_identity(facts, ticket)
    if absolute(recorded, "Worktree").resolve() != worker.resolve():
        raise TodoError(f"{ticket.id}: recorded Worktree is not the ticket's own: {recorded}")
    safety, me = tidy_safety(), os.getpid()
    listed = safety.processes(lsof_output)
    # A caller the list does not hold still has a parent the system names.
    spared = safety.ancestors(me, lambda pid: listed[pid].ppid if pid in listed else os.getppid() if pid == me else 0)
    ended = []
    for pid in sorted(set(listed) - set(spared)):
        proc = listed[pid]
        if any(safety.inside(proc.cwd, str(root)) for root in (worker, scratch_beside(worker))):
            try:
                end_process(pid)
            except ProcessLookupError:
                continue  # it ended between the list and the signal
            ended.append(f"ended {proc.command} (pid {pid}) in {proc.cwd}\n")
    return "".join(ended)


# The note a failed ticket's bead gets when the one `record` wrote did not reach it: the reason was
# in that note alone, and the ticket keeps only its Stage.
NO_REASON = "the reason never reached this task; its ticket's Stage is FAILED"
# The close reason a cancelled ticket's bead is left with; its ticket's Cancelled-Reason follows it.
PLAN_CANCEL = "Cancelled by the plan: "
# The close reason a completed spike's bead is left with. The board's copy of these words, which
# turns a closed spike's card into its answer, lives in av/avlib/board.py.
SPIKE_ANSWERED = "Spike answered: "


def close_reason(ticket: Ticket) -> str:
    """What a completed ticket's bead closes with: a landed ticket's commit on the feature branch,
    or a spike's one-line answer."""
    fields = ticket.fields
    if ticket.spike:
        return SPIKE_ANSWERED + without_time(fields.get("Builder-Result", "")).removeprefix(
            f"{Result.COMPLETE} ")
    return f"landed {fields.get('Landed', '')}".strip()


def owed(ticket: Ticket, held: dict[str, Any], facts: Facts) -> tuple[tuple[str, ...], ...]:
    """The bead steps that take a ticket's bead from where the tracker has it (`held`) to where the
    ticket's Stage says it is: closed once it landed, let go with the outcome as the last word of its
    notes once it failed or blocked, and claimed while it is in flight. A bead that agrees gets none,
    but for the touch of one in flight: a drive someone still looks at keeps its claims, and the board
    releases only one that went quiet. Beside the claim the bead carries the drive's run record; one
    missing it or naming another worktree, branch, harness or session gets it written again, so a
    drive resumed in a new session names the session that drives now. A failed or blocked bead
    someone holds again after that note is their retry, and is left to them. settle_beads asks only
    of a bead the tracker holds; one it no longer holds gets its warning there."""
    fields, stage = ticket.fields, ticket.fields.get("Stage")
    status = held.get("status")
    if stage == Stage.COMPLETE:
        return () if status == "closed" else (("close", close_reason(ticket)),)
    if stage == Stage.CANCELLED:
        return () if status == "closed" else (("close", f"{PLAN_CANCEL}{fields.get('Cancelled-Reason', '')}"),)
    if stage in (Stage.FAILED, Stage.BLOCKED):
        last = next((line for line in reversed((held.get("notes") or "").splitlines()) if line.strip()), "")
        if status != "in_progress" or last.startswith(f"{stage}:"):
            return ()
        why = f"{fields.get('Blocked-By', '')} UNBLOCK-CHECK {fields.get('Unblock-Check', '')}" if stage == Stage.BLOCKED else NO_REASON
        return (("note", f"{stage}: {why}"), ("release",))
    if stage != Stage.BUILD:
        return ()
    harness, session = session_env()
    worktree, branch, base = (fields.get("Worktree", ""), fields.get("Branch", ""),
                              facts.header["Feature-Branch"])
    record = (("record_run", worktree, branch, base, harness, session),) \
        if projection().record_differs(held, worktree, branch, base, harness, session) else ()
    return (*((("claim",),) if status == "open" else ()), *record, ("touch", facts.now))


def owned_epic(facts: Facts, run: Any, seen: Any) -> dict | None:
    """Recut tickets may still name another plan's beads. Verify their parent before any write."""
    spec = os.path.relpath(facts.dag, facts.primary)
    parents = {held.get("parent") for held in seen.beads.values()}
    if not parents:
        return None
    if len(parents) != 1 or None in parents:
        reason = "the plan's beads name more than one parent" if len(parents) > 1 else "the bead has no parent"
        bead_warning(spec, "children", reason)
        return None
    epic = parents.pop()
    found = projection().look(run, [epic])
    if not found.happened:
        bead_warning(spec, "look", found.reason)
        return None
    held = found.beads.get(epic)
    if not held or held.get("spec_id") != spec or held.get("issue_type") != "epic":
        bead_warning(spec, "epic", "the beads' parent is not this plan's epic")
        return None
    return held


def spec_epic(facts: Facts, run: Any) -> dict | None:
    """The plan's epic found by its spec, as the tracker holds it, or None. An epic not found is None
    without a word: a plan no ticket names a bead of may never have been dispatched, or run where `bd`
    is not installed, and the next status looks again. A found epic whose look gets no answer warns once."""
    spec = os.path.relpath(facts.dag, facts.primary)
    found = plan_epic(run, spec)
    if not found.happened:
        return None
    held = projection().look(run, [found.bead])
    if not held.happened:
        bead_warning(spec, "look", held.reason)
        return None
    return held.beads.get(found.bead)


@after_the_verb
def settle_beads(facts: Facts) -> None:
    """After status: each ticket's bead is left as its Stage says. A bead step is one `bd` call after
    a verb's own work, and it can be refused or never made (bd busy, the verb ended first); the verb
    is not run again for it, so this is where it is made up. One look at the plan's beads says which
    differ from their tickets, and only those get a call, beside the touch of each one in flight.
    A tracker that gives the look no answer gets that one warning. A ticket in flight with no Bead is
    status's own line. With no ticket naming a Bead yet the epic is found by its spec instead, so the
    sync below still makes the first beads under the epic a dispatch made."""
    named = {ticket.fields["Bead"]: ticket for ticket in facts.tickets if not ticket.gate and ticket.fields.get("Bead")}
    run = tracker(facts.primary)
    if named:
        seen = projection().look(run, list(named))
        if not seen.happened:
            bead_warning(os.path.relpath(facts.dag, facts.primary), "look", seen.reason)
            return
        for bead, ticket in named.items():
            if bead not in seen.beads and ticket.fields.get("Stage") not in {Stage.COMPLETE, Stage.CANCELLED}:
                bead_warning(ticket.id, "look", f"recorded Bead {bead} is missing")
        epic = owned_epic(facts, run, seen)
    else:
        seen, epic = projection().Seen(True), spec_epic(facts, run)
    if epic is None:
        return
    for bead, ticket in named.items():
        if bead in seen.beads and (steps := owed(ticket, seen.beads[bead], facts)):
            bead_steps(facts, ticket, bead, *steps)
    if epic["status"] != "closed" and not epic.get("external_ref") and all(
            ticket.fields.get("Stage") in {Stage.COMPLETE, Stage.CANCELLED} for ticket in facts.tickets if not ticket.gate):
        did = projection().close(run, epic["id"], "every ticket landed")
        if not did.happened:
            bead_warning(os.path.relpath(facts.dag, facts.primary), "close", did.reason)
    verb_file("sync").settle(sys.modules[__name__], facts, run, epic)


def in_flight(facts: Facts) -> list[Ticket]:
    """The tickets a dispatch left with a builder: the ones whose beads a live drive holds."""
    return [ticket for ticket in facts.tickets if ticket.fields.get("Stage") == Stage.BUILD and not ticket.gate]


def link(dag: Path, pull: str) -> None:
    """Put the pull request on the plan's epic, where the board reads it. Only a dispatch makes an epic:
    a plan with none gets a warning."""
    if not re.fullmatch(r"[1-9][0-9]*", pull):
        raise TodoError(f"link: the pull request must be a positive number: {pull}")
    dag = dag.resolve()
    link_epic(dag, plan_primary(dag), int(pull))


@after_the_verb
def link_epic(dag: Path, primary: Path, pull: int) -> None:
    """A closed epic is opened again first (reopen leaves an open one as it is): the board offers the
    merge of an open epic's pull request."""
    steps, run, spec = projection(), tracker(primary), os.path.relpath(dag, primary)
    epic = did = plan_epic(run, spec)
    if did.happened:
        did = steps.reopen(run, epic.bead)
    if did.happened:
        did = steps.link(run, epic.bead, pull)
    if not did.happened:
        bead_warning(spec, "link", did.reason)


def next_action(facts: Facts, ticket: Ticket, state: TicketState) -> str:
    command = f"python3 {shlex.quote(str(Path(__file__).resolve()))}"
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


def observe_baseline(facts: Facts) -> BaselineSeen | None:
    """Read only: the Baseline-Log's first line, the feature tip's tree, and the trees the feature branch holds
    when that line names another tree than the tip's. None for a feature that was not read."""
    if not facts.feature_tip:
        return None
    try:
        with Path(facts.header["Baseline-Log"]).open("rb") as stream:
            first = stream.readline().decode("utf-8", "replace").strip()
    except OSError:
        return BaselineSeen(first=None)
    seen = BaselineSeen(first, run(facts.primary, "rev-parse", f"{facts.feature_tip}^{{tree}}").strip())
    if first == f"state={seen.tree}" or not facts.default_ref:
        return seen
    return replace(seen, held=tuple(run(
        facts.primary, "log", "--boundary", "--format=%T", f"{facts.default_ref}..{facts.feature_tip}",
        allowed=(0, 128)).split()))


def baseline_warning(facts: Facts, seen: BaselineSeen | None) -> str:
    """Why the Baseline-Log is not a run of this feature branch, or "". The DAG header names the log by
    hand. A landing only adds a commit on top of the tree the log tested, so the log stays the branch's
    list of known failures; a rebase rewrites those commits, and the log is then of a tree the branch
    no longer holds."""
    if seen is None:
        return ""
    if seen.first is None:
        return f"missing Baseline-Log: {Path(facts.header['Baseline-Log'])}"
    if seen.first in {f"state={tree}" for tree in (seen.tree, *(seen.held or ()))}:
        return ""
    return (f"Baseline-Log is stale: its first line is {seen.first[:80]!r}, the tree of neither the feature tip "
            f"(state={seen.tree}) nor an earlier commit the branch holds; run the baseline on the tip, "
            "or name a finished log of that tree")


def kind_label(ticket: Ticket) -> str:
    """The Kind status prints: gate, spike or implementation."""
    return "gate" if ticket.gate else "spike" if ticket.spike else "implementation"


SPIKE_BOX_UNITS = {"m": "minutes", "h": "hours", "d": "days"}


def spike_overdue(ticket: Ticket, now: str) -> str:
    """The warning status prints of a spike in flight past its time box, counted from this dispatch's
    Dispatched-At. A spike not in flight, still inside its box, or whose box or dispatch time cannot
    be read gets none; the helper stops nothing either way."""
    fields = ticket.fields
    if not ticket.spike or fields.get("Stage") != Stage.BUILD or fields.get("Builder-Result"):
        return ""
    match = re.fullmatch(r"(\d+)([mhd])", str(fields.get("Time-Box", "")))
    dispatched, moment = recorded_time(fields.get("Dispatched-At", "")), recorded_time(now)
    if not match or dispatched is None or moment is None or moment - dispatched <= timedelta(
            **{SPIKE_BOX_UNITS[match[2]]: int(match[1])}):
        return ""
    return f"{ticket.id}: spike is past its time box ({fields['Time-Box']} since {fields['Dispatched-At']})"


def spike_warnings(facts: Facts) -> list[str]:
    """The WARNING: line of each spike in flight past its time box."""
    return [f"WARNING: {warning}" for ticket in facts.tickets
            if (warning := spike_overdue(ticket, facts.now))]


def status(facts: Facts, baseline: BaselineSeen | None = None) -> str:
    """The drive as text. baseline is what observe_baseline() read of the Baseline-Log; None, as when
    the log was not looked at, warns of nothing."""
    lines = [f"Primary: {facts.primary}", *(f"{key}: {facts.header[key]}" for key in HEADER_KEYS)]
    lines.append("Feature identity: " + ("FAIL: " + "; ".join(facts.feature_errors) if facts.feature_errors else "OK"))
    if warning := baseline_warning(facts, baseline):
        lines.append(f"WARNING: {warning}")
    lines.extend(f"WARNING: {ticket.id}: dispatched with no Bead, so it is not on the board; a dispatch gives it one "
                 "(dispatch --gone once its builder is gone)" for ticket in in_flight(facts) if not ticket.fields.get("Bead"))
    lines.extend(spike_warnings(facts))
    stages = {ticket.id: ticket.fields.get("Stage") for ticket in facts.tickets}
    states = plan(facts)
    lines.extend(
        f"WARNING: {ticket.id}: depends on cancelled {dep}; change its Depends-On or cancel it"
        for ticket, state in zip(facts.tickets, states, strict=True)
        if not ticket.gate and state.state == TicketState.WAITING
        for dep in ticket.fields.get("Depends-On", []) if stages.get(dep) == Stage.CANCELLED)
    counts = growth(facts.tickets)
    lines.append(f"Growth: original={counts['original']} added={counts['added']} cancelled={counts['cancelled']}")
    for ticket, state in zip(facts.tickets, states, strict=True):
        fields = ticket.fields
        lines.append(
            f"{ticket.id}\tStage={fields.get('Stage', '-')}\tstate={state.state}"
            f"\tWorktree={'yes' if ticket.worktree_present else 'no'}"
            + "".join(f"\t{key}={fields.get(key, '-')}" for key in ("Builder-Result", "Review", "Landed"))
            + f"\tScratch={'yes' if ticket.scratch_present else 'no'}\tLanding-Log={fields.get('Landing-Log', '-')}"
            + f"\tKind={kind_label(ticket)}"
        )
        lines.append(f"Next: {ticket.id}: {next_action(facts, ticket, state.state)}")
    return "\n".join(lines) + "\n"


LANDING_LOG = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*-\d+-[0-9a-f]{40}\.log\Z")
ATTEMPT_REPORT = re.compile(r"([A-Za-z0-9][A-Za-z0-9_-]*-\d+)-report\.md\Z")
# The build brief's stop rule, as builders write it: "the change needs a file outside the ticket's Files".
FILES_HALT = re.compile(r"\boutside\b[^\n.]{0,40}\bFiles\b")
STAT_KEYS = ("implementation", "complete", "gates", "gates_complete", "failed", "blocked",
             "dispatches", "retries", "halts", "files_halts", "landings", "landing_failures", "times_unread",
             "original", "added", "cancelled")


def plan_primary(dag: Path) -> Path:
    """The primary checkout a DAG belongs to, from its path alone: stats reads old plans without Git."""
    for parent in dag.parents:
        if parent.name == "plan" and parent.parent.name == ".agent-local":
            return parent.parent.parent
    raise TodoError(f"DAG is not under a primary checkout's .agent-local/plan: {dag}")


def recorded_time(raw: str) -> datetime | None:
    """The time a recorded field holds, or None when none can be read. The helper always writes an
    offset; one a hand edit left without reads as UTC, so comparing it never mixes naive and aware."""
    match = re.search(r"\d{4}-\d\d-\d\dT[0-9:.+\-]+(?:Z|[+-]\d\d:\d\d)?", raw)
    try:
        parsed = datetime.fromisoformat(match[0]) if match else None
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed and parsed.tzinfo is None else parsed


def plan_stats(dag: Path) -> dict[str, Any]:
    """What one plan's tickets and archived attempts say about the drive: counts, retries, halts, landing
    failures, current verdicts and times. Fields hold only the latest attempt, so an earlier verdict is
    gone, but every attempt left a report, and one with no landing log beside it returned without
    landing: a halt, split out when its report says the change needed a file outside Files."""
    primary = plan_primary(dag)
    _, entries = scan_dag(read(dag))
    if not entries:
        raise TodoError("DAG has no ticket table")
    stats: dict[str, Any] = {"plan": dag.parent.name, **dict.fromkeys(STAT_KEYS, 0),
                             "verdicts": {}, "attempt_seconds": [], "wall_seconds": None}
    started: list[datetime] = []
    finished: list[datetime] = []
    loaded = load_tickets(primary, entries)
    for ticket in loaded:
        fields = ticket.fields
        stage = fields.get("Stage")
        # A cancelled ticket counts in neither pool; growth() tallies it under "cancelled".
        stats["gates" if ticket.gate else "implementation"] += stage != Stage.CANCELLED
        if stage == Stage.COMPLETE:
            stats["gates_complete" if ticket.gate else "complete"] += 1
        elif stage in {Stage.FAILED, Stage.BLOCKED}:
            stats[stage.lower()] += 1
        dispatches = int(fields.get("Dispatches", "0")) if fields.get("Dispatches", "0").isdigit() else 0
        stats["dispatches"] += dispatches
        stats["retries"] += max(dispatches - 1, 0)
        verdict = outcome(fields.get("Review", ""))
        if verdict:
            stats["verdicts"][verdict] = stats["verdicts"].get(verdict, 0) + 1
        raw = [fields.get("Dispatched-At", ""), fields.get("Completed-At", "")]
        start, end = (recorded_time(text) for text in raw)
        # Counted, not dropped: a time that is there and cannot be read leaves the ticket out of the medians.
        stats["times_unread"] += sum(bool(text.strip()) and time is None for text, time in zip(raw, (start, end), strict=True))
        started.extend([start] if start else [])
        finished.extend([end] if end else [])
        if start and end and end >= start and not ticket.gate:
            stats["attempt_seconds"].append((end - start).total_seconds())
    stats.update(growth(loaded))
    reports = dag.parent / "reports"
    landed_attempts = set()
    for log in sorted(reports.glob("*.log")):
        if LANDING_LOG.fullmatch(log.name):
            stats["landings"] += 1
            landed_attempts.add(log.name.rsplit("-", 1)[0])
            sidecar = Path(str(log) + ".exit")
            # No sidecar: the run never finished, which the landing rules refuse too.
            stats["landing_failures"] += not sidecar.is_file() or sidecar.read_text().strip() != "0"
    for report in sorted(reports.glob("*-report.md")):
        match = ATTEMPT_REPORT.fullmatch(report.name)
        if match and match[1] not in landed_attempts:
            stats["halts"] += 1
            stats["files_halts"] += bool(FILES_HALT.search(report.read_text(errors="ignore")))
    if started and finished:
        stats["wall_seconds"] = max(0.0, (max(finished) - min(started)).total_seconds())
    return stats


def duration(seconds: float | None) -> str:
    return str(timedelta(seconds=int(seconds))) if seconds is not None else "-"


def stats_row(label: str, stats: dict[str, Any], wall: str = "wall") -> str:
    median = statistics.median(stats["attempt_seconds"]) if stats["attempt_seconds"] else None
    verdicts = ",".join(f"{key}:{count}" for key, count in stats["verdicts"].items()) or "-"
    return (f"{label}\timpl={stats['complete']}/{stats['implementation']}"
            f"\tgates={stats['gates_complete']}/{stats['gates']}\tdispatches={stats['dispatches']}"
            f"\tretries={stats['retries']}\thalts={stats['halts']}\tfiles-halts={stats['files_halts']}"
            f"\tlandings={stats['landings']}\tlanding-failures={stats['landing_failures']}"
            f"\toriginal={stats['original']}\tadded={stats['added']}\tcancelled={stats['cancelled']}"
            f"\tverdicts={verdicts}\tattempt-median={duration(median)}\t{wall}={duration(stats['wall_seconds'])}"
            + (f"\ttimes-unread={stats['times_unread']}" if stats["times_unread"] else ""))


def stats(paths: list[Path], as_json: bool) -> str:
    """Gauges across plans: each path is a DAG or a folder of plan folders. A plan the helper cannot
    read is reported as skipped, so one stale plan never hides the others."""
    dags: list[Path] = []
    for path in paths:
        if path.is_dir():
            dags.extend(sorted(dag for dag in (path / "task-sequence.md", *path.glob("*/task-sequence.md")) if dag.is_file()))
        else:
            dags.append(path)
    plans: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for dag in dags:
        try:
            plans.append(plan_stats(dag.resolve()))
        except (TodoError, OSError) as exc:
            skipped.append({"plan": dag.parent.name, "reason": str(exc).splitlines()[0]})
    if as_json:
        return json.dumps({"plans": plans, "skipped": skipped}, indent=2) + "\n"
    total: dict[str, Any] = {**dict.fromkeys(STAT_KEYS, 0), "verdicts": {}, "attempt_seconds": [], "wall_seconds": None}
    for item in plans:
        for key in STAT_KEYS:
            total[key] += item[key]
        for key, count in item["verdicts"].items():
            total["verdicts"][key] = total["verdicts"].get(key, 0) + count
        total["attempt_seconds"].extend(item["attempt_seconds"])
        if item["wall_seconds"] is not None:
            total["wall_seconds"] = (total["wall_seconds"] or 0.0) + item["wall_seconds"]
    lines = [stats_row(item["plan"], item) for item in plans]
    if len(dags) > 1:
        lines.append(stats_row("total", total, wall="wall-sum"))
    lines.extend(f"skipped {item['plan']}: {item['reason']}" for item in skipped)
    return "\n".join(lines) + "\n"


def with_build_lines(exc: TodoError, records: list[Record]) -> TodoError:
    """A refusal to record, followed by the BUILD line to record instead for each COMPLETE result
    whose line the refusal does not already carry."""
    hint = "\n".join(f"RESULT: {item.id} BUILD {'; '.join(str(exc).splitlines())}"
                     for item in records if item.role == "RESULT"
                     and item.outcome == Result.COMPLETE and f"RESULT: {item.id} BUILD" not in str(exc))
    return TodoError(f"{exc}\n{hint}".rstrip())


def record(facts: Facts, message: str) -> str:
    """Record a returned message's trailing lines. A refusal prints the BUILD line to record instead, so
    a builder whose result cannot be accepted still leaves the ticket looking returned, not lost.
    The bead steps come last, once every ticket is written."""
    try:
        records = parse_records(message)
    except TodoError as exc:
        # The message names no ticket, so the helper cannot tell which builder sent it; the agent can.
        building = [ticket.id for ticket in facts.tickets if ticket.fields.get("Stage") == Stage.BUILD and not ticket.gate]
        lines = [f"RESULT: {ticket_id} BUILD {exc}" for ticket_id in building]
        if len(lines) > 1:
            lines.insert(0, "Pick one: record only the line for the builder that sent this message:")
        raise TodoError("\n".join([str(exc), *lines])) from exc
    if any(item.role == "VERDICT" for item in records):
        if problems := review_validator().evidence_review_problems(message):
            raise TodoError("evidence review is malformed (shared/EVIDENCE_REVIEWER.md, Output contract):\n"
                            + "\n".join(problems))
    try:
        gather_write(facts, [item.id for item in records], records)
        changes = plan_record(facts, records)
        output = act_record(facts, changes, records)
    except TodoError as exc:
        raise with_build_lines(exc, records) from exc
    record_beads(facts, changes, records)
    return output


def build_parser() -> tuple[argparse.ArgumentParser, argparse.ArgumentParser]:
    """The verb parser, and `record`'s own parser beside it: that verb's lines would swallow a
    subparser's arguments, so main parses it apart."""
    parser = argparse.ArgumentParser(description="/todo bookkeeping and execution briefs")
    commands = parser.add_subparsers(dest="verb", required=True)
    commands.add_parser("status").add_argument("dag", type=Path)
    brief_parser = commands.add_parser("brief")
    brief_parser.add_argument("dag", type=Path)
    brief_parser.add_argument("kind", choices=("review", "gate"))
    brief_parser.add_argument("ids", nargs="+")
    dispatch_parser = commands.add_parser("dispatch")
    dispatch_parser.add_argument("dag", type=Path)
    dispatch_parser.add_argument("ids", nargs="+")
    dispatch_parser.add_argument("--gone", action="store_true")
    for item in (brief_parser, dispatch_parser):
        item.add_argument("--out", type=Path, metavar="DIR", help="write one file per brief there and print the paths")
    record_parser = commands.add_parser("record")
    record_parser.add_argument("dag", type=Path)
    record_parser.add_argument("lines", nargs="*")
    record_parser.add_argument("--file", type=Path, help="read the message from this file, not stdin or arguments")
    land_parser = commands.add_parser("land")
    land_parser.add_argument("dag", type=Path)
    land_parser.add_argument("id")
    land_parser.add_argument("--log", type=Path)
    reap_parser = commands.add_parser("reap")
    reap_parser.add_argument("dag", type=Path)
    reap_parser.add_argument("id")
    link_parser = commands.add_parser("link")
    link_parser.add_argument("dag", type=Path)
    link_parser.add_argument("pr", help="the pull request's number")
    stats_parser = commands.add_parser("stats")
    stats_parser.add_argument("paths", nargs="+", type=Path, metavar="DAG|PLAN-DIR")
    stats_parser.add_argument("--json", action="store_true")
    append_parser = commands.add_parser("append")
    append_parser.add_argument("dag", type=Path)
    append_parser.add_argument("ticket", type=Path, help="the written ticket file that joins the plan")
    append_parser.add_argument("--reason", required=True)
    append_parser.add_argument("--after")
    cancel_parser = commands.add_parser("cancel")
    cancel_parser.add_argument("dag", type=Path)
    cancel_parser.add_argument("id")
    cancel_parser.add_argument("--reason", required=True)
    cancel_parser.add_argument("--with-dependents", action="store_true")
    return parser, record_parser


def main(argv: list[str] | None = None) -> int:
    parser, record_parser = build_parser()
    items = sys.argv[1:] if argv is None else argv
    if items and items[0] == "record":
        args = record_parser.parse_intermixed_args(items[1:])
        args.verb = "record"
    else:
        args = parser.parse_args(items)
    try:
        if args.verb == "stats":
            print(stats(args.paths, args.json), end="")
            return 0
        if args.verb == "link":
            link(args.dag, args.pr)
            return 0
        if args.verb in {"append", "cancel"}:
            print(verb_file(args.verb).run(sys.modules[__name__], args), end="")
            return 0
        facts = gather(args.dag)
        if args.verb == "status":
            facts.now = datetime.now(UTC).isoformat(timespec="microseconds")
            output = status(facts, observe_baseline(facts))
            settle_beads(facts)
        elif args.verb == "reap":
            output = reap(facts, args.id)
        elif args.verb == "land":
            output = land(facts, args.id, args.log)
            landed_bead(facts, args.id)
        elif args.verb == "record":
            if args.file and args.lines:
                raise TodoError("pass the message as --file or as arguments, not both")
            output = record(facts, read(args.file) if args.file
                            else "\n".join(args.lines) if args.lines else sys.stdin.read())
        else:
            references = Path(__file__).resolve().parents[1] / "references"
            facts.templates = "\n".join(read(references / name) for name in TEMPLATE_FILES)
            if args.verb == "dispatch":
                gather_write(facts, args.ids)
                changes = plan_dispatch(facts, args.ids, args.gone)
                output = act_dispatch(facts, changes)
                dispatch_beads(facts, changes)
                parts = [(brief_name(change.ticket), change.output) for change in changes]
            else:
                parts = briefs(facts, args.kind, args.ids)
                output = "\n".join(text for _, text in parts)
            if args.out:
                output = write_briefs(args.out, parts)
    except (TodoError, OSError) as exc:
        print(f"todo: {exc}", file=sys.stderr)
        return 1
    print(output, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
