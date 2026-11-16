"""`av board`: a repo's beads issues as one live page.

Rendered like a diff page (diff.py): a generated HTML file under .agent-local/av/board/ whose
directory the server's mtime watcher already reloads on change, so "live" is a detached `av board
--watch` that rewrites it when `bd export` output changes. Cards are <details> elements named by
bead id: the shell's `c`-pick names one by its <summary> and lands the id in the request's
attributes, so a comment on a card is a comment on that bead. The page reads and never writes;
changing a bead is the agent's or `bd`'s job, not the board's.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from html import escape
from pathlib import Path

from avlib import pages

POLL = 2.0  # seconds between bd reads in the watcher
# One board per repo. Its own directory keeps the dir-mtime reload off pages for diffs.
_DIR = (".agent-local", "av", "board")

_META = ("description", "notes", "design", "acceptance_criteria")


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


def collect(project: Path) -> tuple[str, dict] | None:
    """(raw snapshot, shaped data); the raw text is what a change is told from."""
    exported, ready = _bd(project, "export"), _bd(project, "ready", "--json")
    if exported is None or ready is None:
        return None
    return exported + ready, shape(exported, ready)


def shape(exported: str, ready: str) -> dict:
    """The board's data out of the two bd answers: issues, the ready set, open blockers, parents."""
    issues = [
        i
        for i in (json.loads(line) for line in exported.splitlines() if line.strip())
        if i.get("_type", "issue") == "issue"
    ]
    live = {i["id"] for i in issues if i.get("status") in ("open", "in_progress")}
    blocked: dict[str, list[str]] = {}
    parents: dict[str, str] = {}
    for i in issues:
        for d in i.get("dependencies") or []:
            other = d.get("depends_on_id", "")
            if d.get("type") == "blocks" and other in live:
                blocked.setdefault(i["id"], []).append(other)
            elif d.get("type") == "parent-child":
                parents[i["id"]] = other
    return {
        "issues": issues,
        "ready": {r["id"] for r in json.loads(ready)},
        "blocked": blocked,
        "parents": parents,
    }


def groups(issues: list[dict], ready: set[str]) -> list[tuple[str, list[dict]]]:
    """Four fixed lanes. An open issue that isn't ready is Waiting: blocked or deferred."""
    lanes: dict[str, list[dict]] = {"In progress": [], "Ready": [], "Waiting": [], "Closed": []}
    for i in sorted(issues, key=lambda i: (i.get("priority") or 5, i["id"])):
        status = i.get("status", "open")
        if status == "in_progress":
            lanes["In progress"].append(i)
        elif status == "open":
            lanes["Ready" if i["id"] in ready else "Waiting"].append(i)
        else:
            lanes["Closed"].append(i)
    return list(lanes.items())


def _card(i: dict, blocked: dict[str, list[str]], parents: dict[str, str]) -> str:
    bead = i["id"]
    chips = [f'<span>{escape(i.get("issue_type") or "task")}</span>']
    chips.append(f'<span>P{escape(str(i.get("priority", "?")))}</span>')
    if parent := parents.get(bead):
        chips.append(f'<span>← {escape(parent)}</span>')
    if blockers := blocked.get(bead):
        chips.append(f'<span class="blocker">blocked by {escape(", ".join(blockers))}</span>')
    if n := i.get("dependent_count"):
        chips.append(f'<span>blocks {n}</span>')
    body = [f'<div class="line"><b>{k.replace("_", " ")}</b>\n{escape(i[k])}</div>' for k in _META if i.get(k)]
    body.append(
        f'<div class="meta">status {escape(i.get("status", "?"))}'
        + (f' · {escape(i["created_by"])}' if i.get("created_by") else "")
        + (f' · {i["comment_count"]} comments' if i.get("comment_count") else "")
        + "</div>"
    )
    blocked_cls = " s-blocked" if bead in blocked else ""
    return (
        f'<details class="card s-{escape(i.get("status", "open"))}{blocked_cls}" '
        f'name="{escape(bead)}" id="b-{escape(bead)}">'
        f'<summary><span class="dot"></span><span class="id">{escape(bead)}</span>'
        f'<span class="title">{escape(i.get("title") or "(untitled)")}</span>'
        f'<span class="chips">{"".join(chips)}</span></summary>'
        f'<div class="body">{"".join(body)}</div></details>'
    )


def page(data: dict, project_name: str) -> str:
    lanes = groups(data["issues"], data["ready"])
    sections = []
    for name, cards in lanes:
        body = "".join(_card(i, data["blocked"], data["parents"]) for i in cards)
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
<p class="sub">beads board — {escape(counts)} · press <kbd>c</kbd> then click a card to comment on it</p>
{"".join(sections)}
</main>
<script>{_JS}</script>
</body>
"""


# Open cards and scroll survive a reload: the dir watcher reloads the page on every rewrite.
_JS = """
const KEY = "av-board:" + location.pathname;
addEventListener("beforeunload", () => {
  const open = [...document.querySelectorAll("details.card[open]")].map((d) => d.name);
  sessionStorage.setItem(KEY, JSON.stringify({ open, y: scrollY }));
});
addEventListener("DOMContentLoaded", () => {
  try {
    const { open = [], y = 0 } = JSON.parse(sessionStorage.getItem(KEY) || "{}");
    for (const n of open)
      document.querySelector('details.card[name="' + CSS.escape(n) + '"]')?.setAttribute("open", "");
    scrollTo(0, y);
  } catch {}
});
"""

_CSS = """
body { margin: 0; background: var(--bg); color: var(--fg); font: 14px/1.5 -apple-system, sans-serif; }
main { max-width: 880px; margin: 0 auto; padding: 28px 20px 6rem; }
h1 { font-size: 1.15rem; font-weight: 600; margin: 0; }
.sub { color: var(--dim); font-size: 12.5px; margin: .3em 0 0; }
.sub kbd { border: 1px solid var(--s0); border-radius: 3px; padding: 0 .35em;
  font: 11.5px ui-monospace, Menlo, monospace; }
.lane { margin-top: 1.7em; }
.lane > h2 { font-size: 12px; font-weight: 600; color: var(--dim); margin: 0 0 .5em; }
.lane .fold > summary { font-size: 12px; font-weight: 600; color: var(--dim); cursor: pointer;
  list-style-position: inside; }
.n { font-variant-numeric: tabular-nums; font-weight: 400; }
.card { border: 1px solid var(--s0); border-radius: 6px; background: var(--bg2); margin: 0 0 6px; }
.card > summary { list-style: none; display: flex; align-items: baseline; gap: .55em;
  padding: .5em .75em; cursor: pointer; border-radius: 6px; }
.card > summary::-webkit-details-marker { display: none; }
.card > summary:hover { background: var(--s0); }
.card > summary:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.dot { width: 7px; height: 7px; border-radius: 50%; background: var(--dim); flex: none;
  align-self: center; }
.l-in_progress .dot { background: var(--accent); }
.l-ready .dot { background: var(--ok); }
.s-blocked .dot { background: var(--err); }
.id { font: 12.5px ui-monospace, Menlo, monospace; color: var(--accent); flex: none; }
.title { overflow-wrap: anywhere; }
.chips { margin-left: auto; display: inline-flex; gap: .9em; flex: none;
  font: 11.5px ui-monospace, Menlo, monospace; color: var(--dim); }
.chips .blocker { color: var(--err); }
.card .body { padding: .2em .75em .7em 2.1em; border-top: 1px solid var(--s0); }
.card .line { white-space: pre-wrap; overflow-wrap: anywhere; margin: .6em 0 0; font-size: 13px; }
.card .line b { color: var(--dim); font-size: 11.5px; font-weight: 600; }
.card .meta { color: var(--dim); font-size: 12px; margin-top: .7em;
  font: 12px ui-monospace, Menlo, monospace; }
.s-closed { opacity: .6; }
"""


def snapshot_path(path: Path) -> Path:
    return path.with_name("snapshot.txt")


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
