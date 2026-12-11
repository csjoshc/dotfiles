#!/usr/bin/env python3
"""Pre-push gate: a pushed branch needs proof that the tests its change can reach passed on its content.

A commit passes when no test-impact unit is stale for it: every unit has a passing run whose inputs are the
files of that commit (lib/tools/impact.py). There is no second way in. A whole-tree log does not
stand in for a unit, so the scoped run and this gate read the same records and cannot disagree;
`tests/run.sh --fast` runs exactly the units below and nothing else.

pre-commit runs this at the pre-push stage. It reads git's ref list itself and hands the hook only the
first pushed ref, as PRE_COMMIT_* variables; run as a plain git pre-push hook, it reads every ref on stdin.
It never runs a unit itself: when units are stale it starts the queued `impact run` for this tree, waits a
bounded REPAIR_WAIT, and passes the push when the records land; past that it names the running log to retry
against. A checkout holding content other than the pushed commit cannot be repaired that way, and keeps the
old refusal with the command. One writer per (repository, branch) at a time: the judgment runs under a
host-wide flock in the user state dir, and a concurrent push of the same branch is refused at once naming
its holder. Different branches and repositories never contend, and the kernel releases the lock when a
holder dies, so there is no stale lock to clear.

The common ancestor with origin/main determines which paths the feature changed. A change under the extra
gate's source also needs a log of its smoke tests, whose source and command impact.extra_gate selects from
the origin/main tree. Those are e2e browser journeys, which no unit runs and the scoped fast run therefore never covers. Its logs
are longrun.sh logs in this checkout's .agent-local/logs; one that fails still counts when every failure it
shows is listed in the pushed tree's lib/tools/known-failures.toml by an entry whose review_by is not past, and it
shows as many as pytest counted. When the fetch fails, the local origin/main stands in with a warning. The
passing evidence always applies to the pushed commit.

The pushed tree's hub budget is judged the same way over newest records
for the pushed tree: a file over its cap entry, over its classified entry, or over the reader
limit with no entry refuses, and a directory listing over its `dirs` entry refuses likewise.
The managed merge shares this one hub evaluation over its candidate.
"""

import fcntl
import fnmatch
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from datetime import date, timedelta
from pathlib import Path
from typing import Any, NamedTuple, TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parent))
import impact

ZERO = "0" * 40
# The merge gate and branch protection own these.
OPEN = ("refs/heads/main", "refs/heads/master")
RUN_IMPACT = f"{impact.LONGRUN} start impact --serial {impact.CATCHUP_SERIAL} -- python3 -B lib/tools/impact.py run"
# The extra gate is the one surface only these smoke tests drive; a change to its source needs their log.
# Its source and command are impact.extra_gate's: the base (origin/main) tree's [extra_gates] keys.
EXTRA_GATE_RUN = f"{impact.LONGRUN} start board-ui -- "
# An offline fetch can stall on DNS; past this the local origin/main stands in.
FETCH_TIMEOUT = 30
# How long a push waits for the queued run it started, before it asks for a retry instead. The median merge
# reruns 23 units, seconds rather than minutes; a machine that has lagged main for days needs the retry.
REPAIR_WAIT = 300
ALLOWLIST = "lib/tools/known-failures.toml"
# Found in the pushed tree by name: one budget file per folder at the root or in a direct
# subdirectory, each naming only its own folder's files and listings, except tests/, which
# also carries the av/ and harness/ entries and listings (see hub_budget_at).
HUB_BUDGET = "hub-budget.toml"
HUB_KEYS = {"path", "kind", "readers", "reason", "plan"}
HUB_KINDS = ("cap", "classified")
# The stored count of a classified entry, which sync drops: two branches adding a reader
# would otherwise edit this one token and conflict.
HUB_READERS = re.compile(r"\breaders\s*=\s*\d+\s*,?\s*")
# A classified reason's old count notes ("; recounted 2026-12-07 ...") describe a number the
# file no longer stores; sync drops them with the count.
HUB_REASON_TAIL = re.compile(r"; recounted \d{4}-\d{2}-\d{2}[^;\"]*")
# An unlisted file past this many readers needs an entry saying why, or a narrower read.
HUB_LIMIT = 50
# Lockfiles and build outputs many units read as data, but nothing imports: they are not
# interfaces. Exact names and the ignored build folders, so a source file that merely looks
# generated (a `lock.py`, a `dist` module) is still a hub.
HUB_EXCLUDED_NAMES = frozenset({
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "Cargo.lock", "go.sum", "composer.lock", "Gemfile.lock",
})
HUB_EXCLUDED_DIRS = ("av/web/dist/", "av/web/node_modules/", "__pycache__/", ".venv/")
# The pinned-basis flag is host environment, read only at the push-gate and managed-merge
# entry points: a candidate tree's config must never choose how its own evidence is judged.
PINNED_ENV = "TEST_IMPACT_PINNED_BASIS"
PINNED_MODES = ("off", "shadow", "on")


def excluded_hub(path: str) -> bool:
    """Whether a path is a lockfile or built asset, which hub accounting ignores."""
    return (path.rsplit("/", 1)[-1] in HUB_EXCLUDED_NAMES
            or any(path.startswith(folder) or f"/{folder}" in path for folder in HUB_EXCLUDED_DIRS))
KINDS = ("test", "missing_prereq")
KEYS = {"kind", "match", "why", "follow_up", "review_by"}
TEXT = ("match", "why", "follow_up")
# The furthest review date an entry may carry, so each one is looked at again within a month.
HORIZON = timedelta(days=30)
# A test match names a test file (a directory with no wildcard, then a file name that starts with a letter of its
# own, up to `.py::`) or a module (up to its first dot), so no entry excuses a directory: not `wsl/*`.
NAMED = re.compile(r"(?:[^*?\[]*/)?[^*?\[/][^/]*\.py::|[^*?\[/.]+\.")
# A missing_prereq match is one pushed unit's exact name: alphanumerics and `_./-` only, so no
# wildcard excuses a unit nobody listed, and no trailing folder slash names a directory of units.
EXACT_UNIT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]*")
RUNNING, DIED = "running", "died"

SUITE = re.compile(r"^(pass|fail|skip) ([a-z0-9_]+)\b")
STRICT_SKIP = re.compile(r"^strict: ([a-z0-9_]+) skipped")
MISSING = re.compile(r"^skip ([a-z0-9_]+): (missing: .+?)(?: \d+s)?$")
LONGRUN = re.compile(r"^longrun: \S+ in (.+?): (.*)$")
PYTEST = re.compile(r"^(?:FAILED|ERROR|SUBFAILED\([^)]*\)) (\S+::\S+)")
UNITTEST = re.compile(r"^(?:FAIL|ERROR): \S+ \(([^)]+)\)")
# pytest's last line (`2 failed, 9 passed, 1 error in 4.2s`); a suite naming fewer ids than it counts
# cut its output short, and the ids it dropped could be anything.
STATS = re.compile(r"^=*\s*((?:\d+ \w+(?: \w+)*(?:, )?)+) in \d+\.\d+s")
# A run whose summary shows no passed test (all skipped, e.g. its prerequisite was missing) ran nothing.
PASSED = re.compile(r"\b\d+ passed\b")
SKIPPED = re.compile(r"\b[1-9]\d* skipped\b")
COUNTED = re.compile(r"(\d+) (?:failed|errors?)\b")
# unittest's last line (`FAILED (failures=2, errors=1)`), counted the same way.
UNITTEST_STATS = re.compile(r"^FAILED \((.+)\)$")
UNITTEST_COUNTED = re.compile(r"(?:failures|errors)=(\d+)")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                          env=impact.cleaned_env()).stdout.strip()


def pushed(env: dict[str, str], stdin: str, cwd: Path = Path()) -> list[tuple[str, str]]:
    """(remote ref, local sha) of each pushed ref that needs a log."""
    if "PRE_COMMIT_REMOTE_BRANCH" in env:
        # A push that starts at a root commit gets no TO_REF from pre-commit.
        sha = env.get("PRE_COMMIT_TO_REF") or git(cwd, "rev-parse", env["PRE_COMMIT_LOCAL_BRANCH"])
        refs = [(env["PRE_COMMIT_REMOTE_BRANCH"], sha)]
    else:
        refs = [(parts[2], parts[1]) for line in stdin.splitlines() if len(parts := line.split()) == 4]
    return [(ref, sha) for ref, sha in refs
            if sha != ZERO and ref not in OPEN and not ref.startswith("refs/tags/")]


def writer_state_dir() -> Path:
    """Where host-wide push writer locks live; read per call, so a test's XDG_STATE_HOME holds."""
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "push-gate"


def branch_lock_key(repository: str, ref: str) -> str:
    return hashlib.blake2b(f"{repository}\0{ref}".encode(), digest_size=16).hexdigest()


def branch_lock_path(repository: str, ref: str) -> Path:
    return writer_state_dir() / f"{branch_lock_key(repository, ref)}.lock"


def repo_identity(root: Path) -> str:
    """The repository every checkout of it shares: its origin URL when it has one (so separate
    clones contend), else its common git dir (so a remote-less scratch repo still locks).
    Trailing slash and `.git` are spelling, not identity. Never raises: an unidentifiable
    checkout falls back to itself rather than refusing a push it cannot key."""
    try:
        remote = git(root, "remote", "get-url", "origin").rstrip("/")
    except (OSError, subprocess.CalledProcessError):
        remote = ""
    if remote:
        return remote[:-4] if remote.endswith(".git") else remote
    try:
        common = Path(git(root, "rev-parse", "--git-common-dir"))
    except (OSError, subprocess.CalledProcessError):
        return str(root.resolve())
    return str((common if common.is_absolute() else root / common).resolve())


class BranchWriterLock:
    """One (repository, branch) writer, host-wide, held only while the push gate judges.

    Reuses gate_lock's private open, non-blocking try and holder-label read. gate_lock's
    exec-and-wait loop and managed_merge's Lock both queue their waiter, which a hook must
    never do - a second writer here is refused at once instead. managed_merge's lock is the
    merge-submit serialization per repository and base, a different job, and stays untouched.
    The kernel drops the flock when its holder exits, so a dead holder leaves nothing stale."""

    def __init__(self, repository: str, ref: str, checkout: Path) -> None:
        self.path, self.ref = branch_lock_path(repository, ref), ref
        self.label = f"pid {os.getpid()} checkout {checkout} branch {ref}"
        self.fd = -1

    def acquire(self) -> str:
        """Take the lock and return ""; or take nothing and return the refusal naming the holder."""
        # Function-local: a module-level import would grow every test tree reaching this
        # module by gate_lock (import_closure counts module-scope imports only).
        import gate_lock

        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = gate_lock.open_private(str(self.path), "push-gate")
        if gate_lock.try_lock([self.fd]) is None:
            # The holder writes its label just after locking; gate_lock polls the same way.
            held = gate_lock.holders([self.fd])
            for _ in range(20):
                if held != "an unknown run":
                    break
                time.sleep(0.05)
                held = gate_lock.holders([self.fd])
            os.close(self.fd)
            self.fd = -1
            return (f"push-gate: {self.ref}: another push of this branch holds the writer lock "
                    f"(held by {held}); wait for that push to finish, then retry the push")
        os.ftruncate(self.fd, 0)
        os.pwrite(self.fd, self.label.encode(), 0)
        return ""

    def release(self) -> None:
        if self.fd < 0:
            return
        os.ftruncate(self.fd, 0)
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)
        self.fd = -1


def acquire_branch_locks(repository: str, refs: Sequence[str], checkout: Path) -> tuple[list[BranchWriterLock], str]:
    """Every distinct ref's writer lock, taken in ref order so two multi-ref pushes cannot
    deadlock each other; on contention, release what was taken and return the one refusal."""
    held: list[BranchWriterLock] = []
    for ref in sorted(set(refs)):
        lock = BranchWriterLock(repository, ref, checkout)
        if refusal := lock.acquire():
            for taken in held:
                taken.release()
            return [], refusal
        held.append(lock)
    return held, ""


def entries(text: str, today: date) -> list[dict[str, Any]]:
    """The allowlist: [[failure]] tables with exactly a kind (`test`, or `missing_prereq` for one unit's
    exact name), a match naming a file or module (or that exact unit name), a reason, a follow-up and a
    review_by date at most HORIZON after today, each match listed once. Anything else is refused, since a
    lax entry could excuse a failure nobody reviewed, and a second copy would outlive the fix that removes
    the first. A past review_by still loads: check() stops it excusing failures."""
    listed = tomllib.loads(text).get("failure", [])
    if not isinstance(listed, list) or not all(isinstance(entry, dict) for entry in listed):
        raise ValueError(f"{ALLOWLIST}: failures are [[failure]] tables, one per entry")
    for entry in listed:
        # tomllib gives a datetime, a date subclass, for a timestamp; review_by is a bare date.
        if (set(entry) != KEYS or entry["kind"] not in KINDS or type(entry["review_by"]) is not date
                or not all(isinstance(entry[key], str) and entry[key].strip() for key in TEXT)):
            absent = f" (missing {', '.join(sorted(KEYS - set(entry)))})" if KEYS - set(entry) else ""
            raise ValueError(f"{ALLOWLIST}: each entry has exactly kind ({' or '.join(KINDS)}), match, why, "
                             f"follow_up, none blank, and review_by, an unquoted YYYY-MM-DD date{absent}: {entry}")
        if entry["review_by"] > today + HORIZON:
            raise ValueError(f"{ALLOWLIST}: review_by is at most {HORIZON.days} days after today ({today}): "
                             f"{entry['match']!r} has {entry['review_by']}")
        if entry["kind"] == "missing_prereq":
            if not EXACT_UNIT.fullmatch(entry["match"]) or entry["match"].endswith("/"):
                raise ValueError(f"{ALLOWLIST}: missing_prereq match is an exact unit name with no "
                                 f"wildcard and no trailing '/': {entry['match']!r}")
        elif not NAMED.match(entry["match"]):
            raise ValueError(f"{ALLOWLIST}: match names a test file or module before any wildcard: {entry['match']!r}")
    matches = [entry["match"] for entry in listed]
    if twice := sorted({match for match in matches if matches.count(match) > 1}):
        raise ValueError(f"{ALLOWLIST}: match listed twice: {', '.join(map(repr, twice))}")
    return listed


def checked_hub_entry(entry: dict[str, Any], dirs: bool = False) -> None:
    """One hub entry, or a refusal naming it: path, kind and reason, plus a positive reader ceiling
    for a cap. A `dirs` entry's path is a listing: `folder/`, `./` for the root listing, or `:names`
    for the repo-wide name list. A classified entry may omit readers: its count is a measurement
    the gate derives from the newest records, so storing it only makes two branches edit one line."""
    named = entry.get("path", entry)
    if not {"path", "kind", "reason"} <= set(entry) or not set(entry) <= HUB_KEYS:
        absent = ", ".join(sorted({"path", "kind", "reason"} - set(entry))) or "none"
        extra = ", ".join(sorted(set(entry) - HUB_KEYS)) or "none"
        raise ValueError(f"{HUB_BUDGET}: hub entry {named!r} has path, kind and reason, and at most "
                         f"readers (missing {absent}; unknown {extra}): {entry}")
    if not isinstance(entry["path"], str) or not entry["path"].strip():
        raise ValueError(f"{HUB_BUDGET}: hub entry {named!r} needs a non-empty path: {entry}")
    if dirs and entry["path"] != impact.NAMES and not entry["path"].endswith("/"):
        raise ValueError(f"{HUB_BUDGET}: dir entry {named!r} names a listing (a folder path ending "
                         f"in '/', or {impact.NAMES!r}): {entry}")
    if entry["kind"] not in HUB_KINDS:
        raise ValueError(f"{HUB_BUDGET}: hub entry {named!r} kind is cap or classified: {entry}")
    if entry["kind"] == "cap" and "readers" not in entry:
        raise ValueError(f"{HUB_BUDGET}: cap entry {named!r} needs its readers ceiling: {entry}")
    if "readers" in entry and (type(entry["readers"]) is not int or entry["readers"] <= 0):
        raise ValueError(f"{HUB_BUDGET}: hub entry {named!r} readers is a positive count: {entry}")
    if not isinstance(entry["reason"], str) or not entry["reason"].strip():
        raise ValueError(f"{HUB_BUDGET}: hub entry {named!r} needs a non-empty reason: {entry}")
    if "plan" in entry and (not isinstance(entry["plan"], str) or not entry["plan"].strip()):
        raise ValueError(f"{HUB_BUDGET}: hub entry {named!r} plan is a non-empty split plan: {entry}")


def _hub_lists(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Both sections of one budget text: the `hub` file entries and the `dirs` listing entries.
    Blank text is no budget at all (a tree with no budget file); any other text must carry the
    hub key, the dirs key, or both, and no other key, so a misspelled key or an empty list can
    never drop every entry. A section present must be a non-empty list of checked entries, each
    path listed once in its section."""
    if not text.strip():
        return [], []
    try:
        parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ValueError(f"{HUB_BUDGET}: malformed hub budget: {error}") from error
    if not set(parsed) or not set(parsed) <= {"hub", "dirs"}:
        found = ", ".join(sorted(parsed)) or "nothing"
        raise ValueError(f"{HUB_BUDGET}: top level is a hub = [...] table, a dirs = [...] table, "
                         f"or both (found {found}); a misspelled or absent key would silently "
                         "drop every entry")
    sections: list[list[dict[str, Any]]] = []
    for key in ("hub", "dirs"):
        if key not in parsed:
            sections.append([])
            continue
        listed = parsed[key]
        if not isinstance(listed, list) or not listed or not all(isinstance(entry, dict) for entry in listed):
            raise ValueError(f"{HUB_BUDGET}: {key} entries are hub entries, one per entry")
        for entry in listed:
            checked_hub_entry(entry, dirs=key == "dirs")
        paths = [entry["path"] for entry in listed]
        if twice := sorted({path for path in paths if paths.count(path) > 1}):
            raise ValueError(f"{HUB_BUDGET}: {key} entry {twice[0]!r} is listed twice: "
                             f"{', '.join(map(repr, twice))}")
        sections.append(listed)
    return sections[0], sections[1]


def hub_entries(text: str) -> list[dict[str, Any]]:
    """A budget text's `hub` file entries; see `_hub_lists` for the refusals."""
    return _hub_lists(text)[0]


def dir_entries(text: str) -> list[dict[str, Any]]:
    """A budget text's `dirs` listing entries; see `_hub_lists` for the refusals."""
    return _hub_lists(text)[1]


def _cap_problem(path: str, readers: list[str], entry: dict[str, Any],
                 base: Mapping[str, Sequence[str]] | None, noun: str) -> str:
    """One cap refusal. With base counts the delta readers are named (readers now that the base
    did not have); without them only the excess count is named, never the alphabetical tail of
    the sorted reader list dressed up as the marginal reader."""
    if base is not None:
        delta = sorted(set(readers) - set(base.get(path, ())))
        named = (f"delta readers vs the base: {', '.join(delta)}" if delta else
                 f"{len(readers) - entry['readers']} reader(s) past its count, no new readers vs the base")
    else:
        named = f"{len(readers) - entry['readers']} reader(s) past its count"
    return (f"{path} has {len(readers)} readers, over its cap entry ({entry['readers']}); {named}; "
            f"narrow the {noun} by removing or narrowing a reader")


def _file_hub_problems(counts: Mapping[str, Sequence[str]], listed: list[dict[str, Any]],
                       base_counts: Mapping[str, Sequence[str]] | None,
                       base_listed: AbstractSet[str] | None = None) -> list[str]:
    """File-section refusals: listed files over their entry, and unlisted files newly past the limit.
    Lockfiles and built assets are dropped from both sides: their reads are data, not an interface."""
    problems: list[str] = []
    entries = {entry["path"]: entry for entry in listed if not excluded_hub(entry["path"])}
    active = {path: readers for path, readers in counts.items() if not excluded_hub(path)}
    for path in sorted(entries):
        entry = entries[path]
        # Counts holds every tracked file of the tree, so an absent path was typoed,
        # ./-prefixed, or renamed away: the entry caps nothing and must not pass silently.
        if path not in active:
            problems.append(f"{path} has a hub entry but is not a file of this tree; "
                            "fix its path or remove the entry")
            continue
        readers = sorted(active[path])
        if entry["kind"] != "cap":
            # A classified entry documents a shared file; its count is derived and printed by
            # hub_budget.py, never stored, so two branches adding a reader edit no line here.
            continue
        if len(readers) <= entry["readers"]:
            continue
        problems.append(_cap_problem(path, readers, entry, base_counts, "read"))
    for path in sorted(active):
        if path in entries or len(active[path]) <= HUB_LIMIT:
            continue
        # Derived disposition: a file already past the limit at the base is a known hub whose
        # category the counts report derives (`hub_budget.py counts`); no entry is maintained
        # for it. Crossing the limit since the base is the refusal - a new shared interface
        # needs a policy entry (a cap, or a classified entry with its plan) or a narrower read.
        # Grandfathered by either signal, because each alone is fragile: base counts collapse
        # when a record restart ([env] change) evicts base-vintage records, while the base
        # budget listing lives in git history and survives restarts. After the branch that
        # derived the entries merges, base counts are healthy again and carry the grandfather.
        if base_counts is not None and len(base_counts.get(path, ())) > HUB_LIMIT:
            continue
        if base_listed is not None and path in base_listed:
            continue
        problems.append(f"{path} has {len(active[path])} readers and no hub entry; "
                        "it crossed the hub limit since the base: add a cap or a classified entry "
                        "with its plan, or narrow the read")
    return problems


def _dir_hub_problems(dir_counts: Mapping[str, Sequence[str]], listed_dirs: Sequence[dict[str, Any]],
                      base_dir_counts: Mapping[str, Sequence[str]] | None) -> list[str]:
    """Listing-section refusals over `dirs` entries only; an unlisted listing is not refused."""
    problems: list[str] = []
    entries = {entry["path"]: entry for entry in listed_dirs}
    for path in sorted(entries):
        entry = entries[path]
        if path not in dir_counts:
            problems.append(f"{path} has a dir hub entry but is not a listing of this tree; "
                            "fix its path or remove the entry")
            continue
        readers = sorted(dir_counts[path])
        if entry["kind"] != "cap":
            # Derived and printed, as the file half: a classified listing stores no count.
            continue
        if len(readers) <= entry["readers"]:
            continue
        problems.append(_cap_problem(path, readers, entry, base_dir_counts, "listing read"))
    return problems


class DirBudget(NamedTuple):
    """The listing half of one hub evaluation: the tree's `impact.dir_reader_counts`, its
    `dirs` entries, and the base tree's counts for delta naming (None when unavailable)."""

    counts: Mapping[str, Sequence[str]] | None
    entries: Sequence[dict[str, Any]]
    base_counts: Mapping[str, Sequence[str]] | None


def _growth_notes(counts: Mapping[str, Sequence[str]] | None, listed: Sequence[dict[str, Any]],
                  base_counts: Mapping[str, Sequence[str]] | None) -> list[str]:
    """Non-blocking notes for classified entries whose derived count grew against the base: the
    disposition is unchanged, but the growth is said rather than silently accepted."""
    if counts is None or base_counts is None:
        return []
    notes = []
    for entry in listed:
        if entry["kind"] != "classified":
            continue
        path = entry["path"]
        was, now = len(base_counts.get(path, ())), len(counts.get(path, ()))
        if now > was:
            notes.append(f"note: {path} grew {was} -> {now} readers, classified (disposition unchanged)")
    return notes


def _excluded_notes(listed: Sequence[dict[str, Any]]) -> list[str]:
    """Entries hub accounting ignores because they name a lockfile or built asset, said aloud
    so the entry is not mistaken for an enforced cap."""
    return [f"note: {entry['path']} is a lockfile or built asset, not an interface; its hub entry is ignored"
            for entry in listed if excluded_hub(entry["path"])]


def hub_problems(counts: Mapping[str, Sequence[str]] | None,
                 listed: list[dict[str, Any]],
                 base_counts: Mapping[str, Sequence[str]] | None = None,
                 dirs: DirBudget | None = None,
                 base_listed: AbstractSet[str] | None = None) -> list[str]:
    """Why reader counts refuse against the budget, or [] when they do not. Absolute against
    the pushed tree's entries, with no rename detection, because newest records already use
    pushed paths and a moved entry travels with its file. `base_counts` (the origin/main
    readers, when the caller computed them) only names the delta readers in a cap refusal.
    `dirs` judges the `dirs` listing entries the same way; a listing with no entry is not
    refused, only listed ones are. Counts of None (no config) judge nothing in their section."""
    problems = _file_hub_problems(counts, listed, base_counts, base_listed) if counts is not None else []
    if dirs is not None and dirs.counts is not None:
        problems += _dir_hub_problems(dirs.counts, dirs.entries, dirs.base_counts)
    return problems


class HubRow(TypedDict):
    """One budget entry's derived state: what it documents and how many units read it now."""

    section: str
    path: str
    kind: str
    ceiling: int | None
    readers: int
    reason: str


def hub_budget_files(root: Path) -> list[str]:
    """Every hub-budget file git tracks, relative to root, in path order."""
    done = subprocess.run(["git", "-C", str(root), "ls-files", "--", f"*{HUB_BUDGET}"], capture_output=True,
                          text=True, check=True, env=impact.cleaned_env())
    return sorted(path for path in done.stdout.splitlines() if path)


def scanner_units(counts: Mapping[str, Sequence[str]]) -> set[str]:
    """Units whose newest record reads over half the tracked tree: whole-checkout copies and
    scans, as opposed to units that import a package or run one directory's cases."""
    breadth: dict[str, int] = {}
    for readers in counts.values():
        for unit in readers:
            breadth[unit] = breadth.get(unit, 0) + 1
    total = len(counts)
    return {unit for unit, read in breadth.items() if total and read * 2 > total}


def derived_category(path: str, readers: Sequence[str], scanners: set[str]) -> str:
    """A hub's disposition derived from measured facts, for the counts report: `scan` when most
    of its readers are scanner units (the read to narrow), `runtime` for everything else units
    import or read as data. (No web-specific category: naming that folder here would loop lib
    back into av, and the path itself already says which client it is.)"""
    if readers and sum(unit in scanners for unit in readers) * 2 > len(readers):
        return "scan"
    return "runtime"


def hub_rows(root: Path, tree: str, basis: impact.Basis | None = None) -> list[HubRow]:
    """One row per budget entry at `tree`, plus a derived row per unlisted file or listing past
    the limit: section, path, kind, stored ceiling, derived readers. A derived row's reason is
    its measured category (`scan`/`runtime`/`listing`), never a stored sentence. With `basis`,
    both counts come from that one capture."""
    text = hub_budget_at(root, tree)
    hubs, dirs = hub_entries(text), dir_entries(text)
    counts = (impact.reader_counts(root, tree, basis) if basis is not None
              else impact.reader_counts(root, tree)) or {}
    dir_counts = (impact.dir_reader_counts(root, tree, basis) if basis is not None
                  else impact.dir_reader_counts(root, tree)) or {}
    scanners = scanner_units(counts)
    found: list[HubRow] = []
    for section, entries, measured in (("hub", hubs, counts), ("dirs", dirs, dir_counts)):
        listed_paths = set()
        for entry in entries:
            if section == "hub" and excluded_hub(entry["path"]):
                continue
            listed_paths.add(entry["path"])
            found.append({"section": section, "path": entry["path"], "kind": entry["kind"],
                          "ceiling": entry.get("readers"), "readers": len(measured.get(entry["path"], ())),
                          "reason": entry["reason"]})
        for path in sorted(measured):
            if path in listed_paths or len(measured[path]) <= HUB_LIMIT:
                continue
            if section == "hub" and excluded_hub(path):
                continue
            reason = derived_category(path, measured[path], scanners) if section == "hub" else "listing"
            found.append({"section": section, "path": path, "kind": "derived",
                          "ceiling": None, "readers": len(measured[path]), "reason": reason})
    return found


def hub_sync_file(path: Path, check: bool) -> list[str]:
    """This file with classified entries' counts and stale recount notes removed (written unless
    `check`); returns the paths of every line it changed, so check and sync agree. A cap line is left
    byte for byte, and a classified line that already stores neither is left alone."""
    lines = path.read_text().splitlines(keepends=True)
    out, changed = [], []
    for line in lines:
        original = line
        if 'kind = "classified"' in line:
            line = HUB_REASON_TAIL.sub("", line)
            if HUB_READERS.search(line):
                line = HUB_READERS.sub("", line, count=1)
            if line != original:
                name = re.search(r'path\s*=\s*"([^"]+)"', original)
                changed.append(name.group(1) if name else original.strip()[:60])
        out.append(line)
    if changed and not check:
        path.write_text("".join(out))
    return changed


def hub_sync(root: Path, paths: list[str], check: bool) -> dict[str, list[str]]:
    """The classified counts each named budget file still stores (and drops unless `check`)."""
    targets = paths or hub_budget_files(root)
    result: dict[str, list[str]] = {}
    for relative in targets:
        path = root / relative
        if not path.is_file():
            raise ValueError(f"{HUB_BUDGET}: no budget file at {relative}")
        changed = hub_sync_file(path, check)
        if changed:
            result[relative] = changed
    return result


def render_hub_rows(found: list[HubRow]) -> str:
    """The counts as an aligned table, a cap showing its ceiling beside the count."""
    width = max((len(row["path"]) for row in found), default=4)
    lines = []
    for row in found:
        ceiling = f" ceiling {row['ceiling']}" if row["kind"] == "cap" else ""
        lines.append(f"{row['path']:<{width}}  {row['kind']:<10}{ceiling}  readers {row['readers']}")
    return "\n".join(lines)


def pinned_mode() -> str:
    """The host's pinned-basis mode: off (live, today's behaviour), shadow, or on.

    Read from the host environment only, never from a candidate tree's config. An unknown
    value is off: the live path is the safe default until the flip that removes it."""
    mode = os.environ.get(PINNED_ENV, "off").strip().lower()
    return mode if mode in PINNED_MODES else "off"


def log_basis_divergence(store_dir: Path | None, basis: impact.Basis, leg: str, pinned: Any,  # noqa: PLR0913
                         live: Any, changed_units: Iterable[str]) -> None:
    """Append one shadow divergence to the store's log: basis digest, changed units, both verdicts.

    Best-effort: a log that cannot be written warns on stderr and never refuses a push."""
    if store_dir is None:
        return
    entry = {"basis": basis.digest, "leg": leg, "changed_units": sorted(changed_units),
             "pinned": pinned, "live": live, "cold": basis.cold_units(), "corrupt": basis.corrupt_units()}
    try:
        with (store_dir / "basis-divergences.log").open("a") as stream:
            stream.write(json.dumps(entry, sort_keys=True) + "\n")
    except OSError as error:
        print(f"push-gate: warning: cannot log the pinned-basis divergence: {error}", file=sys.stderr)


def _counts_divergence(pinned: Any, live: Any) -> tuple[Any, Any]:
    """The differing paths of two reader-count maps, as (pinned, live) summaries for the log."""
    if pinned is None or live is None:
        return pinned, live
    differing = [path for path in sorted(set(pinned) | set(live)) if pinned.get(path) != live.get(path)]
    return ({path: pinned.get(path) for path in differing}, {path: live.get(path) for path in differing})


class PinnedGate:
    """One basis per key for a gate's impact legs: `trees_of(key)` names the trees to capture.

    Off calls the live impact functions exactly as before. On judges every leg over the
    captured basis. Shadow judges both ways, decides by the live verdict, and logs each
    divergence (and every corrupt-at-capture record, counted) under the store dir.
    A repair invalidates the key: the next capture is a new segment, named as such by
    the caller. The smoke-log list is taken with the basis: a log that appears after
    capture cannot enter this evaluation, while a listed log's own contents are
    finish-once files judged as they stand at the smoke leg.
    """

    def __init__(self, root: Path, mode: str, trees_of: Callable[[Any], Iterable[str | None]]) -> None:
        if mode not in PINNED_MODES:
            raise ValueError(f"push-gate: pinned-basis mode is one of {PINNED_MODES}: {mode!r}")
        self.root, self.mode, self.trees_of = root, mode, trees_of
        self._bases: dict[Any, impact.Basis] = {}
        self._logs: dict[Any, list[Path]] = {}

    def basis_for(self, key: Any) -> impact.Basis | None:
        """The captured basis for `key`, captured on first use; None in off mode."""
        if self.mode == "off":
            return None
        if key not in self._bases:
            basis = impact.capture_basis(self.root, tuple(self.trees_of(key)))
            self._bases[key] = basis
            self._logs[key] = self._snapshot_logs()
            if self.mode == "shadow" and (corrupt := basis.corrupt_units()):
                log_basis_divergence(basis.store_dir, basis, "capture", corrupt, corrupt, corrupt)
        return self._bases[key]

    def _snapshot_logs(self) -> list[Path]:
        logs = self.root / ".agent-local/logs"
        return sorted(logs.glob("*.log")) if logs.is_dir() else []

    def log_snapshot(self, key: Any) -> list[Path]:
        """The smoke-log paths listed when `key`'s basis was captured."""
        if key not in self._logs:
            self._logs[key] = self._snapshot_logs()
        return list(self._logs[key])

    def invalidate(self, key: Any) -> None:
        """Drop `key`'s capture: its next leg recaptures, which is a new basis segment."""
        self._bases.pop(key, None)
        self._logs.pop(key, None)

    def describe(self, key: Any) -> str:
        """`key`'s basis disclosure, or "" in off mode."""
        basis = self.basis_for(key)
        return basis.describe() if basis is not None else ""

    def _changed(self, key: Any, basis: impact.Basis) -> list[str]:
        fresh = impact.capture_basis(self.root, tuple(self.trees_of(key)))
        return basis.changed_vs(fresh)

    def stale_of(self, key: Any) -> dict[str, list[str]] | None:
        """Stale units for `key`: pinned in on mode, decided live (and logged) in shadow."""
        if self.mode == "off":
            return impact.stale_units(self.root, key)
        basis = self.basis_for(key)
        if self.mode == "on":
            return impact.stale_units(self.root, key, basis)
        return self._shadow(key, "stale", impact.stale_units(self.root, key, basis),
                            impact.stale_units(self.root, key),
                            lambda pinned, live: (sorted(pinned) if pinned is not None else None,
                                                  sorted(live) if live is not None else None))

    def counts_of(self, key: Any, tree: str) -> Mapping[str, Sequence[str]] | None:
        """Reader counts for `tree` under `key`'s basis, by the same mode rule as `stale_of`."""
        if self.mode == "off":
            return impact.reader_counts(self.root, tree)
        basis = self.basis_for(key)
        if self.mode == "on":
            return impact.reader_counts(self.root, tree, basis)
        return self._shadow(key, "counts", impact.reader_counts(self.root, tree, basis),
                            impact.reader_counts(self.root, tree), _counts_divergence)

    def dir_counts_of(self, key: Any, tree: str) -> Mapping[str, Sequence[str]] | None:
        """Listing reader counts for `tree` under `key`'s basis, by the same mode rule."""
        if self.mode == "off":
            return impact.dir_reader_counts(self.root, tree)
        basis = self.basis_for(key)
        if self.mode == "on":
            return impact.dir_reader_counts(self.root, tree, basis)
        return self._shadow(key, "dir_counts", impact.dir_reader_counts(self.root, tree, basis),
                            impact.dir_reader_counts(self.root, tree), _counts_divergence)

    def own_reasons_of(self, key: Any) -> dict[str, list[str]]:
        """Launcher-own reasons for `key`, by the same mode rule as `stale_of`."""
        if self.mode == "off":
            return impact.launcher_own_reasons(self.root, key)
        basis = self.basis_for(key)
        if self.mode == "on":
            return impact.launcher_own_reasons(self.root, key, basis)
        return self._shadow(key, "own_reasons", impact.launcher_own_reasons(self.root, key, basis),
                            impact.launcher_own_reasons(self.root, key),
                            lambda pinned, live: ({name: pinned[name] for name in sorted(pinned)},
                                                  {name: live[name] for name in sorted(live)}))

    def _shadow(self, key: Any, leg: str, pinned: Any, live: Any,
                summarize: Callable[[Any, Any], tuple[Any, Any]]) -> Any:
        """The live verdict, logging the pinned one beside it when a publication tore them apart."""
        if pinned == live:
            return live
        basis = self.basis_for(key)
        assert basis is not None  # shadow mode always captures, above
        pinned_summary, live_summary = summarize(pinned, live)
        log_basis_divergence(basis.store_dir, basis, leg, pinned_summary, live_summary,
                             self._changed(key, basis))
        return live


def refresh(root: Path, tree: str) -> tuple[bool, str]:
    """Make this tree's records current before a push is refused: start the queued run when the checkout
    holds exactly that tree, wait REPAIR_WAIT for it, and say whether to re-read the records. The second
    value is a note for the refusal, naming a run still going or a checkout that holds other content."""
    state = subprocess.run([str(impact.LONGRUN), "state"], cwd=root, capture_output=True, text=True,
                           env=impact.cleaned_env()).stdout.strip()
    if state != f"state={tree}":
        return False, ("push-gate: the checkout holds content other than this commit, so a run here would record "
                       "that instead; commit or stash it, then run the command above.")
    job = impact.running(root)
    if job and job[1] != state:
        return False, ("push-gate: another test-impact run is still going in this checkout; retry the push "
                       "when it finishes.")
    log = job[0] if job else impact.start(root)
    if log is None:
        return False, ""
    code = subprocess.run([str(impact.LONGRUN), "wait", str(log), "--max", str(REPAIR_WAIT)],
                          capture_output=True, text=True, check=False, env=impact.cleaned_env()).returncode
    if code == 75:
        return False, (f"push-gate: started the test-impact catch-up and waited {REPAIR_WAIT}s; it is still "
                       f"running in the background ({log}). Retry the push when it finishes.")
    if code:
        return True, f"push-gate: the catch-up run finished at {log} with failing units; read it, then retry."
    return True, ""


Accepts = Callable[[list[str], Path], bool]


def exactly(wanted: list[str]) -> Accepts:
    """A log whose argv is exactly this command's."""
    def accepts(argv: list[str], _: Path) -> bool:
        return argv == wanted
    return accepts


def run_logs(root: Path, tree: str, accepts: Accepts,
             logs: Iterable[Path] | None = None) -> Iterator[tuple[Path, int | str]]:
    """Newest first: each log of a command `accepts` takes, run from this checkout on this tree, with its
    exit code once finished, else RUNNING or DIED. `logs`, when given, is the path list captured
    with the evaluation's basis: a log appearing after capture never enters that evaluation."""
    if logs is None:
        folder = root / ".agent-local/logs"
        candidates = sorted(folder.glob("*.log"), key=lambda path: path.stat().st_mtime, reverse=True) \
            if folder.is_dir() else []
    else:
        candidates = sorted((path for path in logs if path.is_file()),
                            key=lambda path: path.stat().st_mtime, reverse=True)
    for log in candidates:
        with log.open(errors="replace") as stream:
            state, command = stream.readline().strip(), stream.readline().rstrip("\n")
        match = LONGRUN.match(command)
        if state != f"state={tree}" or not match:
            continue
        try:
            argv = shlex.split(match[2])
        except ValueError:  # an unrelated command line that does not parse is not a strict run
            continue
        here = Path(match[1])
        if os.path.realpath(here) != os.path.realpath(root) or not accepts(argv, root):
            continue
        sidecar = log.with_name(log.name + ".exit")
        code = sidecar.read_text().strip() if sidecar.is_file() else ""
        if re.fullmatch(r"-?\d+", code):
            yield log, int(code)
        else:
            yield log, RUNNING if impact.job_alive(log) else DIED


def failures(text: str, code: int) -> list[tuple[str, str]]:
    """(kind, id) of each failure inside a failing suite's output; a failing suite with none it can
    name, one naming fewer than pytest counted, a suite --strict failed for being skipped, or a nonzero
    exit with no failing suite is a failure of its own that no entry matches. So is a suite the run
    skipped for a missing prerequisite and --strict did not already fail."""
    found: list[tuple[str, str]] = []
    block: list[tuple[str, str]] = []
    counted = 0
    failed_suite = False
    missing: dict[str, str] = {}
    strict_skipped: set[str] = set()
    for line in text.splitlines():
        if match := SUITE.match(line):
            if match[1] == "fail":
                failed_suite = True
                if not block:
                    found.append(("suite", f"suite {match[2]} failed with no test id it names"))
                elif len(block) < counted:
                    found.append(("suite", f"suite {match[2]} names {len(block)} of {counted} failed tests: "
                                  "its log cut the output short"))
                found += block
            elif skipped := MISSING.match(line):
                missing[skipped[1]] = skipped[2]
            block, counted = [], 0
        elif match := STRICT_SKIP.match(line):
            failed_suite = True
            strict_skipped.add(match[1])
            found.append(("suite", f"suite {match[1]} skipped under --strict"))
        elif match := PYTEST.match(line) or UNITTEST.match(line):
            block.append(("test", match[1]))
        elif match := STATS.match(line):
            counted += sum(int(n) for n in COUNTED.findall(match[1]))
        elif match := UNITTEST_STATS.match(line):
            counted += sum(int(n) for n in UNITTEST_COUNTED.findall(match[1]))
    found += [("suite", f"suite {name} skipped ({reason})") for name, reason in missing.items()
              if name not in strict_skipped]
    if code and not failed_suite:
        found.append(("run", f"exit {code} with no failing suite"))
    return found


def listed(failure: tuple[str, str], allowed: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The first entry that matches this failure, if any. Log failures match by fnmatch; a
    missing_prereq entry matches only its exact unit name, never a pattern."""
    kind, name = failure
    return next((entry for entry in allowed if entry["kind"] == kind
                 and (name == entry["match"] if entry["kind"] == "missing_prereq"
                      else fnmatch.fnmatchcase(name, entry["match"]))),
                None)


def expired_note(entry: dict[str, Any]) -> str:
    return f"{entry['match']!r} expired on {entry['review_by']} (follow-up: {entry['follow_up']})"


def pytest_suite_result(text: str, code: int, suite: str) -> str:
    """Wrap a standalone pytest log with the suite lines the gate reads."""
    summaries = [match[1] for line in text.splitlines() if (match := STATS.match(line))]
    ran = any(PASSED.search(summary) for summary in summaries)
    if not code and not ran:
        return f"\nskip {suite}: missing: a prerequisite; no test passed\n"
    skipped = next((match[0] for summary in summaries if (match := SKIPPED.search(summary))), "")
    missing = f"\nskip {suite}: missing: {skipped}\n" if skipped else ""
    result = "fail" if code else "pass"
    return f"{missing}\n{result} {suite}\n"


def judge(root: Path, tree: str, accepts: Accepts, allowed: list[dict[str, Any]], expired: list[dict[str, Any]],
          suite: str = "", required_suites: frozenset[str] = frozenset(), logs: Iterable[Path] | None = None
          ) -> tuple[bool, tuple[Path, list[str], list[str]] | None, dict[str, Path]]:
    """Whether a finished log of this tree passes or fails only on allowed entries; else the newest failing
    log with what no entry excuses and the expired entries that alone matched, and the unfinished logs.
    A log of one pytest run, which prints no suite lines, is read as one `suite` that ends with the run;
    a code-0 run whose summary shows no passed test reads as the suite skipped for a missing prerequisite."""
    unfinished: dict[str, Path] = {}
    unexplained: tuple[Path, list[str], list[str]] | None = None
    for log, code in run_logs(root, tree, accepts, logs):
        if isinstance(code, str):
            unfinished.setdefault(code, log)
            continue
        missing: list[str] = []
        lapsed_matches: list[str] = []
        text = log.read_text(errors="replace")
        if suite:
            text += pytest_suite_result(text, code, suite)
        if required_suites:
            ran = {match[2] for line in text.splitlines() if (match := SUITE.match(line)) and match[1] != "skip"}
            missing.extend(f"suite {name} did not run" for name in sorted(required_suites - ran))
        for failure in failures(text, code):
            if listed(failure, allowed):
                continue
            lapsed = listed(failure, expired)
            missing.append(f"{failure[1]}: entry {expired_note(lapsed)}" if lapsed else failure[1])
            lapsed_matches += [lapsed["match"]] if lapsed else []
        if not missing:
            return True, None, unfinished
        unexplained = unexplained or (log, missing, lapsed_matches)
    return False, unexplained, unfinished


def refusal(ref: str, root: Path, tree: str, label: str, run: str,
            unexplained: tuple[Path, list[str], list[str]] | None, unfinished: dict[str, Path]) -> str:
    """Why no log of `label` vouches for this tree, and the command that makes one."""
    if unexplained:
        log, missing, _ = unexplained
        return (f"push-gate: {ref}: the `{label}` log for this tree fails on entries "
                f"{ALLOWLIST} does not excuse:\n  " + "\n  ".join(missing) + f"\n  ({log})\n"
                "Fix them, or list each with a reason, follow-up and a review_by date "
                "(renewing an expired one), then run:\n  " + run)
    waiting = (f"One is still running: {unfinished[RUNNING]}; wait for it.\n" if RUNNING in unfinished
               else f"One died without finishing: {unfinished[DIED]}; start a new run.\n" if DIED in unfinished
               else "")
    return (f"push-gate: {ref}: no finished `{label}` log for tree {tree} "
            f"in {root / '.agent-local/logs'}.\n{waiting}Run:\n  {run}\nA passing log for this tree unblocks the push.")


def clear(sha: str, stale: dict[str, list[str]], stale_of: Callable[[str], dict[str, list[str]] | None] | None,
          repair: Callable[[str], tuple[bool, str]] | None) -> tuple[dict[str, list[str]], str]:
    """The stale units a refusal names after `repair` tried to clear them, and the note to print under it."""
    if not repair or not stale_of:
        return stale, ""
    done, note = repair(sha)
    return ((stale_of(sha) or {}) if done else stale), note


def stale_problem(ref: str, stale: dict[str, list[str]], note: str = "") -> str:
    """The refusal: each stale unit with why it is stale, the command that runs them, and `note`."""
    units = "\n  ".join(f"{name}: {', '.join(why[:2]) or 'no passing run recorded'}"
                         for name, why in sorted(stale.items())[:20])
    more = f"\n  and {len(stale) - 20} more" if len(stale) > 20 else ""
    return (f"push-gate: {ref}: {len(stale)} test-impact unit(s) have no passing run on this commit's "
            f"content:\n  {units}{more}\nRun:\n  {RUN_IMPACT}" + (f"\n{note}" if note else ""))


def _docker_excusal(ref: str, sha: str, stale: dict[str, list[str]], allowed: list[dict[str, Any]],  # noqa: PLR0913
                    expired: list[dict[str, Any]], docker_down: Callable[[], bool] | None,
                    launchers_of: Callable[[str], set[str]] | None,
                    own_reasons_of: Callable[[str], dict[str, list[str]]] | None
                    ) -> tuple[bool, list[str], list[str]]:
    """Whether this stale set is excused while Docker is unreachable, the remedy lines when it is
    not, and the expired missing_prereq matches the refusal already names. Excusal needs the live
    probe true now, every stale unit a launcher of the pushed tree with no launcher-alone reasons,
    and a live exact missing_prereq entry per unit; a missing callable excuses nothing, so older
    callers keep the plain refusal. Docker is probed at most once here, and only for stale units."""
    if docker_down is None or not docker_down():
        return False, [], []
    launchers = launchers_of(sha) if launchers_of else set()
    own = own_reasons_of(sha) if own_reasons_of else None
    live = {entry["match"]: entry for entry in allowed if entry["kind"] == "missing_prereq"}
    if (set(stale) <= launchers and own is not None
            and all(unit in own and not own[unit] for unit in stale)
            and all(unit in live for unit in stale)):
        named = ", ".join(f"{unit} (review_by {live[unit]['review_by']})" for unit in sorted(stale))
        print(f"push-gate: {ref}: excused stale unit(s) {named} while Docker unreachable", file=sys.stderr)
        return True, [], []
    blocking = {unit: own[unit] for unit in sorted(stale) if own and own.get(unit)}
    if blocking:
        named_inputs = "; ".join(f"{unit}: {', '.join(reasons)}" for unit, reasons in blocking.items())
        lines = [f"push-gate: {ref}: no entry excuses a launcher's own changed inputs ({named_inputs}); "
                 "rerun them once Docker is back"]
    else:
        lines = [f"push-gate: {ref}: add a missing_prereq entry with the exact unit name, a why, a follow-up "
                 f"and a review_by at most {HORIZON.days} days out to {ALLOWLIST} in a further commit, "
                 "then push again"]
    cited = []
    for entry in expired:
        if entry["kind"] == "missing_prereq" and entry["match"] in stale:
            cited.append(entry["match"])
            lines.append(f"push-gate: {ref}: {expired_note(entry)} excuses nothing")
    return False, lines, cited


def warn_expired(expired: list[dict[str, Any]], cited: list[str]) -> None:
    """Tell the person about an entry past its review date that no refusal already names."""
    for entry in expired:
        if entry["match"] not in cited:
            print(f"push-gate: warning: {ALLOWLIST}: entry {expired_note(entry)}; it excuses no failure now, "
                  "renew or remove it", file=sys.stderr)


def stale_web_problems(ref: str, stale: dict[str, list[str]], source: str) -> list[str]:
    """The fast fallback leaves out Vitest, so web pushes need these impact records."""
    units = sorted(name for name in stale if name.startswith(source)
                   and name.endswith((".test.js", ".test.jsx")))
    if not units:
        return []
    return [f"push-gate: {ref}: stale Vitest units need a passing run.\n"
            f"Run:\n  {RUN_IMPACT} {shlex.join(units)}"]


def _preflight_lines(ref: str, sha: str,
                     preflight_of: Callable[[str], list[str]] | None) -> list[str]:
    """Preflight problems dressed as gate lines; surfacing only, they never refuse on their own."""
    if preflight_of is None:
        return []
    return [f"push-gate: {ref}: preflight: {problem}" for problem in preflight_of(sha)]


def _surface_preflight(problems: list[str], before: int, ref: str, sha: str,
                       preflight_of: Callable[[str], list[str]] | None) -> None:
    """Append a ref's preflight problems when this check already refused it something."""
    if len(problems) > before:
        problems.extend(_preflight_lines(ref, sha, preflight_of))


CountsOf = Callable[[str], Mapping[str, Sequence[str]] | None]


def hub_refusals(ref: str, sha: str,
                 hubs_of: CountsOf | None,
                 hub_budget_of: Callable[[str], str] | None,
                 hub_base_of: CountsOf | None = None,
                 dirs_of: CountsOf | None = None,
                 dir_base_of: CountsOf | None = None,
                 base_listed_of: Callable[[str], AbstractSet[str]] | None = None) -> list[str]:
    """The hub refusals for one sha, prefixed for the push gate; the pair is both or neither.
    `hub_base_of`/`dir_base_of` give the base tree's counts for delta naming in cap refusals;
    without them a cap refusal names only the excess count. `base_listed_of` gives the paths
    listed in the base tree's budget, the restart-proof half of hub grandfathering."""
    if (hubs_of is None) != (hub_budget_of is None):
        raise ValueError("push-gate: hubs_of and hub_budget_of are both or neither")
    if hubs_of is None or hub_budget_of is None:
        return []
    hubs, listings = _hub_lists(hub_budget_of(sha))
    base_hubs = hub_base_of(sha) if hub_base_of else None
    base_listings = dir_base_of(sha) if dir_base_of else None
    # Each count read once for this verdict: notes and refusals must judge the same vintage.
    counts = hubs_of(sha)
    listing_counts = dirs_of(sha) if dirs_of else None
    notes = _excluded_notes(hubs) + _growth_notes(counts, hubs, base_hubs)
    if dirs_of:
        notes += _growth_notes(listing_counts, listings, base_listings)
    for note in notes:
        # A note, not a refusal: the classification is the acknowledgment, this only shows it.
        print(f"push-gate: {ref}: {note}", file=sys.stderr)
    return [f"push-gate: {ref}: {problem}" for problem in
            hub_problems(counts, hubs,
                         base_counts=base_hubs,
                         dirs=DirBudget(listing_counts, listings, base_listings),
                         base_listed=base_listed_of(sha) if base_listed_of else None)]


def _disclose_basis(ref: str, basis_of: Callable[[str], impact.Basis | None] | None,
                    sha: str) -> impact.Basis | None:
    """The basis this evaluation judges `sha` over, disclosed on stderr; None without one."""
    basis = basis_of(sha) if basis_of else None
    if basis is not None:
        print(f"push-gate: {ref}: {basis.describe()}", file=sys.stderr)
    return basis


def _repair_segment(basis: impact.Basis | None, basis_of: Callable[[str], impact.Basis | None] | None,
                    sha: str) -> tuple[impact.Basis | None, str]:
    """After a repair, the recaptured basis and its segment-break line, when the digest moved."""
    if basis is None or basis_of is None:
        return basis, ""
    recaptured = basis_of(sha)
    if recaptured is None or recaptured.digest == basis.digest:
        return basis, ""
    segment = (f"push-gate: basis changed after repair: {basis.digest} -> {recaptured.digest}; "
               f"changed units: {', '.join(recaptured.changed_vs(basis)) or 'none named'}")
    return recaptured, segment


def _extra_gate_problems(ref: str, sha: str, root: Path, tree: str, stale: dict[str, list[str]],  # noqa: PLR0913
                         allowed: list[dict[str, Any]], expired: list[dict[str, Any]],
                         smoke_of: Callable[[str], list[str]] | None,
                         source_of: Callable[[str], str] | None,
                         log_snapshot_of: Callable[[str], Sequence[Path] | None] | None) -> tuple[list[str], list[str]]:
    """The extra-gate refusal for one sha (plus the expired matches it cites), or []s when its log passes."""
    if smoke_of is None or source_of is None:
        raise ValueError("push-gate: an extra-gate change needs its smoke command and source, but check() "
                         "was given no smoke_of/source_of")
    smoke, source = smoke_of(sha), source_of(sha)
    problems = stale_web_problems(ref, stale, source)
    passed, unexplained, unfinished = judge(root, tree, exactly(smoke), allowed, expired, suite="extra_gate",
                                            logs=log_snapshot_of(sha) if log_snapshot_of else None)
    if not passed:
        problems.append(f"push-gate: {ref}: it changes {source}, so it needs the extra gate smoke tests.\n"
                        + refusal(ref, root, tree, shlex.join(smoke), EXTRA_GATE_RUN + shlex.join(smoke),
                                  unexplained, unfinished))
        return problems, unexplained[2] if unexplained else []
    return problems, []


def check(refs: list[tuple[str, str]], root: Path, tree_of: Callable[[str], str],
          allowlist_of: Callable[[str], str],
          stale_of: Callable[[str], dict[str, list[str]] | None] | None = None,
          today: Callable[[], date] = date.today,
          touches_gate: Callable[[str], bool] | None = None,
          smoke_of: Callable[[str], list[str]] | None = None,
          source_of: Callable[[str], str] | None = None,
          hubs_of: CountsOf | None = None,
          hub_budget_of: Callable[[str], str] | None = None,
          hub_base_of: CountsOf | None = None,
          dirs_of: CountsOf | None = None,
          dir_base_of: CountsOf | None = None,
          base_listed_of: Callable[[str], AbstractSet[str]] | None = None,
          repair: Callable[[str], tuple[bool, str]] | None = None,
          preflight_of: Callable[[str], list[str]] | None = None,
          docker_down: Callable[[], bool] | None = None,
          launchers_of: Callable[[str], set[str]] | None = None,
          own_reasons_of: Callable[[str], dict[str, list[str]]] | None = None,
          basis_of: Callable[[str], impact.Basis | None] | None = None,
          log_snapshot_of: Callable[[str], Sequence[Path] | None] | None = None) -> str:
    """Empty when every ref may be pushed, else why not and what to run.
    `stale_of` gives the test-impact units with no passing run on a sha's content, None without a config.
    `touches_gate` says whether a sha changes the extra gate's source compared with its branch baseline; such a sha needs a
    log of the extra gate's smoke command, which `smoke_of` gives for a sha and `source_of` its source. Both are
    required for such a sha: without them there is no rule to check against, so check refuses by raising.
    `repair` tries to clear a sha's stale units before they are refused: (True, note) says re-read them, and
    a note is printed under the refusal either way.
    An allowlist entry whose review_by is before `today` excuses nothing: a failure it alone matches is
    refused naming it, and one that matched no failure is a warning on stderr.
    `hubs_of` gives a sha's newest-record reader counts and `hub_budget_of` its budget text;
    both or neither, and the hub refusal is judged before the empty-stale continue below.
    `hub_base_of`/`dir_base_of` give the base tree's file and listing counts for cap delta
    naming, and `dirs_of` a sha's listing counts; each is judged only when given.
    `preflight_of` gives a sha's preflight problems, surfaced only inside a refusal this check
    already issues for that ref: alone they never change the verdict.
    `docker_down`, `launchers_of` and `own_reasons_of` feed the one probe-bound exception to the
    stale refusal: while the live probe says Docker is unreachable, staleness of a pushed-tree
    launcher with no launcher-alone reasons and a live exact `missing_prereq` entry is excused
    (disclosed on stderr); hub and extra-gate verdicts are still judged. Direct `impact run` semantics
    are unchanged - preflight exits the run, and only this gate branch may pass a push.
    `basis_of`, when given, discloses the basis this evaluation judges over on stderr, and a
    repair that recaptures is named as a basis-changed segment break; `log_snapshot_of` pins
    the smoke leg to the log list captured with that basis."""
    problems: list[str] = []
    for ref, sha in dict.fromkeys(refs):
        before = len(problems)
        basis = _disclose_basis(ref, basis_of, sha)
        stale = stale_of(sha) if stale_of else None
        gate = bool(touches_gate and touches_gate(sha))
        if stale == {} and not gate:
            problems.extend(hub_refusals(ref, sha, hubs_of, hub_budget_of, hub_base_of, dirs_of, dir_base_of,
                                         base_listed_of))
            _surface_preflight(problems, before, ref, sha, preflight_of)
            continue
        now = today()
        tree, allowlist = tree_of(sha), entries(allowlist_of(sha), now)
        allowed = [entry for entry in allowlist if entry["review_by"] >= now]
        expired = [entry for entry in allowlist if entry["review_by"] < now]
        cited: list[str] = []  # expired entries the refusal names, so they are not warned about twice
        excused = False
        if stale is None:
            problems.append(f"push-gate: {ref}: no {impact.config_label(root, tree)} to say what this change reaches, and no "
                            "other evidence is taken")
        elif stale:
            stale, note = clear(sha, stale, stale_of, repair)
            # Repair published records: a new segment, named in the refusal and on stderr.
            basis, segment = _repair_segment(basis, basis_of, sha)
            if segment:
                print(segment, file=sys.stderr)
                if stale:
                    note = "\n".join(part for part in (note, segment) if part)
            if stale:
                excused, remedy, lapsed = _docker_excusal(ref, sha, stale, allowed, expired, docker_down,
                                                          launchers_of, own_reasons_of)
                cited += lapsed
                if not excused:
                    problems.append(stale_problem(ref, stale, "\n".join(part for part in [note, *remedy] if part)))
        problems.extend(hub_refusals(ref, sha, hubs_of, hub_budget_of, hub_base_of, dirs_of, dir_base_of,
                                     base_listed_of))
        if gate:
            smoke_problems, smoke_cited = _extra_gate_problems(
                ref, sha, root, tree, {} if excused else stale or {}, allowed, expired,
                smoke_of, source_of, log_snapshot_of)
            problems.extend(smoke_problems)
            cited += smoke_cited
        warn_expired(expired, cited)
        _surface_preflight(problems, before, ref, sha, preflight_of)
    return "\n".join(problems)


def fetch_main(root: Path) -> bool:
    """Update origin/main from the remote; False when the remote cannot be reached in time."""
    try:
        return subprocess.run(["git", "-C", str(root), "fetch", "-q", "--no-tags", "--no-write-fetch-head", "origin",
                               "+refs/heads/main:refs/remotes/origin/main"], capture_output=True,
                              timeout=FETCH_TIMEOUT, env=impact.cleaned_env()).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def base_extra_gate(root: Path, main_tip: str) -> tuple[str, list[str]] | None:
    """The extra gate in the base (origin/main) tree's selected config: (source, smoke), or None."""
    return impact.extra_gate(root, main_tip)


def require_base_extra_gate(root: Path, main_tip: str) -> tuple[str, list[str]]:
    """The base tree's extra gate, refused when the base names none but a change already touched its source."""
    gate = base_extra_gate(root, main_tip)
    if gate is None:
        raise ValueError("push-gate: the extra gate changed a source the base tree names no smoke command for")
    return gate


def touches_extra_gate(root: Path, main_tip: str, sha: str) -> bool:
    """Whether `sha` changes the base tree's extra-gate source since its merge base with origin/main."""
    bases = subprocess.run(["git", "-C", str(root), "merge-base", "--all", main_tip, sha],
                           check=False, capture_output=True, text=True, env=impact.cleaned_env())
    if bases.returncode or len(bases.stdout.splitlines()) != 1:
        raise ValueError(f"cannot establish a unique merge base for {sha} and origin/main")
    gate = base_extra_gate(root, main_tip)
    if gate is None:
        return False
    code = subprocess.run(["git", "-C", str(root), "diff", "--quiet", bases.stdout.strip(), sha, "--",
                           gate[0]], capture_output=True, env=impact.cleaned_env()).returncode
    if code > 1:
        raise ValueError(f"cannot diff {sha} against its merge base with origin/main")
    return code == 1


def allowlist_at(root: Path, sha: str) -> str:
    """The pushed tree's failure list; older trees carry it at the previous location."""
    for path in (ALLOWLIST, "utils/tools/known-failures.toml"):
        shown = subprocess.run(["git", "-C", str(root), "show", f"{sha}:{path}"], capture_output=True, text=True,
                               env=impact.cleaned_env())
        if shown.returncode == 0:
            return shown.stdout
    return ""


def _require_unique(section: str, listed: list[dict[str, Any]]) -> None:
    """Refuse a merged section listing one path twice (it was filed in two budget files)."""
    paths = [entry["path"] for entry in listed]
    if twice := sorted({path for path in paths if paths.count(path) > 1}):
        raise ValueError(f"{HUB_BUDGET}: {section} entry {twice[0]!r} is listed in more than "
                         f"one budget file: {', '.join(map(repr, twice))}")


def _hub_section_lines(listed: list[dict[str, Any]]) -> list[str]:
    """Each entry as one line, keeping only the fields it has: a cap's readers, a new shared
    interface's plan, and never a classified entry's derived count."""
    rows = []
    for entry in listed:
        parts = [f'path = {json.dumps(entry["path"])}', f'kind = {json.dumps(entry["kind"])}']
        if "readers" in entry:
            parts.append(f'readers = {entry["readers"]}')
        if "plan" in entry:
            parts.append(f'plan = {json.dumps(entry["plan"])}')
        parts.append(f'reason = {json.dumps(entry["reason"])}')
        rows.append("{ " + ", ".join(parts) + " },")
    return rows


def hub_budget_at(root: Path, rev: str) -> str:
    """The pushed tree's hub budget, merged from every budget file the tree carries by name:
    at the root and alone in each direct subdirectory, one per folder. Each folder's file names
    only that folder's files and listings, so the budget never makes one folder read another in
    the graph. The root file also carries the repo-wide listings (`./` and `:names`). One
    exception: tests/hub-budget.toml also carries the av/ and harness/ entries and listings,
    because a budget file inside either folder raised that folder's internal coupling past its
    ceiling (av 1.76 and harness 1.70 measured) and neither folder carries a file of its own.
    A tree carrying none has no entries; a budget file below a folder, an empty one, one whose
    top level is not hub and dirs, or one listing a path twice across files refuses, as does
    any listing or reading failure."""
    listed = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "--name-only", "-z", rev],
                            capture_output=True, text=True, env=impact.cleaned_env())
    if listed.returncode != 0:
        raise ValueError(f"{HUB_BUDGET}: cannot list the tree at {rev}: {listed.stderr.strip()}")
    all_names = [name for name in listed.stdout.split("\0") if name]
    # A budget file below a folder is never read, so it caps nothing; refuse it by name
    # rather than letting it look filed.
    deep = sorted(name for name in all_names
                  if name.count("/") > 1 and name.endswith("/" + HUB_BUDGET))
    if deep:
        raise ValueError(f"{HUB_BUDGET}: budget files below a folder are never read and cap nothing: "
                         f"{', '.join(deep)}; move each to its folder root")
    names = sorted(name for name in all_names
                   if name == HUB_BUDGET or (name.count("/") == 1 and name.endswith("/" + HUB_BUDGET)))
    entries, listings = [], []
    for path in names:
        shown = subprocess.run(["git", "-C", str(root), "show", f"{rev}:{path}"],
                               capture_output=True, text=True, env=impact.cleaned_env())
        if shown.returncode != 0:
            raise ValueError(f"{path}: cannot read the hub budget in this tree: {shown.stderr.strip()}")
        if not shown.stdout.strip():
            raise ValueError(f"{path}: hub budget file is empty, so it caps nothing; "
                             "add its entries or remove the file")
        try:
            found_hub, found_dirs = _hub_lists(shown.stdout)
        except ValueError as error:
            raise ValueError(f"{path}: {error}") from error
        entries += found_hub
        listings += found_dirs
    _require_unique("hub", entries)
    _require_unique("dirs", listings)

    text = ""
    if lines := _hub_section_lines(entries):
        text += "hub = [\n" + "\n".join(lines) + "\n]\n"
    if lines := _hub_section_lines(listings):
        text += "dirs = [\n" + "\n".join(lines) + "\n]\n"
    return text


def main(env: dict[str, str], stdin: str, cwd: Path, fetch: Callable[[Path], bool] = fetch_main,
         refresh_tree: Callable[[Path, str], tuple[bool, str]] = refresh) -> int:
    root = Path(git(cwd, "rev-parse", "--show-toplevel"))

    held: list[BranchWriterLock] = []
    try:
        refs = pushed(env, stdin, root)
        if not refs:
            return 0
        # One writer per branch: held across fetch and check (refresh wait and hub checks
        # included), released however this hook exits, including a refusal inside check.
        held, message = acquire_branch_locks(repo_identity(root), [ref for ref, _ in refs], root)
        if message:
            print(message, file=sys.stderr)
            return 1
        if not fetch(root):
            print("push-gate: warning: could not fetch origin main; using the local origin/main for the extra-gate diff",
                  file=sys.stderr)
        main_tip = git(root, "rev-parse", "--verify", "refs/remotes/origin/main^{commit}")

        # The base tree governs: a pushed commit rewriting its own [extra_gates] keys cannot
        # weaken or trivialise the smoke evidence origin/main demands for its source.
        # The pinned gate is the one capture behind every impact leg (host flag only); a
        # repair that ran invalidates it, so the re-read after repair is a named new segment.
        gate = PinnedGate(root, pinned_mode(), lambda sha: (sha, main_tip))

        def repair_gate(sha: str) -> tuple[bool, str]:
            done, note = refresh_tree(root, git(root, "rev-parse", f"{sha}^{{tree}}"))
            if done:
                gate.invalidate(sha)
            return done, note

        message = check(refs, root, lambda sha: git(root, "rev-parse", f"{sha}^{{tree}}"),
                        lambda sha: allowlist_at(root, sha),
                        gate.stale_of,
                        touches_gate=lambda sha: touches_extra_gate(root, main_tip, sha),
                        smoke_of=lambda sha: require_base_extra_gate(root, main_tip)[1],
                        source_of=lambda sha: require_base_extra_gate(root, main_tip)[0],
                        hubs_of=lambda sha: gate.counts_of(sha, sha),
                        hub_budget_of=lambda sha: hub_budget_at(root, sha),
                        hub_base_of=lambda sha: gate.counts_of(sha, main_tip),
                        base_listed_of=lambda sha: {entry["path"] for entry in
                                                    hub_entries(hub_budget_at(root, main_tip))},
                        dirs_of=lambda sha: gate.dir_counts_of(sha, sha),
                        dir_base_of=lambda sha: gate.dir_counts_of(sha, main_tip),
                        repair=repair_gate,
                        preflight_of=lambda sha: impact.preflight_for_tree(root, sha),
                        docker_down=lambda: impact.docker_daemon_problem() is not None,
                        launchers_of=lambda sha: impact.launchers_at(root, sha),
                        own_reasons_of=gate.own_reasons_of,
                        basis_of=gate.basis_for,
                        log_snapshot_of=lambda sha: gate.log_snapshot(sha) if gate.mode != "off" else None)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        message = f"push-gate: cannot check this push: {error}"
    finally:
        for lock in reversed(held):
            lock.release()
    if message:
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # A terminal stdin means `pre-commit run` by hand, which has no refs to hand over.
    sys.exit(main(dict(os.environ), "" if sys.stdin.isatty() else sys.stdin.read(), Path.cwd()))
