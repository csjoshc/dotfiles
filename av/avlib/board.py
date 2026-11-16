"""`av board`: a repo's beads issues as one live page.

Rendered like a diff page (diff.py): a generated HTML file under .agent-local/av/board/ whose
directory the server's mtime watcher already reloads on change, so "live" is a detached `av board
--watch` that rewrites it when `bd export` output changes. Cards are <details> elements named by
bead id: the shell's `c`-pick names one by its <summary> and lands the id in the request's
attributes, so a comment on a card is a comment on that bead. The page reads and never writes;
changing a bead is the agent's or `bd`'s job, not the board's.

Order is the point of the page: `layers` puts every issue after what blocks it and after its
parent, the graph draws that left to right, and each lane lists its cards in the same order with
children under their parent.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from html import escape
from pathlib import Path

from avlib import pages, render

POLL = 2.0  # seconds between bd reads in the watcher
# One board per repo. Its own directory keeps the dir-mtime reload off pages for diffs.
_DIR = (".agent-local", "av", "board")

_META = ("description", "notes", "design", "acceptance_criteria")
_LIVE = ("open", "in_progress")
_CHECK = re.compile(r"^\s*[-*] \[([ xX])\]", re.M)
# The graph's grid, in px: a node, and the gaps the edges cross.
_W, _H, _GX, _GY = 220, 34, 48, 10


def page_path(top: Path) -> Path:
    return top.joinpath(*_DIR, "index.html")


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


def collect(project: Path) -> tuple[str, dict] | None:
    """(raw snapshot, shaped data); the raw text is what a change is told from."""
    exported, ready = _bd(project, "export"), _bd(project, "ready", "--json")
    if exported is None or ready is None:
        return None
    data = shape(exported, ready)
    data["specs"] = spec_files(project, data["issues"])
    stamps = "".join(f"{spec} {path.stat().st_mtime_ns}\n" for spec, path in sorted(data["specs"].items()))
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
    }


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


def state(i: dict, data: dict) -> str:
    """One word for the dot: what bd's status and the ready set say together."""
    status = i.get("status", "open")
    if status == "in_progress":
        return "in_progress"
    if status != "open":
        return "closed"
    if i["id"] in data["blocked"]:
        return "blocked"
    return "ready" if i["id"] in data["ready"] else "waiting"


def _key(data: dict):
    return lambda i: (data["layers"].get(i["id"], 0), i.get("priority") or 5, i["id"])


def groups(data: dict) -> list[tuple[str, list[tuple[dict, int]]]]:
    """Four fixed lanes of (issue, indent). An open issue that isn't ready is Waiting: blocked or
    deferred. A lane runs in dependency order, and a child sits under its parent when both are in it."""
    lanes: dict[str, list[dict]] = {"In progress": [], "Ready": [], "Waiting": [], "Closed": []}
    names = {"in_progress": "In progress", "ready": "Ready", "closed": "Closed"}
    for i in data["issues"]:
        lanes[names.get(state(i, data), "Waiting")].append(i)
    out = []
    for name, members in lanes.items():
        here = {i["id"] for i in members}
        kids: dict[str | None, list[dict]] = {}
        for i in sorted(members, key=_key(data)):
            parent = data["parents"].get(i["id"])
            kids.setdefault(parent if parent in here else None, []).append(i)
        ordered: list[tuple[dict, int]] = []

        def emit(parent: str | None, indent: int, kids=kids, ordered=ordered) -> None:
            for i in kids.get(parent, []):
                ordered.append((i, indent))
                emit(i["id"], indent + 1)

        emit(None, 0)
        out.append((name, ordered))
    return out


def progress(i: dict, data: dict) -> tuple[int, int] | None:
    """(done, of): closed children for a parent, else the ticked boxes of the issue's own checklists."""
    by_id = {x["id"]: x for x in data["issues"]}
    kids = [by_id[c] for c, p in data["parents"].items() if p == i["id"]]
    if kids:
        return sum(k.get("status") not in _LIVE for k in kids), len(kids)
    boxes = [m for k in _META for m in _CHECK.findall(i.get(k) or "")]
    return (sum(b != " " for b in boxes), len(boxes)) if boxes else None


def _ago(stamp: str | None) -> str:
    return f'<time class="ago" datetime="{escape(stamp)}">{escape(stamp[:10])}</time>' if stamp else ""


def _card(i: dict, data: dict, indent: int = 0) -> str:
    bead, blocked, parents = i["id"], data["blocked"], data["parents"]
    chips = []
    if done := progress(i, data):
        pct = round(100 * done[0] / done[1])
        chips.append(f'<span class="prog" title="done"><i style="--p:{pct}%"></i>{done[0]}/{done[1]}</span>')
    chips.append(f'<span>{escape(i.get("issue_type") or "task")}</span>')
    chips.append(f'<span>P{escape(str(i.get("priority", "?")))}</span>')
    if parent := parents.get(bead):
        chips.append(f'<span>← {escape(parent)}</span>')
    if blockers := blocked.get(bead):
        chips.append(f'<span class="blocker">blocked by {escape(", ".join(blockers))}</span>')
    if n := i.get("dependent_count"):
        chips.append(f'<span>blocks {n}</span>')
    if i.get("status") == "in_progress":
        chips.append(f'<span>{escape(i.get("assignee") or "unclaimed")} · {_ago(i.get("updated_at"))}</span>')
    body = [f'<div class="line"><b>{k.replace("_", " ")}</b>\n{escape(i[k])}</div>' for k in _META if i.get(k)]
    if spec := i.get("spec_id"):
        shown = escape(spec)
        if spec in data["specs"]:
            shown = f'<a href="{spec_page_name(spec)}">{shown}</a>'
        body.append(f'<div class="line"><b>ticket</b> {shown}</div>')
    body.append(
        f'<div class="meta">status {escape(i.get("status", "?"))}'
        + (f' · {escape(i["assignee"])}' if i.get("assignee") else "")
        + (f' · by {escape(i["created_by"])}' if i.get("created_by") else "")
        + (f' · updated {_ago(i["updated_at"])}' if i.get("updated_at") else "")
        + (f' · {i["comment_count"]} comments' if i.get("comment_count") else "")
        + "</div>"
    )
    return (
        f'<details class="card st-{state(i, data)}" name="{escape(bead)}" id="b-{escape(bead)}"'
        + (f' style="--indent:{indent}"' if indent else "")
        + f'><summary><span class="dot"></span><span class="id">{escape(bead)}</span>'
        f'<span class="title">{escape(i.get("title") or "(untitled)")}</span>'
        f'<span class="chips">{"".join(chips)}</span></summary>'
        f'<div class="body">{"".join(body)}</div></details>'
    )


def graph(data: dict) -> str:
    """The live issues and what touches them, left to right in the order they can be done. Empty
    when nothing depends on anything: the lanes already say all there is."""
    by_id = {i["id"]: i for i in data["issues"]}
    live = {i for i, x in by_id.items() if x.get("status") in _LIVE}
    edges = [(a, b, k) for a, b, k in data["edges"] if a in live or b in live]
    if not edges:
        return ""
    shown = {n for a, b, _ in edges for n in (a, b)} | live
    # Layers again, over what is drawn: a closed chain that is not drawn takes no column.
    col = layers(shown, edges)
    before: dict[str, list[str]] = {}
    for a, b, _ in edges:
        before.setdefault(b, []).append(a)
    at: dict[str, tuple[int, int]] = {}
    for c in range(max(col.values()) + 1):
        # Under what it follows, then by priority: an edge crosses as few rows as the order allows.
        column = sorted(
            (n for n in shown if col[n] == c),
            key=lambda n: (min((at[b][1] for b in before.get(n, []) if b in at), default=0), *_key(data)(by_id[n])[1:]),
        )
        for row, n in enumerate(column):
            at[n] = (c, row)
    x = lambda c: c * (_W + _GX)  # noqa: E731
    y = lambda r: r * (_H + _GY)  # noqa: E731
    paths = []
    for a, b, kind in edges:
        (ca, ra), (cb, rb) = at[a], at[b]
        x1, y1, x2, y2 = x(ca) + _W, y(ra) + _H // 2, x(cb), y(rb) + _H // 2
        mid = (x1 + x2) // 2
        paths.append(f'<path class="e-{"part" if kind == "parent-child" else "blocks"}" d="M{x1} {y1}C{mid} {y1} {mid} {y2} {x2} {y2}"/>')
    nodes = "".join(
        f'<a class="node st-{state(by_id[n], data)}" name="{escape(n)}" href="#b-{escape(n)}" '
        f'style="left:{x(c)}px;top:{y(r)}px"><span class="dot"></span><span class="id">{escape(n)}</span>'
        f'<span class="title">{escape(by_id[n].get("title") or "")}</span></a>'
        for n, (c, r) in sorted(at.items())
    )
    width = x(max(c for c, _ in at.values())) + _W
    height = y(max(r for _, r in at.values())) + _H
    return (
        '<section class="lane graph"><h2>Order <span class="n">left runs first · solid line blocks · '
        'dashed line is part of</span></h2>'
        f'<div class="scroll"><div class="canvas" style="width:{width}px;height:{height}px">'
        f'<svg width="{width}" height="{height}" aria-hidden="true">{"".join(paths)}</svg>{nodes}</div></div></section>'
    )


def page(data: dict, project_name: str) -> str:
    lanes = groups(data)
    sections = []
    for name, cards in lanes:
        body = "".join(_card(i, data, indent) for i, indent in cards)
        lane = name.lower().replace(" ", "_")
        if name == "Closed":
            sections.append(
                f'<section class="lane"><details class="fold"><summary>{name} '
                f'<span class="n">{len(cards)}</span></summary>{body}</details></section>'
            )
        else:
            sections.append(
                f'<section class="lane l-{lane}"><h2>{name} '
                f'<span class="n">{len(cards)}</span></h2>{body}</section>'
            )
    counts = " · ".join(f"{len(cards)} {name.lower()}" for name, cards in lanes if cards)
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(project_name)} board</title>
<style>{pages.colour_variables()}{_CSS}</style>
<body>
<main>
<h1>{escape(project_name)}</h1>
<p class="sub">beads board — {escape(counts)} · read from <code>bd</code> every {POLL:g}s · <kbd>c</kbd> toggles comment mode, where a click on a card comments on it</p>
{graph(data)}
{"".join(sections)}
</main>
<script>{_JS}</script>
</body>
"""


def spec_page(spec: str, path: Path, beads: list[str]) -> str:
    """A ticket's markdown file as a page beside the board, so a card can link to it and a comment
    on it reaches the same thread."""
    try:
        body = render.render_markdown(path)
    except (RuntimeError, subprocess.CalledProcessError):
        body = f"<pre>{escape(path.read_text(errors='replace'))}</pre>"
    back = " · ".join(f'<a href="index.html#b-{escape(b)}">{escape(b)}</a>' for b in beads)
    return f"""<!doctype html>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(spec)}</title>
<style>{pages.colour_variables()}{_CSS}</style>
<body>
<main class="spec">
<p class="sub"><a href="index.html">← board</a> · {back}</p>
<p class="sub"><code>{escape(spec)}</code></p>
{body}
</main>
</body>
"""


# Open cards and scroll survive a reload: the dir watcher reloads the page on every rewrite.
_JS = """
const KEY = "av-board:" + location.pathname;
addEventListener("beforeunload", () => {
  const open = [...document.querySelectorAll("details.card[open]")].map((d) => d.name);
  sessionStorage.setItem(KEY, JSON.stringify({ open, y: scrollY }));
});
// A graph node, or a link back from a ticket page, names a card: open it, inside Closed too.
const show = () => {
  const card = location.hash && document.getElementById(location.hash.slice(1));
  if (!card) return;
  card.closest("details.fold")?.setAttribute("open", "");
  card.setAttribute("open", "");
  card.scrollIntoView({ block: "nearest" });
};
addEventListener("hashchange", show);
const UNITS = [["d", 86400], ["h", 3600], ["m", 60]];
const ago = () => {
  for (const t of document.querySelectorAll("time.ago")) {
    const s = (Date.now() - Date.parse(t.dateTime)) / 1000;
    const [unit, size] = UNITS.find(([, size]) => s >= size) ?? ["m", 60];
    t.textContent = s < 60 ? "just now" : Math.floor(s / size) + unit + " ago";
    t.title = new Date(t.dateTime).toLocaleString();
  }
};
addEventListener("DOMContentLoaded", () => {
  try {
    const { open = [], y = 0 } = JSON.parse(sessionStorage.getItem(KEY) || "{}");
    for (const n of open)
      document.querySelector('details.card[name="' + CSS.escape(n) + '"]')?.setAttribute("open", "");
    scrollTo(0, y);
  } catch {}
  show();
  ago();
  setInterval(ago, 60000);
});
"""

_CSS = """
body { margin: 0; background: var(--bg); color: var(--fg); font: 14px/1.5 -apple-system, sans-serif; }
main { max-width: 880px; margin: 0 auto; padding: 28px 20px 6rem; }
h1 { font-size: 1.15rem; font-weight: 600; margin: 0; }
a { color: var(--accent); }
.sub { color: var(--dim); font-size: 12.5px; margin: .3em 0 0; }
.sub kbd, .sub code { border: 1px solid var(--s0); border-radius: 3px; padding: 0 .35em;
  font: 11.5px ui-monospace, Menlo, monospace; }
.lane { margin-top: 1.7em; }
.lane > h2 { font-size: 12px; font-weight: 600; color: var(--dim); margin: 0 0 .5em; }
.lane .fold > summary { font-size: 12px; font-weight: 600; color: var(--dim); cursor: pointer;
  list-style-position: inside; }
.n { font-variant-numeric: tabular-nums; font-weight: 400; }
.card { border: 1px solid var(--s0); border-radius: 6px; background: var(--bg2);
  margin: 0 0 6px calc(var(--indent, 0) * 22px); }
.card > summary { list-style: none; display: flex; align-items: baseline; gap: .55em;
  padding: .5em .75em; cursor: pointer; border-radius: 6px; }
.card > summary::-webkit-details-marker { display: none; }
.card > summary:hover, .node:hover { background: var(--s0); }
.card > summary:focus-visible, .node:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.dot { width: 7px; height: 7px; border-radius: 50%; background: var(--dim); flex: none;
  align-self: center; }
.st-in_progress .dot { background: var(--accent); }
.st-ready .dot { background: var(--ok); }
.st-blocked .dot { background: var(--err); }
.id { font: 12.5px ui-monospace, Menlo, monospace; color: var(--accent); flex: none; }
.title { overflow-wrap: anywhere; }
.chips { margin-left: auto; display: inline-flex; gap: .9em; flex: none; align-items: baseline;
  font: 11.5px ui-monospace, Menlo, monospace; color: var(--dim); }
.chips .blocker { color: var(--err); }
.prog { font-variant-numeric: tabular-nums; }
.prog i { display: inline-block; width: 36px; height: 4px; border-radius: 2px; margin-right: .5em;
  vertical-align: middle; background: linear-gradient(90deg, var(--ok) var(--p), var(--s0) 0); }
.card .body { padding: .2em .75em .7em 2.1em; border-top: 1px solid var(--s0); }
.card .line { white-space: pre-wrap; overflow-wrap: anywhere; margin: .6em 0 0; font-size: 13px; }
.card .line b { color: var(--dim); font-size: 11.5px; font-weight: 600; }
.card .meta { color: var(--dim); font-size: 12px; margin-top: .7em;
  font: 12px ui-monospace, Menlo, monospace; }
.st-closed { opacity: .6; }
.graph .scroll { overflow-x: auto; padding: 2px 2px 8px; }
.graph .canvas { position: relative; }
.graph svg { position: absolute; inset: 0; }
.graph path { fill: none; stroke: var(--dim); stroke-width: 1.2; }
.graph path.e-part { stroke-dasharray: 3 4; }
.node { position: absolute; box-sizing: border-box; width: 220px; height: 34px; display: flex;
  align-items: center; gap: .5em; padding: 0 .65em; border: 1px solid var(--s0); border-radius: 6px;
  background: var(--bg2); color: var(--fg); text-decoration: none; font-size: 12.5px; }
.node .id { font-size: 11.5px; }
.node .title { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.spec { font-size: 14.5px; line-height: 1.6; }
.spec pre, .spec code { font: 12.5px ui-monospace, Menlo, monospace; }
.spec pre { background: var(--bg2); border: 1px solid var(--s0); border-radius: 6px; padding: .7em;
  overflow-x: auto; }
.spec h1 { margin-top: 1.2em; }
"""


def snapshot_path(path: Path) -> Path:
    return path.with_name("snapshot.txt")


def _write(path: Path, text: str) -> None:
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def refresh(project: Path, path: Path | None = None) -> Path | None:
    """Regenerate the page when the snapshot moved; the dir watcher reloads the open page."""
    path = path or page_path(project)
    got = collect(project)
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
