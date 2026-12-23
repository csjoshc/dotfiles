"""What a board is made from (`collect`): the tracker (`bd export`, `bd ready`), the ticket files its
tasks name, their pull requests, their agents, and the exports kept of the tracker. Every bd call of
the board goes through avlib.tracker. Of the board's modules it imports only paths, reviews and state.
"""

from __future__ import annotations

import itertools
import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

from avlib import passkey, pulls, sweep, tracker
from avlib.acp import supervisor
from avlib.board.paths import page_path, task_kept, task_subject
from avlib.board.reviews import REVIEW
from avlib.board.state import DONE_DAYS, handed, harness, shape


def fix(project: Path, argv: list[str]) -> bool:
    """Run one of the sweep's fixes, a `bd` call as argv; whether bd did it."""
    return tracker.read(project, *argv[1:]) is not None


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
    for spec in {i["spec_id"] for i in issues if i.get("status") in sweep.LIVE and i.get("spec_id") in specs}:
        try:
            text = specs[spec].read_text()
        except (OSError, UnicodeDecodeError):
            continue
        fields = dict(_TICKET_FIELD.findall(text.split("\n---", 1)[0])) if text.startswith("---\n") else {}
        if fields.get("Stage") == "COMPLETE":
            what = fields.get("Landed", "")
            out[spec] = what if _LANDED.fullmatch(what) else ""
    return out


def tracked_pulls(project: Path, issues: list[dict], records: dict[str, dict], cache: Path) -> dict[str, dict]:
    """bead id -> its pull request, for the ones gh knows: the one its `gh-<number>` ref names, else the
    one whose head branch is its run's branch, an open one (or a draft) before the rest, then the
    newest. A ref wins even when gh does not know its pull. No ref and no run, no gh call."""
    wanted = {i["id"]: n for i in issues if (n := pulls.number(i.get("external_ref"))) is not None}
    known = pulls.read(project, cache) if wanted or records else {}
    found = {bead: known[n] for bead, n in wanted.items() if n in known}
    for bead, run in records.items():
        heads = [p for p in known.values() if p.get("branch") == run["av_branch"]]
        if bead not in wanted and heads:
            found[bead] = max(heads, key=lambda p: (p["state"] in ("open", "draft"), p["number"]))
    return found


# Where the exports of a tracker are kept, in the checkout that holds the tracker (`_tracker_home`):
# outside the tracker's own directory, so they outlive it.
_ARCHIVE = (".agent-local", "archive", "beads")
_EXPORT = re.compile(r"(\d{4}-\d{2}-\d{2})(?:-(\d+))?\.jsonl")


def _tracker_home(project: Path) -> Path:
    """The checkout that holds the tracker bd reads from `project`: the project, or, from a linked
    worktree, the checkout bd goes to instead. bd is asked: a worktree can hold a `.beads` of its own
    that bd does not read. An export kept in the worktree would be deleted with it, after a prune had
    deleted the beads it held."""
    try:
        where = Path(json.loads(tracker.read(project, "where", "--json") or "")["path"])
    except (ValueError, KeyError, TypeError):
        return project
    home = next((up for up in where.parents if (up / ".git").exists()), project)
    return project if home.resolve() == project.resolve() else home


def archive_path(home: Path, now: datetime) -> Path:
    """The file the next export of the tracker goes to (`bd export -o`), named by the day and never one
    that is there: bd writes over a file, and an earlier export may hold beads a prune has since deleted."""
    folder, day = home.joinpath(*_ARCHIVE), f"{now:%Y-%m-%d}"
    names = (f"{day}.jsonl" if n == 1 else f"{day}-{n}.jsonl" for n in itertools.count(1))
    return next(folder / name for name in names if not (folder / name).exists())


def _last_export(folder: Path) -> Path | None:
    """The newest export in `folder` by the day and count in its name: WSL stamps writes made in the
    same clock tick with one mtime, so the time does not say which of two exports came later."""
    found = [
        (match[1], int(match[2] or 1), export)
        for export in folder.glob("*.jsonl")
        if (match := _EXPORT.fullmatch(export.name))
    ]
    return max(found)[2] if found else None


def _held(home: Path, beads: list[dict]) -> str:
    """The name of the last export kept in `home` when it holds each of `beads` as the tracker has it
    now, else "": an export from before a bead last changed is not a copy of it."""
    last = _last_export(home.joinpath(*_ARCHIVE))
    if last is None:
        return ""
    try:
        rows = [json.loads(line) for line in last.read_text().splitlines() if line.strip()]
    except (OSError, ValueError):  # the export went away, or it is not bd's
        return ""
    kept = {row["id"]: row for row in rows if isinstance(row, dict) and "id" in row}
    return last.name if all(kept.get(i["id"]) == i for i in beads) else ""


def _prunable(project: Path) -> int | None:
    """How many beads `sweep.PRUNE` would delete, by bd's own preview; None when bd gave no answer to read."""
    try:
        said = json.loads(tracker.read(project, *sweep.PREVIEW) or "")
    except ValueError:
        return None
    # bd names the count `pruned_count` when it is none.
    count = said.get("prune_count", said.get("pruned_count")) if isinstance(said, dict) else None
    return count if isinstance(count, int) else None


def _kept_failure(project: Path, bead: str) -> str:
    """The cause kept for `bead`'s agent in its kept file (`board.task_kept`), "" when none was kept:
    read as the status listener writes it."""
    try:
        kept = json.loads(task_kept(project, bead).read_text())
    except (OSError, ValueError):
        return ""
    cause = kept.get("failed") if isinstance(kept, dict) else ""
    return cause if isinstance(cause, str) else ""


def _closed_before(issue: dict, cutoff: datetime) -> bool:
    """Whether `issue` is closed and was closed before `cutoff`. One closed with no date is kept:
    nothing says it is old, and dropping it would hide a task the tracker still holds."""
    if issue.get("status") in sweep.LIVE:
        return False
    try:
        closed = datetime.fromisoformat(str(issue.get("closed_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    if closed.tzinfo is None:
        closed = closed.replace(tzinfo=UTC)
    return closed < cutoff


def trim_closed(data: dict, now: datetime | None = None, days: int = DONE_DAYS) -> dict:
    """The shaped `data` with the closed beads older than `days` dropped, and every lookup that names
    a bead filtered with them, so a card cannot point at a task the payload no longer holds. Open
    beads, and closed ones inside the window, keep their objects and values. Nothing to trim returns
    `data` itself, so a caller can run this on every read without copying a board it keeps whole."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    keep = {i["id"] for i in data["issues"] if not _closed_before(i, cutoff)}
    if len(keep) == len(data["issues"]):
        return data

    def only(mapping: dict) -> dict:
        return {key: value for key, value in mapping.items() if key in keep}

    def links(mapping: dict) -> dict:
        return {key: [each for each in linked if each in keep] for key, linked in mapping.items() if key in keep}

    return {
        **data,
        "issues": [i for i in data["issues"] if i["id"] in keep],
        "by_id": only(data["by_id"]),
        "children": links(data["children"]),
        "parents": only(data["parents"]),
        "prerequisites": links(data["prerequisites"]),
        "dependents": links(data["dependents"]),
        "blocked": links(data["blocked"]),
        "runs": only(data["runs"]),
        "agents": only(data["agents"]),
        "delivery": only(data.get("delivery", {})),
        "reviews": only(data["reviews"]),
        "pulls": only(data["pulls"]),
        "layers": only(data["layers"]),
        "edges": [edge for edge in data["edges"] if edge[0] in keep and edge[1] in keep],
        "findings": [f for f in data["findings"] if not f.get("bead") or f["bead"] in keep],
    }


def collect(project: Path, page: Path | None = None, now: datetime | None = None) -> tuple[str, dict] | None:
    """(raw snapshot, shaped data); the raw text is what a change is told from. `now` is the time the
    sweep measures from: the findings are in the text, so one that time alone creates (a claim going
    stale) moves the snapshot with no change in bd. It makes one thing: the directory of the export a
    finding hands over, since `bd export -o` writes into a directory and makes none. That path is said
    from the project's root, where every command the board hands over is run, or in full when the
    tracker's checkout is another one."""
    exported, ready = tracker.export(project), tracker.ready(project)
    if exported is None or ready is None:
        return None
    data = shape(exported, ready)
    data["specs"] = spec_files(project, data["issues"])
    data["landed"] = landed(data["specs"], data["issues"])
    data["pulls"] = tracked_pulls(project, data["issues"], data["runs"], (page or page_path(project)).with_name(pulls.CACHE))
    # Only a started task has an agent to ask after; the server answers from its own, a watcher asks it.
    agents = supervisor.statuses(project) if data["runs"] else {}
    # A reviewer's status, held under <bead>:review, is the review's, in `reviews`, not the task's agent's.
    data["agents"] = {key: agent for key, agent in agents.items() if not key.endswith(REVIEW)}
    # The last message each agent said, so an exhausted task's chip can carry it: the activity is this
    # process's, as the statuses are; a watcher asks the server for statuses alone and gets no message.
    for bead, agent in data["agents"].items():
        if said := supervisor.last_said(project, bead):
            agent["message"] = said
    data["reviews"] = {key[: -len(REVIEW)]: agent for key, agent in agents.items() if key.endswith(REVIEW)}
    # A failure the status listener kept on disk stands in for the status a restart no longer holds:
    # the task shows Failed with its cause and offers Try again, as before the restart.
    kept = {bead: {"status": "failed", "cause": cause, "kept": True} for bead in data["runs"]
            if bead not in data["agents"] and (cause := _kept_failure(project, bead))}
    data["agents"] |= kept
    data["merge"] = passkey.available()
    data["trust"] = supervisor.offers(project)
    # A handed task's replies travel by its harness and wait held on its thread until the terminal
    # takes them: name the harness and the thread here, from the board modules already read above;
    # the held count is filled where the thread journals are already read (the board routes, the
    # task CLI), so `collect` gains no new reader and a held reply is never a silent one. The subject
    # is spelled from the tracker home, as the archive below is: a brief is bound there at start, so
    # from a linked worktree `project` would name another journal and the held count would read none.
    handed_issues = [i for i in data["issues"] if handed(i)]
    subject_home = _tracker_home(project) if handed_issues else project
    data["project"] = str(project)
    data["delivery"] = {
        i["id"]: {"harness": harness(i), "subject": task_subject(subject_home, i["id"])}
        for i in handed_issues
    }
    stamps = "".join(f"{spec} {path.stat().st_mtime_ns}\n" for spec, path in sorted(data["specs"].items()))
    stamps += "".join(f"{bead} {p['state']} {p['url']}\n" for bead, p in sorted(data["pulls"].items()))
    stamps += "".join(f"{bead} {json.dumps(agent, sort_keys=True)}\n" for bead, agent in sorted((agents | kept).items()))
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
