"""The board's pages as HTML: a project's board and its month pages (`page`), a ticket's page
(`spec_page`) and the hub (`hub`), with the views, graph, table, Needs attention and tabs they are
made of. It answers each page as a string and writes none. Of the board's modules it imports only
paths, state, assets, parts and panel.
"""

from __future__ import annotations

import json
import subprocess
from datetime import datetime
from html import escape
from pathlib import Path

from avlib import pages, render
from avlib.board.assets import _CSS, _JS, _ago_js
from avlib.board.panel import _detail
from avlib.board.parts import _ago, _chip, _code, _copy, _icon, _mark, _merge_button, _mergeable, _pull_chip
from avlib.board.paths import _INDEX, month_page_name
from avlib.board.state import (
    _LIVE,
    _STATES,
    NEW_BEAD,
    NEW_TASK,
    _closed,
    _key,
    homes,
    layers,
    months,
    ordered,
    task_state,
)
from avlib.board.state import (
    tabs as _tabs,
)


def _month_label(month: str) -> str:
    try:
        return datetime.strptime(month, "%Y-%m").strftime("%b %Y")
    except ValueError:
        return "No date"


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
# (act/__init__.py has the calls).
_RUNS = {"close": "Finish", "reclaim": "Reclaim", "release": "Release"}


def _ask(verb: str, bead: str, detail: str) -> str:
    """The button that runs a finding's fix on one bead, named by its verb. av's bridge reports the press
    to the shell, and the shell has the av server run the verb's bd call, built from the verb and the bead
    alone: `detail`, the command beside it to copy, is not what runs."""
    return (
        f'<button class="orch-copy" type="button" data-av-ask="{escape(verb)}" data-bead="{escape(bead)}" '
        f'data-detail="{escape(detail)}" aria-label="{escape(f"{_RUNS[verb]} {bead}: runs bd now")}">{_RUNS[verb]}</button>'
    )


def _new_task_button() -> str:
    """The header's New task button. It creates nothing: av's bridge reports the press, and the shell's panel,
    outside this page, holds the title, details and harness boxes, and the Create that posts them."""
    effect = "Create a task from a title and details you type in the panel; it lands in Ready"
    return (
        f'<button class="orch-copy orch-primary" type="button" data-av-ask="{NEW_TASK}" data-bead="{NEW_BEAD}" '
        f'title="{escape(effect)}">New task</button>'
    )


# The verb of the button beside a finding, by the bd call its command makes: one safe call on one bead,
# which the av server runs on a press (act/__init__.py). An export and a prune are of the whole tracker, and a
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
    states = [task_state(i, data) for i, _ in ordered(data, _tabs(data)[0][2])]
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
        views = _tabs(data)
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


def _back_to_hub(hub: str) -> str:
    """A page's link back to the hub, when `hub` names it; "" when the hub is not among av's pages."""
    return f'<a class="orch-run" href="{escape(hub)}">{_icon("back")}Boards</a>' if hub else ""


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
