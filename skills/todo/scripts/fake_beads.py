"""FakeBeads: a beads tracker in memory that is a runner for beads.py, so tests give it the same
arguments the real `bd` gets.

It answers only the calls beads.py makes and raises on any other, so a new call in beads.py fails
its tests until the fake learns it. It refuses what bd 1.3.4 refuses, in bd's words.
test_beads.py runs one script of every step on this and on the installed `bd` and requires the two
exports to agree. Ids differ from bd's, which are hashes: `t-1`, and `t-1.1` for a child.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

LIVE = ("open", "in_progress")


class FakeBeads:
    def __init__(self, now: datetime, prefix: str = "t") -> None:
        self.now, self.prefix = now, prefix
        self.beads: dict[str, dict] = {}

    def pass_time(self, **spent: float) -> None:
        self.now += timedelta(**spent)

    def export(self) -> str:
        """What `bd export` prints: one bead a line."""
        return "".join(json.dumps(b) + "\n" for b in self.beads.values())

    def __call__(self, args: list[str]) -> tuple[bool, str]:
        match args:
            case ["list", *which, "--json"]:
                return self._list(which)
            case ["create", title, "-t", "epic", "--spec-id", spec, "--silent"]:
                return self._create(title, "epic", None, spec)
            case ["create", title, "--parent", parent, "--spec-id", spec, "--silent"]:
                return self._create(title, "task", parent, spec)
            case ["dep", *which]:
                return self._dep(which)
            case ["update" | "note" | "unclaim" | "close" | "reopen" | "heartbeat", bead, *_] if bead not in self.beads:
                return False, f'no issue found matching "{bead}"'
            case [("update" | "heartbeat") as command, bead, *change]:
                return self._update(self.beads[bead], ["--heartbeat"] if command == "heartbeat" else change)
            case ["note", bead, text]:
                return self._note(self.beads[bead], text)
            case ["unclaim", bead]:
                return self._unclaim(self.beads[bead])
            case ["close", bead, "--reason", reason, *force]:
                return self._close(self.beads[bead], reason, force)
            case ["reopen", bead]:
                return self._reopen(self.beads[bead])
        raise ValueError(f"FakeBeads does not know this call: bd {args!r}")

    def _list(self, which: list[str]) -> tuple[bool, str]:
        match which:
            case ["--spec", spec, "--all"]:
                return True, json.dumps([b for b in self.beads.values() if b["spec_id"].startswith(spec)])
            case ["--id", ids, "--all", "--limit", "0"]:
                # bd takes whole ids here, leaves out one it does not hold, and names a child's parent.
                held = [self.beads[bead] for bead in ids.split(",") if bead in self.beads]
                return True, json.dumps([{**b, "parent": _parent(b)} if _parent(b) else b for b in held])
            case ["--parent", parent, "--all", "--limit", "0"]:
                # The beads under one parent, closed ones included, each naming that parent.
                held = [b for b in self.beads.values() if _parent(b) == parent]
                return True, json.dumps([{**b, "parent": parent} for b in held])
        raise ValueError(f"FakeBeads does not know this call: bd list {which!r}")

    def _update(self, b: dict, change: list[str]) -> tuple[bool, str]:
        match change:
            case ["--claim"]:
                return self._claim(b)
            case ["--heartbeat"]:
                return self._heartbeat(b)
            case ["--external-ref", ref]:
                return self._set(b, external_ref=ref)
            case ["--external-ref", ref, "--set-metadata", pair]:
                key, _, value = pair.partition("=")
                return self._set(b, external_ref=ref, metadata={**b.get("metadata", {}), key: _meta_value(value)})
            case ["--title", title]:
                return self._set(b, title=title)
            case ["--type", kind]:
                return self._set(b, issue_type=kind)
            case ["--set-metadata", *rest] if all(rest[i] == "--set-metadata" for i in range(1, len(rest), 2)):
                # One pair per --set-metadata, the bead's other keys kept; bd types a value that
                # reads as a JSON scalar as one (todo_added: 2, not "2").
                given = {key: _meta_value(value) for pair in rest[::2] for key, _, value in [pair.partition("=")]}
                return self._set(b, metadata={**b.get("metadata", {}), **given})
        raise ValueError(f"FakeBeads does not know this call: bd update {b['id']} {change!r}")

    def _create(self, title: str, kind: str, parent: str | None, spec: str) -> tuple[bool, str]:
        if not title.strip():
            return False, "Error: title cannot be empty or whitespace-only"
        if parent is None:
            bead = f"{self.prefix}-{sum('.' not in b for b in self.beads) + 1}"
        elif parent in self.beads:
            bead = f"{parent}.{sum(_parent(b) == parent for b in self.beads.values()) + 1}"
        else:
            return False, f"Error: parent issue {parent} not found"
        stamp = self.now.isoformat()
        self.beads[bead] = {
            "_type": "issue", "id": bead, "title": title, "spec_id": spec, "status": "open", "priority": 2,
            "issue_type": kind, "created_at": stamp, "updated_at": stamp, "dependencies": [],
        }  # fmt: skip
        if parent:
            self.beads[bead]["dependencies"].append({"issue_id": bead, "depends_on_id": parent, "type": "parent-child"})
        return True, bead + "\n"

    def _dep(self, which: list[str]) -> tuple[bool, str]:
        match which:
            case ["add", bead, on]:
                return self._depend(bead, on)
            case ["remove", bead, on]:
                return self._undepend(bead, on)
        raise ValueError(f"FakeBeads does not know this call: bd dep {which!r}")

    def _depend(self, bead: str, on: str) -> tuple[bool, str]:
        if bead not in self.beads:
            return False, f'Error: resolving issue ID {bead}: no issue found matching "{bead}"'
        if on not in self.beads:
            return False, f'Error: resolving dependency ID {on}: resolving issue ID {on}: no issue found matching "{on}"'
        b = self.beads[bead]
        edge = {"issue_id": bead, "depends_on_id": on, "type": "blocks"}
        if edge not in b["dependencies"]:
            b["dependencies"].append(edge)
            b["updated_at"] = self.now.isoformat()
        return True, f'✓ Added dependency: {bead} ({b["title"]}) depends on {on} ({self.beads[on]["title"]}) (blocks)\n'

    def _undepend(self, bead: str, on: str) -> tuple[bool, str]:
        if bead not in self.beads:
            return False, f'Error: resolving issue ID {bead}: no issue found matching "{bead}"'
        if on not in self.beads:
            return False, f'Error: resolving dependency ID {on}: resolving issue ID {on}: no issue found matching "{on}"'
        b = self.beads[bead]
        edge = {"issue_id": bead, "depends_on_id": on, "type": "blocks"}
        if edge in b["dependencies"]:  # a missing edge answers the same as a dropped one
            b["dependencies"].remove(edge)
            b["updated_at"] = self.now.isoformat()
        return True, f'✓ Removed dependency: {bead} ({b["title"]}) → {on} ({self.beads[on]["title"]})\n'

    def _set(self, b: dict, **fields: object) -> tuple[bool, str]:
        """bd moves a bead's update time only when a field changes."""
        if any(b.get(k) != v for k, v in fields.items()):
            b.update(fields, updated_at=self.now.isoformat())
        return True, f"✓ Updated issue: {b['id']} — {b['title']}\n"

    def _claim(self, b: dict) -> tuple[bool, str]:
        if b["status"] == "closed":
            return False, f"Error updating {b['id']}: issue not claimable: status closed"
        if b["status"] == "open":
            return self._set(b, status="in_progress", assignee="tester", started_at=self.now.isoformat())
        return self._set(b)

    def _heartbeat(self, b: dict) -> tuple[bool, str]:
        if b["status"] != "in_progress":
            return False, f"Error: heartbeat {b['id']}: issue not claimable: {b['id']} status {b['status']}"
        if b.get("assignee") != "tester":
            return False, f"Error: heartbeat {b['id']}: issue already claimed by {b.get('assignee')}"
        return True, ""

    def _note(self, b: dict, text: str) -> tuple[bool, str]:
        if not text.strip():
            return False, "Error: note text cannot be empty"
        self._set(b, notes=(b.get("notes", "") + "\n" + text).strip())
        return True, f"✓ Note added to {b['id']} — {b['title']}\n"

    def _unclaim(self, b: dict) -> tuple[bool, str]:
        if b["status"] == "closed":
            return False, f"Error unclaiming {b['id']}: cannot unclaim closed issue {b['id']}"
        if not b.get("assignee"):
            return False, f"Error unclaiming {b['id']}: issue {b['id']} is not assigned"
        del b["assignee"]
        b.pop("started_at", None)
        self._set(b, status="open")
        return True, f"✓ Unclaimed {b['id']}\n"

    def _close(self, b: dict, reason: str, force: list[str]) -> tuple[bool, str]:
        if force not in ([], ["--force"]):
            raise ValueError(f"FakeBeads does not know this call: bd close {b['id']} {force!r}")
        if b["status"] in LIVE and not force:
            children = sum(_parent(c) == b["id"] and c["status"] in LIVE for c in self.beads.values())
            if children:
                return False, f"cannot close {b['id']}: {children} open child issue(s); close children first or use --force to override"
            # bd 1.3.4 refuses the close of a bead that an open bead still blocks, in these words.
            blockers = sorted(dep for dep in (d["depends_on_id"] for d in b["dependencies"] if d["type"] == "blocks")
                              if self.beads.get(dep, {}).get("status") != "closed")
            if blockers:
                return False, f"cannot close blocked issue: {b['id']} is blocked by [{', '.join(blockers)}] (use --force to override)"
        if b["status"] in LIVE:  # a closed bead keeps its first reason
            self._set(b, status="closed", closed_at=self.now.isoformat(), close_reason=reason)
        return True, f"✓ Closed {b['id']} — {b['title']}: {reason}\n"

    def _reopen(self, b: dict) -> tuple[bool, str]:
        if b["status"] != "closed":
            return True, f"{b['id']} is already open\n"
        del b["closed_at"], b["close_reason"]
        self._set(b, status="open")
        return True, f"↻ Reopened {b['id']}\n"


def _parent(b: dict) -> str | None:
    return next((d["depends_on_id"] for d in b["dependencies"] if d["type"] == "parent-child"), None)


def _meta_value(text: str) -> Any:
    """bd types a metadata value that reads as a JSON scalar as one; anything else stays text."""
    try:
        return json.loads(text)
    except ValueError:
        return text
