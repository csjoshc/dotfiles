"""FakeBd: the beads tracker in memory, for tests that walk a task through its life in-process.

It answers the `bd` calls the board reads with (`export`, `ready --json`, the preview of a prune) and
the ones the board hands over to move a task on (`update --claim`, `note`, `unclaim`, `close`, `reopen`,
`reclaim --id`, `update --status open --assignee "" --force`, `defer`, `undefer`, `export -o`, `prune`),
the board's New task (`create --title <t> --description <d> --silent`, with `--metadata <json>` and
`--parent <id>` or not, printing the new id; a parent it does not hold is refused, as bd refuses it), the board's Start and its undo (`update --status <s> --if-status <s>`, exit 13 on another status), each
close's reason as bd exports it (`close_reason`, dropped by whatever takes the close back),
and the metadata a task's run is kept in: `update --set-metadata k=v` and `--unset-metadata k`, each
repeatable in one call, with each bead's `metadata` exported as bd exports it.
`history <id> --json` answers the bead's snapshots newest first, one per call that moved it (the
create's one included), each Issue holding only the fields `bd history` keeps (`_HISTORY_KEYS`);
`null` for a bead the tracker does not hold.
A call it does not know raises, so a board that starts offering a new command fails its tests until
the fake and its recording learn it.

A claim takes bd's lease: `lease_expires_at` a TTL out and `heartbeat_at` stamped, renewed by claiming
again, so `pass_time` expires it the way a dead worker's does. `reclaim` is the reaper: it releases an
in-progress bead whose lease has been dead for bd's grace, whoever holds it, and answers 0 having
changed nothing while the lease is live or just dead, and for a bead that carries none.
`update --status in_progress` puts a bead in progress by hand: it takes no lease, so the reaper never
takes it back, and `update --status open --assignee "" --force` is the call that does.

Contract: tests/av/fixtures/recorded-bd-trace.json, the real bd's answers to SCRIPT below
(bd_contract_test.py holds this fake to that file, and the file to the installed bd).
`prune` by age is not in the recording, since a real bead cannot be aged in a test: it follows
`bd prune --help` (closed beads older than the duration are deleted; the duration must be positive).
The reclaim that releases is not either, since a real lease cannot be expired in a test: it follows
`bd reclaim --help` (a lease dead for --older-than, 10 minutes unless told, goes back to open with no
assignee) and a timed run of bd 1.3.4 on 2026-11-17. The `reclaim --id` calls the script does record
are the no-ops: a live lease, a bead no one holds, and one in progress with no lease. The preview's
answer is bd 1.3.4's: `prune_count` when a prune would take some, `pruned_count` of 0 when none.
`defer` and `undefer` are in the recording too: bd 1.3.4 defers any bead, even a closed one (taking
its close back) or a held one (the lease is gone, the assignee stays), and answers 0 to `undefer`
on a bead that is not deferred - the only refusal in the pair is `update --claim` on a deferred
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

from avlib import tracker

LIVE = ("open", "in_progress", "deferred")
LEASE = timedelta(minutes=5)  # bd's claim TTL, as 1.3.4 writes it; `pass_time` expires it
GRACE = timedelta(minutes=10)  # how long bd's reaper lets a dead lease be: `bd reclaim`'s --older-than
# What bd exits with when `update --if-status` finds another status: it writes nothing.
MISMATCH = 13
# The release of a bead in progress that carries no lease, after the bead: the board hands it over.
RELEASE = ("--status", "open", "--assignee", "", "--force")
# The fields an edit writes, as the write service's `bd update` flags them.
_FIELDS = ("--title", "--description", "--priority", "--parent", "--spec-id", "--external-ref")

# The tracker the script runs on: (name, type, parent), then (later, earlier) for "later waits on earlier".
SCAFFOLD = [("epic", "epic", None), ("a", "task", "epic"), ("b", "task", "epic")]
BLOCKS = [("b", "a")]
# Every call the board hands over, on beads in each state that matters, refusals included.
SCRIPT = [
    ("update", "a", "--status", "in_progress"),  # in progress by hand: no one is named on it, and it takes no lease
    ("reclaim", "--id", "a"),  # no lease: nothing for the reaper to take
    ("unclaim", "a"),  # no one is named on it: bd has no claim to release
    ("update", "a", "--claim"),  # nor does bd take a claim on a bead already in progress
    ("update", "a", *RELEASE),  # the release of a bead with no lease
    ("update", "a", *RELEASE),  # open already: nothing to set back
    ("update", "a", "--status", "in_progress", "--assignee", "someone"),  # by hand again, with a name on it
    ("update", "a", "--claim"),  # bd refuses a claim on a bead another is named on
    ("update", "a", *RELEASE),  # the release takes it from whoever is named
    ("update", "a", "--claim"),
    ("reclaim", "--id", "a"),  # the claim's lease is live: nothing to reclaim
    ("update", "a", "--status", "in_progress"),  # held already: by hand changes nothing of the claim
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
    ("history", "a", "--json"),  # its snapshots: the statuses it has held, newest first
    ("undefer", "a"),  # closed, not deferred: bd says so and changes nothing
    ("defer", "a"),  # even a closed bead defers: the close is taken back
    ("close", "a", "--reason", "done"),  # a deferred bead can still be closed
    ("close", "b", "--reason", "done"),  # held, and nothing in its way now
    ("history", "b", "--json"),
    ("close", "epic", "--reason", "all children closed"),
    ("reopen", "epic"),
    ("update", "a", "--status", "in_progress"),  # by hand on a closed bead: its close is taken back
    ("defer", "a"),
    ("update", "a", "--status", "in_progress"),  # and on one set aside
    ("update", "a", *RELEASE),
    ("prune", "--older-than", "90d", "--force"),  # nothing that old
    ("prune", "--older-than", "0d", "--force"),  # not a duration bd takes
    ("prune", "--older-than", "90d", "--dry-run", "--json"),  # the preview: nothing is deleted
    ("export", "-o", "@nowhere/tracker.jsonl"),  # bd makes no directory for the file
    ("export", "-o", "@tracker.jsonl"),
    ("update", "a", "--set-metadata", "todo_touched=2026-11-18T10:00:00Z"),  # /todo's touch, a closed bead included
    ("update", "a", "--set-metadata", "av_branch=task/a", "--set-metadata", "av_base=main"),  # merged per key: todo_touched stays
    ("update", "a", "--set-metadata", "av_base=main"),  # the same value again: nothing changes
    ("update", "a", "--set-metadata", "av_session=7", "--set-metadata", "av_harness=true"),  # bd types a number, true, false or null
    ("update", "a", "--set-metadata", "av_worktree=/r/.worktrees/a=b", "--set-metadata", "av_worktree=01"),  # the last wins; 01 stays text
    ("update", "a", "--unset-metadata", "av_session", "--set-metadata", "av_session=8"),  # an unset applies after every set
    ("update", "a", "--unset-metadata", "av_session"),  # gone already: bd answers 0
    ("update", "a", "--set-metadata", "av_base"),  # no `=`: refused
    ("update", "a", "--set-metadata", "ok=1", "--set-metadata", "bad key=2"),  # one bad key refuses the whole call
    ("update", "a", "--unset-metadata", "bad key"),
    ("update", "b", "--set-metadata", "av_branch="),  # an empty value is kept
    ("update", "b", "--unset-metadata", "av_branch"),  # the last key gone: bd exports no metadata
    ("update", "a", "--status", "in_progress", "--if-status", "open"),  # a Start from the board: open, so it takes
    ("update", "a", "--status", "in_progress", "--if-status", "open"),  # a second Start: bd exits 13 and writes nothing
    ("update", "a", "--status", "open", "--if-status", "in_progress"),  # a start that made no worktree sets it back
    ("update", "a", "--status", "open", "--if-status", "in_progress"),  # not in progress now: 13 again
    ("update", "b", "--status", "in_progress", "--if-status", "open"),  # closed is not open: 13, and it stays closed
    ("close", "a", "--reason", "Cancelled from the board"),  # the board's Cancel: bd keeps the reason
    ("reopen", "a"),  # and drops it with the close
    ("history", "a", "--json"),
    ("history", "nobody", "--json"),  # a bead the tracker does not hold: bd prints null
    ("create", "--title", "-rf", "--description", "two words", "--silent"),  # New task: a title like a flag is only the value
    ("create", "--title", "--help", "--description", "", "--silent"),  # no details: bd exports no description
    ("create", "--title", "--status=closed", "--description", "d", "--silent"),  # an option in a title sets nothing
    ("create", "--title", "chosen", "--description", "d", "--silent", "--metadata", '{"av_harness": "omp"}'),  # a harness chosen
    ("create", "--title", "under", "--description", "d", "--silent", "--parent", "epic"),  # made in an epic's lane: its child
    ("create", "--title", "orphan", "--description", "d", "--silent", "--parent", "t-999"),  # a parent bd does not hold: refused
]
# What bd takes as a metadata key; it refuses any other.
META_KEY = re.compile(r"[a-zA-Z_][a-zA-Z0-9_./]*")


def _typed(value: str) -> object:
    """A metadata value as bd keeps it: one JSON reads as a number, true, false or null is kept as
    that, any other as the text it was given."""
    try:
        read = json.loads(value)
    except ValueError:
        return value
    return read if read is None or isinstance(read, bool | int | float) else value


# What a trace names a bead the script created, before its title.
MADE = "made "
# The read that asks how many beads a prune would take (sweep.PREVIEW).
PREVIEW = ("prune", "--older-than", "90d", "--dry-run", "--json")

# The fields of a bead that `bd history` shows in each snapshot's Issue: fewer than an export holds
# (metadata, dependencies and external refs are not in it).
_HISTORY_KEYS = (
    "id",
    "title",
    "description",
    "notes",
    "status",
    "priority",
    "issue_type",
    "assignee",
    "closed_at",
    "close_reason",
    "created_at",
    "updated_at",
)


_READS = {("export",), ("ready", "--json"), PREVIEW, ("where", "--json")}


def is_read(argv: list[str]) -> bool:
    """Whether a bd call is one of the reads the board makes (`FakeBd.answer`), not a call that moves a bead."""
    rest = tuple(argv[1:])
    return rest in _READS or (len(rest) == 3 and rest[::2] == ("history", "--json"))


def is_record(argv: list[str]) -> bool:
    """Whether a bd call writes a task's run record (avlib.runs): an update of its metadata."""
    return argv[1:2] == ["update"] and ("--set-metadata" in argv or "--unset-metadata" in argv)


def answer_reads(monkeypatch, read) -> None:
    """Replace avlib.tracker.run, the one binding every bd call goes through, so that the board's reads
    (`is_read`) are answered by `read(project, *args) -> str | None`, None being a refusal; any other call
    goes on to whatever answered it before."""
    before = tracker.run

    def run(project: Path, argv: list[str]) -> tuple[int, str]:
        if not is_read(argv):
            return before(project, argv)
        out = read(project, *argv[1:])
        return (1, "") if out is None else (0, out)

    monkeypatch.setattr(tracker, "run", run)


def answer_writes(monkeypatch, write) -> None:
    """Replace avlib.tracker.run so that every bd call but the board's reads is answered by
    `write(project, argv) -> (status, printed)`; a read goes on to whatever answered it before."""
    before = tracker.run
    monkeypatch.setattr(tracker, "run", lambda project, argv: before(project, argv) if is_read(argv) else write(project, argv))


def summary(beads: list[dict], ready: list[dict], called: dict[str, str]) -> dict:
    """What a trace keeps of the tracker after a call: each bead's status, whether someone holds it, and
    whether it has a start and a close time; which beads bd calls ready; the metadata of each bead that
    exports one; the close reason of each that exports one; and of each bead the script created, its
    description (None when bd exports none), type, priority and parent (None when it has none). Ids become the script's names, and a
    bead the script created is named by its title (`made <title>`)."""
    titles = {b["id"]: f"{MADE}{b['title']}" for b in beads if b["id"] not in called}
    name = {**titles, **called}.__getitem__
    beads = sorted(beads, key=lambda b: name(b["id"]))
    return {
        "beads": {name(b["id"]): [b["status"], bool(b.get("assignee")), bool(b.get("started_at")), bool(b.get("closed_at"))] for b in beads},
        "ready": sorted(name(r["id"]) for r in ready),
        "metadata": {name(b["id"]): b["metadata"] for b in beads if "metadata" in b},
        "reasons": {name(b["id"]): b["close_reason"] for b in beads if b.get("close_reason")},
        "made": {titles[b["id"]]: [b.get("description"), b["issue_type"], b["priority"], _named(FakeBd._parent(b), name)]
                 for b in beads if b["id"] in titles},
    }


def _named(bead: str | None, name) -> str | None:
    return None if bead is None else name(bead)


class FakeBd:
    def __init__(self, now: datetime, prefix: str = "t", root: Path | None = None) -> None:
        self.now, self.prefix = now, prefix
        self.root = root or Path()  # the project bd runs in: a path it is given is said from there
        self.beads: dict[str, dict] = {}
        self.printed = ""  # what the last call printed: a create with --silent prints the new bead's id
        self._snaps: dict[str, list[dict]] = {}  # each bead's history snapshots, oldest first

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
        self._snaps[bead] = [self._snap(bead)]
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
        """The reads the board makes, by their arguments after "bd"."""
        if len(args) == 3 and args[::2] == ("history", "--json"):
            return self._history(args[1])
        reads = {("export",): self.export, ("ready", "--json"): self.ready, PREVIEW: self.preview, ("where", "--json"): self.where}
        return reads[args]()

    def call(self, project: object, argv: list[str]) -> tuple[int, str]:
        """In the place of avlib.tracker.run: the board's reads answered, every other call made."""
        if is_read(argv):
            out = self.answer(project, *argv[1:])
            return (1, "") if out is None else (0, out)
        return self.run(argv), self.printed

    # What the board hands over. 0 when bd does it (or has nothing to do), 1 when bd refuses.

    def run(self, command: str | list[str]) -> int:
        argv = shlex.split(command) if isinstance(command, str) else list(command)
        if argv[:1] != ["bd"] or len(argv) < 2:
            raise ValueError(f"not a bd call: {command!r}")
        self.printed = ""
        if argv[1] == "create":
            return self._create(argv[2:])
        if argv[1] == "history" and len(argv) == 4 and argv[3] == "--json":
            self.printed = self._history(argv[2])
            return 0
        status = self._move(argv[1], argv[2:], command)
        # Every call that changes a bead is a commit of its tracker: one more snapshot in its
        # history. A call that left it as it was writes no commit, so adds no snapshot.
        bead = argv[3] if argv[1:3] == ["reclaim", "--id"] else argv[2]
        if status == 0 and bead in self.beads:
            snaps, snap = self._snaps.setdefault(bead, []), self._snap(bead)
            if not snaps or snaps[-1] != snap:
                snaps.append(snap)
        return status

    def _move(self, verb: str, rest: list[str], command: str | list[str]) -> int:
        """A call that moves a bead on, or prunes or exports the tracker."""
        call = {
            "note": self._note,
            "unclaim": self._unclaim,
            "close": self._close,
            "reopen": self._reopen,
            "defer": self._defer,
            "undefer": self._undefer,
        }.get(verb)
        written = self._write(verb, rest)
        if written is not None:
            return written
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

    def _create(self, rest: list[str]) -> int:
        """`bd create --title <t> --description <d> --silent`, with `--metadata <json>` and `--parent <id>` or not,
        in any order: each option takes the word after it as its value, whatever it starts with, so a title of
        `-rf` is a title. An empty description is exported as none, as bd exports it. Prints the new bead's id,
        or bd's error for a parent it does not hold, creating nothing."""
        given: dict[str, str] = {}
        rest = list(rest)
        while rest:
            flag = rest.pop(0)
            if flag == "--silent":
                given[flag] = ""
            elif flag in ("--title", "--description", "--metadata", "--parent") and rest and flag not in given:
                given[flag] = rest.pop(0)
            else:
                raise ValueError(f"FakeBd does not know create with {flag!r}")
        if "--silent" not in given or "--title" not in given:
            raise ValueError(f"FakeBd does not know create with {sorted(given)}")
        fields: dict = {"description": given["--description"]} if given.get("--description") else {}
        if "--metadata" in given:
            fields["metadata"] = json.loads(given["--metadata"])
        parent = given.get("--parent")
        if parent is not None and parent not in self.beads:
            self.printed = f"Error: parent issue {parent} not found\n"  # bd 1.3.4, on stderr
            return 1
        bead = self.create(given["--title"], parent=parent, **fields)
        self.printed = f"{bead}\n"
        return 0

    def _claim(self, bead: str) -> int:
        b = self.beads[bead]
        if b["status"] not in ("open", "in_progress"):
            return 1  # bd refuses to claim a closed or deferred issue
        if b["status"] == "in_progress" and b.get("assignee") != "tester":
            return 1  # nor one in progress that it does not hold: by hand, or with another named on it
        if b["status"] == "open":
            b.update(status="in_progress", assignee="tester", started_at=self.now.isoformat())
            self._touch(b)
        # bd's claim carries a lease, renewed by claiming again: this is what goes stale.
        b["lease_expires_at"] = (self.now + LEASE).isoformat()
        b["heartbeat_at"] = self.now.isoformat()
        return 0

    def _status(self, b: dict, rest: list[str]) -> int:
        """`bd update --status`, in the two forms the board's world has. `in_progress` puts a bead in
        progress by hand, from any state: it takes no lease and leaves a claim that is there as it is;
        with `--assignee` it names someone, which drops the lease of a claim it takes over.
        `open --assignee "" --force` (RELEASE) sets a bead in progress back, whoever is named on it."""
        if ("--status", *rest) == RELEASE:
            return self._release(b)
        if rest[1:2] == ["--if-status"] and len(rest) == 3:
            return self._if_status(b, rest[0], rest[2])
        named = rest[2:] if rest[1:2] == ["--assignee"] else []
        if rest[:1] != ["in_progress"] or len(rest) != 1 + 2 * len(named):
            raise ValueError(f"FakeBd does not know update --status with {rest!r}")
        if b["status"] == "in_progress" and not named:
            return 0
        b.update(status="in_progress", started_at=b.get("started_at") or self.now.isoformat())
        for field in ("closed_at", "close_reason", "defer_until"):
            b.pop(field, None)
        if named:
            b["assignee"] = named[0]
            b.pop("lease_expires_at", None)
            b.pop("heartbeat_at", None)
        self._touch(b)
        return 0

    def _if_status(self, b: dict, status: str, expected: str) -> int:
        """`bd update --status <status> --if-status <expected>`, the board's Start and its undo: bd writes
        nothing and exits MISMATCH unless the bead has `expected` now. In progress this way takes no lease
        and names no one; back to open it keeps the start time, as the recording shows."""
        if status not in ("open", "in_progress") or expected not in ("open", "in_progress"):
            raise ValueError(f"FakeBd does not know update --status {status} --if-status {expected}")
        if b["status"] != expected:
            return MISMATCH
        if status != expected:
            b["status"] = status
            if status == "in_progress":
                b["started_at"] = b.get("started_at") or self.now.isoformat()
            self._touch(b)
        return 0

    def _release(self, b: dict) -> int:
        if b["status"] not in ("open", "in_progress"):
            raise ValueError(f"FakeBd does not know the release of a {b['status']} bead")
        if b["status"] == "in_progress" or b.get("assignee"):
            b["status"] = "open"
            for field in ("assignee", "lease_expires_at", "heartbeat_at"):
                b.pop(field, None)
            self._touch(b)
        return 0

    def _reclaim(self, b: dict) -> int:
        expires = b.get("lease_expires_at")
        if b["status"] == "in_progress" and expires and datetime.fromisoformat(expires) + GRACE <= self.now:
            b["status"] = "open"
            for field in ("assignee", "started_at", "lease_expires_at", "heartbeat_at"):
                b.pop(field, None)
            self._touch(b)
        return 0

    def _metadata(self, b: dict, rest: list[str]) -> int:
        """`bd update --set-metadata k=v` and `--unset-metadata k`, each repeatable and mixed in one
        call, on a bead in any state. Every key is checked before anything is written, and one bad key
        or a set with no `=` refuses the whole call. Sets go in order, the last of a key winning, and
        every unset after them. A value is typed as bd types it (`_typed`). The update time moves only
        when the metadata changed, and a bead whose metadata is empty exports none."""
        sets: list[tuple[str, str]] = []
        unsets: list[str] = []
        while rest:
            flag, word = rest[0], rest[1] if len(rest) > 1 else None
            if flag not in ("--set-metadata", "--unset-metadata") or word is None:
                raise ValueError(f"FakeBd does not know update with {rest!r}")
            rest = rest[2:]
            if flag == "--unset-metadata":
                unsets.append(word)
                continue
            key, eq, value = word.partition("=")
            if not eq:
                return 1
            sets.append((key, value))
        if any(not META_KEY.fullmatch(key) for key in [k for k, _ in sets] + unsets):
            return 1
        meta = dict(b.get("metadata", {}))
        before = dict(meta)
        meta.update((key, _typed(value)) for key, value in sets)
        for key in unsets:
            meta.pop(key, None)
        if meta != before:
            if meta:
                b["metadata"] = meta
            else:
                b.pop("metadata", None)
            self._touch(b)
        return 0

    def _write(self, verb: str, rest: list[str]) -> int | None:
        """The update and dep calls of a bead, or None when this is another verb."""
        if verb == "update":
            return self._update(rest)
        if verb == "dep":
            return self._dep_call(rest)
        return None

    def _update(self, rest: list[str]) -> int | None:
        """`bd update <bead> ...`: a claim, metadata, a status or the fields of an edit, or None for a
        bead it does not hold (bd's refusal) and for flags none of these read."""
        if not rest:
            return None
        bead = rest[0]
        if bead not in self.beads:
            self.printed = f"Error: issue {bead} not found\n"  # bd's refusal, on stderr
            return 1
        b = self.beads[bead]
        if rest[1:] == ["--claim"]:
            return self._claim(bead)
        if rest[1:2] in (["--set-metadata"], ["--unset-metadata"]):
            return self._metadata(b, rest[1:])
        if rest[1:2] == ["--status"]:
            return self._status(b, rest[2:])
        if any(flag in rest[1:] for flag in (*_FIELDS, "--set-metadata", "--unset-metadata")):
            return self._fields(b, rest[1:])
        return None

    def _dep_call(self, rest: list[str]) -> int | None:
        """`bd dep add|remove <bead> <other>`: the dependency change, or a refusal for a bead or other
        the tracker does not hold. None for another dep call."""
        if len(rest) != 3:
            return None
        action, bead, other = rest
        if action not in ("add", "remove"):
            return None
        if bead not in self.beads or other not in self.beads:
            missing = bead if bead not in self.beads else other
            self.printed = f"Error: issue {missing} not found\n"
            return 1
        return self._dep(action, bead, other)

    def _fields(self, b: dict, rest: list[str]) -> int:
        """`bd update` of a bead's own fields, the write service's edit: each flag takes the next word,
        and `--parent` moves the bead under that epic ("" takes it out). A parent the tracker does not
        hold is refused, as bd refuses it, and nothing is written."""
        given, metadata = self._parse_fields(rest)
        parent = given.get("--parent")
        if parent and parent not in self.beads:
            self.printed = f"Error: parent issue {parent} not found\n"
            return 1
        self._apply_fields(b, given, parent)
        if metadata and self._metadata(b, metadata):
            return 1
        self._touch(b)
        return 0

    @staticmethod
    def _parse_fields(rest: list[str]) -> tuple[dict[str, str], list[str]]:
        """The flags of an edit as (fields, metadata tokens): each takes the word after it."""
        given: dict[str, str] = {}
        metadata: list[str] = []
        rest = list(rest)
        while rest:
            flag = rest.pop(0)
            if flag in ("--set-metadata", "--unset-metadata") and rest:
                metadata += [flag, rest.pop(0)]
            elif flag in _FIELDS and rest and flag not in given:
                given[flag] = rest.pop(0)
            else:
                raise ValueError(f"FakeBd does not know update with {flag!r}")
        return given, metadata

    def _apply_fields(self, b: dict, given: dict[str, str], parent: str | None) -> None:
        """Write the fields an edit named, moving the bead's parent when one is given."""
        if "--title" in given:
            b["title"] = given["--title"]
        if "--description" in given:
            if given["--description"]:
                b["description"] = given["--description"]
            else:
                b.pop("description", None)
        if "--priority" in given:
            b["priority"] = int(given["--priority"])
        if "--spec-id" in given:
            b["spec_id"] = given["--spec-id"]
        if "--external-ref" in given:
            b["external_ref"] = given["--external-ref"]
        if "--parent" in given:
            b["dependencies"] = [d for d in b["dependencies"] if d["type"] != "parent-child"]
            if parent:
                self._depend(b["id"], parent, "parent-child")

    def _dep(self, action: str, bead: str, other: str) -> int:
        """`bd dep add <bead> <other>` (bead waits on other) or `remove`. A cycle is refused with bd's
        own kind of sentence, and nothing is written."""
        if action == "remove":
            b = self.beads[bead]
            b["dependencies"] = [d for d in b["dependencies"] if not (d["type"] == "blocks" and d["depends_on_id"] == other)]
            self._touch(b)
            return 0
        seen, stack = set(), [other]
        while stack:
            at = stack.pop()
            if at == bead:
                self.printed = f"Error: dependency cycle: {bead} cannot wait on {other}\n"
                return 1
            if at in seen or at not in self.beads:
                continue
            seen.add(at)
            stack += [d["depends_on_id"] for d in self.beads[at]["dependencies"] if d["type"] == "blocks"]
        self._depend(bead, other, "blocks")
        self._touch(self.beads[bead])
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
        if b["status"] != "in_progress" or not b.get("assignee"):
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
            # bd keeps the reason, and calls a close with none "Closed".
            b.update(status="closed", closed_at=self.now.isoformat(), close_reason=rest[1] or "Closed")
            self._touch(b)
        return 0

    def _reopen(self, b: dict, rest: list[str]) -> int:
        if rest:
            raise ValueError(f"FakeBd does not know reopen with {rest!r}")
        if b["status"] == "closed":
            b["status"] = "open"
            b.pop("closed_at", None)
            b.pop("close_reason", None)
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
        for field in ("closed_at", "close_reason", "lease_expires_at", "heartbeat_at"):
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

    def _snap(self, bead: str) -> dict:
        """The bead's fields `bd history` keeps in a snapshot's Issue, as it is now."""
        return {k: v for k, v in self.beads[bead].items() if k in _HISTORY_KEYS}

    def _history(self, bead: str) -> str:
        """What `bd history <id> --json` answers: the bead's snapshots newest first, or `null` for a
        bead the tracker does not hold."""
        snaps = self._snaps.get(bead)
        if snaps is None:
            return "null\n"
        return (
            json.dumps(
                [
                    {"CommitHash": "", "Committer": "", "CommitDate": self.now.isoformat(), "Issue": dict(snap)}
                    for snap in reversed(snaps)
                ],
                indent=1,
            )
            + "\n"
        )

    def _depend(self, bead: str, on: str, kind: str) -> None:
        self.beads[bead]["dependencies"].append({"issue_id": bead, "depends_on_id": on, "type": kind})

    @staticmethod
    def _parent(b: dict) -> str | None:
        # bd exports no dependencies key for a bead that has none
        return next((d["depends_on_id"] for d in b.get("dependencies") or [] if d["type"] == "parent-child"), None)

    def _waits_on(self, b: dict) -> list[str]:
        on = (d["depends_on_id"] for d in b["dependencies"] if d["type"] == "blocks")
        return [o for o in on if o in self.beads and self.beads[o]["status"] in LIVE]
