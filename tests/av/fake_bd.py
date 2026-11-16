"""FakeBd: the beads tracker in memory, for tests that walk a task through its life in-process.

It answers the `bd` calls the board reads with (`export`, `ready --json`) and the ones the board hands
over to move a task on (`update --claim`, `note`, `unclaim`, `close`, `reopen`, `prune`). A call it
does not know raises, so a board that starts offering a new command fails its tests until the fake
and its recording learn it.

Contract: tests/av/fixtures/recorded-bd-trace.json, the real bd's answers to SCRIPT below
(bd_contract_test.py holds this fake to that file, and the file to the installed bd).
`prune` by age is not in the recording, since a real bead cannot be aged in a test: it follows
`bd prune --help` (closed beads older than the duration are deleted; the duration must be positive).
"""

from __future__ import annotations

import json
import re
import shlex
from datetime import datetime, timedelta

LIVE = ("open", "in_progress")

# The tracker the script runs on: (name, type, parent), then (later, earlier) for "later waits on earlier".
SCAFFOLD = [("epic", "epic", None), ("a", "task", "epic"), ("b", "task", "epic")]
BLOCKS = [("b", "a")]
# Every call the board hands over, on beads in each state that matters, refusals included.
SCRIPT = [
    ("update", "a", "--claim"),
    ("update", "a", "--claim"),  # held already: asked again
    ("note", "a", "half way"),
    ("note", "a", ""),  # a note with no text
    ("unclaim", "a"),
    ("unclaim", "a"),  # not held
    ("update", "b", "--claim"),  # a task that waits on another can still be claimed
    ("close", "b", "--reason", "x"),  # and cannot be closed while it waits
    ("close", "epic", "--reason", "x"),  # nor can a parent with open children
    ("update", "a", "--claim"),
    ("close", "a", "--reason", ""),
    ("unclaim", "a"),  # closed
    ("update", "a", "--claim"),  # closed
    ("reopen", "a"),
    ("reopen", "a"),  # open already
    ("close", "a", "--reason", "done"),
    ("close", "b", "--reason", "done"),  # held, and nothing in its way now
    ("close", "epic", "--reason", "all children closed"),
    ("reopen", "epic"),
    ("prune", "--older-than", "90d", "--force"),  # nothing that old
    ("prune", "--older-than", "0d", "--force"),  # not a duration bd takes
]


def summary(beads: list[dict], ready: list[dict], called: dict[str, str]) -> dict:
    """What a trace keeps of the tracker after a call: each bead's status, whether someone holds it, and
    whether it has a start and a close time; and which beads bd calls ready. Ids become the script's names."""
    return {
        "beads": {
            called[b["id"]]: [b["status"], bool(b.get("assignee")), bool(b.get("started_at")), bool(b.get("closed_at"))]
            for b in sorted(beads, key=lambda b: called[b["id"]])
        },
        "ready": sorted(called[r["id"]] for r in ready),
    }


class FakeBd:
    def __init__(self, now: datetime, prefix: str = "t") -> None:
        self.now, self.prefix = now, prefix
        self.beads: dict[str, dict] = {}

    # Setting a tracker up: what `bd create`, `bd dep add` and `bd update --external-ref` do.

    def create(self, title: str, kind: str = "task", parent: str | None = None, **fields: str) -> str:
        if parent:
            bead = f"{parent}.{sum(self._parent(b) == parent for b in self.beads.values()) + 1}"
        else:
            bead = f"{self.prefix}-{sum('.' not in b for b in self.beads) + 1}"
        stamp = self.now.isoformat()
        self.beads[bead] = {
            "_type": "issue", "id": bead, "title": title, "status": "open", "priority": 2, "issue_type": kind,
            "created_at": stamp, "updated_at": stamp, "dependencies": [], **fields,
        }  # fmt: skip
        if parent:
            self._depend(bead, parent, "parent-child")
        return bead

    def block(self, later: str, earlier: str) -> None:
        self._depend(later, earlier, "blocks")

    def scaffold(self) -> dict[str, str]:
        """SCAFFOLD and BLOCKS, as the recording's tracker has them: name -> bead id."""
        names: dict[str, str] = {}
        for name, kind, parent in SCAFFOLD:
            names[name] = self.create(name, kind, names[parent] if parent else None)
        for later, earlier in BLOCKS:
            self.block(names[later], names[earlier])
        return names

    def pass_time(self, **spent: float) -> None:
        self.now += timedelta(**spent)

    # What the board reads.

    def export(self) -> str:
        return "".join(json.dumps(b) + "\n" for b in self.beads.values())

    def ready(self) -> str:
        return json.dumps([{"id": b["id"]} for b in self.beads.values() if b["status"] == "open" and not self._waits_on(b)])

    def answer(self, _project: object, *args: str) -> str | None:
        """In the place of board._bd: the two reads the board makes."""
        return {("export",): self.export, ("ready", "--json"): self.ready}[args]()

    # What the board hands over. 0 when bd does it (or has nothing to do), 1 when bd refuses.

    def run(self, command: str | list[str]) -> int:
        argv = shlex.split(command) if isinstance(command, str) else list(command)
        if argv[:1] != ["bd"] or len(argv) < 2:
            raise ValueError(f"not a bd call: {command!r}")
        verb, rest = argv[1], argv[2:]
        call = {"note": self._note, "unclaim": self._unclaim, "close": self._close, "reopen": self._reopen}.get(verb)
        if verb == "update" and rest[1:] == ["--claim"]:
            return self._claim(rest[0])
        if verb == "prune" and len(rest) == 3 and (rest[0], rest[2]) == ("--older-than", "--force"):
            return self._prune(rest[1])
        if call is None or not rest or rest[0] not in self.beads:
            raise ValueError(f"FakeBd does not know this call: {command!r}")
        return call(self.beads[rest[0]], rest[1:])

    def _claim(self, bead: str) -> int:
        b = self.beads[bead]
        if b["status"] == "closed":
            return 1
        if b["status"] == "open":
            b.update(status="in_progress", assignee="tester", started_at=self.now.isoformat())
            self._touch(b)
        return 0

    def _note(self, b: dict, rest: list[str]) -> int:
        text = " ".join(rest).strip()
        if not text:
            return 1
        b["notes"] = (b.get("notes", "") + "\n" + text).strip()
        self._touch(b)
        return 0

    def _unclaim(self, b: dict, rest: list[str]) -> int:
        if rest:
            raise ValueError(f"FakeBd does not know unclaim with {rest!r}")
        if b["status"] != "in_progress":
            return 1  # bd refuses to release what no one holds
        b["status"] = "open"
        b.pop("assignee", None)
        b.pop("started_at", None)
        self._touch(b)
        return 0

    def _close(self, b: dict, rest: list[str]) -> int:
        if rest[:1] != ["--reason"] or len(rest) != 2:
            raise ValueError(f"FakeBd does not know close with {rest!r}")
        children = [c for c in self.beads.values() if self._parent(c) == b["id"] and c["status"] in LIVE]
        if b["status"] in LIVE and (children or self._waits_on(b)):
            return 1
        if b["status"] in LIVE:
            b.update(status="closed", closed_at=self.now.isoformat())
            self._touch(b)
        return 0

    def _reopen(self, b: dict, rest: list[str]) -> int:
        if rest:
            raise ValueError(f"FakeBd does not know reopen with {rest!r}")
        if b["status"] == "closed":
            b["status"] = "open"
            b.pop("closed_at", None)
            self._touch(b)
        return 0

    def _prune(self, older_than: str) -> int:
        days = re.fullmatch(r"(\d+)d", older_than)
        if not days or int(days[1]) <= 0:
            return 1
        cut = self.now - timedelta(days=int(days[1]))
        for bead in [b["id"] for b in self.beads.values() if b["status"] == "closed" and datetime.fromisoformat(b["closed_at"]) <= cut]:
            del self.beads[bead]
        return 0

    def _touch(self, b: dict) -> None:
        b["updated_at"] = self.now.isoformat()

    def _depend(self, bead: str, on: str, kind: str) -> None:
        self.beads[bead]["dependencies"].append({"issue_id": bead, "depends_on_id": on, "type": kind})

    @staticmethod
    def _parent(b: dict) -> str | None:
        return next((d["depends_on_id"] for d in b["dependencies"] if d["type"] == "parent-child"), None)

    def _waits_on(self, b: dict) -> list[str]:
        on = (d["depends_on_id"] for d in b["dependencies"] if d["type"] == "blocks")
        return [o for o in on if o in self.beads and self.beads[o]["status"] in LIVE]
