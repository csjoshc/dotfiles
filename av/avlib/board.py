"""`av board`: a repo's beads issues as one live page.

Rendered like a diff page (diff.py): a generated HTML file under .agent-local/av/board/ whose
directory the server's mtime watcher already reloads on change, so "live" is a detached `av board
--watch` that rewrites it when `bd export` output changes. A graph node, a table row and the
side panel of a task are each named by bead id: the shell's `c`-pick lands that id in the request's
attributes, so a comment on any of them is a comment on that bead. The page reads and never writes;
changing a bead is the agent's or `bd`'s job, not the board's.

Order is the point of the page: `layers` puts every issue after what blocks it and after its
parent, the graph draws that left to right, and the table lists the tasks in the same order with
children under their parent. A live parent gets a view of its own: one thread of work, its graph
and its tasks.

`av board --all` writes the hub: one row for each repo whose board is among av's pages, with its
counts and a link to that board. It is written once per run, with no watcher, and takes no asks.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from html import escape
from pathlib import Path

from avlib import core, pages, pulls, registry, render, subjects, sweep

POLL = 2.0  # seconds between bd reads in the watcher
# One board per repo. Its own directory keeps the dir-mtime reload off pages for diffs.
_DIR = (".agent-local", "av", "board")

_META = ("description", "notes", "design", "acceptance_criteria")
_LIVE = sweep.LIVE
_CHECK = re.compile(r"^\s*[-*] \[([ xX])\]", re.M)


def page_path(top: Path) -> Path:
    return top.joinpath(*_DIR, "index.html")


def is_page(path: Path) -> bool:
    """Whether a file is the board page of a project: the one place `page_path` puts one."""
    return len(path.parents) > len(_DIR) and path == page_path(path.parents[len(_DIR)])


def pid_path(top: Path) -> Path:
    return top.joinpath(*_DIR, "watch.pid")


def _bd(project: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["bd", *args], cwd=project, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def spec_files(project: Path, issues: list[dict]) -> dict[str, Path]:
    """spec_id -> the markdown file it names, for the ones that name a file inside the project."""
    root, found = project.resolve(), {}
    for spec in {i["spec_id"] for i in issues if i.get("spec_id")}:
        path = (root / spec).resolve()
        if path.suffix.lower() in (".md", ".markdown") and path.is_relative_to(root) and path.is_file():
            found[spec] = path
    return found


def spec_page_name(spec: str) -> str:
    return "spec-" + re.sub(r"[^A-Za-z0-9]+", "-", spec.rsplit(".", 1)[0]).strip("-") + ".html"


def tracked_pulls(project: Path, issues: list[dict], cache: Path) -> dict[str, dict]:
    """bead id -> the pull request its `gh-<number>` ref names, for the ones gh knows. No such ref, no gh call."""
    wanted = {i["id"]: n for i in issues if (n := pulls.number(i.get("external_ref"))) is not None}
    known = pulls.read(project, cache) if wanted else {}
    return {bead: known[n] for bead, n in wanted.items() if n in known}


def collect(project: Path, page: Path | None = None, now: datetime | None = None) -> tuple[str, dict] | None:
    """(raw snapshot, shaped data); the raw text is what a change is told from. `now` is the time the
    sweep measures from: the findings are in the text, so one that time alone creates (a claim going
    stale) moves the snapshot with no change in bd."""
    exported, ready = _bd(project, "export"), _bd(project, "ready", "--json")
    if exported is None or ready is None:
        return None
    data = shape(exported, ready)
    data["specs"] = spec_files(project, data["issues"])
    data["pulls"] = tracked_pulls(project, data["issues"], (page or page_path(project)).with_name(pulls.CACHE))
    stamps = "".join(f"{spec} {path.stat().st_mtime_ns}\n" for spec, path in sorted(data["specs"].items()))
    stamps += "".join(f"{bead} {p['state']} {p['url']}\n" for bead, p in sorted(data["pulls"].items()))
    data["findings"] = sweep.findings(data, now or datetime.now(UTC))
    stamps += "".join(json.dumps(found) + "\n" for found in data["findings"])
    return exported + ready + stamps, data


def shape(exported: str, ready: str) -> dict:
    """The board's data out of the two bd answers: issues, the ready set, open blockers, parents."""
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
        "blocked": blocked,
        "parents": parents,
        "edges": edges,
        "layers": layers(known, edges),
        "specs": {},
        "pulls": {},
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


# What the dot and the badge say, in the order the legend lists them.
_STATES = {"done": "Done", "running": "Running", "ready": "Ready", "blocked": "Blocked", "queued": "Queued"}
# One 16px mark per state, drawn with the text colour: a tick, a play head, a dot, a pause, a dashed ring.
_RING = '<circle cx="8" cy="8" r="6.2"/>'
_ICONS = {
    "done": _RING + '<path d="m5.4 8.2 1.8 1.8 3.5-3.7"/>',
    "running": '<path d="M5 3.4v9.2a.6.6 0 0 0 .9.5l7.3-4.6a.6.6 0 0 0 0-1L5.9 2.9a.6.6 0 0 0-.9.5z"/>',
    "ready": _RING + '<circle cx="8" cy="8" r="1.4" fill="currentColor"/>',
    "blocked": _RING + '<path d="M6.6 6v4M9.4 6v4"/>',
    "queued": '<circle cx="8" cy="8" r="6.2" stroke-dasharray="2.4 2.5"/>',
    "run": '<rect x="2" y="2" width="5" height="5" rx="1"/><rect x="9" y="9" width="5" height="5" rx="1"/>'
    '<path d="M4.5 7v2.5a2 2 0 0 0 2 2H9"/>',
}


def _icon(name: str, cls: str = "") -> str:
    return (
        f'<svg class="orch-icon {cls}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_ICONS[name]}</svg>'
    )


def _mark(name: str, badge: bool = False) -> str:
    if badge:
        return f'<span class="orch-mark orch-badge" data-state="{name}">{_icon(name)}{_STATES[name]}</span>'
    return f'<span class="orch-mark" data-state="{name}" title="{_STATES[name]}">{_icon(name)}</span>'


def state(i: dict, data: dict) -> str:
    """One word for the mark: what bd's status and the ready set say together. An open issue that is
    neither ready nor blocked by a live one is queued: deferred, or waiting on something bd knows."""
    status = i.get("status", "open")
    if status == "in_progress":
        return "running"
    if status != "open":
        return "done"
    if i["id"] in data["blocked"]:
        return "blocked"
    return "ready" if i["id"] in data["ready"] else "queued"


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
    is the last of what was closed, so a finished task leaves the other views and is still found."""
    by_id = {i["id"]: i for i in data["issues"]}
    live = {i for i, x in by_id.items() if x.get("status") in _LIVE}
    touching = {n for a, b, _ in data["edges"] if a in live or b in live for n in (a, b)}
    out = [("all", "All tasks", (live | touching) or set(by_id))]
    if data["findings"]:
        out.append(("attention", "Needs attention", {f["bead"] for f in data["findings"] if f["bead"]}))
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
        out.append(("done", "Done", {i["id"] for i in _closed(data)[:DONE_SHOWN]}))
    return out


def _closed(data: dict) -> list[dict]:
    """What is closed, the last closed first."""
    shut = [i for i in data["issues"] if i.get("status") not in _LIVE]
    return sorted(shut, key=lambda i: i.get("closed_at") or i.get("updated_at") or "", reverse=True)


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
    script flags one that has not moved in a day."""
    if not stamp:
        return ""
    return f'<time class="ago" datetime="{escape(stamp)}"{" data-running" if running else ""}>{escape(stamp[:10])}</time>'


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
        f'<span class="orch-node-meta">{_mark(state(by_id[n], data))}{_code(n, data["prefix"])}</span>'
        f'<span class="orch-node-title">{escape(by_id[n].get("title") or "")}</span></button>'
        for n, (c, r) in sorted(at.items(), key=lambda item: item[1])
    )
    wires = escape(json.dumps([[a, b, "part" if k == "parent-child" else "blocks"] for a, b, k in edges]))
    return (
        f'<div class="orch-board" role="group" aria-label="Task dependencies, from prerequisite to dependent" '
        f'data-edges="{wires}"><div class="orch-canvas"><svg class="orch-edge-board" aria-hidden="true" '
        f'focusable="false"></svg>{nodes}</div></div>'
    )


def _table(data: dict, run: str, rows: list[tuple[dict, int]]) -> str:
    if not rows:
        return '<p class="orch-empty orch-small orch-muted">No tasks here. <code>bd create "title"</code> adds one.</p>'
    out = []
    for i, indent in rows:
        bead, running = i["id"], i.get("status") == "in_progress"
        needs = [a for a, b, k in data["edges"] if b == bead and k == "blocks"]
        out.append(
            f'<tr><td><button class="orch-row-task" type="button" id="r-{escape(run)}-{escape(bead)}" '
            f'name="{escape(bead)}" data-task="{escape(bead)}" aria-pressed="false"'
            + (f' style="--indent:{indent}"' if indent else "")
            + f'>{_code(bead, data["prefix"])}<span class="orch-row-title">{escape(i.get("title") or "(untitled)")}</span></button></td>'
            f"<td>{_mark(state(i, data), badge=True)}</td>"
            f'<td>{", ".join(_code(n, data["prefix"]) for n in needs) or "—"}</td>'
            f"<td>{_ago(i.get('updated_at'), running)}</td></tr>"
        )
    return (
        '<table class="orch-table"><thead><tr><th scope="col">Task</th><th scope="col">Status</th>'
        '<th scope="col">Depends on</th><th scope="col">Updated</th></tr></thead>'
        f'<tbody>{"".join(out)}</tbody></table>'
    )


def _ask(verb: str, bead: str, detail: str) -> str:
    """The button that asks the agent to do one thing to one bead. The board still writes nothing: av's
    bridge reports the press to the shell, which files it as a request (kinds.ASKS has the verbs)."""
    return (
        f'<button class="orch-copy" type="button" data-av-ask="{escape(verb)}" data-bead="{escape(bead)}" '
        f'data-detail="{escape(detail)}" aria-label="Ask the agent to {escape(verb)} {escape(bead)}">Ask</button>'
    )


def _command(command: str, ask: str = "") -> str:
    """A command to run, with the button that copies it, and the one that asks the agent for it when it has one."""
    return (
        f'<span class="orch-command"><code>{escape(command)}</code><span class="orch-buttons">'
        f'<button class="orch-copy" type="button" data-copy="{escape(command)}" aria-label="Copy command: {escape(command)}">Copy</button>'
        f"{ask}</span></span>"
    )


# The verb a finding's command runs, for the rules whose fix is one safe call on one bead. A missing
# ticket needs a decision, and pruning old beads deletes for good: neither is asked for by one press.
_FIXES = {"merged": "close", "stale-claim": "unclaim", "parent-done": "close"}


def _attention(data: dict, title: str, hidden: bool) -> str:
    """The sweep's findings as a view: the task, what is wrong with it, and the command that fixes it.
    A finding about the tracker has no task, and one that needs a decision has no command."""
    by_id = {i["id"]: i for i in data["issues"]}
    found, out, seen = data["findings"], [], set()
    for f in found:
        bead = f["bead"]
        task = "—"
        if bead:
            # A task with two findings has two rows; the first is the one an address or a key lands on.
            anchor = "" if bead in seen else f' id="r-attention-{escape(bead)}"'
            seen.add(bead)
            task = (
                f'<button class="orch-row-task" type="button"{anchor} name="{escape(bead)}" data-task="{escape(bead)}" '
                f'aria-pressed="false">{_code(bead, data["prefix"])}'
                f'<span class="orch-row-title">{escape(by_id[bead].get("title") or "(untitled)")}</span></button>'
            )
        verb = _FIXES.get(f["rule"])
        fix = _command(f["command"], _ask(verb, bead, f["command"]) if verb else "") if f["command"] else "Needs a decision"
        out.append(f'<tr><td>{task}</td><td>{escape(f["what"])}</td><td>{fix}</td></tr>')
    first = next((f["bead"] for f in found if f["bead"]), "")
    # The masthead's completion is the board's, as `All tasks` counts it: findings are not tasks done.
    states = [state(i, data) for i, _ in ordered(data, runs(data)[0][2])]
    return (
        f'<div class="orch-view" data-run="attention" data-title="{escape(title)}" data-initial="{escape(first)}" '
        f'data-done="{states.count("done")}" data-total="{len(states)}"{" hidden" if hidden else ""}>'
        f'<section class="orch-panel"><div class="orch-section-bar"><h2>{escape(title)}</h2>'
        f'<span class="orch-section-meta">{len(found)} finding{"" if len(found) == 1 else "s"}</span></div>'
        '<table class="orch-table orch-sweep"><thead><tr><th scope="col">Task</th><th scope="col">What is wrong</th>'
        f'<th scope="col">Fix</th></tr></thead><tbody>{"".join(out)}</tbody></table></section></div>'
    )


def _view(data: dict, run: str, title: str, ids: set[str], hidden: bool) -> str:
    """One view: its graph and its table. The script shows the one the address names. `done` is a list
    with no graph: what is finished has no order left to show."""
    if run == "attention":
        return _attention(data, title, hidden)
    history = run == "done"
    rows = [(i, 0) for i in _closed(data) if i["id"] in ids] if history else ordered(data, ids)
    states = [state(i, data) for i, _ in rows]
    first = next((i["id"] for want in _FIRST for i, _ in rows if state(i, data) == want), "")
    legend = "".join(
        f'<li class="{"" if states.count(name) else "orch-none"}">{_mark(name)}<span>{label}</span>'
        f'<span class="orch-mono">{states.count(name)}</span></li>'
        for name, label in _STATES.items()
    )
    total = sum(i.get("status") not in _LIVE for i in data["issues"])
    count = f"last {len(rows)} of {total}" if history and total > len(rows) else f"{len(rows)} task{'' if len(rows) == 1 else 's'}"
    graph = "" if history else (
        '<section class="orch-panel"><div class="orch-section-bar"><h2>Dependency graph</h2>'
        f'<span class="orch-section-meta">{states.count("running")} running · {states.count("ready")} ready</span></div>'
        f'{_graph(data, run, ids)}<ul class="orch-legend" aria-label="Task statuses">{legend}</ul></section>'
    )
    return (
        f'<div class="orch-view" data-run="{escape(run)}" data-title="{escape(title)}" data-initial="{escape(first)}" '
        f'data-done="{states.count("done")}" data-total="{len(states)}"{" hidden" if hidden else ""}>{graph}'
        f'<section class="orch-panel"><div class="orch-section-bar"><h2>{"Done" if history else "Tasks"}</h2>'
        f'<span class="orch-section-meta">{count}</span></div>{_table(data, run, rows)}</section></div>'
    )


# The task a view opens on: what someone holds, then what can start, then what waits.
_FIRST = ("running", "ready", "blocked", "queued", "done")


def _refs(ids: list[str], prefix: str) -> str:
    return "".join(f'<button class="orch-ref" type="button" data-task="{escape(n)}">{_code(n, prefix)}</button>' for n in ids)


def _next_steps(i: dict, data: dict) -> list[tuple[str, str]]:
    """The bd calls that move this task on from where it stands, as (what it does, the command). The
    board writes nothing: it hands over the command to run, or to give an agent."""
    bead = i["id"]
    # bd refuses to close a task that still waits on another or has open children: no Finish until then.
    finish = [] if sweep.in_the_way(bead, data) else [("Finish it", f'bd close {bead} --reason ""')]
    return {
        "ready": [("Start it", f"bd update {bead} --claim")],
        # The note's text is a stand-in to write over; bd refuses a note with none.
        "running": [("Note progress", f'bd note {bead} "{NOTE}"'), *finish, ("Hand it back", f"bd unclaim {bead}")],
        "queued": [("Start it", f"bd update {bead} --claim")],
        "done": [("Reopen it", f"bd reopen {bead}")],
    }.get(state(i, data), [])


NOTE = "what is done, what is next"

# The verb a next step asks for. `Note progress` has none: a note is its text, which a press cannot give.
_STEPS = {"Start it": "claim", "Finish it": "close", "Hand it back": "unclaim", "Reopen it": "reopen"}


def _detail(i: dict, data: dict) -> str:
    """What the side panel shows of one issue. Named by its bead, so a `c`-pick on it is a comment on that bead."""
    bead, prefix = i["id"], data["prefix"]
    needs = [a for a, b, k in data["edges"] if b == bead and k == "blocks"]
    wanted_by = [b for a, b, k in data["edges"] if a == bead and k == "blocks"]
    rows = []
    if parent := data["parents"].get(bead):
        rows.append(("Part of", _refs([parent], prefix)))
    # A relation with nothing in it is left out: "None" twice on every task is noise.
    rows += [(label, _refs(ids, prefix)) for label, ids in (("Depends on", needs), ("Required by", wanted_by)) if ids]
    if done := progress(i, data):
        rows.append(
            ("Progress", f'<span class="orch-prog"><progress max="{done[1]}" value="{done[0]}"></progress>'
             f'<span class="orch-mono">{done[0]} / {done[1]} done</span></span>')
        )
    if spec := i.get("spec_id"):
        shown = f"<code>{escape(spec)}</code>"
        if spec in data["specs"]:
            shown = f'<a href="{spec_page_name(spec)}">{shown}</a>'
        rows.append(("Ticket", shown))
    if ref := i.get("external_ref"):
        shown = f"<code>{escape(ref)}</code>"
        if pull := data["pulls"].get(bead):
            # The URL is gh's own answer; the page is framed, so the pull request opens beside it.
            shown = f'<a href="{escape(pull["url"])}" target="_blank" rel="noopener">PR #{pull["number"]}</a> {escape(pull["state"])}'
        rows.append(("Tracks", shown))
    facts = [f"{i.get('issue_type') or 'task'} · P{i.get('priority', '?')}"]
    running = i.get("status") == "in_progress"
    if running:
        facts.append(f"held by {i.get('assignee') or 'no one'}")
    elif i.get("assignee"):
        facts.append(i["assignee"])
    if i.get("comment_count"):
        facts.append(f"{i['comment_count']} comments")
    # Its life so far, one step per time bd recorded.
    life = [("Created", i.get("created_at")), ("Started", i.get("started_at") if i.get("status") != "open" else None),
            ("Updated", i.get("updated_at") if i.get("status") in _LIVE else None), ("Closed", i.get("closed_at"))]
    rows += [(label, _ago(stamp, running and label == "Updated")) for label, stamp in life if stamp]
    fields = "".join(
        f'<div class="orch-field"><h4>{k.replace("_", " ").capitalize()}</h4><p>{escape(i[k])}</p></div>' for k in _META[1:] if i.get(k)
    )
    steps = "".join(
        f"<li><span>{label}</span>{_command(command, _ask(_STEPS[label], bead, command) if label in _STEPS else '')}</li>"
        for label, command in _next_steps(i, data)
    )
    pull = data["pulls"].get(bead)
    if pull and pull["state"] == "open" and i.get("status") in _LIVE:
        # Open and not a draft (pulls.py tells those apart). The agent merges it, through the repo's merge gate.
        merge = f'<span class="orch-command"><code>{escape(pull["url"])}</code>{_ask("merge", bead, pull["url"])}</span>'
        steps += f'<li><span>Merge PR #{pull["number"]}</span>{merge}</li>'
    return (
        f'<article class="orch-detail" id="b-{escape(bead)}" name="{escape(bead)}" data-task="{escape(bead)}" hidden>'
        f'<div class="orch-detail-head"><span><code translate="no">{escape(bead)}</code>'
        f'<button class="orch-copy" type="button" data-copy="{escape(bead)}" aria-label="Copy id {escape(bead)}">Copy</button></span>'
        f"{_mark(state(i, data), badge=True)}</div>"
        f'<h3>{escape(i.get("title") or "(untitled)")}</h3>'
        + (f'<p class="orch-description">{escape(i["description"])}</p>' if i.get("description") else "")
        + f'<p class="orch-facts orch-small orch-muted">{escape(" · ".join(facts))}</p>'
        + '<dl class="orch-relations">'
        + "".join(f'<div class="orch-relation"><dt>{k}</dt><dd>{v}</dd></div>' for k, v in rows)
        + f"</dl>{fields}"
        + (f'<div class="orch-field"><h4>Next step</h4><ul class="orch-steps">{steps}</ul></div>' if steps else "")
        + "</article>"
    )


def _tab(data: dict, run: str, title: str, ids: set[str]) -> str:
    """A view's tab: its name cut to one line, with the whole of it in the title, and how far along it is."""
    members = [i for i in data["issues"] if i["id"] in ids]
    plain = run in ("all", "attention", "done")
    if run == "attention":
        count = str(len(data["findings"]))  # the findings, not the tasks: one is about no task
    else:
        count = str(len(members)) if plain else f"{sum(i.get('status') not in _LIVE for i in members)}/{len(members)}"
    name = (
        f"<span>{escape(title)}</span>"
        if plain
        else f'{_code(run, data["prefix"])}<span class="orch-run-title">{escape(title)}</span>'
    )
    return (
        f'<a class="orch-run" data-run="{escape(run)}" href="#run={escape(run)}" title="{escape(title)}">'
        f'{_icon("run")}{name}<span class="orch-count orch-mono">{count}</span></a>'
    )


def page(data: dict, project_name: str) -> str:
    views = runs(data)
    tabs = ""
    if len(views) > 1:
        tabs = '<nav class="orch-nav" aria-label="Views">' + "".join(_tab(data, *view) for view in views) + "</nav>"
    stack = "".join(_view(data, run, title, ids, hidden=n > 0) for n, (run, title, ids) in enumerate(views))
    details = "".join(_detail(i, data) for i in data["issues"])
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(project_name)} board</title>
<style>{pages.colour_variables()}{_CSS}</style>
<body data-project="{escape(project_name)}">
<main class="orch-main">
<div class="orch-mast">
<h1>Task orchestration <code class="orch-project" translate="no">{escape(project_name)}</code></h1>
<div class="orch-progress"><div class="orch-progress-label"><span>Completion</span><span class="orch-mono" data-slot="done"></span></div>
<progress max="1" value="0" aria-label="Tasks done"></progress></div>
</div>
{tabs}
<div class="orch-layout">
<div class="orch-stack">{stack}</div>
<aside class="orch-panel orch-side" aria-label="Task details">
<div class="orch-section-bar"><h2>Task details</h2></div>
{details}
<p class="orch-hint orch-small orch-muted">Read from <code>bd</code> every {POLL:g}s. <kbd>↑</kbd> <kbd>↓</kbd> move between tasks, <kbd>[</kbd> <kbd>]</kbd> between views. <kbd>c</kbd>, then a click on a task, comments on it.</p>
</aside>
</div>
</main>
<script>{_AGO_JS}{_JS}</script>
</body>
"""


def spec_page(spec: str, path: Path, beads: list[str]) -> str:
    """A ticket's markdown file as a page beside the board, so a card can link to it and a comment
    on it reaches the same thread."""
    try:
        body = render.render_markdown(path)
    except (RuntimeError, subprocess.CalledProcessError):
        body = f"<pre>{escape(path.read_text(errors='replace'))}</pre>"
    back = "".join(f'<a class="orch-ref" href="index.html#task={escape(b)}">{_code(b)}</a>' for b in beads)
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(spec)}</title>
<style>{pages.colour_variables()}{_CSS}</style>
<body>
<main class="orch-main orch-spec">
<nav class="orch-nav"><a class="orch-run" href="index.html">← Task orchestration</a></nav>
<section class="orch-panel">
<div class="orch-section-bar"><h2><code>{escape(spec)}</code></h2><span class="orch-relation"><dd>{back}</dd></span></div>
<div class="orch-doc">{body}</div>
</section>
</main>
</body>
"""


# Words each `_ago` time as "3h ago". Its own script: the board and the hub both run it.
_AGO_JS = r"""
const UNITS = [["d", 86400], ["h", 3600], ["m", 60]];
const ago = () => {
  for (const t of document.querySelectorAll("time.ago")) {
    const s = (Date.now() - Date.parse(t.dateTime)) / 1000;
    const [unit, size] = UNITS.find(([, size]) => s >= size) ?? ["m", 60];
    t.textContent = s < 60 ? "just now" : Math.floor(s / size) + unit + " ago";
    t.title = new Date(t.dateTime).toLocaleString();
    // Held, and not moved in a day: its claim may be dead (bd reclaim hands such a task back).
    const stale = t.hasAttribute("data-running") && s > 86400;
    t.classList.toggle("orch-stale", stale);
    if (stale) t.title += " · held, no update in over a day";
  }
};
"""

# The address says which view and which task are shown (#run=<view>&task=<bead>), so a reload by the dir
# watcher, a link from a ticket page and the back button all land on the same thing. The script also
# places the graph: the page says each node's column and row, and the width decides the rest.
_JS = r"""
const KEY = "av-board:" + location.pathname;
const views = [...document.querySelectorAll(".orch-view")];
const NODE_H = 66;

const read = () => {
  const asked = new URLSearchParams(location.hash.slice(1));
  let view = views.find((v) => v.dataset.run === asked.get("run")) ?? views[0];
  let task = asked.get("task");
  const holds = (v) => v.querySelector('[data-task="' + CSS.escape(task ?? "") + '"]');
  if (task && !holds(view)) view = views.find(holds) ?? view;
  if (!task || !holds(view)) task = view.dataset.initial;
  return { view, task };
};

const place = (view) => {
  const board = view.querySelector(".orch-board[data-edges]");
  if (!board || !board.clientWidth) return;
  const canvas = board.querySelector(".orch-canvas");
  const nodes = [...board.querySelectorAll(".orch-node")];
  const cols = Math.max(...nodes.map((n) => +n.dataset.col)) + 1;
  const inCol = (c) => nodes.filter((n) => +n.dataset.col === c).length;
  const rows = Math.max(...Array.from({ length: cols }, (_, c) => inCol(c)));
  const vertical = board.clientWidth < 520;
  const pad = 17, gap = vertical ? 24 : cols > 3 ? 28 : 48;
  const width = vertical ? board.clientWidth : Math.max(board.clientWidth, cols * 132 + (cols - 1) * gap + pad * 2);
  const room = width - pad * 2;
  const w = vertical ? Math.min(176, (room - 12 * (rows - 1)) / rows) : Math.min(190, (room - gap * (cols - 1)) / cols);
  const step = cols === 1 ? 0 : Math.min((room - w) / (cols - 1), w + 96);
  const first = (width - (step * (cols - 1) + w)) / 2;
  const height = vertical ? cols * (NODE_H + gap) + 12 : Math.max(180, rows * (NODE_H + 14) + 36);
  canvas.style.width = width + "px";
  canvas.style.height = height + "px";
  const at = new Map();
  for (const n of nodes) {
    const c = +n.dataset.col, off = +n.dataset.row - (inCol(c) - 1) / 2;
    const x = vertical ? (width - w) / 2 + off * (w + 12) : first + step * c;
    const y = vertical ? 18 + c * (NODE_H + gap) : (height - NODE_H) / 2 + off * (NODE_H + 14);
    at.set(n.dataset.task, { x, y });
    Object.assign(n.style, { left: x + "px", top: y + "px", width: w + "px", height: NODE_H + "px" });
  }
  const chosen = view.querySelector('.orch-node[aria-pressed="true"]')?.dataset.task;
  const head = (cls) => '<marker id="arrow' + cls + '" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" refX="7" refY="4" orient="auto"><path class="' + cls + '" d="M1 1L7 4L1 7"/></marker>';
  const paths = JSON.parse(board.dataset.edges).map(([a, b, kind]) => {
    const from = at.get(a), to = at.get(b), on = a === chosen || b === chosen;
    const x1 = from.x + (vertical ? w / 2 : w), y1 = from.y + (vertical ? NODE_H : NODE_H / 2);
    const x2 = to.x + (vertical ? w / 2 : -5), y2 = to.y + (vertical ? -5 : NODE_H / 2);
    const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
    const d = vertical ? `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}` : `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`;
    return { on, html: `<path class="edge-${kind}${on ? " edge-on" : ""}" d="${d}" marker-end="url(#arrow${on ? "edge-on" : ""})"/>` };
  });
  const svg = board.querySelector("svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.innerHTML = "<defs>" + head("") + head("edge-on") + "</defs>" + paths.sort((p, q) => p.on - q.on).map((p) => p.html).join("");
};

const show = () => {
  const { view, task } = read();
  for (const v of views) v.hidden = v !== view;
  for (const tab of document.querySelectorAll(".orch-run[data-run]"))
    tab.dataset.run === view.dataset.run ? tab.setAttribute("aria-current", "page") : tab.removeAttribute("aria-current");
  for (const pick of view.querySelectorAll(".orch-node, .orch-row-task")) {
    const on = pick.dataset.task === task;
    pick.setAttribute("aria-pressed", String(on));
    pick.closest("tr")?.classList.toggle("orch-current", on);
  }
  for (const detail of document.querySelectorAll(".orch-detail")) detail.hidden = detail.dataset.task !== task;
  const { done, total } = view.dataset;
  document.querySelector('[data-slot="done"]').textContent = `${done} / ${total} done`;
  document.title = `${view.dataset.title} · ${document.body.dataset.project} board`;
  view.querySelector(".orch-current")?.scrollIntoView({ block: "nearest" });
  document.querySelector('.orch-run[aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "nearest" });
  Object.assign(document.querySelector(".orch-progress progress"), { max: +total || 1, value: +done });
  place(view);
  sessionStorage.setItem(KEY, JSON.stringify({ hash: location.hash, y: scrollY }));
};

const go = (run, task) => {
  location.hash = "run=" + encodeURIComponent(run) + (task ? "&task=" + encodeURIComponent(task) : "");
};
document.addEventListener("click", (event) => {
  const copy = event.target.closest("[data-copy]");
  if (copy) {
    // A sandboxed frame has no clipboard permission: the old command works from a click.
    const held = Object.assign(document.createElement("textarea"), { value: copy.dataset.copy });
    document.body.append(held);
    held.select();
    const done = document.execCommand("copy");
    held.remove();
    copy.textContent = done ? "Copied" : "Select it";
    setTimeout(() => { copy.textContent = "Copy"; }, 1500);
    return;
  }
  const ask = event.target.closest("[data-av-ask]");
  if (ask) {
    // av's bridge reports the press to the shell, which files the request: the page says only that it was made.
    ask.textContent = "Asked";
    setTimeout(() => { ask.textContent = "Ask"; }, 1500);
    return;
  }
  const pick = event.target.closest("[data-task]:is(button)");
  if (pick) go(read().view.dataset.run, pick.dataset.task);
});
// Arrows (or j and k) walk the tasks of the view in the table's order; [ and ] walk the views.
document.addEventListener("keydown", (event) => {
  if (event.metaKey || event.ctrlKey || event.altKey || event.target.closest("input, textarea, select")) return;
  const { view, task } = read();
  const step = { ArrowDown: 1, j: 1, ArrowUp: -1, k: -1 }[event.key];
  const turn = { "]": 1, "[": -1 }[event.key];
  if (step) {
    const rows = [...view.querySelectorAll(".orch-row-task")].map((row) => row.dataset.task);
    const next = rows[rows.indexOf(task) + step];
    if (next) go(view.dataset.run, next);
    event.preventDefault();
  } else if (turn && views.length > 1) {
    go(views[(views.indexOf(view) + turn + views.length) % views.length].dataset.run);
  }
});
addEventListener("hashchange", show);
addEventListener("resize", () => place(read().view));
addEventListener("scroll", () => sessionStorage.setItem(KEY, JSON.stringify({ hash: location.hash, y: scrollY })), { passive: true });

addEventListener("DOMContentLoaded", () => {
  let y = 0;
  try {
    const kept = JSON.parse(sessionStorage.getItem(KEY) || "{}");
    if (!location.hash && kept.hash) history.replaceState(null, "", kept.hash);
    y = kept.y || 0;
  } catch {}
  show();
  scrollTo(0, y);
  ago();
  setInterval(ago, 60000);
});
"""

# The task-orchestration layout: tabs of views, a dependency graph on a dotted canvas, a table of tasks
# and a side panel of the chosen task. Every colour is a palette variable or a mix of two.
_CSS = """
:root {
  --base: var(--bg2); --surface: var(--bg); --canvas: color-mix(in srgb, var(--bg) 55%, var(--bg2));
  --node: color-mix(in srgb, var(--s0) 38%, var(--bg)); --hover: color-mix(in srgb, var(--s0) 70%, var(--bg));
  --selected: color-mix(in srgb, var(--accent) 17%, var(--bg));
  --line: var(--s0); --line-strong: var(--s1); --ink: var(--fg); --muted-ink: var(--dim);
  --edge: color-mix(in srgb, var(--dim) 70%, var(--bg)); --dot-grid: var(--s0);
  --done: color-mix(in srgb, var(--ok) 72%, var(--fg)); --running: color-mix(in srgb, var(--accent) 78%, var(--fg));
  --blocked: color-mix(in srgb, var(--err) 76%, var(--fg)); --ready: color-mix(in srgb, var(--warn) 88%, var(--fg));
  --queued: var(--dim);
  --mono-font: ui-monospace, "SF Mono", Menlo, monospace; --radius: 7px; --panel-padding: 18px;
}
*, *::before, *::after { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; background: var(--base); color: var(--ink); font: 400 14px/1.45 system-ui, -apple-system, sans-serif; }
h1, h2, h3, h4, p, ul, dl, dd { margin: 0; }
h1, h2, h3 { font-weight: 600; text-wrap: balance; }
h1 { font-size: 26px; line-height: 1.12; letter-spacing: -.035em; }
h2 { font-size: 16px; line-height: 1.28; letter-spacing: -.01em; }
a, button { font: inherit; color: inherit; }
button { cursor: pointer; }
:is(a, button):focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
code, kbd, .orch-mono { font: 500 11px/1.3 var(--mono-font); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
kbd { border: 1px solid var(--line-strong); border-radius: 3px; padding: 0 .35em; }
.orch-muted { color: var(--muted-ink); }
.orch-small { font-size: 12px; }
.orch-icon { flex: none; width: 14px; height: 14px; }
.orch-main { max-width: 1400px; margin: 0 auto; padding: 23px 21px 22px; }
.orch-mast { display: flex; align-items: center; justify-content: space-between; gap: 18px; margin-bottom: 17px; }
.orch-project { margin-left: 10px; padding-left: 12px; border-left: 1px solid var(--line-strong);
  color: var(--muted-ink); letter-spacing: 0; vertical-align: middle; }
.orch-progress { width: 147px; flex: none; }
.orch-progress-label { display: flex; align-items: center; justify-content: space-between; gap: 7px;
  color: var(--muted-ink); margin-bottom: 5px; font-size: 12px; }
progress { display: block; appearance: none; width: 100%; height: 4px; border: 0; border-radius: 4px; background: var(--line); }
progress::-webkit-progress-bar { background: var(--line); border-radius: 4px; }
progress::-webkit-progress-value { background: var(--done); border-radius: 4px; }
progress::-moz-progress-bar { background: var(--done); border-radius: 4px; }
.orch-nav { display: flex; align-items: stretch; gap: 0 17px; margin: 0 0 16px; overflow-x: auto;
  scrollbar-width: thin; box-shadow: inset 0 -1px var(--line); }
.orch-run { display: inline-flex; flex: none; align-items: center; gap: 7px; min-height: 41px; padding: 0 3px;
  text-decoration: none; color: var(--muted-ink); border-bottom: 2px solid transparent; white-space: nowrap; }
.orch-run-title { max-width: 22ch; overflow: hidden; text-overflow: ellipsis; }
.orch-count { background: var(--hover); color: var(--muted-ink); border-radius: 4px; padding: 1px 5px; }
.orch-run:hover { color: var(--ink); }
.orch-run[aria-current="page"] { border-bottom-color: var(--accent); color: var(--ink); font-weight: 600; }
.orch-run[aria-current="page"] .orch-icon { color: var(--accent); }
.orch-layout { display: grid; grid-template-columns: minmax(0, 1fr) minmax(235px, .37fr); align-items: start; gap: 14px; }
.orch-stack, .orch-view { min-width: 0; display: grid; gap: 14px; }
.orch-panel { min-width: 0; background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.orch-section-bar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap;
  gap: 5px 12px; min-height: 49px; padding: 9px var(--panel-padding); }
.orch-section-meta { font-size: 12px; color: var(--muted-ink); }
.orch-board { overflow-x: auto; border-block: 1px solid var(--line); background-color: var(--canvas);
  background-image: radial-gradient(circle, var(--dot-grid) .8px, transparent 1px); background-size: 14px 14px; }
.orch-board.orch-unavailable { display: grid; place-items: center; min-height: 96px; padding: 16px; text-align: center; }
.orch-canvas { position: relative; min-height: 180px; }
.orch-edge-board { position: absolute; inset: 0; width: 100%; height: 100%; overflow: visible; }
.orch-edge-board path { fill: none; stroke: var(--edge); stroke-width: 1.2; }
.orch-edge-board .edge-part { stroke-dasharray: 3 4; }
.orch-edge-board .edge-on { stroke: var(--accent); stroke-width: 1.6; }
.orch-node { display: grid; align-content: center; gap: 5px; position: absolute; min-width: 0; text-align: left;
  padding: 8px 9px; border: 1px solid var(--line-strong); border-radius: var(--radius); background: var(--node);
  line-height: 1.18; overflow: hidden; }
.orch-node:hover { background: var(--hover); }
.orch-node[aria-pressed="true"] { border-color: var(--accent); background: var(--selected); }
.orch-node-meta { display: flex; align-items: center; gap: 5px; color: var(--muted-ink); white-space: nowrap; }
.orch-node-title { font-weight: 600; font-size: 12px; overflow: hidden; display: -webkit-box;
  -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.orch-legend { display: flex; flex-wrap: wrap; gap: 7px 16px; list-style: none;
  padding: 11px var(--panel-padding); color: var(--muted-ink); font-size: 12px; }
.orch-legend li { display: flex; align-items: center; gap: 5px; }
.orch-mark { --mark-ink: var(--queued); display: inline-flex; color: var(--mark-ink); }
.orch-mark[data-state="done"] { --mark-ink: var(--done); }
.orch-mark[data-state="running"] { --mark-ink: var(--running); }
.orch-mark[data-state="blocked"] { --mark-ink: var(--blocked); }
.orch-mark[data-state="ready"] { --mark-ink: var(--ready); }
.orch-mark .orch-icon { width: 13px; height: 13px; }
.orch-badge { align-items: center; gap: 4px; width: max-content; max-width: 100%; padding: 2px 6px; border-radius: 4px;
  background: color-mix(in srgb, var(--mark-ink) 17%, var(--surface)); font-size: 11px; font-weight: 600; line-height: 1.45; }
.orch-table { width: 100%; border-collapse: collapse; table-layout: fixed; }
.orch-table :is(th, td) { min-width: 0; text-align: left; border-top: 1px solid var(--line); }
.orch-table th { background: var(--canvas); padding: 7px 6px; font-size: 11px; font-weight: 600; color: var(--muted-ink); }
.orch-table td { padding: 0 6px; height: 37px; }
.orch-table :is(th, td):first-child { padding-left: var(--panel-padding); }
.orch-table :is(th, td):last-child { padding-right: var(--panel-padding); text-align: right; }
.orch-table th:nth-child(2) { width: 98px; }
.orch-table th:nth-child(3) { width: 110px; }
.orch-table th:nth-child(4) { width: 88px; }
.orch-table td:nth-child(n+3) { color: var(--muted-ink); font-size: 11px; }
.orch-table tr.orch-current td { background: var(--selected); }
.orch-table.orch-sweep :is(th, td):nth-child(n+2) { display: table-cell; width: auto; padding-block: 6px; text-align: left;
  color: var(--ink); font-size: 12px; }
.orch-table tr:last-child td:first-child { border-bottom-left-radius: var(--radius); }
.orch-table tr:last-child td:last-child { border-bottom-right-radius: var(--radius); }
.orch-row-task { display: flex; align-items: baseline; gap: 10px; width: 100%; min-height: 36px;
  padding: 7px 0 7px calc(var(--indent, 0) * 18px); background: transparent; border: 0; border-radius: 2px; text-align: left; }
.orch-row-task:hover .orch-row-title { text-decoration: underline; text-underline-offset: 3px; }
.orch-row-task code { color: var(--muted-ink); white-space: nowrap; }
.orch-row-title { min-width: 0; font-size: 13px; font-weight: 500; overflow-wrap: anywhere; }
.orch-table tr.orch-current .orch-row-title { color: var(--accent); font-weight: 600; }
.orch-side .orch-section-bar { border-bottom: 1px solid var(--line); }
.orch-side { position: sticky; top: 14px; max-height: calc(100vh - 28px); overflow-y: auto; }
.orch-empty { padding: 14px var(--panel-padding) 16px; border-top: 1px solid var(--line); }
.orch-legend .orch-none { opacity: .55; }
.orch-stale { color: var(--ready); }
.orch-copy { margin-left: 6px; padding: 1px 6px; min-height: 22px; border: 1px solid var(--line-strong); border-radius: 4px;
  background: transparent; color: var(--muted-ink); font-size: 11px; }
.orch-copy:hover { background: var(--hover); color: var(--ink); }
.orch-steps { list-style: none; padding: 0; display: grid; gap: 8px; font-size: 12px; color: var(--muted-ink); }
.orch-steps li { display: grid; gap: 2px; }
.orch-command { display: flex; align-items: center; justify-content: space-between; gap: 6px; padding: 3px 4px 3px 8px;
  background: var(--canvas); border: 1px solid var(--line); border-radius: 4px; }
.orch-command code { color: var(--ink); min-width: 0; }
.orch-buttons { display: flex; flex: none; }
.orch-detail { padding: 14px var(--panel-padding) 15px; }
.orch-detail-head { display: flex; justify-content: space-between; align-items: center; gap: 6px;
  margin-bottom: 8px; color: var(--muted-ink); }
.orch-detail h3 { font-size: 17px; line-height: 1.3; margin-bottom: 7px; }
.orch-description, .orch-field p { color: var(--muted-ink); font-size: 13px; line-height: 1.5; max-width: 68ch;
  white-space: pre-wrap; overflow-wrap: anywhere; }
.orch-facts { margin-top: 6px; }
.orch-field { margin-top: 14px; }
.orch-field h4 { font-size: 12px; font-weight: 600; margin-bottom: 3px; }
.orch-relations { display: grid; gap: 6px; margin-top: 14px; color: var(--muted-ink); font-size: 12px; }
.orch-relation { display: grid; grid-template-columns: 74px minmax(0, 1fr); align-items: start; gap: 4px; }
.orch-relation dt { padding-block: 4px; }
.orch-relation dd { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; min-height: 24px; }
.orch-relation dd a { color: var(--accent); text-underline-offset: 3px; }
.orch-ref { border: 1px solid var(--line-strong); background: transparent; color: var(--ink); border-radius: 4px;
  padding: 2px 6px; min-height: 24px; text-decoration: none; display: inline-flex; align-items: center; }
.orch-ref:hover { background: var(--hover); }
.orch-prog { display: inline-flex; align-items: center; gap: 8px; }
.orch-prog progress { width: 64px; }
.orch-hint { padding: 11px var(--panel-padding) 13px; border-top: 1px solid var(--line); }
.orch-spec { max-width: 920px; }
.orch-spec .orch-relation { display: block; }
.orch-doc { padding: 6px var(--panel-padding) 18px; border-top: 1px solid var(--line); font-size: 14px; line-height: 1.6; }
.orch-doc :is(h1, h2, h3) { margin: 1.1em 0 .4em; letter-spacing: -.01em; }
.orch-doc h1 { font-size: 19px; }
.orch-doc :is(p, ul, ol) { margin: .6em 0; }
.orch-doc ul, .orch-doc ol { padding-left: 1.4em; }
.orch-doc a { color: var(--accent); }
.orch-doc pre { background: var(--canvas); border: 1px solid var(--line); border-radius: var(--radius); padding: .7em; overflow-x: auto; }
.orch-hub-scroll { overflow-x: auto; }
.orch-table.orch-hub { table-layout: auto; min-width: 760px; }
.orch-table.orch-hub th { white-space: nowrap; }
.orch-table.orch-hub :is(th, td):nth-child(n+2) { display: table-cell; width: auto; text-align: right; font-size: 12px; }
.orch-table.orch-hub td[colspan] { text-align: left; }
.orch-table.orch-hub th .orch-mark { margin-right: 4px; vertical-align: -2px; }
@media (max-width: 825px) {
  .orch-layout { grid-template-columns: minmax(0, 1fr); }
  .orch-side { position: static; max-height: none; }
}
@media (max-width: 639px) {
  :root { --panel-padding: 12px; }
  .orch-main { padding: 17px 12px 14px; }
  .orch-nav { gap: 0 10px; }
  .orch-run { font-size: 13px; }
  .orch-table.orch-sweep thead { display: none; }
  .orch-table.orch-sweep tr { display: block; padding-block: 6px; border-top: 1px solid var(--line); }
  .orch-table.orch-sweep td:nth-child(n) { display: block; height: auto; padding: 3px var(--panel-padding); border-top: 0; }
  .orch-progress { width: 106px; }
}
@media (max-width: 440px) {
  .orch-mast { align-items: start; flex-direction: column; gap: 11px; margin-bottom: 10px; }
  .orch-progress { width: min(100%, 200px); }
  .orch-table :is(th, td):nth-child(3) { display: none; }
  .orch-table th:nth-child(2) { width: 81px; }
  .orch-table th:nth-child(4) { width: 66px; }
  .orch-row-task { flex-direction: column; align-items: start; gap: 1px; }
}
@media (pointer: coarse) {
  :is(.orch-run, .orch-ref, .orch-row-task, .orch-copy) { min-height: 44px; }
  .orch-ref { min-width: 44px; justify-content: center; }
}
"""


def snapshot_path(path: Path) -> Path:
    return path.with_name("snapshot.txt")


def _write(path: Path, text: str) -> None:
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def refresh(project: Path, path: Path | None = None) -> Path | None:
    """Regenerate the page when the snapshot moved; the dir watcher reloads the open page."""
    path = path or page_path(project)
    got = collect(project, path)
    if got is None:
        return None
    text, data = got
    if path.exists() and text == (snapshot_path(path).read_text() if snapshot_path(path).exists() else ""):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    wanted = set()
    for spec, source in data["specs"].items():
        beads = sorted(i["id"] for i in data["issues"] if i.get("spec_id") == spec)
        wanted.add(spec_page_name(spec))
        _write(path.with_name(spec_page_name(spec)), spec_page(spec, source, beads))
    for old in path.parent.glob("spec-*.html"):
        if old.name not in wanted:
            old.unlink()
    snapshot_path(path).write_text(text)
    path.write_text(page(data, project.name))
    return path


def watch(project: Path) -> None:
    """The detached refresh loop `av board` leaves behind; dies with the page file."""
    path = page_path(project)
    pid_path(project).write_text(str(os.getpid()))
    try:
        while path.exists():
            refresh(project, path)
            time.sleep(POLL)
    finally:
        pid_path(project).unlink(missing_ok=True)


def watch_running(top: Path) -> bool:
    try:
        os.kill(int(pid_path(top).read_text().strip()), 0)
        return True
    except (OSError, ValueError):
        return False


def ensure_watcher(top: Path) -> None:
    if watch_running(top):
        return
    pid_path(top).parent.mkdir(parents=True, exist_ok=True)
    log = (top.joinpath(*_DIR) / "watch.log").open("a")
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve().parent.parent / "av.py"), "board", "--watch", str(top)],
        cwd=top,
        stdout=log,
        stderr=log,
        start_new_session=True,
    )


def hub_path() -> Path:
    """Where the hub is written: av's state, since it is of no one repo. A directory of its own,
    because a page's whole directory is served to its frame, and av's state holds the token."""
    return core.state_dir() / "hub" / "index.html"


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
            states = [state(i, data) for i in data["issues"]]
            cells = "".join(f'<td class="orch-mono">{states.count(s)}</td>' for s in _STATES)
            last = max((i.get("updated_at") or "" for i in data["issues"]), default="")
            cells += f'<td class="orch-mono">{len(data["findings"])}</td><td>{_ago(last) or "—"}</td>'
        # The page is framed: the board opens in a tab of its own, under the page it already has.
        link = (
            f'<a class="orch-ref" href="{escape(repo["url"])}" target="_blank" rel="noopener" '
            f'aria-label="Open the board of {name}">Open board</a>'
        )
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
<p class="orch-hint orch-small orch-muted">Written {_ago(written.isoformat())}, and not kept current: <code>av board --all</code> writes it again.</p>
</section>
</main>
<script>{_AGO_JS}ago(); setInterval(ago, 60000);</script>
</body>
"""
