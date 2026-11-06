import argparse
import hashlib
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any


class TodoError(ValueError):
    pass


HEADER_KEYS = ("Feature-Worktree", "Feature-Branch", "Baseline-Log")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
KEY_VALUE = re.compile(r"([A-Za-z][A-Za-z0-9-]*):(?: (.*))?\Z")


def identifier(value: str) -> str:
    if not ID.fullmatch(value):
        raise TodoError(f"invalid ticket id: {value!r}")
    return value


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


def parse_dag(text: str) -> tuple[dict[str, str], list[tuple[str, str | None]]]:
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


@dataclass
class Facts:
    tickets: list[Ticket] = field(default_factory=list)
    primary: Path = Path()
    dag: Path = Path()
    header: dict[str, str] = field(default_factory=dict)
    feature_errors: tuple[str, ...] = ()
    feature_tip: str = ""
    prd: Path | None = None
    templates: str = ""
    worktrees: list[dict[str, str]] = field(default_factory=list)
    workers: dict[str, "Worker"] = field(default_factory=dict)
    write_errors: list[str] = field(default_factory=list)
    paths: dict[str, tuple[str, ...]] = field(default_factory=dict)
    now: str = ""


@dataclass
class Worker:
    path: Path
    branch: str
    exists: bool = False
    registered: bool = False
    tip: str = ""
    count: int = 0
    errors: list[str] = field(default_factory=list)
    report: bytes | None = None
    archive: Path | None = None
    dirty: bool = False
    base: str = ""
    current_report: bytes | None = None
    current_failure: bool = False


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
    state: str


def plan(facts: Facts) -> list[State]:
    stages = {ticket.id: ticket.fields.get("Stage") for ticket in facts.tickets}
    rows = []
    for ticket in facts.tickets:
        fields = ticket.fields
        stage = fields.get("Stage")
        state = "unknown"
        if stage in {"COMPLETE", "FAILED", "BLOCKED"}:
            state = stage.lower()
        elif stage == "NEW" and "Depends-On" in fields:
            ready = all(stages.get(dep) == "COMPLETE" for dep in fields.get("Depends-On", []))
            state = "ready" if ready else "waiting"
            if ticket.gate and ready:
                state = "gate-failed" if fields.get("Review", "").split(" ", 1)[0] == "FAIL" else "gate-pending"
        elif stage == "BUILD" and fields.get("Worktree"):
            result = fields.get("Builder-Result", "").split(" ", 1)[0]
            review = fields.get("Review", "").split(" ", 1)[0]
            if fields.get("Landed"):
                state = "landing"
            elif result == "COMPLETE":
                state = {
                    "": "awaiting-review",
                    "VERIFIED": "verified",
                    "DRIFT-DETECTED": "review-failed",
                    "EVIDENCE-INSUFFICIENT": "review-failed",
                }.get(review, "unknown")
                if state == "verified":
                    failure = Path(fields.get("Landing-Log", "")).name
                    if failure.startswith(f"{ticket.id}-{fields.get('Dispatches', '0')}-"):
                        state = "landing-failed"
                    elif ticket.scratch_present:
                        state = "landing-pending"
            elif not review:
                state = {"": "in-flight", "BUILD": "returned-build", "FAILED": "returned-failed"}.get(result, "unknown")
        rows.append(State(ticket.id, state))
    return rows


LABELS = {
    "build": {"Ticket", "PRD (if present)", "DAG (if present)", "Exploration notes (if present)",
              "Worktree", "Branch", "Base", "Baseline log", "Report"},
    "resume": {"Ticket", "Worktree", "Branch", "Base", "Baseline log",
               "Landing failure (if landing ejected it)", "Report", "PRD / DAG (if present)", "Re-scope"},
    "review": {"Ticket", "Worktree", "Base", "Commit", "Report", "Result line", "Baseline log",
               "Snapshots (when Branch is `none`)"},
    "gate": {"Gate ticket", "Slice tickets", "Feature worktree", "PRD parity / demo policy"},
}
TEMPLATE_NAMES = {"review": "evidence-review", "gate": "slice-gate-review",
                  "build": "build-ticket", "resume": "build-ticket-resume"}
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


def review_values(facts: Facts, ticket: Ticket) -> dict[str, str | None]:
    fields = ticket.fields
    branch = required(fields, "Branch")
    if branch == "none":
        raise TodoError(f"{ticket.id}: Branch: none needs the manual snapshot review brief")
    result = re.sub(r" \(\d{4}-\d\d-\d\dT[^()]+\)$", "", required(fields, "Builder-Result"))
    match = re.fullmatch(r"COMPLETE ([0-9a-f]+)", result)
    if not match:
        raise TodoError(f"{ticket.id}: Builder-Result must be COMPLETE <full sha>")
    return {
        "Ticket": str(ticket.path),
        "Worktree": str(absolute(required(fields, "Worktree"), "Worktree")),
        "Base": commit_sha(required(fields, "Base"), "Base"),
        "Commit": commit_sha(match[1], "Builder-Result"),
        "Report": str(absolute(required(fields, "Report"), "Report")),
        "Result line": f"RESULT: {ticket.id} {result}",
        "Baseline log": str(absolute(required(facts.header, "Baseline-Log"), "Baseline-Log")),
        "Snapshots (when Branch is `none`)": None,
    }


def brief(facts: Facts, kind: str, ids: list[str]) -> str:
    if not ids or len(ids) != len(set(ids)):
        raise TodoError("brief needs distinct DAG ticket ids")
    for ticket_id in ids:
        identifier(ticket_id)
    selected = [ticket for ticket in facts.tickets if ticket.id in ids]
    missing = set(ids) - {ticket.id for ticket in selected}
    if missing:
        raise TodoError(f"ids not in this DAG: {', '.join(sorted(missing))}")
    source = template(facts.templates, kind)
    states = {row.id: row.state for row in plan(facts)}
    if kind == "review":
        matches = list(LABEL.finditer(source))
        start, end = matches[0].start(), matches[-1].end()
        inputs = source[start:end]
        blocks = []
        for ticket in selected:
            values = review_values(facts, ticket)
            if ticket.gate or states[ticket.id] not in {"awaiting-review", "review-failed", "verified"}:
                raise TodoError(f"{ticket.id}: review requires a returned COMPLETE build")
            blocks.append(fill_labels(inputs, values))
        output = source[:start] + "\n\n".join(blocks) + source[end:]
        allowed = {"<id>", "<Worktree>"}
    else:
        if facts.feature_errors:
            raise TodoError("Feature worktree: " + "; ".join(facts.feature_errors))
        blocks = []
        for ticket in selected:
            if not ticket.gate or states[ticket.id] not in {"gate-pending", "gate-failed"}:
                raise TodoError(f"{ticket.id}: gate needs NEW stage and COMPLETE dependencies")
            dependencies = ticket.fields.get("Depends-On", [])
            if not dependencies:
                raise TodoError(f"{ticket.id}: missing Depends-On for Slice tickets")
            values = {
                "Gate ticket": str(ticket.path),
                "Slice tickets": ", ".join(str(item.path) for item in facts.tickets if item.id in dependencies),
                "Feature worktree": f"{required(facts.header, 'Feature-Worktree')} at "
                                    f"{commit_sha(facts.feature_tip, 'Feature tip')}",
                "PRD parity / demo policy": str(facts.prd) if facts.prd else None,
            }
            blocks.append(fill_labels(source, values).replace("<slice-id>", ticket.id).replace("<gate-id>", ticket.id))
        output = "\n\n".join(blocks)
        allowed = set()
    unexpected = set(re.findall(r"<[^>]+>", output)) - allowed
    if unexpected:
        raise TodoError("unfilled template slots: " + ", ".join(sorted(unexpected)))
    return output + "\n"


def process_run(cwd: Path, argv: list[str], input: str | None = None) -> subprocess.CompletedProcess[str]:
    git_prefix = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(cwd)]
    longrun = str(Path(__file__).resolve().parents[2] / "shared/scripts/longrun.sh")
    if not cwd.is_absolute() or not cwd.is_dir():
        raise TodoError(f"invalid command cwd: {cwd}")
    if argv[:6] == git_prefix:
        args = argv[6:]
        read_command = (
            len(args) in (2, 3) and args[0] == "rev-parse" and not args[-1].startswith("-")
            and (len(args) == 2 or args[1] == "--verify")
            or len(args) == 3 and args[:2] in (["rev-list", "--parents"], ["rev-list", "--count"])
            and not args[2].startswith("-")
            or len(args) == 5 and args[:4] == ["rev-list", "--parents", "-n", "1"] and SHA.fullmatch(args[4])
            or args in (["status", "--porcelain"], ["status", "--porcelain=v1", "--untracked-files=all"],
                        ["patch-id", "--stable"])
            or len(args) == 3 and args[:2] == ["check-ignore", "--no-index"] and Path(args[2]).is_absolute()
            or len(args) == 6 and args[:4] == ["diff", "--no-ext-diff", "--no-textconv", "--binary"]
            and all(SHA.fullmatch(arg) for arg in args[4:])
            or len(args) == 3 and args[0] == "merge-base" and all(SHA.fullmatch(arg) for arg in args[1:])
        )
        worktree_add = (
            len(args) == 6 and args[:3] == ["worktree", "add", "-b"]
            and Path(args[4]).parent == cwd / ".worktrees" and SHA.fullmatch(args[5])
            or len(args) == 5 and args[:3] == ["worktree", "add", "--detach"]
            and Path(args[3]).parent == cwd / ".worktrees" and SHA.fullmatch(args[4])
            or len(args) == 4 and args[:2] == ["worktree", "add"]
            and Path(args[2]).parent == cwd / ".worktrees" and not args[3].startswith("-")
        )
        valid = bool(args) and (
            read_command
            or args in (["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"],
                        ["symbolic-ref", "--quiet", "--short", "HEAD"])
            or args == ["worktree", "list", "--porcelain", "-z"] or worktree_add
            or len(args) == 3 and args[:2] == ["worktree", "remove"] and Path(args[2]).parent == cwd / ".worktrees"
            or len(args) == 3 and args[:2] in (["branch", "-D"], ["branch", "--list"]) and not args[2].startswith("-")
            or len(args) == 3 and args[:2] == ["merge", "--ff-only"] and SHA.fullmatch(args[2])
            or args[0] == "cherry-pick" and (len(args) == 2 and
                                            (SHA.fullmatch(args[1]) is not None or args[1] == "--abort"))
        )
        if not valid:
            raise TodoError(f"unlisted git command: {args}")
    elif argv not in ([longrun, "state"], ["lsof", "-d", "cwd", "-FpRcn"]):
        raise TodoError(f"unlisted command: {argv}")
    env = {key: item for key, item in os.environ.items() if key not in {
        "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
    }}
    try:
        return subprocess.run(
            argv, cwd=cwd, capture_output=True, text=True, timeout=10, check=False, env=env, input=input,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TodoError(f"command failed in {cwd}: {exc}") from exc


def run(cwd: Path, *args: str, allowed: tuple[int, ...] = (0,), input: str | None = None) -> str:
    result = process_run(cwd, ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(cwd), *args], input)
    if result.returncode not in allowed:
        raise TodoError(f"git {args[0]} exited {result.returncode} in {cwd}: {result.stderr.strip()}")
    return result.stdout


def tidy_process_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
    result = process_run(Path.cwd().resolve(), argv)
    if result.returncode not in (0, 1) or result.returncode == 1 and not result.stdout:
        raise TodoError("process probe failed; cleanup refused")
    return result


@cache
def tidy_safety() -> Any:
    spec = importlib.util.spec_from_file_location("todo_tidy_safety", Path(__file__).resolve().parents[3] / "git/tidy.py")
    if spec is None or spec.loader is None:
        raise TodoError("cannot import git/tidy.py safety guards")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.__dict__["subprocess"] = SimpleNamespace(run=tidy_process_run, PIPE=subprocess.PIPE, DEVNULL=subprocess.DEVNULL)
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


def load_tickets(primary: Path, entries: list[tuple[str, str | None]]) -> list[Ticket]:
    root = no_symlinks(primary / ".agent-local/tickets", primary)
    tickets = []
    paths: set[Path] = set()
    for ticket_id, explicit in entries:
        if explicit:
            raw = Path(explicit)
            if ".." in raw.parts or raw.suffix != ".md":
                raise TodoError(f"{ticket_id}: invalid ticket path: {explicit}")
            path = raw if raw.is_absolute() else primary / raw
            safe_ticket_path(path, root)
            path = contained(path, root, "ticket path")
        else:
            candidates = []
            for directory, dirs, files in os.walk(root):
                dirs[:] = sorted(name for name in dirs if name != "tdd" and not (Path(directory) / name).is_symlink())
                for name in sorted(files):
                    candidate = Path(directory) / name
                    if candidate.suffix != ".md" or candidate.is_symlink():
                        continue
                    candidates.append(candidate)
            matches = []
            for candidate in candidates:
                text = read(contained(candidate, root, "ticket path"))
                try:
                    lines = frontmatter(text)
                except TodoError:
                    continue
                ids = re.findall(r"^id: (.+)$", "\n".join(lines), re.M)
                for raw in ids:
                    try:
                        candidate_id = scalar(raw)
                    except TodoError:
                        continue
                    if candidate_id == ticket_id:
                        matches.append(candidate)
                        break
            if len(matches) != 1:
                raise TodoError(f"{ticket_id}: expected one ticket by id, found {len(matches)}; add an explicit Path")
            path = matches[0].resolve()
        if path in paths:
            raise TodoError(f"duplicate ticket path: {path}")
        paths.add(path)
        fields = parse_ticket(read(path))
        if fields["id"] != ticket_id:
            raise TodoError(f"{path}: expected id {ticket_id}, found {fields['id']}")
        worktree = fields.get("Worktree")
        present = absolute(worktree, f"{ticket_id} Worktree").is_dir() if worktree else False
        tickets.append(Ticket(ticket_id, path, fields, present, read(path)))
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
    return tickets


def safe_ticket_path(path: Path, root: Path) -> None:
    if not path.is_relative_to(root) or "tdd" in path.relative_to(root).parts:
        raise TodoError(f"ticket path must stay under {root}, outside scratch tdd: {path}")
    if any(part.is_symlink() for part in (path, *path.parents) if part.is_relative_to(root)):
        raise TodoError(f"symlink ticket path: {path}")


def gather(dag: Path) -> Facts:
    dag = dag.resolve()
    text = read(dag)
    header, entries = parse_dag(text)
    listing = run(dag.parent, "worktree", "list", "--porcelain", "-z")
    worktrees = []
    for record in listing.split("\0\0"):
        fields = dict((line.split(" ", 1) + [""])[:2] for line in record.split("\0") if line)
        if "worktree" in fields:
            worktrees.append(fields)
    if not worktrees:
        raise TodoError("DAG repository has no primary worktree")
    primary = Path(worktrees[0]["worktree"]).resolve()
    contained(dag, primary / ".agent-local/plan", "DAG")
    feature = absolute(header["Feature-Worktree"], "Feature-Worktree").resolve()
    registered = next((item for item in worktrees[1:] if Path(item["worktree"]).resolve() == feature), None)
    errors = []
    tip = ""
    branch = header["Feature-Branch"]
    default = run(primary, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD", allowed=(0, 1)).strip()
    if branch in {"main", "master", "trunk", "dev", default.removeprefix("refs/remotes/origin/")}:
        errors.append(f"Feature-Branch {branch} is a default branch")
    if registered is None or not feature.is_dir():
        errors.append(f"Feature-Worktree {feature} is not a linked worktree of {primary}")
    else:
        actual = run(feature, "symbolic-ref", "--quiet", "--short", "HEAD", allowed=(0, 1)).strip()
        if actual != branch:
            errors.append(f"Feature-Branch {branch} is not checked out at {feature} (found {actual or 'detached HEAD'})")
        tip = run(feature, "rev-parse", "--verify", "HEAD").strip()
        if run(feature, "status", "--porcelain=v1", "--untracked-files=all").strip():
            errors.append(f"Feature-Worktree {feature} is not clean")
    prd = dag.parent / "PRD.md"
    facts = Facts(
        tickets=load_tickets(primary, entries), primary=primary, dag=dag, header=header,
        feature_errors=tuple(errors), feature_tip=tip, prd=prd if prd.is_file() else None,
        worktrees=worktrees,
    )
    for ticket in facts.tickets:
        path = scratch_path(facts, ticket)
        ticket.scratch_present = path.exists() or any(item["worktree"] == str(path) for item in worktrees)
    return facts


OWNED_KEYS = {
    "Stage", "Worktree", "Branch", "Base", "Dispatched-At", "Dispatches", "Ticket-Hash",
    "Builder-Result", "Report", "Review", "Completed-At", "Blocked-By", "Unblock-Check",
    "Landed", "Landing-Log",
}


def ticket_hash(ticket: Ticket) -> str:
    sections = {}
    for name in ("Scope", "Acceptance Criteria → Tests", "Verify"):
        matches = re.findall(rf"^## {re.escape(name)}\n(.*?)(?=^## |\Z)", ticket.text, re.M | re.S)
        if len(matches) != 1:
            raise TodoError(f"{ticket.id}: expected one ## {name} section")
        sections[name] = matches[0].rstrip()
    definition = {key: ticket.fields.get(key) for key in ("Files", "Depends-On")}
    return hashlib.sha256(json.dumps([definition, sections], sort_keys=True).encode()).hexdigest()


def updated_text(ticket: Ticket, updates: dict[str, str | None]) -> str:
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
    slug = identifier(facts.dag.parent.name) + "-" + ticket.id.lower()
    path = no_symlinks(facts.primary / ".worktrees" / slug, facts.primary)
    return path, branch_name(facts.header["Feature-Branch"] + "-" + ticket.id.lower())


def rebased_patch_matches(facts: Facts, ticket: Ticket, tip: str) -> bool:
    result = ticket.fields.get("Builder-Result", "").split()
    if len(result) < 2 or result[0] != "COMPLETE" or not SHA.fullmatch(result[1]):
        return False
    old = result[1]
    base = required(ticket.fields, "Base")
    original = run(facts.primary, "rev-list", "--parents", "-n", "1", old).split()
    candidate = run(facts.primary, "rev-list", "--parents", f"{facts.feature_tip}..{tip}").splitlines()
    if original[1:] != [base] or len(candidate) != 1 or candidate[0].split()[1:] != [facts.feature_tip]:
        return False
    old_patch = run(facts.primary, "diff", "--no-ext-diff", "--no-textconv", "--binary", base, old)
    new_patch = run(facts.primary, "diff", "--no-ext-diff", "--no-textconv", "--binary", facts.feature_tip, tip)
    old_id = run(facts.primary, "patch-id", "--stable", input=old_patch).split()
    new_id = run(facts.primary, "patch-id", "--stable", input=new_patch).split()
    return bool(old_id and new_id and old_id[0] == new_id[0])


def gather_write(facts: Facts, ids: list[str], records: list[Record] | None = None) -> None:
    selected = selected_tickets(facts, ids)
    outcomes = {record.id: record.outcome for record in records or [] if record.role == "RESULT"}
    facts.now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    caller = Path.cwd().resolve()
    for ticket in facts.tickets:
        recorded = ticket.fields.get("Worktree")
        if recorded and caller.is_relative_to(absolute(recorded, "Worktree").resolve()):
            facts.write_errors.append(f"caller is inside recorded worker {recorded}")
    for name in (".agent-local", ".worktrees"):
        probe = facts.primary / name / "todo-ignore-probe"
        if not run(facts.primary, "check-ignore", "--no-index", str(probe), allowed=(0, 1)).strip():
            facts.write_errors.append(f"{name}/ must be ignored")
    baseline = absolute(facts.header["Baseline-Log"], "Baseline-Log")
    if not baseline.is_file() or not Path(str(baseline) + ".exit").is_file():
        facts.write_errors.append(f"missing finished Baseline-Log: {baseline}")
    elif not re.fullmatch(r"\d+\s*", read(Path(str(baseline) + ".exit"))):
        facts.write_errors.append(f"invalid Baseline-Log exit sidecar: {baseline}")
    feature = absolute(facts.header["Feature-Worktree"], "Feature-Worktree")
    for ticket in facts.tickets if records is None else []:
        paths = []
        for entry in ticket.fields.get("Files", []):
            raw = Path(entry["path"])
            if raw.is_absolute() or ".." in raw.parts or not raw.parts or any(c in str(raw) for c in "*?[]\\"):
                raise TodoError(f"{ticket.id}: unsafe Files path: {raw}")
            path = no_symlinks(feature / raw, feature)
            paths.append(str(path).casefold())
        facts.paths[ticket.id] = tuple(paths)
    for ticket in selected:
        if records is not None and ticket.id not in outcomes:
            continue
        path, branch = worker_identity(facts, ticket)
        worker = Worker(path, branch, exists=path.exists())
        facts.workers[ticket.id] = worker
        fields = ticket.fields
        if records is not None and outcomes[ticket.id] != "COMPLETE":
            try:
                if fields.get("Worktree") != str(path) or fields.get("Branch") != branch:
                    raise TodoError("worker ownership differs; report not attached")
                current = no_symlinks(path / ".agent-local/reviews" / f"{ticket.id}-report.md", facts.primary)
                if current.is_file():
                    worker.current_report = current.read_bytes()
            except (TodoError, OSError) as exc:
                worker.errors.append(str(exc))
            continue
        attempt = fields.get("Dispatches", "0")
        if not re.fullmatch(r"\d+", attempt):
            raise TodoError(f"{ticket.id}: invalid Dispatches")
        if fields.get("Landing-Log"):
            log = absolute(fields["Landing-Log"], "Landing-Log")
            match = re.match(rf"{re.escape(ticket.id)}-(0|[1-9]\d*)-.+\.log\Z", log.name)
            if not match or int(match[1]) > int(attempt):
                worker.errors.append(f"foreign Landing-Log attempt: {log}")
            else:
                worker.current_failure = int(match[1]) == int(attempt)
        if fields.get("Stage") != "NEW" or fields.get("Worktree"):
            if fields.get("Worktree") != str(path) or fields.get("Branch") != branch:
                worker.errors.append(f"worker ownership differs: expected {path} on {branch}")
        registrations = [item for item in facts.worktrees
                         if Path(item["worktree"]).resolve() == path or item.get("branch") == f"refs/heads/{branch}"]
        if registrations:
            worker.registered = True
            if (len(registrations) != 1 or registrations[0]["worktree"] != str(path)
                    or registrations[0].get("branch") != f"refs/heads/{branch}"
                    or "locked" in registrations[0]):
                worker.errors.append(f"foreign, locked or ambiguous registration: {path} / {branch}")
        worker.tip = run(facts.primary, "rev-parse", "--verify", f"refs/heads/{branch}", allowed=(0, 128)).strip()
        if worker.exists:
            if not worker.registered or not (path / ".git").is_file():
                worker.errors.append(f"foreign worker path: {path}")
            elif not worker.errors:
                actual = run(path, "symbolic-ref", "--quiet", "--short", "HEAD", allowed=(0, 1)).strip()
                if actual != branch:
                    worker.errors.append(f"worker is on another branch: {path}")
                worker.dirty = bool(run(path, "status", "--porcelain=v1", "--untracked-files=all").strip())
        base = fields.get("Base", facts.feature_tip)
        worker.base = base
        if worker.tip:
            commit_sha(base, "Base")
            commits = run(facts.primary, "rev-list", "--parents", f"{base}..{worker.tip}").splitlines()
            worker.count = len(commits)
            if worker.tip != base and (len(commits) != 1 or commits[0].split()[1:] != [base]):
                if worker.current_failure and rebased_patch_matches(facts, ticket, worker.tip):
                    worker.base = facts.feature_tip
                    worker.count = 1
                else:
                    worker.errors.append(f"branch must be Base or one commit past Base with matching rebased patch: {branch}")
        report_path = fields.get("Report")
        current = no_symlinks(path / ".agent-local/reviews" / f"{ticket.id}-report.md", facts.primary)
        if current.is_file():
            worker.current_report = current.read_bytes()
        if fields.get("Builder-Result", "").startswith("COMPLETE ") and not report_path:
            worker.errors.append("missing required Report for COMPLETE")
        archive = no_symlinks(facts.dag.parent / "reports" / f"{ticket.id}-{attempt}-report.md", facts.primary)
        worker.archive = archive
        if report_path:
            report = absolute(report_path, "Report")
            if report != path / ".agent-local/reviews" / f"{ticket.id}-report.md" and report != archive:
                worker.errors.append(f"foreign Report: {report}")
            elif report.is_file():
                no_symlinks(report, facts.primary)
                worker.report = report.read_bytes()
            elif archive.is_file():
                worker.report = archive.read_bytes()
            else:
                worker.errors.append(f"missing required Report and archive: {report}")
            if archive.is_file() and worker.report != archive.read_bytes():
                worker.errors.append(f"report archive collision: {archive}")
        if fields.get("Landing-Log"):
            log = absolute(fields["Landing-Log"], "Landing-Log")
            no_symlinks(log, facts.dag.parent / "reports")
            sidecar = no_symlinks(Path(str(log) + ".exit"), facts.dag.parent / "reports")
            if not log.is_file() or not sidecar.is_file():
                worker.errors.append(f"missing required Landing-Log: {log}")
            elif not re.fullmatch(r"[1-9]\d*\s*", read(sidecar)):
                worker.errors.append(f"Landing-Log is not a finished failure: {log}")


def write_guard(facts: Facts) -> None:
    errors = [*facts.feature_errors, *facts.write_errors]
    if errors:
        raise TodoError("; ".join(errors))


def build_brief(facts: Facts, ticket: Ticket, fields: dict[str, Any], resume: bool, rescope: bool) -> str:
    kind = "resume" if resume else "build"
    values: dict[str, str | None] = {
        "Ticket": str(ticket.path), "Worktree": fields["Worktree"], "Branch": fields["Branch"],
        "Base": fields["Base"], "Baseline log": facts.header["Baseline-Log"],
        "Report": str(Path(fields["Worktree"]) / ".agent-local/reviews" / f"{ticket.id}-report.md"),
        "PRD (if present)": str(facts.prd) if facts.prd else None,
        "DAG (if present)": str(facts.dag), "Exploration notes (if present)": None,
        "PRD / DAG (if present)": " ".join(str(path) for path in (facts.prd, facts.dag) if path),
        "Landing failure (if landing ejected it)": fields.get("Landing-Log"),
        "Re-scope": "yes" if rescope else "no",
    }
    output = fill_labels(template(facts.templates, kind), values).replace("<id>", ticket.id)
    allowed = {"<Worktree>", "<Base>", "<full commit sha>", "<one-line reason>", "<ticket title>"}
    unexpected = set(re.findall(r"<[^>]+>", output)) - allowed
    if unexpected:
        raise TodoError(f"unfilled template slots: {sorted(unexpected)}")
    return output + "\n"


def plan_dispatch(facts: Facts, ids: list[str], gone: bool = False) -> list[Change]:
    write_guard(facts)
    selected = selected_tickets(facts, ids)
    active = [ticket for ticket in facts.tickets if ticket.fields.get("Worktree")
              and not ticket.fields.get("Landed") and ticket.id not in ids]
    together = [*active, *selected]
    for i, left in enumerate(together):
        for right in together[i + 1:]:
            if left.id not in ids and right.id not in ids:
                continue
            if any(ticket.fields.get("Risk", "").lower() != "low" for ticket in (left, right)):
                raise TodoError(f"{left.id}, {right.id}: only low Risk tickets may run together")
            if any(a == b or a.startswith(b + "/") or b.startswith(a + "/")
                   for a in facts.paths[left.id] for b in facts.paths[right.id]):
                raise TodoError(f"{left.id}, {right.id}: overlapping Files")
    stages = {ticket.id: ticket.fields.get("Stage") for ticket in facts.tickets}
    changes = []
    for ticket in selected:
        fields = ticket.fields
        worker = facts.workers[ticket.id]
        if ticket.gate or fields.get("Branch") == "none":
            raise TodoError(f"{ticket.id}: gate or Branch: none; use the gate or no-commit prose path")
        if fields.get("Landed") or fields.get("Stage") not in {"NEW", "BUILD"}:
            raise TodoError(f"{ticket.id}: dispatch requires NEW or unlanded BUILD")
        if "Depends-On" not in fields or any(stages.get(dep) != "COMPLETE" for dep in fields["Depends-On"]):
            raise TodoError(f"{ticket.id}: Depends-On must be COMPLETE")
        if not fields.get("Files") or fields.get("Risk", "").lower() not in {"low", "medium", "high"}:
            raise TodoError(f"{ticket.id}: Files and Risk are required")
        if worker.errors:
            raise TodoError(f"{ticket.id}: " + "; ".join(worker.errors))
        if worker.current_failure and worker.base != facts.feature_tip:
            raise TodoError(f"{ticket.id}: after-wave rebase onto the feature tip is required before dispatch")
        digest = ticket_hash(ticket)
        resume = fields["Stage"] == "BUILD"
        rescope = bool(fields.get("Ticket-Hash") and fields["Ticket-Hash"] != digest)
        returned = bool(fields.get("Builder-Result"))
        operation = ""
        if resume:
            if not worker.tip:
                raise TodoError(f"{ticket.id}: missing owned branch {worker.branch}")
            if not returned and not gone:
                if not worker.exists:
                    raise TodoError(f"{ticket.id}: missing worker; confirm builder gone with --gone")
                output = build_brief(facts, ticket, fields, int(fields.get("Dispatches", "1")) > 1, rescope)
                changes.append(Change(ticket, {}, output=output))
                continue
            failed_review = fields.get("Review", "").split(" ", 1)[0] in {
                "DRIFT-DETECTED", "EVIDENCE-INSUFFICIENT",
            }
            if returned and not (failed_review or rescope or worker.current_failure
                                 or fields["Builder-Result"].split(" ", 1)[0] in {"BUILD", "FAILED"}):
                raise TodoError(f"{ticket.id}: returned ticket needs failed review, changed hash or landing failure")
            if not worker.exists:
                if not gone:
                    raise TodoError(f"{ticket.id}: missing worker recovery needs --gone")
                operation = "recover"
        elif worker.tip or worker.exists or worker.registered:
            if not (worker.tip == facts.feature_tip and worker.exists and worker.registered):
                raise TodoError(f"{ticket.id}: path or branch collision: {worker.path} / {worker.branch}")
        else:
            operation = "create"
        if ticket.scratch_present:
            raise TodoError(f"{ticket.id}: retained scratch candidate; finish land cleanup before dispatch")
        if worker.dirty and not (resume and gone and not fields.get("Builder-Result", "").startswith("COMPLETE ")
                                 and worker.base == fields.get("Base")
                                 and not operation):
            raise TodoError(f"{ticket.id}: worker is dirty: {worker.path}")
        updates: dict[str, str | None] = {
            "Stage": "BUILD", "Worktree": str(worker.path), "Branch": worker.branch,
            "Base": worker.base if resume else facts.feature_tip, "Dispatched-At": facts.now,
            "Dispatches": str(int(fields.get("Dispatches", "0")) + 1), "Ticket-Hash": digest,
        }
        if resume:
            updates.update({"Builder-Result": None, "Report": None, "Review": None})
        updated_text(ticket, updates)
        output = build_brief(facts, ticket, {**fields, **updates}, resume, rescope)
        changes.append(Change(ticket, updates, operation, output))
    return changes


def act_dispatch(facts: Facts, changes: list[Change]) -> str:
    for change in changes:
        if not change.updates:
            continue
        ticket = change.ticket
        fresh = gather(facts.dag)
        gather_write(fresh, [ticket.id])
        write_guard(fresh)
        worker = fresh.workers[ticket.id]
        if worker != facts.workers[ticket.id] or fresh.feature_tip != facts.feature_tip:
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


def without_time(raw: str) -> str:
    return re.sub(r" \(\d{4}-\d\d-\d\dT[^()]+\)$", "", raw)


def parse_records(message: str) -> list[Record]:
    records = []
    patterns = {
        "RESULT": r"RESULT: ([A-Za-z0-9_-]+) (COMPLETE|BUILD|FAILED) (.+)",
        "VERDICT": r"# VERDICT ([A-Za-z0-9_-]+): (VERIFIED|DRIFT-DETECTED|EVIDENCE-INSUFFICIENT)",
        "GATE": r"GATE ([A-Za-z0-9_-]+): (PASS|FAIL)",
        "STAGE": r"STAGE ([A-Za-z0-9_-]+): (FAILED|BLOCKED) (.+)",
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
    if ticket.gate or fields.get("Stage") != "BUILD" or fields.get("Branch") == "none":
        raise TodoError(f"{ticket.id}: RESULT needs a dispatched commit-mode builder")
    result = f"{record.outcome} {record.detail}"
    previous = without_time(fields.get("Builder-Result", ""))
    if previous.startswith("COMPLETE ") and previous != result:
        raise TodoError(f"{ticket.id}: redispatch before replacing a recorded COMPLETE")
    if record.outcome == "COMPLETE":
        errors = list(worker.errors)
        if not SHA.fullmatch(record.detail) or record.detail != worker.tip:
            errors.append("COMPLETE sha is not the owned branch tip")
        if not worker.exists or not worker.registered or worker.count != 1 or worker.base != fields.get("Base"):
            errors.append("owned Worktree must contain exactly one commit past recorded Base")
        if worker.dirty:
            errors.append(f"Worktree is not clean: {worker.path}")
        if worker.current_report is None:
            errors.append("builder Report file is missing")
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
            updates["Report"] = str(worker.path / ".agent-local/reviews" / f"{ticket.id}-report.md")
    return updates, note


def plan_record(facts: Facts, records: list[Record]) -> list[Change]:
    write_guard(facts)
    selected_tickets(facts, [record.id for record in records])
    tickets = {ticket.id: ticket for ticket in facts.tickets}
    changes = []
    for record in records:
        ticket = tickets[record.id]
        fields = ticket.fields
        updates: dict[str, str | None] = {}
        note = ""
        if fields.get("Branch") == "none":
            raise TodoError(f"{ticket.id}: Branch: none needs the no-commit prose path")
        if record.role == "RESULT":
            updates, note = result_updates(facts, ticket, record)
        elif record.role in {"VERDICT", "GATE"}:
            previous = without_time(fields.get("Review", ""))
            if previous in {"VERIFIED", "PASS"} and previous != record.outcome:
                raise TodoError(f"{ticket.id}: cannot change away from {previous}")
            if record.role == "VERDICT":
                complete = without_time(fields.get("Builder-Result", "")).split()
                if (ticket.gate or fields.get("Stage") != "BUILD" or len(complete) != 2
                        or complete[0] != "COMPLETE" or not SHA.fullmatch(complete[1])):
                    raise TodoError(f"{ticket.id}: verdict needs an earlier COMPLETE")
            else:
                if not ticket.gate:
                    raise TodoError(f"{ticket.id}: GATE needs a gate ticket")
                deps = fields.get("Depends-On")
                if not deps or any(tickets[dep].fields.get("Stage") != "COMPLETE" for dep in deps):
                    raise TodoError(f"{ticket.id}: gate needs COMPLETE dependencies")
                if fields.get("Stage") not in {"NEW", "COMPLETE"}:
                    raise TodoError(f"{ticket.id}: gate needs NEW or previously passed COMPLETE")
                if fields.get("Stage") == "COMPLETE" and previous != "PASS":
                    raise TodoError(f"{ticket.id}: COMPLETE gate has no recorded PASS")
                if previous != record.outcome:
                    updates["Stage"] = "COMPLETE" if record.outcome == "PASS" else "NEW"
                    if record.outcome == "PASS":
                        updates["Completed-At"] = facts.now
            if previous != record.outcome:
                updates["Review"] = f"{record.outcome} ({facts.now})"
        elif record.role == "STAGE":
            if fields.get("Stage") == "COMPLETE" or fields.get("Landed"):
                raise TodoError(f"{ticket.id}: cannot change a completed or landed ticket")
            updates["Stage"] = record.outcome
            if record.outcome == "BLOCKED":
                parts = record.detail.split(" UNBLOCK-CHECK ")
                if len(parts) != 2 or not all(part.strip() for part in parts):
                    raise TodoError(f"{ticket.id}: BLOCKED needs reason UNBLOCK-CHECK command")
                updates.update({"Blocked-By": parts[0], "Unblock-Check": parts[1]})
            else:
                updates.update({"Blocked-By": None, "Unblock-Check": None})
            updates = {key: item for key, item in updates.items() if fields.get(key) != item}
        else:
            raise TodoError(f"unsupported record role: {record.role}")
        updated_text(ticket, updates)
        output = f"{record.line}: {'recorded' if updates else 'unchanged'}{note}\n"
        changes.append(Change(ticket, updates, output=output))
    return changes


def act_record(facts: Facts, changes: list[Change], records: list[Record]) -> str:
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


def scratch_path(facts: Facts, ticket: Ticket) -> Path:
    worker, _ = worker_identity(facts, ticket)
    return no_symlinks(worker.with_name(worker.name + "-land"), facts.primary)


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


def land_fields(ticket: Ticket, updates: dict[str, str | None]) -> None:
    if read(ticket.path) != ticket.text:
        raise TodoError(f"{ticket.id}: ticket changed during landing")
    if all(ticket.fields.get(key) == item for key, item in updates.items()):
        return
    text = updated_text(ticket, updates)
    atomic_write(ticket.path, text.encode())
    ticket.text, ticket.fields = text, parse_ticket(text)


def candidate_patch(facts: Facts, ticket: Ticket, candidate: str) -> str:
    reviewed = review_values(facts, ticket)["Commit"]
    assert reviewed is not None
    original = run(facts.primary, "rev-list", "--parents", "-n", "1", reviewed).split()
    picked = run(facts.primary, "rev-list", "--parents", "-n", "1", candidate).split()
    if original[1:] != [ticket.fields["Base"]] or len(picked) != 2:
        raise TodoError("candidate or reviewed commit is not a single-parent patch")
    old = run(facts.primary, "diff", "--no-ext-diff", "--no-textconv", "--binary", original[1], reviewed)
    new = run(facts.primary, "diff", "--no-ext-diff", "--no-textconv", "--binary", picked[1], candidate)
    if not old or old != new:
        raise TodoError("candidate does not contain the exact reviewed patch")
    return picked[1]


def scratch_tip(facts: Facts, scratch: Path) -> str:
    registrations = [item for item in facts.worktrees if Path(item["worktree"]).resolve() == scratch]
    if not registrations and not scratch.exists():
        return ""
    if (len(registrations) != 1 or registrations[0]["worktree"] != str(scratch)
            or "detached" not in registrations[0] or "locked" in registrations[0]
            or not (scratch / ".git").is_file()):
        raise TodoError(f"foreign, missing or locked scratch: {scratch}")
    if run(scratch, "status", "--porcelain=v1", "--untracked-files=all").strip():
        raise TodoError(f"dirty scratch: {scratch}")
    return run(scratch, "rev-parse", "--verify", "HEAD").strip()


def landing_evidence(facts: Facts, candidate: str, log: Path) -> tuple[bytes, bytes, int]:
    root = facts.dag.parent / "reports"
    no_symlinks(absolute(str(log), "landing log"), root)
    sidecar = no_symlinks(Path(str(log) + ".exit"), root)
    data, exit_data = log.read_bytes(), sidecar.read_bytes()
    tree = run(facts.primary, "rev-parse", f"{candidate}^{{tree}}").strip()
    if not data.splitlines() or data.splitlines()[0] != f"state={tree}".encode():
        raise TodoError("stale or unknown landing log state")
    if not re.fullmatch(rb"(?:0|[1-9]\d*)\n?", exit_data):
        raise TodoError("landing log needs a finished numeric exit sidecar")
    return data, exit_data, int(exit_data)


def cleanup_guard(facts: Facts, path: Path, expected: str, branch: str = "") -> bool:
    no_symlinks(path, facts.primary / ".worktrees")
    safety = tidy_safety()
    if safety.inside(str(Path.cwd().resolve()), str(path)):
        raise TodoError(f"caller is inside cleanup path: {path}")
    registrations = [item for item in facts.worktrees if Path(item["worktree"]).resolve() == path]
    if any(safety.inside(item["worktree"], str(path)) and Path(item["worktree"]).resolve() != path
           for item in facts.worktrees):
        raise TodoError(f"nested worktree under {path}")
    if registrations:
        item = registrations[0]
        if (len(registrations) != 1 or "locked" in item or item["worktree"] != str(path)
                or (item.get("branch") != f"refs/heads/{branch}" if branch else "detached" not in item)):
            raise TodoError(f"foreign or locked cleanup registration: {path}")
    if not path.exists():
        return bool(registrations)
    if not registrations or not (path / ".git").is_file():
        raise TodoError(f"foreign cleanup path: {path}")
    if run(path, "rev-parse", "HEAD").strip() != expected:
        raise TodoError(f"unlanded commits at {path}")
    if run(path, "status", "--porcelain=v1", "--untracked-files=all").strip():
        raise TodoError(f"dirty cleanup path: {path}")
    durable = safety.durable_entries(str(path))
    if durable:
        raise TodoError(f"durable local state at {path}: {', '.join(durable)}")
    if any(safety.inside(proc.cwd, str(path)) for proc in safety.processes().values() if proc.cwd):
        raise TodoError(f"live process under {path}")
    return True


def finish_landing(facts: Facts, ticket: Ticket, candidate: str, failed: bool) -> str:
    worker = facts.workers[ticket.id]
    scratch = scratch_path(facts, ticket)
    fresh = gather(facts.dag)
    scratch_exists = cleanup_guard(fresh, scratch, candidate)
    worker_exists = False
    reviewed = str(review_values(facts, ticket)["Commit"])
    if not failed:
        worker_exists = cleanup_guard(fresh, worker.path, reviewed, worker.branch)
        tip = run(facts.primary, "rev-parse", "--verify", f"refs/heads/{worker.branch}", allowed=(0, 128)).strip()
        if tip and tip != reviewed:
            raise TodoError("worker branch has unlanded commits")
        if any(item.get("branch") == f"refs/heads/{worker.branch}" and item["worktree"] != str(worker.path)
               for item in fresh.worktrees):
            raise TodoError("worker branch checked out at foreign path")
    if worker.report is None or worker.archive is None:
        raise TodoError("missing builder report and archive")
    archive_bytes(worker.archive, worker.report, facts.dag.parent / "reports")
    land_fields(ticket, {"Report": str(worker.archive)})
    if scratch_exists:
        run(facts.primary, "worktree", "remove", str(scratch))
    if failed:
        return f"{ticket.id}: landing failed; retained {ticket.fields['Landing-Log']}; after-wave rebase then dispatch --gone\n"
    if worker_exists:
        cleanup_guard(gather(facts.dag), worker.path, reviewed, worker.branch)
        run(facts.primary, "worktree", "remove", str(worker.path))
    tip = run(facts.primary, "rev-parse", "--verify", f"refs/heads/{worker.branch}", allowed=(0, 128)).strip()
    if tip:
        if tip != reviewed:
            raise TodoError("worker branch moved before deletion")
        run(facts.primary, "branch", "-D", worker.branch)
    land_fields(ticket, {"Stage": "COMPLETE", "Completed-At": facts.now})
    return f"{ticket.id}: COMPLETE; {candidate} on {facts.header['Feature-Branch']}\n"


def land(facts: Facts, ticket_id: str, log: Path | None) -> str:
    ticket = selected_tickets(facts, [ticket_id])[0]
    for other in facts.tickets:
        if (ticket.fields.get("Stage") != "COMPLETE" and other.id != ticket_id
                and (other.scratch_present or other.fields.get("Landed") and other.fields.get("Stage") != "COMPLETE")):
            raise TodoError(f"finish landing {other.id} before landing {ticket_id}")
    gather_write(facts, [ticket_id])
    write_guard(facts)
    worker = facts.workers[ticket_id]
    fields = ticket.fields
    attempt = fields.get("Dispatches", "0")
    if worker.errors:
        raise TodoError("; ".join(worker.errors))
    if (ticket.gate or fields.get("Branch") == "none" or fields.get("Stage") not in {"BUILD", "COMPLETE"}
            or fields.get("Review", "").split(" ", 1)[0] != "VERIFIED"):
        raise TodoError("land requires a VERIFIED commit-mode worker")
    if fields.get("Ticket-Hash") and fields["Ticket-Hash"] != ticket_hash(ticket):
        raise TodoError("Ticket-Hash changed; review the current scope")
    reviewed = str(review_values(facts, ticket)["Commit"])
    if worker.dirty or worker.tip and (worker.tip != reviewed or worker.count != 1):
        raise TodoError("worker is dirty or its reviewed commit changed")
    landed = fields.get("Landed", "")
    if not worker.tip and not landed:
        raise TodoError("missing owned worker branch before landing")
    if landed and not re.fullmatch(rf"[0-9a-f]{{40,64}} on {re.escape(facts.header['Feature-Branch'])}", landed):
        raise TodoError("invalid Landed identity")
    scratch = scratch_path(facts, ticket)
    candidate = scratch_tip(facts, scratch)
    failure = fields.get("Landing-Log") if worker.current_failure else None
    if not candidate and landed:
        candidate = landed.split()[0]
    if not candidate and failure:
        match = re.fullmatch(rf"{re.escape(ticket_id)}-{attempt}-([0-9a-f]{{40,64}})\.log",
                             Path(failure).name)
        if not match:
            raise TodoError("failed landing has no owned candidate identity")
        candidate = match[1]
    if not candidate:
        if log:
            raise TodoError("missing scratch candidate; refusing supplied log")
        if not worker.exists or not worker.tip:
            raise TodoError("missing worker; dispatch --gone before landing")
        run(facts.primary, "worktree", "add", "--detach", str(scratch), facts.feature_tip)
        candidate = facts.feature_tip
    if candidate == facts.feature_tip and not landed and not failure:
        promoted_log = facts.dag.parent / "reports" / f"{ticket_id}-{attempt}-{candidate}.log"
        try:
            candidate_patch(facts, ticket, candidate)
            already_picked = True
        except TodoError:
            already_picked = False
        if already_picked and not promoted_log.is_file():
            raise TodoError("promoted patch lacks archived passing evidence")
        if not already_picked:
            if log:
                raise TodoError("scratch has no picked candidate for supplied log")
            try:
                run(scratch, "cherry-pick", reviewed)
            except TodoError:
                run(scratch, "cherry-pick", "--abort", allowed=(0, 128))
                raise
            candidate = run(scratch, "rev-parse", "HEAD").strip()
    parent = candidate_patch(facts, ticket, candidate)
    archive = no_symlinks(facts.dag.parent / "reports" / f"{ticket_id}-{attempt}-{candidate}.log",
                          facts.primary)
    promoted = run(facts.primary, "merge-base", candidate, facts.feature_tip, allowed=(0, 1)).strip() == candidate
    if landed:
        if landed.split()[0] != candidate or not promoted:
            raise TodoError("Landed candidate does not match feature")
    if not promoted and facts.feature_tip != parent and not failure:
        raise TodoError("feature moved from candidate parent")
    if log is None:
        if archive.is_file():
            log = archive
        elif failure:
            log = Path(failure)
        elif promoted:
            raise TodoError("promoted candidate lacks archived passing evidence")
        else:
            return (f"Scratch: {scratch}\nRun external wave-covering tests through longrun.sh with --dir "
                    f"{facts.dag.parent / 'reports'}.\nNext: python3 {shlex.quote(str(Path(__file__).resolve()))} "
                    f"land {shlex.quote(str(facts.dag))} {ticket_id} --log <log>\n")
    data, exit_data, code = landing_evidence(facts, candidate, log)
    if promoted and (code or not archive.is_file() or archive.read_bytes() != data):
        raise TodoError("promoted candidate requires archived passing evidence")
    archive_bytes(archive, data, facts.dag.parent / "reports")
    archive_bytes(Path(str(archive) + ".exit"), exit_data, facts.dag.parent / "reports")
    if code:
        land_fields(ticket, {"Landing-Log": str(archive)})
        return finish_landing(facts, ticket, candidate, True)
    if not promoted:
        fresh = gather(facts.dag)
        gather_write(fresh, [ticket_id])
        write_guard(fresh)
        if (fresh.feature_tip != parent or fresh.workers[ticket_id] != worker
                or read(ticket.path) != ticket.text or scratch_tip(fresh, scratch) != candidate):
            raise TodoError("identities changed before promotion")
        run(Path(facts.header["Feature-Worktree"]), "merge", "--ff-only", candidate)
    if not landed:
        land_fields(ticket, {"Landed": f"{candidate} on {facts.header['Feature-Branch']}"})
    if fields.get("Stage") == "COMPLETE":
        return f"{ticket_id}: COMPLETE (unchanged)\n"
    return finish_landing(facts, ticket, candidate, False)


def next_action(facts: Facts, ticket: Ticket, state: str) -> str:
    command = f"python3 {shlex.quote(str(Path(__file__).resolve()))}"
    dag = shlex.quote(str(facts.dag))
    if facts.feature_errors:
        return "HALT: " + "; ".join(facts.feature_errors)
    if state == "landing-failed" and not ticket.scratch_present:
        return f"HALT: after-wave external rebase required, then {command} dispatch {dag} {ticket.id} --gone"
    actions = {
        "ready": f"{command} dispatch {dag} {ticket.id}",
        "verified": f"{command} land {dag} {ticket.id}",
        "landing-pending": f"{command} land {dag} {ticket.id}",
        "landing": f"{command} land {dag} {ticket.id}",
        "landing-failed": f"{command} land {dag} {ticket.id}",
        "awaiting-review": f"{command} brief {dag} review {ticket.id}",
        "gate-pending": f"{command} brief {dag} gate {ticket.id}",
        "in-flight": "HALT: builder outcome unknown; confirm gone before dispatch --gone",
        "returned-build": f"{command} dispatch {dag} {ticket.id} --gone",
        "returned-failed": "HALT: builder failed; agent decides whether to resume",
        "review-failed": "HALT: review failed; user's decision required",
        "gate-failed": "HALT: gate failed; agent reviews evidence",
        "waiting": "HALT: dependencies are not COMPLETE",
        "complete": "HALT: already COMPLETE; no action",
        "failed": "HALT: FAILED; user's decision required",
        "blocked": "HALT: BLOCKED; satisfy Unblock-Check",
        "unknown": "HALT: unsupported or missing ticket facts",
    }
    return actions[state]


def status(facts: Facts) -> str:
    lines = [f"Primary: {facts.primary}", *(f"{key}: {facts.header[key]}" for key in HEADER_KEYS)]
    lines.append("Feature identity: " + ("FAIL: " + "; ".join(facts.feature_errors) if facts.feature_errors else "OK"))
    for ticket, state in zip(facts.tickets, plan(facts), strict=True):
        fields = ticket.fields
        lines.append(
            f"{ticket.id}\tStage={fields.get('Stage', '-')}\tstate={state.state}"
            f"\tWorktree={'yes' if ticket.worktree_present else 'no'}"
            + "".join(f"\t{key}={fields.get(key, '-')}" for key in ("Builder-Result", "Review", "Landed"))
            + f"\tScratch={'yes' if ticket.scratch_present else 'no'}\tLanding-Log={fields.get('Landing-Log', '-')}"
            + f"\tKind={'gate' if ticket.gate else 'implementation'}"
        )
        lines.append(f"Next: {ticket.id}: {next_action(facts, ticket, state.state)}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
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
    record_parser = commands.add_parser("record")
    record_parser.add_argument("dag", type=Path)
    record_parser.add_argument("lines", nargs="*")
    land_parser = commands.add_parser("land")
    land_parser.add_argument("dag", type=Path)
    land_parser.add_argument("id")
    land_parser.add_argument("--log", type=Path)
    args = parser.parse_args(argv)
    try:
        facts = gather(args.dag)
        if args.verb == "status":
            output = status(facts)
        elif args.verb == "land":
            output = land(facts, args.id, args.log)
        elif args.verb == "record":
            message = "\n".join(args.lines) if args.lines else sys.stdin.read()
            try:
                records = parse_records(message)
            except TodoError as exc:
                hint = "\n".join(f"RESULT: {ticket.id} BUILD {exc}" for ticket in facts.tickets
                                 if ticket.fields.get("Stage") == "BUILD" and not ticket.gate)
                raise TodoError(f"{exc}\n{hint}".rstrip()) from exc
            try:
                gather_write(facts, [record.id for record in records], records)
                output = act_record(facts, plan_record(facts, records), records)
            except TodoError as exc:
                hint = "\n".join(f"RESULT: {record.id} BUILD {'; '.join(str(exc).splitlines())}"
                                 for record in records if record.role == "RESULT"
                                 and record.outcome == "COMPLETE" and f"RESULT: {record.id} BUILD" not in str(exc))
                raise TodoError(f"{exc}\n{hint}".rstrip()) from exc
        else:
            facts.templates = read(Path(__file__).resolve().parents[1] / "references/execution-templates.md")
            if args.verb == "dispatch":
                gather_write(facts, args.ids)
                output = act_dispatch(facts, plan_dispatch(facts, args.ids, args.gone))
            else:
                output = brief(facts, args.kind, args.ids)
    except (TodoError, OSError) as exc:
        print(f"todo: {exc}", file=sys.stderr)
        return 1
    print(output, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
