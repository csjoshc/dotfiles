import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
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
            elif not review:
                state = {"": "in-flight", "BUILD": "returned-build", "FAILED": "returned-failed"}.get(result, "unknown")
        rows.append(State(ticket.id, state))
    return rows


LABELS = {
    "review": {"Ticket", "Worktree", "Base", "Commit", "Report", "Result line", "Baseline log",
               "Snapshots (when Branch is `none`)"},
    "gate": {"Gate ticket", "Slice tickets", "Feature worktree", "PRD parity / demo policy"},
}
TEMPLATE_NAMES = {"review": "evidence-review", "gate": "slice-gate-review"}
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
    return matches[0]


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


def run(cwd: Path, *args: str, allowed: tuple[int, ...] = (0,), input: str | None = None) -> str:
    env = {key: item for key, item in os.environ.items() if key not in {
        "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX",
    }}
    try:
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(cwd), *args],
            capture_output=True, text=True, timeout=10, check=False, env=env, input=input,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise TodoError(f"git {args[0]} failed in {cwd}: {exc}") from exc
    if result.returncode not in allowed:
        raise TodoError(f"git {args[0]} exited {result.returncode} in {cwd}: {result.stderr.strip()}")
    return result.stdout


def contained(path: Path, root: Path, label: str) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise TodoError(f"{label} must stay under {root}: {path}")
    return resolved


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise TodoError(f"cannot read {path}: {exc}") from exc


def load_tickets(primary: Path, entries: list[tuple[str, str | None]]) -> list[Ticket]:
    root = contained(primary / ".agent-local/tickets", primary, "tickets directory")
    tickets = []
    paths: set[Path] = set()
    for ticket_id, explicit in entries:
        if explicit:
            raw = Path(explicit)
            if ".." in raw.parts or raw.suffix != ".md":
                raise TodoError(f"{ticket_id}: invalid ticket path: {explicit}")
            path = contained(raw if raw.is_absolute() else primary / raw, root, "ticket path")
        else:
            candidates = []
            for candidate in sorted(root.glob("*.md")):
                text = read(contained(candidate, root, "ticket path"))
                try:
                    lines = frontmatter(text)
                except TodoError:
                    continue
                ids = re.findall(r"^id: (.+)$", "\n".join(lines), re.M)
                if any(scalar(raw) == ticket_id for raw in ids):
                    candidates.append(candidate)
            if len(candidates) != 1:
                raise TodoError(f"{ticket_id}: expected one ticket by id, found {len(candidates)}; add an explicit Path")
            path = candidates[0].resolve()
        if path in paths:
            raise TodoError(f"duplicate ticket path: {path}")
        paths.add(path)
        fields = parse_ticket(read(path))
        if fields["id"] != ticket_id:
            raise TodoError(f"{path}: expected id {ticket_id}, found {fields['id']}")
        worktree = fields.get("Worktree")
        present = absolute(worktree, f"{ticket_id} Worktree").is_dir() if worktree else False
        tickets.append(Ticket(ticket_id, path, fields, present))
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


def gather(dag: Path) -> Facts:
    dag = dag.resolve()
    text = read(dag)
    header, entries = parse_dag(text)
    listing = run(dag.parent, "worktree", "list", "--porcelain", "-z")
    worktrees = []
    for record in listing.split("\0\0"):
        fields = dict(line.split(" ", 1) for line in record.split("\0") if " " in line)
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
    return Facts(
        tickets=load_tickets(primary, entries), primary=primary, dag=dag, header=header,
        feature_errors=tuple(errors), feature_tip=tip, prd=prd if prd.is_file() else None,
    )


def status(facts: Facts) -> str:
    lines = [f"Primary: {facts.primary}", *(f"{key}: {facts.header[key]}" for key in HEADER_KEYS)]
    lines.append("Feature identity: " + ("FAIL: " + "; ".join(facts.feature_errors) if facts.feature_errors else "OK"))
    for ticket, state in zip(facts.tickets, plan(facts), strict=True):
        fields = ticket.fields
        lines.append(
            f"{ticket.id}\tStage={fields.get('Stage', '-')}\tstate={state.state}"
            f"\tWorktree={'yes' if ticket.worktree_present else 'no'}"
            + "".join(f"\t{key}={fields.get(key, '-')}" for key in ("Builder-Result", "Review", "Landed"))
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only /todo drive state and execution briefs")
    commands = parser.add_subparsers(dest="verb", required=True)
    commands.add_parser("status").add_argument("dag", type=Path)
    brief_parser = commands.add_parser("brief")
    brief_parser.add_argument("dag", type=Path)
    brief_parser.add_argument("kind", choices=tuple(TEMPLATE_NAMES))
    brief_parser.add_argument("ids", nargs="+")
    args = parser.parse_args(argv)
    try:
        facts = gather(args.dag)
        if args.verb == "status":
            output = status(facts)
        else:
            facts.templates = read(Path(__file__).resolve().parents[1] / "references/execution-templates.md")
            output = brief(facts, args.kind, args.ids)
    except TodoError as exc:
        print(f"todo: {exc}", file=sys.stderr)
        return 1
    print(output, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
