"""FakeBd: the beads tracker in memory, for tests that walk a task through its life in-process.

It answers the `bd` calls the board reads with (`export`, `ready --json`, the preview of a prune) and
the ones the board hands over to move a task on (`update --claim`, `note`, `unclaim`, `close`, `reopen`,
`reclaim --id`, `defer`, `undefer`, `export -o`, `prune`). A call it does not know raises, so a board
that starts offering a new command fails its tests until the fake and its recording learn it.

A claim takes bd's lease: `lease_expires_at` a TTL out and `heartbeat_at` stamped, renewed by claiming
again, so `pass_time` expires it the way a dead worker's does. `reclaim` is the reaper: it releases an
in-progress bead whose lease died, whoever holds it, and answers 0 having changed nothing while the
lease is live or the bead is not held.

Contract: tests/av/fixtures/recorded-bd-trace.json, the real bd's answers to SCRIPT below
(bd_contract_test.py holds this fake to that file, and the file to the installed bd).
`prune` by age is not in the recording, since a real bead cannot be aged in a test: it follows
`bd prune --help` (closed beads older than the duration are deleted; the duration must be positive).
The reclaim that releases is not either, since a real lease cannot be expired in a test: it follows
`bd reclaim --help` (a stale lease's issue goes back to open with no assignee). The two `reclaim --id`
calls the script does record are the no-ops. The preview's answer is bd 1.3.4's: `prune_count` when a
prune would take some, `pruned_count` of 0 when none.
`defer` and `undefer` are in the recording too: bd 1.3.4 defers any bead, even a closed one (taking
its close back) or a held one (the lease is gone, the assignee stays), and answers 0 to `undefer`
on a bead that is not deferred — the only refusal in the pair is `update --claim` on a deferred
issue, which exits 1. A deferred bead still counts as live: it withholds what waits on it from
`ready` and its parent from `close`.
A word of the script that starts with `@` is a path under the directory the script runs in.
"""

from __future__ import annotations

import json
import re
import shlex
from datetime import datetime, timedelta
from pathlib import Path

LIVE = ("open", "in_progress", "deferred")
LEASE = timedelta(minutes=5)  # bd's claim TTL, as 1.3.4 writes it; `pass_time` expires it

# The tracker the script runs on: (name, type, parent), then (later, earlier) for "later waits on earlier".
SCAFFOLD = [("epic", "epic", None), ("a", "task", "epic"), ("b", "task", "epic")]
BLOCKS = [("b", "a")]
# Every call the board hands over, on beads in each state that matters, refusals included.
SCRIPT = [
    ("update", "a", "--claim"),
    ("reclaim", "--id", "a"),  # the claim's lease is live: nothing to reclaim
    ("update", "a", "--claim"),  # held already: asked again
    ("note", "a", "half way"),
    ("note", "a", ""),  # a note with no text
    ("unclaim", "a"),
    ("unclaim", "a"),  # not held
    ("undefer", "a"),  # not deferred: bd says so and changes nothing
    ("defer", "a"),  # set aside: it leaves `bd ready`, and still blocks what waits on it
    ("defer", "a"),  # deferred already
    ("update", "a", "--claim"),  # bd refuses to claim a deferred issue
    ("undefer", "a"),  # back to open and ready
    ("reclaim", "--id", "a"),  # still not held: nothing to reclaim
    ("update", "b", "--claim"),  # a task that waits on another can still be claimed
    ("defer", "b"),  # a held bead is set aside: its lease is gone, its assignee stays
    ("undefer", "b"),  # back to open; the claim is not restored
    ("update", "b", "--claim"),  # held again
    ("close", "b", "--reason", "x"),  # and cannot be closed while it waits
    ("close", "epic", "--reason", "x"),  # nor can a parent with open children
    ("update", "a", "--claim"),
    ("close", "a", "--reason", ""),
    ("unclaim", "a"),  # closed
    ("update", "a", "--claim"),  # closed
    ("reopen", "a"),
    ("reopen", "a"),  # open already
    ("close", "a", "--reason", "done"),
    ("undefer", "a"),  # closed, not deferred: bd says so and changes nothing
    ("defer", "a"),  # even a closed bead defers: the close is taken back
    ("close", "a", "--reason", "done"),  # a deferred bead can still be closed
    ("close", "b", "--reason", "done"),  # held, and nothing in its way now
    ("close", "epic", "--reason", "all children closed"),
    ("reopen", "epic"),
    ("prune", "--older-than", "90d", "--force"),  # nothing that old
    ("prune", "--older-than", "0d", "--force"),  # not a duration bd takes
    ("prune", "--older-than", "90d", "--dry-run", "--json"),  # the preview: nothing is deleted
    ("export", "-o", "@nowhere/tracker.jsonl"),  # bd makes no directory for the file
    ("export", "-o", "@tracker.jsonl"),
]
# The read that asks how many beads a prune would take (sweep.PREVIEW).
PREVIEW = ("prune", "--older-than", "90d", "--dry-run", "--json")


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
    def __init__(self, now: datetime, prefix: str = "t", root: Path | None = None) -> None:
        self.now, self.prefix = now, prefix
        self.root = root or Path()  # the project bd runs in: a path it is given is said from there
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

    def preview(self) -> str:
        """What `bd prune --dry-run --json` answers: how many closed beads are 90 days old or more."""
        count = len(self._old(timedelta(days=90)))
        return json.dumps({"dry_run": True, "prune_count": count} if count else {"message": "No closed beads to prune", "pruned_count": 0})

    def where(self) -> str:
        """What `bd where --json` answers: the tracker's directory, in the project it runs in."""
        return json.dumps({"path": str(self.root / ".beads")})

    def answer(self, _project: object, *args: str) -> str | None:
        """In the place of board._bd: the reads the board makes."""
        reads = {("export",): self.export, ("ready", "--json"): self.ready, PREVIEW: self.preview, ("where", "--json"): self.where}
        return reads[args]()

    # What the board hands over. 0 when bd does it (or has nothing to do), 1 when bd refuses.

    def run(self, command: str | list[str]) -> int:
        argv = shlex.split(command) if isinstance(command, str) else list(command)
        if argv[:1] != ["bd"] or len(argv) < 2:
            raise ValueError(f"not a bd call: {command!r}")
        verb, rest = argv[1], argv[2:]
        call = {
            "note": self._note,
            "unclaim": self._unclaim,
            "close": self._close,
            "reopen": self._reopen,
            "defer": self._defer,
            "undefer": self._undefer,
        }.get(verb)
        if verb == "update" and rest[1:] == ["--claim"]:
            return self._claim(rest[0])
        if verb == "reclaim" and rest[:1] == ["--id"] and len(rest) == 2 and rest[1] in self.beads:
            return self._reclaim(self.beads[rest[1]])
        if verb == "prune" and len(rest) == 3 and (rest[0], rest[2]) == ("--older-than", "--force"):
            return self._prune(rest[1])
        if (verb, *rest) == PREVIEW:
            return 0
        if verb == "export" and len(rest) == 2 and rest[0] == "-o":
            return self._export_to(Path(rest[1]))
        if call is None or not rest or rest[0] not in self.beads:
            raise ValueError(f"FakeBd does not know this call: {command!r}")
        return call(self.beads[rest[0]], rest[1:])

    def _claim(self, bead: str) -> int:
        b = self.beads[bead]
        if b["status"] not in ("open", "in_progress"):
            return 1  # bd refuses to claim a closed or deferred issue
        if b["status"] == "open":
            b.update(status="in_progress", assignee="tester", started_at=self.now.isoformat())
            self._touch(b)
        # bd's claim carries a lease, renewed by claiming again: this is what goes stale.
        b["lease_expires_at"] = (self.now + LEASE).isoformat()
        b["heartbeat_at"] = self.now.isoformat()
        return 0

    def _reclaim(self, b: dict) -> int:
        expires = b.get("lease_expires_at")
        if b["status"] == "in_progress" and not (expires and datetime.fromisoformat(expires) > self.now):
            b["status"] = "open"
            for field in ("assignee", "started_at", "lease_expires_at", "heartbeat_at"):
                b.pop(field, None)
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
        for field in ("assignee", "started_at", "lease_expires_at", "heartbeat_at"):
            b.pop(field, None)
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

    def _defer(self, b: dict, rest: list[str]) -> int:
        # bd defers any bead, closed or held included: a close is taken back, a held bead keeps its
        # assignee but loses its lease. `--until` writes the snooze's wake date (real bd parses words
        # like "+1h" into a time; the fake keeps what it is given), `--reason` appends a note.
        until = reason = ""
        rest = list(rest)
        while rest:
            name, eq, value = rest.pop(0).partition("=")
            if name in ("--until", "--reason") and (eq or rest):
                if name == "--until":
                    until = value if eq else rest.pop(0)
                else:
                    reason = value if eq else rest.pop(0)
            else:
                raise ValueError(f"FakeBd does not know defer with {rest!r}")
        b["status"] = "deferred"
        for field in ("closed_at", "lease_expires_at", "heartbeat_at"):
            b.pop(field, None)
        if until:
            b["defer_until"] = until
        if reason:
            self._note(b, [reason])
        else:
            self._touch(b)
        return 0

    def _undefer(self, b: dict, rest: list[str]) -> int:
        if rest:
            raise ValueError(f"FakeBd does not know undefer with {rest!r}")
        # bd answers 0 on a bead that is not deferred and changes nothing; a deferred one opens again.
        if b["status"] == "deferred":
            b["status"] = "open"
            b.pop("defer_until", None)
            self._touch(b)
        return 0

    def _old(self, age: timedelta) -> list[str]:
        cut = self.now - age
        return [b["id"] for b in self.beads.values() if b["status"] == "closed" and datetime.fromisoformat(b["closed_at"]) <= cut]

    def _prune(self, older_than: str) -> int:
        days = re.fullmatch(r"(\d+)d", older_than)
        if not days or int(days[1]) <= 0:
            return 1
        for bead in self._old(timedelta(days=int(days[1]))):
            del self.beads[bead]
        return 0

    def _export_to(self, path: Path) -> int:
        path = self.root / path
        if not path.parent.is_dir():
            return 1  # bd writes into a directory that is there, and makes none
        path.write_text(self.export())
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
