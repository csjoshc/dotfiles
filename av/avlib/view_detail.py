"""One task's details for the board's drawer: `detail`, the answer of `board_api.task_json`.

It is of views.py's family — the same field names where the two overlap — but not pure: it reads
`bd history` and renders with cmark, so it lives in a module of its own and only the board's API
imports it. What it answers comes of the collect the board is of (the issue, its run record, the
ticket file its `spec_id` names), plus what a snapshot never holds: the description and notes rendered
(`render.render_text`, raw HTML escaped as a doc's is), the bead's history as the changes the fields
the drawer names went through (`_history`), and the agent's recent activity (`supervisor.activity`, whose
entries keep their `id`).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from avlib import render, tracker
from avlib.acp import supervisor
from avlib.board import state

# The fields a change in which the drawer's history names: the bead's state and who holds it.
_WATCHED = ("status", "assignee", "close_reason")
# The most changes the drawer is sent, the latest ones.
_CAP = 50


def detail(project: Path, issue: dict, data: dict) -> dict[str, Any] | None:
    """The JSON of `task.json` for `issue` of `project`, `data` the collect it is read from. None
    when the ticket file the issue's `spec_id` names cannot be read."""
    bead = issue["id"]
    run = data["runs"].get(bead) or {}
    spec = data["specs"].get(issue.get("spec_id") or "")
    try:
        ticket = spec.read_bytes() if spec else b""
    except OSError:
        return None
    return {
        "id": bead,
        "title": issue.get("title") or "",
        "description_html": render.render_text(issue.get("description") or ""),
        "notes_html": render.render_text(issue.get("notes") or ""),
        "ticket": {"path": str(spec), "html": render.render_bytes(ticket)} if spec else None,
        "fields": {
            "description": issue.get("description") or "",
            "epic": data["parents"].get(bead) or "",
            "priority": issue.get("priority"),
            "type": issue.get("issue_type"),
            "assignee": issue.get("assignee"),
            "labels": issue.get("labels") or [],
            "created": issue.get("created_at"),
            "updated": issue.get("updated_at"),
            "closed": issue.get("closed_at"),
            "close_reason": issue.get("close_reason"),
            "worktree": run.get("av_worktree"),
            "branch": run.get("av_branch"),
            "harness": state.harness(issue),
            "session": run.get("av_session"),
        },
        "history": _history(project, bead),
        "activity": supervisor.activity(project, bead),
    }


def _history(project: Path, bead: str) -> list[dict[str, Any]]:
    """The changes in `_WATCHED` between consecutive snapshots `bd history <id> --json` shows, oldest
    first and `_CAP` at most; `at` is the newer commit's date as bd says it. [] when the tracker holds
    no such bead or answers no list."""
    try:
        entries = json.loads(tracker.history(project, bead) or "")
    except ValueError:
        entries = None
    if not isinstance(entries, list):
        return []
    out: list[dict[str, Any]] = []
    for index in range(len(entries) - 1, 0, -1):  # bd lists the snapshots newest first
        before, after = entries[index].get("Issue"), entries[index - 1].get("Issue")
        if not isinstance(before, dict) or not isinstance(after, dict):
            continue
        at = entries[index - 1].get("CommitDate")
        out += [
            {"at": at, "field": field, "from": before.get(field), "to": after.get(field)}
            for field in _WATCHED
            if before.get(field) != after.get(field)
        ]
    return out[-_CAP:]
