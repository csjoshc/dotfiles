"""`av board`: a repo's beads issues as one live page.

Rendered like a diff page (diff.py): a generated HTML file under .agent-local/av/board/ whose
directory the server's mtime watcher already reloads on change, so "live" is a detached `av board
--watch` that rewrites it when `bd export` output changes. A graph node, a table row and the
side panel of a task are each named by bead id: the shell's `c`-pick lands that id in the request's
attributes, so a comment on any of them is a comment on that bead. The page reads and never writes.
A refresh writes to the tracker the fixes that follow from facts (`sweep.apply`): it closes a task
whose pull merged or whose ticket landed, and releases a claim gone quiet.

Each task shows one state, worked out on every read and never stored (`task_state`): Ready, Starting,
Waiting, Held, Working, Needs you, Failed, Stopped, In review, Done or Cancelled. It follows from the
bead, the run record a start from the board leaves in its metadata (`RUN_KEYS`), its pull request (the
one its ref names, else the one of its run's branch) and its live agent. The side panel offers only the
actions that state allows (`actions`), each beside the sentence that says what it will change
(`ACTIONS`). A press is reported to the av server, which runs the action from its verb and the bead,
after checking the task's state offers it now (act.py). A press on Start, Trust and start, Cancel or
Merge runs nothing by itself: av's panel opens beside the page, where Start picks the agent's harness,
Cancel lists what it will stop, close, remove and keep, and Merge shows the pull, each acting on its own
button there. A press on the fix beside a finding in Needs attention runs that fix's one bd call. Any
other change to a bead is the agent's or `bd`'s job, not the board's. A started task's brief is its av
subject (`task_subject`), so a request on it reaches its agent.

Order is the point of the page: `layers` puts every issue after what blocks it and after its
parent, the graph draws that left to right, and the table lists the tasks in the same order with
children under their parent. A live parent gets a view of its own: one thread of work, its graph
and its tasks.

The page holds what its views list, so it does not grow with what the tracker keeps. Its Done view is
the last closed; once more is closed than it lists, every closed task is also on a page for the month
it closed in (`months`), written beside the board like a ticket's page. A month page changes only
when a task of its month does, and offers no action.

`av board --all` writes the hub: one row for each repo whose board is among av's pages, with its
counts and a link to that board. The server's board sweep writes it again on its rounds, since its
counts are of what the sweep leaves. Its link and each page's back to it are shell addresses: a click
is the shell's to follow in the same tab, a framed page having no way to move the page around it, and
a modified click opens a tab. The hub has no button that runs a step or opens a merge.
"""

from __future__ import annotations

import fcntl
import itertools
import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import IO

from avlib import acp, content, core, pages, passkey, pulls, registry, render, subjects, sweep

POLL = 2.0  # seconds between bd reads in the watcher
IDLE = 30 * 60.0  # seconds without a change or an `av board` before the watcher ends
# One board per repo. Its own directory keeps the dir-mtime reload off pages for diffs.
_DIR = (".agent-local", "av", "board")
_INDEX = "index.html"

_META = ("description", "notes", "design", "acceptance_criteria")
_LIVE = sweep.LIVE
# A task's run record: the keys a start from the board writes into the bead's metadata, one at a time
# so other keys there survive: its worktree, branch, base, harness and ACP session id. A bead has a run
# when `av_branch` is set; `av_harness` may be set before one, to choose the task's harness.
RUN_KEYS = ("av_worktree", "av_branch", "av_base", "av_harness", "av_session")
# Set beside the run record when a task's conversation was handed to a terminal (Copy attach command, act.py),
# until Resume takes it back. Its value is "copied"; an older av kept the terminal tab it opened there.
TERMINAL = "av_terminal"
DEFAULT_HARNESS = "codex"
# The header's New task button: its verb, and the word it holds where a task's button holds its bead. A New task
# names no task, but the shell takes a press only with a bead (capture.js bridgeMessage), and finds the button
# to tell what came of it by the two together.
NEW_TASK = "new_task"
NEW_BEAD = "new"
# The close reason the board's Cancel writes. It alone tells Cancelled from Done: every other close,
# a landing, a merge, one made by hand, is Done.
CANCEL_REASON = "Cancelled from the board"
_CHECK = re.compile(r"^\s*[-*] \[([ xX])\]", re.M)


def page_path(top: Path) -> Path:
    return top.joinpath(*_DIR, _INDEX)


# Where a task's own file is kept: the brief its agent was started with, beside the board's directory.
_TASKS = (".agent-local", "av", "tasks")


def task_subject(project: Path, bead: str) -> str:
    """The subject of a task's av requests, as deliver spells one: its brief, `<bead>.md` under the
    project's `.agent-local/av/tasks/`. A start binds it to the task's session, so a request filed on
    it (a Reply, a comment on its changes) reaches the task's agent."""
    return os.path.realpath(project.joinpath(*_TASKS, f"{bead}.md"))


def project_of(path: Path) -> Path | None:
    """The project a file is the board page of, when it is one: the one place `page_path` puts one."""
    top = path.parents[len(_DIR)] if len(path.parents) > len(_DIR) else None
    return top if top and path == page_path(top) else None


def is_page(path: Path) -> bool:
    """Whether a file is the board page of a project."""
    return project_of(path) is not None


def lock_path(top: Path) -> Path:
    return top.joinpath(*_DIR, "watch.lock")


def _bd(project: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["bd", *args], cwd=project, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def _fix(project: Path, argv: list[str]) -> bool:
    """Run one of the sweep's fixes, a `bd` call as argv; whether bd did it."""
    return _bd(project, *argv[1:]) is not None


def spec_files(project: Path, issues: list[dict]) -> dict[str, Path]:
    """spec_id -> the markdown file it names, for the ones that name a file inside the project."""
    root, found = project.resolve(), {}
    for spec in {i["spec_id"] for i in issues if i.get("spec_id")}:
        path = (root / spec).resolve()
        if path.suffix.lower() in (".md", ".markdown") and path.is_relative_to(root) and path.is_file():
            found[spec] = path
    return found


# Two fields of a /todo ticket's frontmatter (skills/shared/TICKET_CONTRACT.md, "Fields the orchestrator
# writes"): `todo.py land` writes Landed once the commit is on the feature branch, then Stage COMPLETE.
_TICKET_FIELD = re.compile(r'^(Stage|Landed): "?(.*?)"?[ \t]*$', re.M)
# What landed becomes part of a command the board runs and a reader copies into a shell: a commit and
# a branch name, and no other text a file could hold.
_LANDED = re.compile(r"[0-9a-f]{7,64} on [A-Za-z0-9][A-Za-z0-9._/-]*")


def landed(specs: dict[str, Path], issues: list[dict]) -> dict[str, str]:
    """spec_id -> what its ticket says landed ("<commit> on <branch>", or "" when it says no more than
    that it is complete), for each live task whose ticket's Stage is COMPLETE. That is the record of
    the drive that built it: its work is on the feature branch, so a task still live missed the close
    its landing makes (bd refused it, or the drive ended first). Only the frontmatter is read, and the
    ticket of a closed task not at all."""
    out: dict[str, str] = {}
    for spec in {i["spec_id"] for i in issues if i.get("status") in _LIVE and i.get("spec_id") in specs}:
        try:
            text = specs[spec].read_text()
        except (OSError, UnicodeDecodeError):
            continue
        fields = dict(_TICKET_FIELD.findall(text.split("\n---", 1)[0])) if text.startswith("---\n") else {}
        if fields.get("Stage") == "COMPLETE":
            what = fields.get("Landed", "")
            out[spec] = what if _LANDED.fullmatch(what) else ""
    return out


def spec_page_name(spec: str) -> str:
    return "spec-" + re.sub(r"[^A-Za-z0-9]+", "-", spec.rsplit(".", 1)[0]).strip("-") + ".html"


def tracked_pulls(project: Path, issues: list[dict], runs: dict[str, dict], cache: Path) -> dict[str, dict]:
    """bead id -> its pull request, for the ones gh knows: the one its `gh-<number>` ref names, else the
    one whose head branch is its run's branch, an open one (or a draft) before the rest, then the
    newest. A ref wins even when gh does not know its pull. No ref and no run, no gh call."""
    wanted = {i["id"]: n for i in issues if (n := pulls.number(i.get("external_ref"))) is not None}
    known = pulls.read(project, cache) if wanted or runs else {}
    found = {bead: known[n] for bead, n in wanted.items() if n in known}
    for bead, run in runs.items():
        heads = [p for p in known.values() if p.get("branch") == run["av_branch"]]
        if bead not in wanted and heads:
            found[bead] = max(heads, key=lambda p: (p["state"] in ("open", "draft"), p["number"]))
    return found


# Where the exports of a tracker are kept, in the checkout that holds the tracker (`_tracker_home`):
# outside the tracker's own directory, so they outlive it.
_ARCHIVE = (".agent-local", "archive", "beads")


def _tracker_home(project: Path) -> Path:
    """The checkout that holds the tracker bd reads from `project`: the project, or, from a linked
    worktree, the checkout bd goes to instead. bd is asked: a worktree can hold a `.beads` of its own
    that bd does not read. An export kept in the worktree would be deleted with it, after a prune had
    deleted the beads it held."""
    try:
        tracker = Path(json.loads(_bd(project, "where", "--json") or "")["path"])
    except (ValueError, KeyError, TypeError):
        return project
    home = next((up for up in tracker.parents if (up / ".git").exists()), project)
    return project if home.resolve() == project.resolve() else home


def archive_path(home: Path, now: datetime) -> Path:
    """The file the next export of the tracker goes to (`bd export -o`), named by the day and never one
    that is there: bd writes over a file, and an earlier export may hold beads a prune has since deleted."""
    folder, day = home.joinpath(*_ARCHIVE), f"{now:%Y-%m-%d}"
    names = (f"{day}.jsonl" if n == 1 else f"{day}-{n}.jsonl" for n in itertools.count(1))
    return next(folder / name for name in names if not (folder / name).exists())


def _held(home: Path, beads: list[dict]) -> str:
    """The name of the last export kept in `home` when it holds each of `beads` as the tracker has it
    now, else "": an export from before a bead last changed is not a copy of it."""
    try:
        last = max(home.joinpath(*_ARCHIVE).glob("*.jsonl"), key=lambda export: export.stat().st_mtime)
        rows = [json.loads(line) for line in last.read_text().splitlines() if line.strip()]
    except (OSError, ValueError):  # no export, one that went away, or one that is not bd's
        return ""
    kept = {row["id"]: row for row in rows if isinstance(row, dict) and "id" in row}
    return last.name if all(kept.get(i["id"]) == i for i in beads) else ""


def _prunable(project: Path) -> int | None:
    """How many beads `sweep.PRUNE` would delete, by bd's own preview; None when bd gave no answer to read."""
    try:
        said = json.loads(_bd(project, *sweep.PREVIEW) or "")
    except ValueError:
        return None
    # bd names the count `pruned_count` when it is none.
    count = said.get("prune_count", said.get("pruned_count")) if isinstance(said, dict) else None
    return count if isinstance(count, int) else None


def collect(project: Path, page: Path | None = None, now: datetime | None = None) -> tuple[str, dict] | None:
    """(raw snapshot, shaped data); the raw text is what a change is told from. `now` is the time the
    sweep measures from: the findings are in the text, so one that time alone creates (a claim going
    stale) moves the snapshot with no change in bd. It makes one thing: the directory of the export a
    finding hands over, since `bd export -o` writes into a directory and makes none. That path is said
    from the project's root, where every command the board hands over is run, or in full when the
    tracker's checkout is another one."""
    exported, ready = _bd(project, "export"), _bd(project, "ready", "--json")
    if exported is None or ready is None:
        return None
    data = shape(exported, ready)
    data["specs"] = spec_files(project, data["issues"])
    data["landed"] = landed(data["specs"], data["issues"])
    data["pulls"] = tracked_pulls(project, data["issues"], data["runs"], (page or page_path(project)).with_name(pulls.CACHE))
    # Only a started task has an agent to ask after; the server answers from its own, a watcher asks it.
    data["agents"] = acp.statuses(project) if data["runs"] else {}
    data["merge"] = passkey.available()
    data["trust"] = acp.offers(project)
    stamps = "".join(f"{spec} {path.stat().st_mtime_ns}\n" for spec, path in sorted(data["specs"].items()))
    stamps += "".join(f"{bead} {p['state']} {p['url']}\n" for bead, p in sorted(data["pulls"].items()))
    stamps += "".join(f"{bead} {json.dumps(agent, sort_keys=True)}\n" for bead, agent in sorted(data["agents"].items()))
    stamps += "".join(f"trust {name} {json.dumps(offer, sort_keys=True)}\n" for name, offer in sorted(data["trust"].items()))
    when = now or datetime.now(UTC)
    home = project
    old = sweep.aged(data["issues"], when)
    # Only once something is that old is bd asked a third time; only when a prune would take some of
    # it is bd asked where its tracker is, and the last export read.
    data["prunable"] = _prunable(project) if old else 0
    if data["prunable"] != 0:
        home = _tracker_home(project)
        export = archive_path(home, when)
        data["archive"] = {"path": str(export.relative_to(project) if home == project else export), "held": _held(home, old)}
    data["findings"] = sweep.findings(data, when)
    if any(found["command"].startswith("bd export ") for found in data["findings"]):
        home.joinpath(*_ARCHIVE).mkdir(parents=True, exist_ok=True)
    stamps += "".join(json.dumps(found) + "\n" for found in data["findings"])
    return exported + ready + stamps, data


def _run_of(i: dict) -> dict | None:
    """The run record in a bead's metadata (`RUN_KEYS` and `TERMINAL`, the ones set), or None when it has
    no branch: then the task was never started from the board."""
    meta = i.get("metadata")
    if not isinstance(meta, dict) or not isinstance(meta.get("av_branch"), str) or not meta["av_branch"]:
        return None
    return {key: meta[key] for key in (*RUN_KEYS, TERMINAL) if isinstance(meta.get(key), str)}


def handed(i: dict) -> bool:
    """Whether the task's conversation was handed to a terminal (`TERMINAL`) and not taken back."""
    meta = i.get("metadata")
    return isinstance(meta, dict) and isinstance(meta.get(TERMINAL), str) and bool(meta[TERMINAL])


def harness(i: dict) -> str:
    """The harness that runs this task: the one its metadata names, else the default."""
    meta = i.get("metadata")
    named = meta.get("av_harness") if isinstance(meta, dict) else None
    return named if isinstance(named, str) and named else DEFAULT_HARNESS


def shape(exported: str, ready: str) -> dict:
    """The board's data out of the two bd answers: issues, the ready set, open blockers, parents, and
    each started task's run record. `agents` (bead -> its live agent, or None) and `trust` (harness ->
    its trust offer, empty when none is needed) start empty: `collect` fills them from acp."""
    issues = [
        i
        for i in (json.loads(line) for line in exported.splitlines() if line.strip())
        if i.get("_type", "issue") == "issue"
    ]
    known = {i["id"] for i in issues}
    live = {i["id"] for i in issues if i.get("status") in _LIVE}
    blocked: dict[str, list[str]] = {}
    parents: dict[str, str] = {}
    edges: list[tuple[str, str, str]] = []  # (before, after, kind): a blocker or a parent comes before
    for i in issues:
        for d in i.get("dependencies") or []:
            other, kind = d.get("depends_on_id", ""), d.get("type")
            if kind not in ("blocks", "parent-child") or other not in known:
                continue
            edges.append((other, i["id"], kind))
            if kind == "parent-child":
                parents[i["id"]] = other
            elif other in live:
                blocked.setdefault(i["id"], []).append(other)
    return {
        "issues": issues,
        "ready": {r["id"] for r in json.loads(ready)},
        "runs": {i["id"]: run for i in issues if (run := _run_of(i))},
        "agents": {},
        "trust": {},
        "blocked": blocked,
        "parents": parents,
        "edges": edges,
        "layers": layers(known, edges),
        "specs": {},
        "landed": {},
        "pulls": {},
        "prunable": None,
        "archive": {"path": "", "held": ""},
        "findings": [],
        "prefix": _shared_prefix(known),
    }


def _shared_prefix(ids: set[str]) -> str:
    """The project prefix every bead id starts with ("dotfiles-"), or nothing when they differ. The
    board shows ids without it; bd takes the short form too."""
    heads = {i.partition("-")[0] + "-" if "-" in i else "" for i in ids}
    return heads.pop() if len(heads) == 1 else ""


def layers(ids: set[str], edges: list[tuple[str, str, str]]) -> dict[str, int]:
    """How many steps come before each issue: 0 can start now, the rest follow their longest chain."""
    before: dict[str, list[str]] = {}
    for src, dst, _ in edges:
        before.setdefault(dst, []).append(src)
    depth: dict[str, int] = {}

    def walk(node: str, path: frozenset[str]) -> int:
        if node not in depth:
            # A cycle bd let through: the edge back counts as no step, so the walk ends.
            depth[node] = max((walk(b, path | {node}) + 1 for b in before.get(node, []) if b not in path), default=0)
        return depth[node]

    for node in sorted(ids):
        walk(node, frozenset())
    return depth


# A task's states and the word each one's chip starts with, in the order a task lives through them,
# which is the order the hub's columns list them.
_STATES = {
    "ready": "Ready",
    "starting": "Starting",
    "waiting": "Waiting",
    "held": "Held",
    "working": "Working",
    "needs_you": "Needs you",
    "failed": "Failed",
    "stopped": "Stopped",
    "in_review": "In review",
    "done": "Done",
    "cancelled": "Cancelled",
}
# One 16px mark per state, drawn with the text colour.
_RING = '<circle cx="8" cy="8" r="6.2"/>'
_ICONS = {
    "ready": _RING + '<circle cx="8" cy="8" r="1.4" fill="currentColor"/>',
    "starting": '<circle cx="8" cy="8" r="6.2" stroke-dasharray="2.4 2.5"/>',
    "waiting": _RING + '<path d="M6.6 6v4M9.4 6v4"/>',
    "held": '<rect x="3.5" y="7.2" width="9" height="6.3" rx="1.3"/><path d="M5.5 7.2V5.4a2.5 2.5 0 0 1 5 0v1.8"/>',
    "working": '<path d="M5 3.4v9.2a.6.6 0 0 0 .9.5l7.3-4.6a.6.6 0 0 0 0-1L5.9 2.9a.6.6 0 0 0-.9.5z"/>',
    "needs_you": _RING + '<path d="M8 4.8v3.8M8 11h.01"/>',
    "failed": _RING + '<path d="M6 6l4 4m0-4-4 4"/>',
    "stopped": _RING + '<rect x="5.9" y="5.9" width="4.2" height="4.2" rx=".6"/>',
    "in_review": '<circle cx="4.5" cy="3.8" r="1.6"/><circle cx="4.5" cy="12.2" r="1.6"/><circle cx="11.5" cy="12.2" r="1.6"/>'
    '<path d="M4.5 5.4v5.2M11.5 10.6V6.6a2 2 0 0 0-2-2H7.4"/>',
    "done": _RING + '<path d="m5.4 8.2 1.8 1.8 3.5-3.7"/>',
    "cancelled": _RING + '<path d="m3.7 12.3 8.6-8.6"/>',
    "more": '<path d="M3.5 8h.01M8 8h.01M12.5 8h.01" stroke-width="2.2"/>',
    "keys": '<rect x="1.75" y="3.75" width="12.5" height="8.5" rx="1.5"/><path d="M4.6 6.7h.01M7 6.7h.01M9.4 6.7h.01M11.8 6.7h.01M5.5 9.5h5"/>',
    "back": '<path d="M12.5 8h-9M7 4.5 3.5 8 7 11.5"/>',
    "stale": '<path d="M8 2.6 14 13H2z"/><path d="M8 6.8v2.8M8 11.3h.01"/>',
    "copy": '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M3.5 10.5h-.3A1.2 1.2 0 0 1 2 9.3V3.2A1.2 1.2 0 0 1 3.2 2h6.1a1.2 1.2 0 0 1 1.2 1.2v.3"/>',
    "out": '<path d="M6 4.5h5.5V10M11.5 4.5l-7 7"/>',
}


def _icon(name: str, cls: str = "") -> str:
    return (
        f'<svg class="orch-icon {cls}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_ICONS[name]}</svg>'
    )


def _mark(name: str) -> str:
    """A state's mark alone, its word in the title: the hub's column heads."""
    return f'<span class="orch-mark" data-state="{name}" title="{_STATES[name]}">{_icon(name)}</span>'


def _chip(i: dict, data: dict) -> str:
    """A task's state as its graph node, its table row, its side panel and its finding show it: the
    mark and the words of `_label`."""
    name = task_state(i, data)
    said = escape(_label(i, data, name))
    return f'<span class="orch-mark orch-badge" data-state="{name}" title="{said}">{_icon(name)}<span class="orch-chip-text">{said}</span></span>'


def _label(i: dict, data: dict, name: str) -> str:
    """What a task's chip says: its state's word, with what it waits on, who holds it, what its agent
    is doing, or why the agent failed."""
    agent = data["agents"].get(i["id"]) or {}
    if name == "waiting":
        if needs := data["blocked"].get(i["id"]):
            return "Waiting on " + ", ".join(n.removeprefix(data["prefix"]) for n in needs)
        until = (i.get("defer_until") or "")[:10]
        return f"Waiting, deferred until {until}" if until else "Waiting, deferred"
    if name == "held":
        return f"Held by {i.get('assignee') or 'someone'}"
    if name == "stopped" and handed(i):
        return "Handed to a terminal"
    if name == "working" and agent.get("detail"):
        return f"Working: {agent['detail']}"
    if name == "failed" and agent.get("cause"):
        return f"Failed: {agent['cause']}"
    if name == "in_review" and _request(agent):
        return "In review, its agent asks a permission"
    if name == "in_review" and agent.get("status") == "failed":
        return "In review, its agent failed" + (f": {agent['cause']}" if agent.get("cause") else "")
    return _STATES[name]


def _attempt(i: dict) -> str:
    """The marker line `todo.py record` leaves on a bead when it records a FAILED or BLOCKED outcome
    and releases it (`<outcome>: <detail>`), else "". Only the last non-empty line of the bead's notes
    speaks: a note written after the marker is the newer word."""
    line = next((line for line in reversed((i.get("notes") or "").splitlines()) if line.strip()), "")
    return line if line.startswith(("FAILED:", "BLOCKED:")) else ""


# A live agent's status (the agent host's word) -> the state of a task it runs. An agent idle between
# turns waits for an answer, as one waiting on a permission does.
_AGENT_STATES = {"starting": "starting", "working": "working", "waiting": "needs_you", "idle": "needs_you", "failed": "failed"}


def task_state(i: dict, data: dict) -> str:
    """The state of one task, out of the bead and the board's shaped `data` alone: its run record
    (`data["runs"]`), its pull request (`data["pulls"]`) and its live agent (`data["agents"]`). The
    first rule that holds decides: closed; a pull open or a draft; started from the board, where the
    agent's status speaks, and no agent is Stopped (a run's state wins over what it waits on); held by
    someone else; waiting on a live blocker or deferred; else ready. Starts no process."""
    bead, status = i["id"], i.get("status", "open")
    if status not in _LIVE:
        return "cancelled" if i.get("close_reason") == CANCEL_REASON else "done"
    pull = data["pulls"].get(bead)
    if pull and pull["state"] in ("open", "draft"):
        return "in_review"
    if bead in data["runs"]:
        agent = data["agents"].get(bead)
        return _AGENT_STATES[agent["status"]] if agent else "stopped"
    if status == "in_progress":
        return "held"
    if bead in data["blocked"] or status == "deferred":
        return "waiting"
    return "ready"


# What each action's button reads, and the sentence beside it saying what a press will change.
ACTIONS = {
    "start": (
        "Start",
        "Creates a worktree and branch for the task and starts the agent you pick in the panel (Codex unless the "
        "task says otherwise) on it in the background, with the task's title, details and ticket. No terminal is needed.",
    ),
    "trust_start": (
        "Trust and start",
        "Lets the agent trust the task's worktree for this start, which it asks before working in a folder it "
        "does not know, then does what Start does: a worktree and branch, and the agent on it in the background.",
    ),
    "reply": ("Reply", "Sends your text to the task's agent as a message; it starts a turn at once."),
    "diff": (
        "View changes",
        "Opens the diff of the task's branch against its base as a page; comments on it go to the task's agent.",
    ),
    "allow": ("Allow", "Answers the agent's permission request: it may run the command or touch the file it named."),
    "deny": ("Deny", "Answers the agent's permission request: it may not run that command or touch that file."),
    "terminal": (
        "Copy attach command",
        "Copies the command that continues this conversation in the agent's own TUI, in its worktree: paste it in "
        "any terminal. The board lets go of the conversation first, so only that terminal writes it, and the task "
        "shows Handed to a terminal until Resume takes it back.",
    ),
    "stop": ("Stop", "Interrupts the agent's turn and ends it. The worktree, branch and any PR stay. The task shows Stopped."),
    "resume": (
        "Resume",
        "Continues the agent's own conversation, with its history, in the same worktree. Only when that "
        "conversation is gone does a fresh agent start, briefed from the task's notes and diff. A Reply also "
        "resumes it, with your text as the agent's next message.",
    ),
    "try_again": ("Try again", "Retries the failed start or turn; the message that failed is kept."),
    "merge": (
        "Merge",
        "After a confirm panel and your passkey (Touch ID, Windows Hello or phone), merges the PR, stops the "
        "agent, removes the worktree, deletes the branch locally and on GitHub, and updates main. Files in the "
        "worktree that are not committed are kept and named, never deleted.",
    ),
    "cancel": (
        "Cancel",
        "After a confirm panel, stops the agent, closes any PR, removes the worktree and keeps the branch on GitHub and "
        "on this machine. A worktree with uncommitted files is kept, and the files named. Reopen brings the task back.",
    ),
    "reopen": ("Reopen", "Puts the cancelled task back to Stopped (its branch exists) or Ready (it never started)."),
}
# What Resume says on a task handed to a terminal, in place of its own sentence.
TAKE_BACK = ("Takes the conversation back from the terminal: quit it in the terminal first, so only the board's agent "
             "writes it. It continues here with its history.")
# What each state offers, primary first, where the state alone decides it (`actions` has the rest).
_OFFERS = {
    "starting": ("cancel",),
    "waiting": ("cancel",),
    "held": (),
    "working": ("reply", "diff", "terminal", "stop", "cancel"),
    "failed": ("try_again", "diff", "cancel"),
    "stopped": ("resume", "reply", "diff", "terminal", "cancel"),
    "done": (),
    "cancelled": ("reopen",),
}
# The filled buttons of each state: what moves the task on. Starting, Waiting, Held and Done have none,
# and a Reply is filled only where it is what the agent waits for.
_PRIMARY = {
    "ready": ("start", "trust_start"),
    "working": ("reply",),
    "needs_you": ("allow", "deny", "reply"),
    "failed": ("try_again",),
    "stopped": ("resume",),
    "in_review": ("allow", "deny", "merge"),
    "cancelled": ("reopen",),
}


def actions(i: dict, data: dict) -> tuple[str, ...]:
    """The actions a task in its state allows, primary first, out of the bead and `data` alone.
    Ready offers Trust and start in Start's place when the task's harness needs the folder trusted;
    a plan (a task with live children) gets no Start of its own. Needs you offers Allow and Deny when
    the agent asks a permission, else Reply. In review offers no Merge for a draft, which GitHub does
    not merge, and Copy attach command while an agent runs, else Resume, beside it when the task was handed to a terminal.
    Its agent's own needs are offered there too, each in Reply's place, since the agent would not read one: Allow
    and Deny when it asks a permission, Try again when it failed."""
    name, bead = task_state(i, data), i["id"]
    agent = data["agents"].get(bead)
    if name == "ready":
        live = {x["id"] for x in data["issues"] if x.get("status") in _LIVE}
        plan = any(parent == bead and child in live for child, parent in data["parents"].items())
        start = () if plan else ("trust_start" if data["trust"].get(harness(i)) else "start",)
        return (*start, "cancel")
    if name == "needs_you":
        request = _request(agent)
        answer = tuple(a for a in ("allow", "deny") if request[a]) if request else ("reply",)
        return (*answer, "diff", "terminal", "stop", "cancel")
    if name == "in_review":
        merge = () if data["pulls"][bead]["state"] == "draft" else ("merge",)
        if request := _request(agent):
            return (*(a for a in ("allow", "deny") if request[a]), *merge, "diff", "terminal", "cancel")
        if agent and agent.get("status") == "failed":
            return (*merge, "diff", "try_again", "cancel")
        return (*merge, "diff", "reply", *(("terminal",) if agent else ("resume", "terminal") if handed(i) else ("resume",)), "cancel")
    return _OFFERS[name]


def no_terminal(i: dict, data: dict) -> str:
    """"" when Copy attach command can hand this task's conversation to a terminal, else why not: the task's
    harness has no command that continues a conversation in one. The board shows the button disabled with it,
    and the server refuses a press with it."""
    name = (data["runs"].get(i["id"]) or {}).get("av_harness") or harness(i)
    row = acp.HARNESSES.get(name)
    return "" if row and row.resume else f"{name} has no command that continues this conversation in a terminal"


def _request(agent: dict | None) -> dict | None:
    """The permission request a live agent waits on (acp.card), or None."""
    request = agent.get("request") if agent else None
    return request if isinstance(request, dict) else None


# What the agent of a permission request wants, by the tool kind it names (ACP's ToolKind); any other
# kind is said in the agent's own title.
_WANTS = {
    "execute": "run a command",
    "edit": "change a file",
    "delete": "delete a file",
    "move": "move a file",
    "fetch": "open a web page",
}
# The line of a card whose agent offers no Allow but one that always allows, which the board never sends.
ONLY_ALWAYS = "This agent only offers to always allow; answer it in its terminal (Copy attach command)."


def _card(i: dict, data: dict) -> str:
    """The permission card of a task whose agent asks one, in Needs you or In review, above its action bar:
    what the agent wants, the request exactly as acp drew it (`shown`), and the line for an agent that
    offers no once-only Allow. "" for any other task."""
    request = _request(data["agents"].get(i["id"]))
    if request is None or task_state(i, data) not in ("needs_you", "in_review"):
        return ""
    wants = f"The agent wants to {_WANTS[request['kind']]}" if request["kind"] in _WANTS else f"The agent asks: {request['title']}"
    note = "" if request["allow"] else f'<p class="orch-ask-note">{escape(ONLY_ALWAYS)}</p>'
    return (
        f'<section class="orch-ask" aria-label="Permission request"><h3>{escape(wants)}</h3>'
        f'<pre class="orch-ask-shown"><code>{escape(request["shown"])}</code></pre>{note}</section>'
    )


def _key(data: dict):
    return lambda i: (data["layers"].get(i["id"], 0), i.get("priority") or 5, i["id"])


def ordered(data: dict, ids: set[str]) -> list[tuple[dict, int]]:
    """The issues named, as (issue, indent), in dependency order, a child under its parent when both are named."""
    kids: dict[str | None, list[dict]] = {}
    for i in sorted((i for i in data["issues"] if i["id"] in ids), key=_key(data)):
        parent = data["parents"].get(i["id"])
        kids.setdefault(parent if parent in ids else None, []).append(i)
    out: list[tuple[dict, int]] = []

    def emit(parent: str | None, indent: int) -> None:
        for i in kids.get(parent, []):
            out.append((i, indent))
            emit(i["id"], indent + 1)

    emit(None, 0)
    return out


DONE_SHOWN = 50  # the Done view lists this many, the last closed first


def runs(data: dict) -> list[tuple[str, str, set[str]]]:
    """The views of the board as (id, title, issue ids). `all` holds what is live and what touches it;
    `attention` is there when the sweep found something, and holds the tasks it found it on; each parent that is still live gets a view of its own with everything under it, done or not; `done`
    is the last of what was closed, so a finished task leaves the other views and is still found.
    With nothing live, `all` holds everything; once that is more than `done` lists, `done` stands in its place."""
    by_id = {i["id"]: i for i in data["issues"]}
    live = {i for i, x in by_id.items() if x.get("status") in _LIVE}
    touching = {n for a, b, _ in data["edges"] if a in live or b in live for n in (a, b)}
    done = ("done", "Done", {i["id"] for i in _closed(data)[:DONE_SHOWN]})
    attention = [("attention", "Needs attention", {f["bead"] for f in data["findings"] if f["bead"]})] if data["findings"] else []
    if not live and len(by_id) > DONE_SHOWN:
        # One list of every task the tracker ever closed grows without end: the board opens on the last closed.
        return [done, *attention]
    out = [("all", "All tasks", (live | touching) or set(by_id)), *attention]
    under: dict[str, set[str]] = {}
    for child in data["parents"]:
        top, seen = child, {child}
        while (up := data["parents"].get(top)) and up not in seen:
            top = up
            seen.add(up)
        under.setdefault(top, {top}).add(child)
    for top in sorted(under, key=lambda t: _key(data)(by_id[t])):
        if top in live:
            out.append((top, by_id[top].get("title") or top, under[top]))
    if live and len(live) < len(by_id):
        out.append(done)
    return out


def _closed(data: dict) -> list[dict]:
    """What is closed, the last closed first."""
    shut = [i for i in data["issues"] if i.get("status") not in _LIVE]
    return sorted(shut, key=lambda i: i.get("closed_at") or i.get("updated_at") or "", reverse=True)


def _month(i: dict) -> str:
    """The month a task closed in, as "2026-11": by its close time, or its last move when bd kept none."""
    stamp = (i.get("closed_at") or i.get("updated_at") or "")[:7]
    return stamp if re.fullmatch(r"\d{4}-\d{2}", stamp) else "undated"


def _month_label(month: str) -> str:
    try:
        return datetime.strptime(month, "%Y-%m").strftime("%b %Y")
    except ValueError:
        return "No date"


def months(data: dict) -> dict[str, list[dict]]:
    """What is closed, by the month it closed in, the latest month and the last closed first. Each month
    is a page beside the board (`month_page_name`), so a task the Done view leaves out is still listed.
    Empty while that view lists all that is closed: no page is needed then."""
    shut = _closed(data)
    out: dict[str, list[dict]] = {}
    for i in shut if len(shut) > DONE_SHOWN else []:
        out.setdefault(_month(i), []).append(i)
    return out


def month_page_name(month: str) -> str:
    return f"done-{month}.html"


def homes(data: dict) -> dict[str, str]:
    """bead -> the file that lists it, for a link from another page: the board for what its views hold,
    else the page of the month the task closed in."""
    out = {bead: _INDEX for _, _, ids in runs(data) for bead in ids}
    for month, shut in months(data).items():
        for i in shut:
            out.setdefault(i["id"], month_page_name(month))
    return out


def progress(i: dict, data: dict) -> tuple[int, int] | None:
    """(done, of): closed children for a parent, else the ticked boxes of the issue's own checklists."""
    by_id = {x["id"]: x for x in data["issues"]}
    kids = [by_id[c] for c, p in data["parents"].items() if p == i["id"]]
    if kids:
        return sum(k.get("status") not in _LIVE for k in kids), len(kids)
    boxes = [m for k in _META for m in _CHECK.findall(i.get(k) or "")]
    return (sum(b != " " for b in boxes), len(boxes)) if boxes else None


def _ago(stamp: str | None, running: bool = False) -> str:
    """A time the script words as "3h ago". `running` marks the last move of a task someone holds: the
    script flags one that has not moved for `sweep.STALE`."""
    if not stamp:
        return ""
    # The mark the script shows on a held task that has gone quiet; its words are for a reader that sees no icon.
    stale = f'<span class="orch-stale" hidden>{_icon("stale")}<span class="orch-sr">No update in {sweep.STALE.days} days or more. </span></span>' if running else ""
    return f'{stale}<time class="ago" datetime="{escape(stamp)}"{" data-running" if running else ""}>{escape(stamp[:10])}</time>'


def _code(bead: str, prefix: str = "") -> str:
    """A bead id as the board shows it: without the project prefix, the whole id in its title."""
    return f'<code translate="no" title="{escape(bead)}">{escape(bead.removeprefix(prefix))}</code>'


def _graph(data: dict, run: str, ids: set[str]) -> str:
    """One view's issues, left to right in the order they can be done: each node says its column and its
    row in it, and the page's script places them and draws the edges for the width it has. A message
    stands in when nothing depends on anything: the table already says all there is."""
    by_id = {i["id"]: i for i in data["issues"]}
    edges = [(a, b, k) for a, b, k in data["edges"] if a in ids and b in ids]
    if not edges:
        return '<div class="orch-board orch-unavailable"><p class="orch-muted orch-small">No dependencies between these tasks.</p></div>'
    # Layers again, over what is drawn: a chain outside the view takes no column.
    col = layers(ids, edges)
    before: dict[str, list[str]] = {}
    for a, b, _ in edges:
        before.setdefault(b, []).append(a)
    at: dict[str, tuple[int, int]] = {}
    for c in range(max(col.values()) + 1):
        # Under what it follows, then by priority: an edge crosses as few rows as the order allows.
        column = sorted(
            (n for n in ids if col[n] == c),
            key=lambda n: (min((at[b][1] for b in before.get(n, []) if b in at), default=0), *_key(data)(by_id[n])[1:]),
        )
        for row, n in enumerate(column):
            at[n] = (c, row)
    nodes = "".join(
        f'<button class="orch-node" type="button" id="n-{escape(run)}-{escape(n)}" name="{escape(n)}" '
        f'data-task="{escape(n)}" data-col="{c}" data-row="{r}" aria-pressed="false">'
        f'<span class="orch-node-meta">{_chip(by_id[n], data)}{_code(n, data["prefix"])}{_pull_chip(by_id[n], data)}</span>'
        f'<span class="orch-node-title">{escape(by_id[n].get("title") or "")}</span></button>'
        for n, (c, r) in sorted(at.items(), key=lambda item: item[1])
    )
    wires = escape(json.dumps([[a, b, "part" if k == "parent-child" else "blocks"] for a, b, k in edges]))
    return (
        f'<div class="orch-board" role="group" aria-label="Task dependencies, from prerequisite to dependent" '
        f'data-edges="{wires}"><div class="orch-canvas"><svg class="orch-edge-board" aria-hidden="true" '
        f'focusable="false"></svg>{nodes}</div></div>'
    )


def _rows(beads: list[str], prefix: str, items: list[str]) -> str:
    """The rows of a view, with one column as wide as its longest id, so the titles line up."""
    widest = max((len(b.removeprefix(prefix)) for b in beads), default=3)
    return f'<ul class="orch-rows" style="--id-w:{widest}ch">{"".join(items)}</ul>'


def _table(data: dict, run: str, rows: list[tuple[dict, int]], history: bool = False) -> str:
    """A view's tasks as a list, in the order they can be done. A row ends in at most one thing: the
    merge of its pull request, else when a held or a closed task last moved. What a task waits on is
    in its chip."""
    if not rows:
        return '<p class="orch-empty orch-small orch-muted">No tasks here. <code>bd create "title"</code> adds one.</p>'
    prefix, out = data["prefix"], []
    for i, indent in rows:
        bead, running = i["id"], i.get("status") == "in_progress"
        if _mergeable(i, data):
            # The row's one action sits at its end, so a pull that can be merged shows without opening the task.
            side = _merge_button(bead, data.get("merge", ""))
        elif running or history:
            side = f'<span class="orch-side-note">{_ago((i.get("closed_at") if history else None) or i.get("updated_at"), running)}</span>'
        else:
            side = ""
        out.append(
            f'<li class="orch-row"><button class="orch-row-task" type="button" id="r-{escape(run)}-{escape(bead)}" '
            f'name="{escape(bead)}" data-task="{escape(bead)}" aria-pressed="false"'
            + (f' style="--indent:{indent}"' if indent else "")
            + f'>{_code(bead, prefix)}<span class="orch-row-title">{escape(i.get("title") or "(untitled)")}</span>{_chip(i, data)}</button>{side}</li>'
        )
    return _rows([i["id"] for i, _ in rows], prefix, out)


# What the button beside a finding calls its verb. The av server runs that verb's one bd call on a press
# (act.py has the calls).
_RUNS = {"close": "Finish", "reclaim": "Reclaim", "release": "Release"}


def _ask(verb: str, bead: str, detail: str) -> str:
    """The button that runs a finding's fix on one bead, named by its verb. av's bridge reports the press
    to the shell, and the shell has the av server run the verb's bd call, built from the verb and the bead
    alone: `detail`, the command beside it to copy, is not what runs."""
    return (
        f'<button class="orch-copy" type="button" data-av-ask="{escape(verb)}" data-bead="{escape(bead)}" '
        f'data-detail="{escape(detail)}" aria-label="{escape(f"{_RUNS[verb]} {bead}: runs bd now")}">{_RUNS[verb]}</button>'
    )


def _merge_button(bead: str, why: str = "") -> str:
    """The button that opens the merge of the pull request a bead tracks. It merges nothing: av's
    bridge reports the press, and the shell's panel, outside this page, shows the pull as the server
    read it, with the Confirm that merges. The button holds the bead and no address or number: the
    server finds the pull by the tracker's own ref (act.py), so nothing this page says names one.
    `why` is the reason no merge can run here (passkey.available): the button is disabled and says it."""
    label = f"Merge the pull request of {bead}: {why or 'the panel asks you to confirm'}"
    off = f' disabled title="{escape(why)}"' if why else ""
    return (
        f'<button class="orch-copy orch-primary" type="button" data-av-ask="merge" data-bead="{escape(bead)}"{off} '
        f'aria-label="{escape(label)}">Merge</button>'
    )


def _new_task_button() -> str:
    """The header's New task button. It creates nothing: av's bridge reports the press, and the shell's panel,
    outside this page, holds the title, details and harness boxes, and the Create that posts them."""
    effect = "Create a task from a title and details you type in the panel; it lands in Ready"
    return (
        f'<button class="orch-copy orch-primary" type="button" data-av-ask="{NEW_TASK}" data-bead="{NEW_BEAD}" '
        f'title="{escape(effect)}">New task</button>'
    )


def _pull_chip(i: dict, data: dict) -> str:
    """The mark a graph node and a table row carry for the pull request a task tracks, so the task
    with something to merge is found without opening each one: filled when the pull can be merged
    now, plain while it is a draft. A merged or closed pull is the task's history and gets none."""
    pull = data["pulls"].get(i["id"])
    if not pull or pull["state"] not in ("open", "draft") or i.get("status") not in _LIVE:
        return ""
    ready = _mergeable(i, data)
    says = "ready to merge" if ready else "a draft"
    return (
        f'<span class="orch-pull{" orch-pull-ready" if ready else ""}" title="PR #{pull["number"]}, {says}">'
        f'PR #{pull["number"]}{" · merge" if ready else " · draft"}</span>'
    )


def _mergeable(i: dict, data: dict) -> bool:
    """Whether the board offers to merge this task's pull request: the task is live and the pull is
    open and not a draft (pulls.py tells those apart)."""
    pull = data["pulls"].get(i["id"])
    return bool(pull) and pull["state"] == "open" and i.get("status") in _LIVE


def _copy(text: str, label: str, shown: str) -> str:
    """A button that copies `text`: an id or a command to run by hand."""
    return f'<button class="orch-copy" type="button" data-copy="{escape(text)}" aria-label="{escape(label)}">{shown}</button>'


# The verb of the button beside a finding, by the bd call its command makes: one safe call on one bead,
# which the av server runs on a press (act.py). An export and a prune are of the whole tracker, and a
# prune deletes for good: neither is run by one press. `bd update` is the release of a task in progress
# that carries no lease, the only update the sweep hands over.
_FIXES = {"close": "close", "reclaim": "reclaim", "update": "release"}


def _attention(data: dict, title: str, hidden: bool) -> str:
    """The sweep's findings as a view: the task, what is wrong with it, and the step that fixes it, beside
    the button that copies its command. A finding about the tracker has no task, and one that needs a
    decision has no command."""
    by_id = {i["id"]: i for i in data["issues"]}
    found, out, seen = data["findings"], [], set()
    for f in found:
        bead = f["bead"]
        task = ""
        if bead:
            # A task with two findings has two rows; the first is the one an address or a key lands on.
            anchor = "" if bead in seen else f' id="r-attention-{escape(bead)}"'
            seen.add(bead)
            task = (
                f'<button class="orch-row-task" type="button"{anchor} name="{escape(bead)}" data-task="{escape(bead)}" '
                f'aria-pressed="false">{_code(bead, data["prefix"])}'
                f'<span class="orch-row-title">{escape(by_id[bead].get("title") or "(untitled)")}</span>{_chip(by_id[bead], data)}</button>'
            )
        verb = _FIXES.get(f["command"].split(" ", 2)[1]) if f["command"] else None
        # No command: nothing one press can do.
        fix = '<span class="orch-side-note">Needs a decision</span>'
        if f["command"]:
            fix = _copy(f["command"], f"Copy command: {f['command']}", _icon("copy")) + (_ask(verb, bead, f["command"]) if verb else "")
        out.append(f'<li class="orch-row orch-finding"><div>{task}<p class="orch-what">{escape(f["what"])}</p></div>{fix}</li>')
    first = next((f["bead"] for f in found if f["bead"]), "")
    # The view's counts are the board's, as `All tasks` counts them: findings are not tasks done.
    states = [task_state(i, data) for i, _ in ordered(data, runs(data)[0][2])]
    return (
        f'<div class="orch-view" data-run="attention" data-title="{escape(title)}" data-initial="{escape(first)}" '
        f'data-done="{_finished(states)}" data-total="{len(states)}"{" hidden" if hidden else ""}>'
        f'<section class="orch-panel">{_rows([f["bead"] for f in found], data["prefix"], out)}</section></div>'
    )


def _view(data: dict, run: str, title: str, ids: set[str], hidden: bool, month: str | None = None) -> str:
    """One view: its tasks as a list, and as a graph the script shows in the list's place when the
    address asks for it. The script shows the view the address names. `done` is a list with no graph:
    what is finished has no order left to show. The board's `done` says how much it leaves out and links
    the pages that list it; the `done` of a month page (`month`) is that whole month."""
    if run == "attention":
        return _attention(data, title, hidden)
    history = run == "done"
    rows = [(i, 0) for i in _closed(data) if i["id"] in ids] if history else ordered(data, ids)
    states = [task_state(i, data) for i, _ in rows]
    first = next((i["id"] for want in _FIRST for (i, _), got in zip(rows, states, strict=True) if got == want), "")
    total = sum(i.get("status") not in _LIVE for i in data["issues"])
    cut = ""
    if history and month is None and total > len(rows):
        older = next(iter(months(data)), None)
        browse = f'<a class="orch-copy" href="{month_page_name(older)}">Browse by month</a>' if older else ""
        cut = f'<p class="orch-empty orch-more orch-small orch-muted"><span>last {len(rows)} of {total}</span>{browse}</p>'
    graph = "" if history else f'<section class="orch-panel orch-graph" hidden>{_graph(data, run, ids)}</section>'
    return (
        f'<div class="orch-view" data-run="{escape(run)}" data-title="{escape(title)}" data-initial="{escape(first)}" '
        f'data-done="{_finished(states)}" data-total="{len(states)}"{" hidden" if hidden else ""}>'
        f'<section class="orch-panel orch-list">{_table(data, run, rows, history)}{cut}</section>{graph}</div>'
    )


# The task a view opens on: what needs you, then what failed, what runs, what is in review, what can
# start, then what waits on someone or something else, then what is closed.
_FIRST = ("needs_you", "failed", "working", "starting", "stopped", "in_review", "ready", "held", "waiting", "done", "cancelled")


def _finished(states: list[str]) -> int:
    """How many of these tasks are closed: done or cancelled."""
    return sum(name in ("done", "cancelled") for name in states)


def _refs(ids: list[str], prefix: str, away: dict[str, str] | None = None) -> str:
    """Each task named as a button that chooses it here, or, for one this page does not list (`away`
    has the file that does), as a link to it there."""
    return "".join(
        f'<a class="orch-ref" href="{escape(away[n])}#task={escape(n)}">{_code(n, prefix)}</a>'
        if away and n in away
        else f'<button class="orch-ref" type="button" data-task="{escape(n)}">{_code(n, prefix)}</button>'
        for n in ids
    )


def _facts(i: dict) -> list[str]:
    """The line under a task's title in its side panel, after its state's chip: its type when it is not
    a plain task, its priority, who it is assigned to, and how many comments it has. Who holds a task
    in progress, and until when one is deferred, is the chip's to say."""
    facts = ([i["issue_type"]] if i.get("issue_type") not in (None, "task") else []) + [f"P{i.get('priority', '?')}"]
    if i.get("assignee") and i.get("status") != "in_progress":
        facts.append(i["assignee"])
    if i.get("comment_count"):
        facts.append(f"{i['comment_count']} comments")
    return facts


def _detail(i: dict, data: dict, away: dict[str, str] | None = None, asks: bool = True) -> str:
    """What the side panel shows of one issue. Named by its bead, so a `c`-pick on it is a comment on that bead.
    `away` is `_refs`'s. A page that is not the board passes `asks` false and gets no action: the shell
    takes a press from the board's own file alone."""
    bead, prefix = i["id"], data["prefix"]
    needs = [a for a, b, k in data["edges"] if b == bead and k == "blocks"]
    wanted_by = [b for a, b, k in data["edges"] if a == bead and k == "blocks"]
    rows = []
    if parent := data["parents"].get(bead):
        rows.append(("Part of", _refs([parent], prefix, away)))
    # A relation with nothing in it is left out: "None" twice on every task is noise.
    rows += [(label, _refs(ids, prefix, away)) for label, ids in (("Depends on", needs), ("Required by", wanted_by)) if ids]
    if bead not in data["runs"] and i.get("status") == "open" and (attempt := _attempt(i)):
        # A failed attempt of a drive leaves the task Ready; the panel says it failed and why with the
        # marker line itself, and the full notes stay in Notes.
        rows.append(("Last attempt", f"<code>{escape(attempt)}</code>"))
    if done := progress(i, data):
        rows.append(
            ("Progress", f'<span class="orch-prog"><progress max="{done[1]}" value="{done[0]}"></progress>'
             f'<span class="orch-mono">{done[0]} / {done[1]} done</span></span>')
        )
    if spec := i.get("spec_id"):
        # A ticket that is a file of the project is linked by its name; any other is shown as the bead names it.
        shown = f"<code>{escape(spec)}</code>"
        if spec in data["specs"]:
            shown = f'<a href="{spec_page_name(spec)}" title="{escape(spec)}"><code translate="no">{escape(Path(spec).name)}</code></a>'
        rows.append(("Ticket", shown))
    pull = data["pulls"].get(bead)
    # The URL is gh's own answer; the page is framed, so the pull request opens beside it.
    link = f'<a href="{escape(pull["url"])}" target="_blank" rel="noopener">PR #{pull["number"]}{_icon("out")}</a> {escape(pull["state"])}' if pull else ""
    if ref := i.get("external_ref"):
        rows.append(("Tracks", link or f"<code>{escape(ref)}</code>"))
    elif pull:
        # Found by its run's branch: no agent had to record it.
        rows.append(("Pull request", link))
    facts, running = _facts(i), i.get("status") == "in_progress"
    # Its last move, of the times bd recorded: the one a reader acts on. A held task's is marked when it has gone quiet.
    when = ("Closed", i.get("closed_at")) if i.get("status") not in _LIVE and i.get("closed_at") else ("Updated", i.get("updated_at"))
    fields = "".join(
        f'<div class="orch-field"><h3>{k.replace("_", " ").capitalize()}</h3><p>{escape(i[k])}</p></div>' for k in _META[1:] if i.get(k)
    )
    copies = _copy(bead, f"Copy id {bead}", "Copy ID")
    short = bead.removeprefix(prefix)
    return (
        f'<article class="orch-detail" id="b-{escape(bead)}" name="{escape(bead)}" data-task="{escape(bead)}" hidden>'
        f'<div class="orch-detail-head"><h2>{escape(i.get("title") or "(untitled)")}</h2>'
        f'<details class="orch-menu"><summary class="orch-copy orch-icon-button" aria-label="{escape(f"More for {short}")}">{_icon("more")}</summary>'
        f'<div class="orch-menu-list">{copies}</div></details></div>'
        f'<p class="orch-facts">{_chip(i, data)}<code translate="no">{escape(short)}</code>'
        f'<span class="orch-muted">{escape(" · ".join(facts))}</span></p>'
        + (_card(i, data) + _actions(i, data) if asks else "")
        + (f'<p class="orch-description">{escape(i["description"])}</p>' if i.get("description") else "")
        + ('<dl class="orch-relations">' + "".join(f'<div class="orch-relation"><dt>{k}</dt><dd>{v}</dd></div>' for k, v in rows) + "</dl>" if rows else "")
        + fields
        + (f'<p class="orch-when orch-small orch-muted">{when[0]} {_ago(when[1], running and when[0] == "Updated")}</p>' if when[1] else "")
        + "</article>"
    )


def _actions(i: dict, data: dict) -> str:
    """A task's one action bar: a button for each of `actions`, the primary ones filled, each beside the
    sentence saying what a press will change. A button holds its action and the bead, and nothing else:
    the server checks the action against the task's state as it reads it. Allow and Deny hold the id of the
    request the card shows too, so a press answers that request and never a newer one. Merge is its own
    button (`_merge_button`): it opens av's panel. "" for a state that offers nothing."""
    bead, name, out = i["id"], task_state(i, data), []
    request = _request(data["agents"].get(bead))
    for action in actions(i, data):
        label, effect = ACTIONS[action]
        said = f"e-{bead}-{action}"
        asked = f' data-request="{escape(str(request["id"]))}"' if request and action in ("allow", "deny") else ""
        # Copy attach command where there is none: disabled, its reason in place of what it would change.
        off = ""
        if action == "terminal" and (why := no_terminal(i, data)):
            off, effect = " disabled", f"{why}."
        if action == "merge" and data.get("merge"):
            effect = data["merge"]
        if action == "resume" and handed(i):
            effect = TAKE_BACK
        # Copy attach command is a clipboard icon, its words its name and tooltip.
        icon = action == "terminal"
        shown = _icon("copy") if icon else label
        named = f' aria-label="{label}" title="{label}"' if icon else ""
        button = (
            _merge_button(bead, data.get("merge", ""))
            if action == "merge"
            else f'<button class="orch-copy{" orch-primary" if action in _PRIMARY.get(name, ()) else ""}" type="button" '
            f'data-av-ask="{action}" data-bead="{escape(bead)}"{asked}{off}{named} aria-describedby="{escape(said)}">{shown}</button>'
        )
        out.append(f'<div class="orch-action">{button}<p class="orch-effect" id="{escape(said)}">{escape(effect)}</p></div>')
    return f'<div class="orch-actions">{"".join(out)}</div>' if out else ""


def _tab(data: dict, run: str, title: str, ids: set[str]) -> str:
    """A view's tab: its name cut to one line, with the whole of it in the title, and how far along it is."""
    members = [i for i in data["issues"] if i["id"] in ids]
    plain = run in ("all", "attention", "done")
    if run == "attention":
        count = str(len(data["findings"]))  # the findings, not the tasks: one is about no task
    else:
        count = str(len(members)) if plain else f"{_finished([task_state(i, data) for i in members])}/{len(members)}"
    name = (
        f"<span>{escape(title)}</span>"
        if plain
        else f'{_code(run, data["prefix"])}<span class="orch-run-title">{escape(title)}</span>'
    )
    return (
        f'<a class="orch-run" data-run="{escape(run)}" href="#run={escape(run)}" title="{escape(title)}">'
        f'{name}<span class="orch-count orch-mono">{count}</span></a>'
    )


def _month_tabs(data: dict, month: str, hub: str = "") -> str:
    """A month page's tabs: every month with how many closed in it, beside the way back to the board's
    Done view and, when `hub` names it, the hub — all in sight while the months scroll."""
    tabs = ""
    for name, shut in months(data).items():
        current = ' aria-current="page"' if name == month else ""
        tabs += (
            f'<a class="orch-run" href="{month_page_name(name)}"{current}>{_month_label(name)}'
            f'<span class="orch-count orch-mono">{len(shut)}</span></a>'
        )
    return (
        f'<div class="orch-months"><a class="orch-run" href="{_INDEX}#run=done">{_icon("back")}Board</a>'
        f'{_back_to_hub(hub)}<nav class="orch-nav" aria-label="Closed tasks by month">{tabs}</nav></div>'
    )


def page(data: dict, project_name: str, month: str | None = None, hub: str = "") -> str:
    """The board's page, or with `month` the page of what closed in that month: the same list and side
    panel over one view, with the months as its tabs and no button that runs a step. `hub` is the
    hub's address for the link back to it, when the hub is among av's pages."""
    title = f"{escape(project_name)} board"
    if month is None:
        views = runs(data)
        tabs = ""
        if len(views) > 1:
            tabs = '<nav class="orch-nav" aria-label="Views">' + "".join(_tab(data, *view) for view in views) + "</nav>"
        if hub:
            tabs = f'<div class="orch-months">{_back_to_hub(hub)}{tabs}</div>'
        new = _new_task_button()
    else:
        views = [("done", f"Done, {_month_label(month)}", {i["id"] for i in months(data).get(month, [])})]
        tabs, new = _month_tabs(data, month, hub), ""
        title = f"{escape(views[0][1])} · {title}"
    stack = "".join(_view(data, run, name, ids, hidden=n > 0, month=month) for n, (run, name, ids) in enumerate(views))
    # Only what a view lists: a row is the one way to a task's details, and a tracker keeps every task it closed.
    listed = set().union(*(ids for _, _, ids in views))
    away = {bead: file for bead, file in homes(data).items() if bead not in listed}
    details = "".join(_detail(i, data, away, asks=month is None) for i in data["issues"] if i["id"] in listed)
    return f"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>{pages.colour_variables()}{_CSS}</style>
<body data-project="{escape(project_name)}">
<main class="orch-main">
<div class="orch-mast">
<h1><span translate="no">{escape(project_name)}</span> board</h1>
<div class="orch-tools">
{new}<div class="orch-display" role="group" aria-label="Display">
<button type="button" data-show="list" aria-pressed="true">List</button><button type="button" data-show="graph" aria-pressed="false">Graph</button>
</div>
<details class="orch-menu orch-keys"><summary class="orch-copy orch-icon-button" aria-label="Keyboard shortcuts">{_icon("keys")}</summary>
<dl class="orch-menu-list">
<div><dt><kbd>↑</kbd><kbd>↓</kbd></dt><dd>Move between tasks</dd></div>
<div><dt><kbd>[</kbd><kbd>]</kbd></dt><dd>Switch views</dd></div>
<div><dt><kbd>c</kbd></dt><dd>Comment</dd></div>
</dl></details>
</div>
</div>
{tabs}
<div class="orch-layout">
<div class="orch-stack">{stack}</div>
<aside class="orch-side" aria-label="Task details">
<a class="orch-back orch-copy" href="#">{_icon("back")}<span></span></a>
{details}
</aside>
</div>
</main>
<script>{_ago_js()}{_JS}</script>
</body>
</html>
"""


def spec_page(spec: str, path: Path, beads: list[str], home: dict[str, str] | None = None, hub: str = "") -> str:
    """A ticket's markdown file as a page beside the board, so a card can link to it and a comment
    on it reaches the same thread. Each of its tasks is linked on the page that lists it (`homes`),
    and `hub` is the hub's address for a second way back, when the hub is among av's pages."""
    try:
        body = render.render_markdown(path)
    except (RuntimeError, subprocess.CalledProcessError):
        body = f"<pre>{escape(path.read_text(errors='replace'))}</pre>"
    back = "".join(f'<a class="orch-ref" href="{escape((home or {}).get(b, _INDEX))}#task={escape(b)}">{_code(b)}</a>' for b in beads)
    boards = f'<a class="orch-back orch-copy" href="{escape(hub)}">{_icon("back")}<span>Boards</span></a>' if hub else ""
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(spec)}</title>
<style>{pages.colour_variables()}{_CSS}</style>
<body>
<main class="orch-main orch-spec">
<nav class="orch-nav"><a class="orch-back orch-copy" href="{_INDEX}">{_icon("back")}<span>Board</span></a>{boards}</nav>
<section class="orch-panel">
<div class="orch-section-bar"><h2><code>{escape(spec)}</code></h2><span class="orch-relation"><dd>{back}</dd></span></div>
<div class="orch-doc">{body}</div>
</section>
</main>
</body>
"""


# Words each `_ago` time as "3h ago". Its own script: the board and the hub both run it. QUIET_SECONDS and QUIET_DAYS are
# `sweep.STALE`, filled in by `_ago_js`: the mark and the sweep's release have one threshold.
_AGO_JS = r"""
const UNITS = [["d", 86400], ["h", 3600], ["m", 60]];
const ago = () => {
  for (const t of document.querySelectorAll("time.ago")) {
    const s = (Date.now() - Date.parse(t.dateTime)) / 1000;
    const [unit, size] = UNITS.find(([, size]) => s >= size) ?? ["m", 60];
    t.textContent = s < 60 ? "just now" : Math.floor(s / size) + unit + " ago";
    t.title = new Date(t.dateTime).toLocaleString();
    // Held, and not moved for as long as the sweep waits: the next refresh releases the claim.
    const stale = t.hasAttribute("data-running") && s >= QUIET_SECONDS;
    // The mark before the time, which says so in words too.
    if (t.previousElementSibling?.classList.contains("orch-stale")) t.previousElementSibling.hidden = !stale;
    if (stale) t.title += " · held, no update in QUIET_DAYS days or more";
  }
};
"""


def _ago_js() -> str:
    quiet = sweep.STALE
    return _AGO_JS.replace("QUIET_SECONDS", str(int(quiet.total_seconds()))).replace("QUIET_DAYS", str(quiet.days))


# Inlined at render: the page is one file that needs nothing beside it.
_JS = (Path(__file__).resolve().parents[1] / "client" / "board.js").read_text()

# The board's layout: tabs of views, a list of tasks or their dependency graph on a dotted canvas, and
# a side panel of the chosen task. Every colour is a palette variable or a mix of two; the shapes are
# the shell panel's (pages.py): one button shape, filled for the one action that matters.
_CSS = """
:root {
  --base: var(--bg2); --surface: var(--bg); --canvas: color-mix(in srgb, var(--bg) 55%, var(--bg2));
  --node: var(--bg); --hover: color-mix(in srgb, var(--s0) 45%, transparent);
  --selected: color-mix(in srgb, var(--s0) 75%, var(--bg));
  --line: var(--s0); --line-strong: var(--s1); --ink: var(--fg);
  /* The palette's dim is under 4.5:1 on the surface in light; mixed with the text it is 5:1. */
  --muted-ink: color-mix(in srgb, var(--dim) 55%, var(--fg));
  --edge: color-mix(in srgb, var(--dim) 70%, var(--bg)); --dot-grid: var(--s0);
  --done: color-mix(in srgb, var(--ok) 72%, var(--fg)); --running: color-mix(in srgb, var(--accent) 78%, var(--fg));
  --blocked: color-mix(in srgb, var(--err) 76%, var(--fg)); --stale: color-mix(in srgb, var(--warn) 60%, var(--fg));
  /* Ready is the text's own colour: most open tasks are ready, so the marks that stand out are the others. */
  --ready: var(--fg); --queued: var(--muted-ink);
  --mono-font: ui-monospace, "SF Mono", Menlo, monospace; --radius: 10px; --control: 8px; --panel-padding: 16px;
}
*, *::before, *::after { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; background: var(--base); color: var(--ink); font: 400 14px/1.45 system-ui, -apple-system, sans-serif; }
h1, h2, h3, p, ul, dl, dd { margin: 0; }
h1, h2, h3 { font-weight: 600; }
h1 { font-size: 18px; line-height: 1.3; letter-spacing: -.01em; }
a, button, summary { font: inherit; color: inherit; }
button, summary { cursor: pointer; }
:is(a, button, summary):focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
code, kbd, .orch-mono { font: 500 12px/1.4 var(--mono-font); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
kbd { display: inline-grid; place-items: center; min-width: 20px; height: 20px; padding: 0 4px; border-radius: 4px;
  background: var(--hover); color: var(--muted-ink); }
.orch-muted { color: var(--muted-ink); }
.orch-small { font-size: 12px; }
.orch-icon { flex: none; width: 16px; height: 16px; }
.orch-sr { position: absolute; width: 1px; height: 1px; margin: -1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.orch-main { max-width: 1400px; margin: 0 auto; padding: 20px 20px 32px; }
.orch-mast { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 32px; margin-bottom: 8px; }
.orch-tools { display: flex; align-items: center; gap: 4px; }
/* List or graph: the pressed one is the lighter of the two. */
.orch-display { display: inline-flex; padding: 3px; border-radius: var(--control); background: var(--hover); }
.orch-display button { height: 26px; padding: 0 10px; border: 0; border-radius: 6px; background: transparent;
  color: var(--muted-ink); font-size: 13px; font-weight: 500; }
.orch-display button[aria-pressed="true"] { background: var(--surface); color: var(--ink); }
.orch-nav { display: flex; align-items: stretch; gap: 0 16px; margin: 0 0 12px; overflow-x: auto;
  scrollbar-width: none; box-shadow: inset 0 -1px var(--line); }
.orch-run { display: inline-flex; flex: none; align-items: center; gap: 6px; min-height: 36px; padding: 0 4px;
  text-decoration: none; color: var(--muted-ink); border-bottom: 2px solid transparent; white-space: nowrap; font-weight: 500; }
.orch-run code { color: var(--muted-ink); }
.orch-run-title { max-width: 24ch; overflow: hidden; text-overflow: ellipsis; }
.orch-count { color: var(--muted-ink); font-weight: 400; }
.orch-run:hover { color: var(--ink); }
.orch-run[aria-current="page"] { border-bottom-color: var(--ink); color: var(--ink); }
/* A month page: the way back to the board stays in sight while the months scroll. */
.orch-months { display: flex; gap: 16px; margin: 0 0 12px; box-shadow: inset 0 -1px var(--line); }
.orch-months .orch-nav { flex: 1; min-width: 0; margin: 0; box-shadow: none; }
.orch-layout { display: grid; grid-template-columns: minmax(0, 1fr) clamp(300px, 34%, 420px); align-items: start; gap: 16px; }
.orch-stack, .orch-view { min-width: 0; }
.orch-panel, .orch-detail { min-width: 0; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.orch-rows { display: grid; gap: 1px; list-style: none; padding: 6px; }
.orch-row { display: flex; align-items: center; gap: 8px; min-width: 0; border-radius: var(--control); }
.orch-row:hover { background: var(--hover); }
.orch-row.orch-current { background: var(--selected); }
.orch-row-task { display: flex; flex: 1; align-items: flex-start; gap: 8px; min-width: 0;
  padding: 8px 10px 8px calc(10px + var(--indent, 0) * 24px); background: transparent; border: 0;
  border-radius: inherit; text-align: left; line-height: 20px; }
.orch-row-task:focus-visible { outline-offset: -2px; }
.orch-row-task .orch-badge { margin-left: auto; }
.orch-row-task code { flex: none; min-width: var(--id-w, 3ch); color: var(--muted-ink); line-height: 20px; white-space: nowrap; }
.orch-row-title { min-width: 0; overflow-wrap: anywhere; }
.orch-current .orch-row-title { font-weight: 500; }
.orch-row > .orch-copy { flex: none; margin-right: 6px; }
.orch-side-note { display: inline-flex; flex: none; align-items: center; gap: 4px; margin-right: 10px;
  color: var(--muted-ink); font-size: 12px; white-space: nowrap; }
/* A finding: its task, what is wrong under it, and the fix at the row's end. */
.orch-finding > div { flex: 1; min-width: 0; }
.orch-what { padding: 0 10px 8px calc(42px + var(--id-w, 3ch)); color: var(--muted-ink); font-size: 12px; overflow-wrap: anywhere; }
.orch-finding .orch-row-task { padding-bottom: 2px; }
.orch-finding .orch-what:first-child { padding-top: 8px; padding-left: 10px; }
.orch-empty { padding: 14px var(--panel-padding) 16px; }
.orch-more { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
/* One shape for every button with words: outlined, and filled for the one action that matters. */
.orch-copy { display: inline-flex; align-items: center; justify-content: center; gap: 6px; height: 28px; padding: 0 10px;
  border: 1px solid var(--line); border-radius: var(--control); background: var(--surface); color: var(--ink);
  font-size: 12px; font-weight: 500; line-height: 1; white-space: nowrap; text-decoration: none; list-style: none; }
.orch-copy::-webkit-details-marker { display: none; }
.orch-copy:hover { background: var(--hover); }
.orch-copy:disabled { opacity: .6; cursor: default; }
/* The filled button: the one action of a row or a task that moves it on. */
.orch-copy.orch-primary { background: var(--btn); border-color: var(--btn); color: var(--on-btn); font-weight: 600; }
.orch-copy.orch-primary:hover { background: var(--btn); filter: brightness(.94); }
.orch-icon-button { width: 28px; padding: 0; border-color: transparent; background: none; color: var(--muted-ink); }
/* A step bd refused: the button holds bd's words, which wrap on a line of their own. */
.orch-copy.orch-refused { flex: 1 1 100%; height: auto; padding: 6px 8px; border-color: var(--blocked); color: var(--blocked);
  background: var(--surface); line-height: 1.4; white-space: normal; overflow-wrap: anywhere; text-align: left; justify-content: flex-start; }
.orch-row:has(> .orch-refused) { flex-wrap: wrap; padding-bottom: 6px; }
.orch-row > .orch-refused { margin: 0 6px; }
/* A menu opens under its button. Lifted by its shadow in light and by a lighter ground in dark. */
.orch-menu { position: relative; flex: none; }
.orch-menu-list { position: absolute; z-index: 10; top: calc(100% + 4px); right: 0; display: grid; gap: 1px;
  width: max-content; max-width: min(320px, 80vw); padding: 4px; border-radius: var(--radius);
  background: var(--s0); background: light-dark(var(--bg), var(--s0)); box-shadow: 0 8px 24px rgba(0, 0, 0, .22); }
.orch-menu-list .orch-copy { justify-content: flex-start; height: auto; min-height: 28px; padding: 4px 8px; border: 0;
  background: none; font-size: 13px; font-weight: 400; line-height: 1.4; text-align: left; white-space: normal; }
.orch-menu-list .orch-copy:hover { background: var(--hover); }
.orch-keys .orch-menu-list { gap: 8px; padding: 10px; font-size: 13px; white-space: nowrap; }
.orch-keys .orch-menu-list > div { display: grid; grid-template-columns: 52px auto; align-items: center; gap: 10px; }
.orch-keys dt { display: flex; gap: 4px; }
.orch-graph { overflow: hidden; }
.orch-board { overflow-x: auto; background-image: radial-gradient(circle, var(--dot-grid) 1px, transparent 1.2px);
  background-size: 16px 16px; }
.orch-board.orch-unavailable { display: grid; place-items: center; min-height: 96px; padding: 16px; text-align: center;
  background-image: none; }
.orch-canvas { position: relative; min-height: 190px; }
.orch-edge-board { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
.orch-edge-board path { fill: none; stroke: var(--edge); stroke-width: 1.2; }
.orch-edge-board .edge-part { stroke-dasharray: 3 4; }
.orch-edge-board .edge-on { stroke: var(--ink); stroke-width: 1.5; }
.orch-node { display: grid; align-content: center; gap: 4px; position: absolute; min-width: 0; text-align: left;
  padding: 8px 10px; border: 1px solid var(--line); border-radius: var(--control); background: var(--node);
  line-height: 1.25; overflow: hidden; }
.orch-node:hover { background: var(--selected); }
.orch-node[aria-pressed="true"] { border-color: var(--ink); background: var(--selected); }
.orch-node-meta { display: flex; align-items: center; gap: 6px; color: var(--muted-ink); white-space: nowrap; }
.orch-node-meta .orch-icon { width: 14px; height: 14px; }
.orch-node-title { font-weight: 500; font-size: 13px; overflow: hidden; display: -webkit-box;
  -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.orch-mark { --mark-ink: var(--queued); display: inline-flex; flex: none; color: var(--mark-ink); }
.orch-mark[data-state="done"] { --mark-ink: var(--done); }
.orch-mark:is([data-state="working"], [data-state="starting"], [data-state="in_review"]) { --mark-ink: var(--running); }
.orch-mark[data-state="failed"] { --mark-ink: var(--blocked); }
/* Needs you is a warning's colour, as a quiet claim is: it waits on the reader. */
.orch-mark[data-state="needs_you"] { --mark-ink: var(--stale); }
.orch-mark[data-state="ready"] { --mark-ink: var(--ready); }
/* A state's word is in the text's colour; its colour is the icon's alone. */
.orch-badge { align-items: center; gap: 4px; padding: 1px 8px 1px 6px; border: 1px solid var(--line); border-radius: 999px;
  color: var(--ink); font-size: 12px; font-weight: 500; line-height: 1.5; }
.orch-badge .orch-icon { width: 13px; height: 13px; color: var(--mark-ink); }
/* A chip in a row or a node gives way to the title: its words end in an ellipsis, whole in its title. */
:is(.orch-row-task, .orch-node-meta) .orch-badge { min-width: 0; max-width: 45%; }
.orch-node-meta .orch-badge { max-width: 58%; }
.orch-chip-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.orch-pull { margin-left: auto; padding: 0 5px; border: 1px solid var(--line-strong); border-radius: 4px;
  font: 500 11px/1.5 var(--mono-font); color: var(--muted-ink); }
.orch-pull-ready { background: var(--btn); border-color: var(--btn); color: var(--on-btn); font-weight: 600; }
.orch-side { position: sticky; top: 16px; min-width: 0; }
.orch-back { display: none; margin-bottom: 8px; border-color: transparent; background: none; }
.orch-detail { display: grid; gap: 12px; max-height: calc(100vh - 32px); padding: var(--panel-padding); overflow-y: auto; }
.orch-detail-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.orch-detail h2 { font-size: 16px; line-height: 1.35; overflow-wrap: anywhere; text-wrap: balance; }
.orch-facts { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; margin-top: -6px; font-size: 13px; }
/* The action bar: each button beside the sentence that says what it changes. */
.orch-actions { display: grid; gap: 8px; }
.orch-action { display: grid; grid-template-columns: 128px minmax(0, 1fr); align-items: start; gap: 10px; }
.orch-action:has(> .orch-refused) { grid-template-columns: minmax(0, 1fr); }
.orch-action .orch-copy { width: 100%; }
.orch-effect { padding-top: 5px; color: var(--muted-ink); font-size: 12px; line-height: 1.45; }
/* A permission card: what the agent asks, exactly, above the Allow and Deny it answers with. */
.orch-ask { display: grid; gap: 6px; padding: 10px; border: 1px solid var(--line-strong); border-radius: var(--control); }
.orch-ask h3 { font-size: 13px; overflow-wrap: anywhere; }
.orch-ask-shown { margin: 0; max-height: 320px; overflow: auto; padding: .6em; background: var(--canvas); border: 1px solid var(--line);
  border-radius: var(--control); font: 12px/1.45 var(--mono-font); white-space: pre-wrap; overflow-wrap: anywhere; }
.orch-ask-note { color: var(--muted-ink); font-size: 12px; line-height: 1.45; }
.orch-description, .orch-field p { font-size: 13px; line-height: 1.5; max-width: 68ch; white-space: pre-wrap; overflow-wrap: anywhere; }
.orch-field h3 { font-size: 13px; margin-bottom: 2px; }
.orch-relations { display: grid; gap: 6px; font-size: 13px; }
.orch-relation { display: grid; grid-template-columns: 96px minmax(0, 1fr); align-items: center; gap: 8px; min-height: 24px; }
.orch-relation dt { color: var(--muted-ink); }
.orch-relation dd { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.orch-relation dd a { display: inline-flex; align-items: center; gap: 2px; text-underline-offset: 3px; overflow-wrap: anywhere; }
.orch-relation dd a .orch-icon { width: 14px; height: 14px; }
.orch-ref { display: inline-flex; align-items: center; height: 24px; padding: 0 8px; border: 1px solid var(--line);
  border-radius: 999px; background: none; color: var(--ink); text-decoration: none; }
.orch-ref:hover { background: var(--hover); }
.orch-prog { display: inline-flex; align-items: center; gap: 8px; }
.orch-prog progress { width: 72px; }
progress { display: block; appearance: none; height: 4px; border: 0; border-radius: 4px; background: var(--hover); }
progress::-webkit-progress-bar { background: var(--hover); border-radius: 4px; }
progress::-webkit-progress-value { background: var(--ink); border-radius: 4px; }
progress::-moz-progress-bar { background: var(--ink); border-radius: 4px; }
.orch-when { display: flex; align-items: center; gap: 4px; }
/* A held task with no update for as long as the sweep waits: the next refresh releases the claim. */
.orch-stale { display: inline-flex; color: var(--stale); }
.orch-stale .orch-icon { width: 14px; height: 14px; }
.orch-section-bar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 6px 12px; min-height: 48px; padding: 8px var(--panel-padding); }
.orch-section-bar h2 { font-size: 14px; }
.orch-section-meta { font-size: 12px; color: var(--muted-ink); }
.orch-hint { padding: 10px var(--panel-padding) 12px; border-top: 1px solid var(--line); }
.orch-spec { max-width: 920px; }
.orch-spec .orch-nav { box-shadow: none; }
.orch-spec .orch-back { display: inline-flex; margin: 0; }
.orch-spec .orch-relation { display: block; }
.orch-doc { padding: 6px var(--panel-padding) 18px; border-top: 1px solid var(--line); font-size: 14px; line-height: 1.6; }
.orch-doc :is(h1, h2, h3) { margin: 1.1em 0 .4em; letter-spacing: -.01em; }
.orch-doc h1 { font-size: 19px; }
.orch-doc :is(p, ul, ol) { margin: .6em 0; }
.orch-doc ul, .orch-doc ol { padding-left: 1.4em; }
.orch-doc a { color: var(--accent); }
.orch-doc pre { background: var(--canvas); border: 1px solid var(--line); border-radius: var(--control); padding: .7em; overflow-x: auto; }
/* The hub: one row a repo, its counts in columns. */
.orch-table { width: 100%; border-collapse: collapse; }
.orch-table :is(th, td) { min-width: 0; padding: 8px; text-align: left; border-top: 1px solid var(--line); }
.orch-table th { font-size: 12px; font-weight: 600; color: var(--muted-ink); }
.orch-table :is(th, td):first-child { padding-left: var(--panel-padding); }
.orch-table :is(th, td):last-child { padding-right: var(--panel-padding); text-align: right; }
.orch-hub-scroll { overflow-x: auto; }
.orch-table.orch-hub { min-width: 760px; }
.orch-table.orch-hub th { white-space: nowrap; }
.orch-table.orch-hub :is(th, td):nth-child(n+2) { text-align: right; font-size: 12px; }
.orch-table.orch-hub td[colspan] { text-align: left; }
.orch-table.orch-hub th .orch-mark { margin-right: 4px; vertical-align: -3px; }
@media (max-width: 825px) {
  .orch-main { padding: 16px 12px 24px; }
  .orch-layout { grid-template-columns: minmax(0, 1fr); }
  .orch-side { position: static; display: none; }
  .orch-opened .orch-side { display: block; }
  .orch-opened .orch-stack { display: none; }
  .orch-back { display: inline-flex; }
  .orch-detail { max-height: none; }
}
@media (max-width: 520px) {
  .orch-row { flex-wrap: wrap; }
  .orch-side-note { flex-basis: 100%; margin: -6px 0 8px; padding-left: calc(42px + var(--id-w, 3ch)); }
}
@media (hover: none) {
  .orch-keys { display: none; }
}
@media (pointer: coarse) {
  :is(.orch-run, .orch-ref, .orch-row-task, .orch-copy, .orch-display button) { min-height: 44px; }
  .orch-ref, .orch-icon-button { min-width: 44px; justify-content: center; }
}
"""


def snapshot_path(path: Path) -> Path:
    return path.with_name("snapshot.txt")


def _write(path: Path, text: str) -> None:
    """Swapped in whole: the server never reads half a page."""
    if not path.exists() or path.read_text() != text:
        part = path.with_name(path.name + ".part")
        part.write_text(text)
        part.replace(path)


def _fixed(project: Path, path: Path, now: datetime | None) -> tuple[str, dict] | None:
    """`collect`, with the sweep's safe fixes applied first: the tracker as they left it. It is read
    again after the fixes, which is what tells a release that happened from one bd only accepted, and
    once more after the notes on what was released. A fix bd refuses stays a finding and is tried on
    the next refresh."""

    def run(argv: list[str]) -> bool:
        return _fix(project, argv)

    got = collect(project, path, now)
    applied = sweep.apply(got[1]["findings"], run) if got is not None else []
    if not applied:
        return got
    got = collect(project, path, now)
    if got is not None and sweep.note_released(applied, got[1], run):
        got = collect(project, path, now)
    return got


def refresh(project: Path, path: Path | None = None, now: datetime | None = None) -> Path | None:
    """Apply the sweep's safe fixes, then regenerate the page when the snapshot moved; the dir
    watcher reloads the open page. `now` is `collect`'s."""
    path = path or page_path(project)
    # Before the snapshot is compared: the page and the snapshot are of the tracker as the fixes left it.
    got = _fixed(project, path, now)
    if got is None:
        return None
    text, data = got
    if path.exists() and text == (snapshot_path(path).read_text() if snapshot_path(path).exists() else ""):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    wanted, home = set(), homes(data)
    # The hub's address for the pages' links back to it, when it is among av's pages; "" when not.
    hub = _hub_url()
    for spec, source in data["specs"].items():
        beads = sorted(i["id"] for i in data["issues"] if i.get("spec_id") == spec)
        wanted.add(spec_page_name(spec))
        _write(path.with_name(spec_page_name(spec)), spec_page(spec, source, beads, home, hub))
    for month in months(data):
        wanted.add(month_page_name(month))
        _write(path.with_name(month_page_name(month)), page(data, project.name, month, hub))
    # A ticket no task names any more, and a month nothing closed in any more, lose their pages.
    for old in (*path.parent.glob("spec-*.html"), *path.parent.glob("done-*.html")):
        if old.name not in wanted:
            old.unlink()
    _write(path, page(data, project.name, hub=hub))
    # Last: a snapshot says the page is current, so a write that failed above is done again.
    snapshot_path(path).write_text(text)
    return path


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _locked(held: IO[str]) -> bool:
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def watch(project: Path, poll: float = POLL, idle: float = IDLE) -> None:
    """The detached refresh loop `av board` leaves behind, one per board: it holds the lock for its
    life. It ends with the page file, or once the data and `av board` have both been quiet for `idle`:
    the registry keeps a page's row for weeks after its tab closed and only the server knows who is
    subscribed, so nothing a second process can read says whether the board is still open."""
    path, lock = page_path(project), lock_path(project)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as held:
        if not _locked(held):
            return
        lock.touch()
        while path.exists() and time.time() - max(_mtime(lock), _mtime(snapshot_path(path))) < idle:
            try:
                refresh(project, path)
            # One bd answer that does not parse, or a file gone mid-read: the next poll reads again.
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
                print(f"av board: refresh failed: {err!r}", file=sys.stderr, flush=True)
            time.sleep(poll)


def watch_running(top: Path) -> bool:
    """Whether a watcher holds the board's lock; a pid file would read a reused pid as one."""
    try:
        with lock_path(top).open("a") as held:
            return not _locked(held)
    except OSError:
        return False


def ensure_watcher(top: Path) -> None:
    lock_path(top).parent.mkdir(parents=True, exist_ok=True)
    # `av board` was run: a watcher that is there counts its idle time from now.
    lock_path(top).touch()
    if watch_running(top):
        return
    import runtime  # av/runtime.py, beside av.py, which put av/ on the path

    with (top.joinpath(*_DIR) / "watch.log").open("a") as log:
        # On the server's interpreter (runtime.interpreter), so the pages it writes say what the server can
        # do: a Merge it cannot check a passkey for is disabled (passkey.available).
        subprocess.Popen(
            [runtime.interpreter(), str(Path(__file__).resolve().parent.parent / "av.py"), "board", "--watch", str(top)],
            cwd=top,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )


def hub_path() -> Path:
    """Where the hub is written: av's state, since it is of no one repo. A directory of its own,
    because a page's whole directory is served to its frame, and av's state holds the token."""
    return core.state_dir() / "hub" / "index.html"


def is_hub(path: Path) -> bool:
    """Whether a file is the hub page, in the one place `hub_path` puts it."""
    try:
        return path.samefile(hub_path())
    except OSError:  # one of the two is gone: it is no page of av's then
        return False


def hub_page() -> str | None:
    """The page id the hub was last opened under, when its file is still there: like a board, it is
    one page, kept at one address by `_kept_page`, so a link back to it keeps its one target."""
    found = None
    for page_id, row in registry.load_pages().items():
        subject = subjects.read(row)
        if isinstance(subject, subjects.File) and is_hub(Path(subject.path)):
            found = page_id  # a later row is a later opening
    return found


def _hub_url() -> str:
    """The hub page's address, when the hub is among av's pages: the link the boards' pages carry
    back to it. "" when it is not."""
    page_id = hub_page()
    return content.page_url(page_id, str(hub_path())) if page_id else ""


def write_hub() -> Path:
    """`av board --all` without the opening: write the hub page over every board among av's pages,
    each linked by the page that board already has, and answer its path."""
    repos = []
    for project, page_id in registered().items():
        got = collect(project)
        url = content.page_url(page_id, str(page_path(project)))
        repos.append({"project": project, "url": url, "data": got[1] if got else None})
    path = hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(hub(repos, datetime.now(UTC)))
    return path


def _back_to_hub(hub: str) -> str:
    """A page's link back to the hub, when `hub` names it; "" when the hub is not among av's pages."""
    return f'<a class="orch-run" href="{escape(hub)}">{_icon("back")}Boards</a>' if hub else ""


def registered() -> dict[Path, str]:
    """project -> the page id its board was last opened under, for each board page among av's pages
    whose file is still there. The page registry is the list: no second one is kept."""
    found: dict[Path, str] = {}
    for page_id, row in registry.load_pages().items():
        subject = subjects.read(row)
        if isinstance(subject, subjects.File) and is_page(path := Path(subject.path)) and path.is_file():
            found[path.parents[len(_DIR)]] = page_id  # a later row is a later opening
    return found


def hub(repos: list[dict], written: datetime) -> str:
    """The hub page over `repos`, each {project, url, data}: the repo's directory, the address of its
    board page, and what `collect` shaped for it, or None when its tracker could not be read. The
    counts are of every task in the tracker, by state in the legend's order."""
    out = []
    for repo in sorted(repos, key=lambda r: (r["project"].name, str(r["project"]))):
        project, data = repo["project"], repo["data"]
        name = escape(project.name)
        if data is None:
            cells = f'<td colspan="{len(_STATES) + 2}">Its tracker could not be read (<code>bd export</code> failed there).</td>'
        else:
            states = [task_state(i, data) for i in data["issues"]]
            cells = "".join(f'<td class="orch-mono">{states.count(s)}</td>' for s in _STATES)
            last = max((i.get("updated_at") or "" for i in data["issues"]), default="")
            cells += f'<td class="orch-mono">{len(data["findings"])}</td><td>{_ago(last) or "—"}</td>'
        # A link to another of av's pages: a click is the shell's to follow in the same tab — a
        # framed page may not move the page around it — a modified one opens a tab of its own.
        link = f'<a class="orch-ref" href="{escape(repo["url"])}" aria-label="Open the board of {name}">Open board</a>'
        out.append(f'<tr><td><code translate="no" title="{escape(str(project))}">{name}</code></td>{cells}<td>{link}</td></tr>')
    heads = "".join(f'<th scope="col">{_mark(s)}{_STATES[s]}</th>' for s in _STATES)
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Boards</title>
<style>{pages.colour_variables()}{_CSS}</style>
<body>
<main class="orch-main">
<div class="orch-mast"><h1>Boards</h1></div>
<section class="orch-panel">
<div class="orch-section-bar"><h2>Repos</h2><span class="orch-section-meta">{len(out)} repo{"" if len(out) == 1 else "s"}</span></div>
<div class="orch-hub-scroll"><table class="orch-table orch-hub"><thead><tr><th scope="col">Repo</th>{heads}<th scope="col">Findings</th>
<th scope="col">Updated</th><th scope="col">Board</th></tr></thead><tbody>{"".join(out)}</tbody></table></div>
<p class="orch-hint orch-small orch-muted">Written {_ago(written.isoformat())}; the server's board sweep writes it again, and so does <code>av board --all</code>.</p>
</section>
</main>
<script>{_ago_js()}ago(); setInterval(ago, 60000);</script>
</body>
"""
