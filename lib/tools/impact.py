#!/usr/bin/env python3
"""test-impact: rerun only the tests whose inputs changed, in any git repo and for any language.

A unit is one command: a test file, or a whole suite. When a unit passes, the files it read are recorded with
their modes and content hashes, and it is skipped for as long as every one of them is unchanged. A read is taken from
file access times, not from parsing code: each unit runs in a private clone of the checkout whose access
times were set back, and a file or directory is an input when its time moved. A unit's inputs can only grow
through a change to an input it already has, and that change reruns it, so a skipped unit would pass again.
A unit that asks git what the checkout holds (`git ls-files`, `git status`) reads the index, so the list of
file names is an input of that unit too. A `dir/` input's hash is of the names in the directory, so a file
that is removed or renamed reruns the units that read it or a directory whose list of names it was in (a
directory removed whole likewise reaches the units that read it, what was under it, or the list of names it
was in); a new file reaches the same units the same way. A listing input reruns a unit only when its
dependence on the listing is real (see `listing_sensitive`): a directory an import merely listed must not
rerun its unit for an unrelated file, while a unit that opened nothing under the listing, the changed
entry, every entry, or every file of the changed suffix still reruns. A record whose kept name list is
gone stays sensitive, so an old record is never quietly taken as proving a unit is now independent of a
listing it may have asserted over.
Access times miss inputs outside the checkout (tool versions, the network, the clock), reads answered by
a cache, and paths checked only with stat. Declare stat-only paths as described below.
On macOS execve() of a file moves its directory's
access time, so a directory that holds a script a unit runs is an input of it whether the unit listed it or
only ran the script — telling the two apart is impossible at the access-time level, and a removal under
such a directory reruns the unit anyway. Turn such caches off under [env]; a full run stays the backstop.

Two kinds of test read files where access times in the clone do not show it, and each has to say so.
A unit's command finds the clone in $TEST_IMPACT_ROOT, and the file to say it in in $TEST_IMPACT_READS:
- One that runs elsewhere (a container): it writes the paths it read there, one per line (`dir/` for a
  directory it listed, `:names` for git's index), to that file. Report a path tested for existence the same
  way, including when it is missing. `[inputs]` declares such paths by unit name for checks that cannot report.
- One that works in a copy of the checkout: the clone's HEAD holds every file, uncommitted ones too, so the
  copy can come from git (`git archive HEAD`), which reads none of them; what is then read in the copy has to
  be told. `test-impact copy DIR` makes such a copy and `test-impact reads DIR` tells, before the copy is
  removed; in Python, copy_checkout(), mark_unread() and report_reads() here.
The push gate, tests/scope.py and todo.py import this file too: stale_units(), and readers() with Store and CONFIG.
`test-impact prove` checks all of this: it runs each unit with every file its record does not list replaced
by text no test can use, and the unit must pass without reading one of them.

A suite that runs elsewhere as one unit (a container) can have its test files as units there: they carry
`inside = "<that unit>"`, and its command runs `test-impact run --inside <that unit>` where it runs. That
run keeps its records with this one's ($TEST_IMPACT_STORE), reruns only its stale units, and tells this one
every input of all of them; `prove` reaches them the same way.

test-impact.toml at the root of the repo, or alone in a direct subdirectory (this repo):
  jobs = 4                        # clones that run units at the same time, at most half the host's CPUs
  max_processes = 4               # total-process budget: caps those workers on any host, when positive
                                  # TEST_IMPACT_JOBS / TEST_IMPACT_MAX_PROCESSES (positive integers) replace
                                  # jobs / max_processes for that run and drop the half-CPU ceiling: the
                                  # operator accepts that risk knowingly. Invalid values are ignored.
  timeout = 600                   # seconds a unit may run before it is stopped and fails; a named unit may set its own
  keep = [".venv"]                # what a unit may leave in its clone for the next one; anything else it leaves is
                                  # removed, since a cache (a .pyc) answers a read without the file being read
  [stamp]                         # files every unit reads to start (`uv run` reads pyproject and uv.lock): a change
  files = ["pyproject.toml"]      # to one reruns only the unit named here, which must keep them as inputs
  unit = "env stamp"              # (a named unit, with [inputs] naming the files too)
  [batch]                         # a `[[unit]]` with `batch = true` runs one directory's stale files together
  least = 4                       # ... once at least this many of that directory are stale (else one process each)
  most = 8                        # ... at most this many files in one process, since they share an interpreter
  [env]                           # set for every unit; {scratch}, here and in `run`, is a directory made for that one run
  PYTHONPYCACHEPREFIX = "{scratch}/pyc"   # a cached .pyc answers an import without the source being read
  [[unit]]
  files = ["tests/*_test.py"]     # one unit per tracked file that matches; `*` stays within a path
                                  # segment, `**` crosses `/` (tests/**/*_test.py reaches every depth)
  exclude = ["tests/slow/*"]      # but not these
  batch = true                    # its `run` names the file once, so the directory's files share one start
  run = "python3 -m pytest -q {file}"
  [[unit]]
  name = "lint"
  run = "make lint"
  [[unit]]
  name = "linux"                  # one unit here: a container that runs the units inside it
  run = "container/run.sh test-impact run --inside linux"
  [[unit]]
  inside = "linux"
  files = ["linux/tests/*_test.py"]
  run = "python3 -m pytest -q {file}"

test-impact run [--all] [UNIT...]  run the stale units, the slowest first, or every one with --all; exit 1
                                   when a unit fails
test-impact stale [--tree REV] [--full]
                                   the stale units grouped by the first input that changed, with counts;
                                   --full lists each unit with that input; with --tree, for that commit and
                                   its own selected test-impact.toml (at the root, else alone in a direct
                                   subdirectory) (what a push gate asks)
test-impact why UNIT               every input of one unit that changed
test-impact inputs UNIT            what its last passing run read
test-impact radius                 how many units a change to one file reruns, and the files that rerun most
test-impact radius --base REV [--tree REV]
                                   affected units by scope, with missing baseline evidence shown separately;
                                   without --tree the destination is the working tree
test-impact readers PATH...        the units whose last passing run read one of these files, one per line
test-impact prove [UNIT...]        rerun each unit with the files it is not recorded to read scrambled; exit 1
                                   when one fails or reads one of them, so its record misses an input
test-impact run|stale|prove --inside UNIT   the same for the units that run inside UNIT
test-impact archive [DIR]          copy the records and name lists to DIR (default: under the state
                                   dir), with an external <DIR>.manifest.json beside it; no slots,
                                   logs or lock files, and a refusal while a record lock is held
test-impact restore [DIR]          restore such an archive into the kept store: refuses on any
                                   host, interpreter, image or stamp fingerprint mismatch, a digest
                                   mismatch, or a held record lock, then swaps the staged copy in
test-impact retain [--apply]     expire store litter within count and order bounds only (never
                                    by age): records past the per-unit kept count, name lists no
                                    remaining record references, slot clones a non-blocking
                                    flock probe finds unheld whose holder pid is dead or
                                    unrecorded, record files no current unit in any scope
                                    addresses, empty slot cohorts with their build litter and
                                    broken entries, and logs whose record is gone; each
                                    category is reported with its bytes. Without --apply it
                                    only reports what it would drop and changes nothing;
                                    --apply archives the whole store first (as `archive`
                                    does) and then drops, each item rechecked under its
                                    flock probe
test-impact copy DIR               a copy of the checkout for a test to work in (see above)
test-impact reads DIR              tell which files of that copy were read
Records live under the repo's git directory (test-impact/), shared by its worktrees; a change to [env] or
`keep` starts them over, since it changes what a trace can see. When [env] declares COVERAGE_FILE, a
passing run also records the lines coverage saw execute in each Python file it read, merged over every
parallel data file the run (and any Python child it started) left in the run's scratch; a file coverage
never saw keeps the whole-file rule, and a change to lines a unit never executed does not rerun it.
When [env] declares VITEST_COVERAGE_FILE, a passing run also records the lines a vitest
coverage-final report saw execute in each JS/TS file it read, under the same rule.

Porting to another repo: commit test-impact.toml and ignore nothing for the tool itself — everything it
makes lives under .git/test-impact/. The workflow's own dirs do want .gitignore entries: .agent-local/
(run logs) and .worktrees/ (linked checkouts). This repo also gets .agent-local/ from the user's global
gitignore, so a new repo needs the line where that file does not reach (CI, other machines, other users).
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import fcntl
import filecmp
import fnmatch
import hashlib
import json
import os
import platform
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

CONFIG = "test-impact.toml"

OLD = 946684800  # 2000-01-01: a read moves an access time that is older than the modification time

NAMES = ":names"  # the input that stands for the list of file names, for a unit that read git's index

KEPT = 8  # passing records kept per unit, so switching between branches does not rerun what passed there

# A suffix class of one shared file (lib/caller_env.txt) is a file read, not an enumeration of its
# suffix: below this size at record time, opening every file of a suffix proves no listing dependence.
LISTING_SUFFIX_MIN = 2

TRACE = 4  # previous clones could record a pass under a file mode they did not test

SLOTS = 64  # slot numbers one checkout hands out at once; probing past this many held locks refuses

BASE = "refs/test-impact/base"  # in a clone: the checkout's commit, under the commit of its uncommitted files

# On macOS a file that was written, put in place by a rename, or mapped into memory (git maps its index) has
# its access time moved once more, up to about a second later (measured on APFS: 1.03 s at most), which would
# read as the next unit's doing. So a unit waits this long after such a file was last touched. Linux moves the
# time when the file is read and not again.
SETTLE = 1.25 if sys.platform == "darwin" else 0.0

# Seconds one unit may run unless the config says otherwise, and the seconds it then has to end when asked.
TIMEOUT, GRACE = 600.0, 10.0

SCRAMBLED = b"\0test-impact prove: this file is not an input of the unit under proof\n"

# Git hooks export these naming the caller's repo. Leaked into a unit's `git init` they
# initialise the leaked gitdir instead and set its core.bare=true there.
GIT_STEERING_VARS = frozenset({
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_NAMESPACE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_WORK_TREE",
})



class _ListingData(NamedTuple):
    """One record judged against one tree: the file sets, and each set's per-directory index."""

    opened_files: set[str]
    opened_entries: dict[str, set[str]]
    before_files: set[str]
    current_files: set[str]
    before_index: dict[str, tuple[set[str], list[str], dict[str, list[str]]]]
    current_index: dict[str, tuple[set[str], list[str], dict[str, list[str]]]]



# Not a dataclass: tests/bootstrap/conftest.py loads this file by spec without putting it in sys.modules,
# and dataclass looks itself up there. A NamedTuple has what a job needs (equality, fields) without that.
class Job(NamedTuple):
    """One process: a single unit, or the units of one directory sharing its command."""

    names: tuple[str, ...]
    command: str


def merge_ranges(ranges: Iterable[Sequence[int]]) -> list[list[int]]:
    """The ranges as sorted, non-overlapping `[start, end]` pairs, 1-based and inclusive.

    Adjacent, overlapping and duplicate ranges merge: a wider range only ever selects more, and a
    skipped line is the one mistake this format cannot make, so merging errs toward over-selection.
    Inverted or empty ranges are dropped.
    """
    spans = sorted((start, end) for start, end in ranges if start <= end)
    merged: list[list[int]] = []
    for start, end in spans:
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def normalize_lines(lines: Mapping[str, Iterable[Sequence[int]]]) -> dict[str, list[list[int]]]:
    """Each file's ranges merged; a file with no range left is omitted, never kept as an empty set."""
    normalized: dict[str, list[list[int]]] = {}
    for path, ranges in lines.items():
        merged = merge_ranges(ranges)
        if merged:
            normalized[path] = merged
    return normalized


def _line_union(records: Iterable[dict]) -> dict[str, list[list[int]] | None]:
    """Per file, the union of the kept records' line maps; None when one read it without a map.

    One run executes a lower bound of a file's lines, so a line only another run reached must still
    be judged: the union can only add lines, and a missing map stays whole-file, never an empty set.
    """
    found: dict[str, list[list[int]] | None] = {}
    for record in records:
        line_map = record.get("lines") or {}
        for path in record["inputs"]:
            if path.endswith("/") or path == NAMES:
                continue
            ranges = line_map.get(path)
            if ranges is None:
                found[path] = None
            elif found.get(path, []) is not None:
                found[path] = merge_ranges([*(found.get(path) or []), *ranges])
    return found


def _within(ranges: Iterable[Sequence[int]], line: int) -> bool:
    return any(start <= line <= end for start, end in ranges)


def _hunk_groups(old_start: int, new_start: int, body: list[str]) -> Iterator[tuple[list[int], list[int], int]]:
    """Each maximal run of changed lines in a hunk: the old lines it removed, the new lines it added,
    and the new line that follows it (what a deletion maps to)."""
    old_line, new_line = old_start, new_start
    at = 0
    while at < len(body):
        if body[at] == " ":
            old_line, new_line, at = old_line + 1, new_line + 1, at + 1
            continue
        removed: list[int] = []
        added: list[int] = []
        while at < len(body) and body[at] != " ":
            if body[at] == "-":
                removed.append(old_line)
                old_line += 1
            else:
                added.append(new_line)
                new_line += 1
            at += 1
        yield removed, added, new_line


def affected_lines(diff: str, executed: Iterable[Sequence[int]] | None,
                   parses: bool = True) -> list[list[int]] | None:
    """The new-file line ranges a unified diff touches that can reach a line the unit executed.

    `executed` is the file's executed line ranges in the old file (a record's line map), or None for
    whole-file fallback; `parses` is the caller's verdict on the new file, since only it has the text.
    The result is merged, 1-based and inclusive, in the NEW file's numbering, and None when every
    line may be affected: no line set, a new file that does not parse, a diff that does not parse,
    or a deletion with no line left to map to. [] means the change touches nothing executed.

    The rule errs toward over-selection, because a skipped line is the one mistake it cannot make:
    - a hunk group that removes or rewrites an executed old line is affected, and maps to its new lines;
    - a pure deletion of an executed line maps to the lines on either side of where it was;
    - a pure insertion is affected whenever the file has any executed line: it may sit between
      executed lines, before the first or after the last, and each of those can change what the
      executed code does (a new import, a redefined name). A file with no executed line has none to
      reach, so an insertion there is not affected.
    """
    import unified  # here: a top-level import would grow the import closure test trees reach
    ranges = None if executed is None else merge_ranges(executed)
    if ranges is None or not parses:
        return None
    hunks = unified.hunks(diff)
    if hunks is None:
        return None
    if not hunks:
        # A diff with no hunk changed no line (it may be a mode or rename change): over-select rather
        # than skip, since a binary change is shown the same way.
        return [] if not diff.strip() else None
    affected: list[list[int]] = []
    for old_start, old_count, new_start, new_count, body in hunks:
        first_old = old_start + (0 if old_count else 1)
        first_new = new_start + (0 if new_count else 1)
        for removed, added, following in _hunk_groups(first_old, first_new, body):
            touched = any(_within(ranges, line) for line in removed) if removed else bool(ranges)
            if not touched:
                continue
            if added:
                affected.append([added[0], added[-1]])
            else:
                affected.append([max(following - 1, 1), following])
    return merge_ranges(affected)


# Line coverage is collected for Python (coverage) and for JS/TS (a vitest coverage-final
# report); every other suffix keeps the whole-file rule.
LINE_SUFFIXES = (".py", ".js", ".jsx", ".ts", ".tsx")

JS_SUFFIXES = LINE_SUFFIXES[1:]



@cache
def _compiles(path: str, text: str) -> bool:
    """Whether the new file still parses, by a verdict its own toolchain gives.

    Python compiles in-process. A JS/TS file is checked with `node --check` on a scratch copy
    carrying its suffix, when a node is on PATH. No node, or a failed check - a syntax error,
    or the JSX/TSX/TS syntax current node --check does not accept - is no verdict in the file's
    favour: False keeps the whole-file rule rather than guessing that it parses. Cached, since
    one scan judges the same moved file once per record that read it.
    """
    if _file_suffix(path) == ".py":
        try:
            compile(text, path, "exec")
        except (SyntaxError, ValueError):
            return False
        return True
    if _file_suffix(path) not in JS_SUFFIXES:
        return False
    node = shutil.which("node")
    if node is None:
        return False
    scratch: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=_file_suffix(path), delete=False,
                                         encoding="utf-8") as tmp:
            tmp.write(text)
            scratch = Path(tmp.name)
        done = subprocess.run([node, "--check", str(scratch)], capture_output=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        if scratch is not None:
            scratch.unlink(missing_ok=True)
    return done.returncode == 0


def _line_unchanged(root: Path, path: str, was: str, now: str,
                    executed: Iterable[Sequence[int]] | None, *,
                    blob_cache: dict[str, str | None] | None = None,
                    diff_cache: dict[tuple[str, str], str | None] | None = None) -> bool:
    """Whether a moved file's change reaches no executed line, so the unit cannot see it.

    Coverage is a lower bound and an insertion may reach any executed line, so only an empty
    `affected_lines` proves the change safe. A missing line set, a blob git no longer holds, a mode
    change, a diff that does not parse and a new file that does not compile all keep the whole-file
    rule: skipping a unit a change could break is the one mistake that cannot be taken back.
    `blob_cache` and `diff_cache` (a Store's, when it calls) fetch each blob and diff once.
    """
    if executed is None or _file_suffix(path) not in LINE_SUFFIXES:
        return False
    old_mode, _, old_sha = was.partition(":")
    new_mode, _, new_sha = now.partition(":")
    if old_mode != new_mode:
        return False  # a chmod reruns readers as a rewrite does
    old, new = _blob_text_cached(root, old_sha, blob_cache), _blob_text_cached(root, new_sha, blob_cache)
    if old is None or new is None:
        return False
    diff = _blob_diff(root, old_sha, new_sha, diff_cache)
    if diff is None:
        return False
    parses = _compiles(path, new)
    return affected_lines(diff, executed, parses) == []



def holders(path: str) -> Iterator[str]:
    """Each directory (`dir/`, keyed as `now` keys them) whose list of names holds the file `path`."""
    yield "./"
    parts = path.split("/")[:-1]
    for depth in range(1, len(parts) + 1):
        yield "/".join(parts[:depth]) + "/"


def _file_suffix(path: str) -> str:
    name = path.rsplit("/", 1)[-1]
    return "." + name.rsplit(".", 1)[-1] if "." in name[1:] else ""



def _directory_index(files: set[str]) -> dict[str, tuple[set[str], list[str], dict[str, list[str]]]]:
    """Each directory key (as state() keys them) to its entries, immediate and recursive-by-suffix files."""
    index: dict[str, tuple[set[str], list[str], dict[str, list[str]]]] = {}
    for path in files:
        suffix = _file_suffix(path)
        parts = path.split("/")
        for depth, entry in enumerate(parts):
            folder = "/".join(parts[:depth]) + "/" if depth else "./"
            entries, immediate, groups = index.setdefault(folder, (set(), [], {}))
            entries.add(entry)
            groups.setdefault(suffix, []).append(path)
            if depth == len(parts) - 1:
                immediate.append(path)
    return index


def _opened_entries(opened_files: set[str]) -> dict[str, set[str]]:
    """Each directory key to the immediate entries of it that some opened file sits under."""
    by_folder: dict[str, set[str]] = {}
    for path in opened_files:
        parts = path.split("/")
        for depth, entry in enumerate(parts):
            folder = "/".join(parts[:depth]) + "/" if depth else "./"
            by_folder.setdefault(folder, set()).add(entry)
    return by_folder


def _cached_index(store: Store, key: str, files: set[str]) -> dict[str, tuple[set[str], list[str], dict[str, list[str]]]]:
    """The directory index of a file list, reused across the units a scan judges against it.

    Both keys used here are NAMES-style hashes of a whole file list, so a hit is the same list
    by content, never a list a later tree merely resembles.
    """
    if not key:
        return _directory_index(files)
    index = store.listing_indexes.get(key)
    if index is None:
        index = store.listing_indexes[key] = _directory_index(files)
    return index


def _opened_group(opened_files: set[str], group: list[str]) -> bool:
    """Whether a record-time suffix group of at least LISTING_SUFFIX_MIN files was opened in full."""
    return bool(group) and len(group) >= LISTING_SUFFIX_MIN and all(path in opened_files for path in group)


def _names_sensitive(data: _ListingData) -> bool:
    changed = data.before_files ^ data.current_files
    if not changed:
        return False
    if not data.opened_files or (data.before_files and data.before_files <= data.opened_files):
        return True
    groups = data.before_index.get("./", (set(), [], {}))[2]
    return any(path in data.opened_files or _opened_group(data.opened_files, groups.get(_file_suffix(path), []))
               for path in changed)


def _listing_prefix(folder: str) -> str:
    # Folders here are dir keys from state() or normalized by listing_sensitive: they end in '/'.
    return "" if folder == "./" else folder


def _excluded_subdirs(data: _ListingData, prefix: str, subdirs: set[str], suffix: str) -> set[str]:
    """Record-time subdirs of this directory the unit entered for no file of `suffix`.

    Entry is per suffix, not per subtree as a whole: windows_reach opened .sh files under
    wezterm/tests/ yet no .lua there, and it is the .lua finder whose group is being reckoned.
    """
    entered = {path[len(prefix):].split("/", 1)[0] for path in data.opened_files
               if path.startswith(prefix) and _file_suffix(path) == suffix}
    return subdirs - entered


def _subdir_sensitive(changed_entry: str, prefix: str, data: _ListingData) -> bool:
    """Whether files changed beneath a new or gone subdir entry make its parent listing sensitive.

    The entry itself was never opened and has no suffix, but a finder over every file of a suffix
    in the whole tree below this directory must rerun when such a file arrives under a new subdir,
    so the suffix groups here are reckoned recursively under the directory, not by immediate files.
    Subtrees the unit never entered for that suffix are left out of the group: a finder that skips
    wezterm/tests/ opened every .lua it ever looked at, and counting the skipped files against it
    would make its sensitivity depend on files outside its own assertion.
    """
    entries, immediate, groups = data.before_index.get(prefix or "./", (set(), [], {}))
    immediate_names = {path[len(prefix):] for path in immediate}
    subdirs = entries - immediate_names
    beneath = prefix + changed_entry + "/"
    changed_files = [path for path in data.before_files ^ data.current_files if path.startswith(beneath)]
    excluded_by_suffix: dict[str, set[str]] = {}
    for path in changed_files:
        if path in data.opened_files:
            return True
        excluded = excluded_by_suffix.setdefault(
            _file_suffix(path), _excluded_subdirs(data, prefix, subdirs, _file_suffix(path)))
        if path[len(prefix):].split("/", 1)[0] in excluded:
            continue
        group = [name for name in groups.get(_file_suffix(path), [])
                 if name[len(prefix):].split("/", 1)[0] not in excluded]
        if _opened_group(data.opened_files, group):
            return True
    return False


def _changed_entry_sensitive(changed_entries: set[str], covered: set[str], data: _ListingData, prefix: str,  # noqa: PLR0913
                             before_immediate: list[str], current_immediate: list[str]) -> bool:
    immediate_entries = ({path[len(prefix):] for path in before_immediate}
                         | {path[len(prefix):] for path in current_immediate})
    for changed_entry in changed_entries:
        if changed_entry in covered:
            return True
        if changed_entry in immediate_entries:
            group = [path for path in before_immediate if _file_suffix(path) == _file_suffix(changed_entry)]
            if _opened_group(data.opened_files, group):
                return True
        elif _subdir_sensitive(changed_entry, prefix, data):
            return True
    return False


def _dir_sensitive(folder: str, data: _ListingData) -> bool:
    prefix = _listing_prefix(folder)
    key = prefix or "./"
    before_entries, before_immediate, _groups = data.before_index.get(key, (set(), [], {}))
    current_entries, current_immediate, _now_groups = data.current_index.get(key, (set(), [], {}))
    changed_entries = before_entries ^ current_entries
    if not changed_entries:
        return False
    covered = data.opened_entries.get(key)
    if not covered:
        return True
    if before_entries and before_entries <= covered:
        return True
    return _changed_entry_sensitive(changed_entries, covered, data, prefix, before_immediate, current_immediate)


def _listing_sensitive_sets(folder: str, data: _ListingData) -> bool:
    if folder == NAMES:
        return _names_sensitive(data)
    return _dir_sensitive(folder, data)


def listing_sensitive(folder: str, opened: Iterable[str], before: Iterable[str], current: Iterable[str]) -> bool:
    """Whether a changed listing should rerun the unit that recorded it.

    A `dir/` listing holds the immediate entry names of its directory, so opened files map to their
    immediate entry first (a subdir entry counts as opened when any file under it was opened) and
    suffix groups then apply to immediate files only. `:names` is the root case with whole paths as
    its entries: its list is every file path in the repo, so its suffix groups are repo-wide, and
    grouping root-level files instead would make nearly every index reader sensitive to any addition.

    Sensitive means the unit opened nothing under the listing (its assertion is about the listing
    itself), opened a changed entry, opened every entry, or opened every file of the changed
    entry's suffix group at record time, the group holding at least LISTING_SUFFIX_MIN files then.
    Nothing else about the listing reruns it: an unrelated addition, or a deeper addition under an
    entry whose name never changed, leaves it standing. A changed subdir entry is judged by the
    files changed beneath it, their suffix groups reckoned recursively under the directory over
    the subtrees the unit entered for that suffix, so a finder over every `.lua` outside
    wezterm/tests/ reruns
    for a new `.lua` in a new subdir beside them. Groups are judged at record time, never from
    the tree now, which would let the very file that arrived make its own suffix class look
    enumerated.

    Accepted residual: a suffix class of one file confers nothing, so a globber that was its
    directory's only reader of a suffix misses the first matching addition there, while a one-entry
    directory still reruns because opening its only entry is opening every entry.
    Accepted residual: `:names` misses most additions for a unit that asserted over the name list
    while opening only unrelated files, because the snapshot cannot tell it from an incidental
    index reader.
    Accepted residual: a subtree the unit never entered for a suffix is invisible to its parent
    listing for that suffix, so an addition inside it does not rerun the unit through that
    listing (its own dir/ input may).
    """
    if folder != NAMES and folder != "./" and not folder.endswith("/"):
        folder += "/"
    opened_files, before_files, current_files = set(opened), set(before), set(current)
    data = _ListingData(opened_files, _opened_entries(opened_files), before_files, current_files,
                        _directory_index(before_files), _directory_index(current_files))
    return _listing_sensitive_sets(folder, data)


def _listing_data(store: Store, record: dict, before: list[str], now: dict[str, str]) -> _ListingData:
    """The file sets and indexes one record's listings are judged with, built once for all of them."""
    before_files = set(before)
    current_files = {path for path in now if not path.endswith("/") and path != NAMES}
    opened_files = {path for path in record["inputs"] if not path.endswith("/") and path != NAMES}
    return _ListingData(opened_files, _opened_entries(opened_files), before_files, current_files,
                        _cached_index(store, record.get("names", ""), before_files),
                        _cached_index(store, now[NAMES], current_files))


def _line_holds(store: Store, path: str, was: str, now: str,
                executed: Iterable[Sequence[int]] | None) -> bool:
    """A Store's remembered verdict; a store-shaped stand-in without one fetches for itself."""
    check = getattr(store, "line_unchanged", None)
    return check(path, was, now, executed) if check is not None else _line_unchanged(store.root, path, was, now, executed)


def changed(record: dict, now: dict[str, str], store: Store,
            lines: Mapping[str, list[list[int]] | None] | None = None, name: str | None = None) -> list[str]:
    """The inputs that changed since this record passed, and — as the clearer reason — the files that went
    away from a directory it read, which is why that `dir/` input changed. A removed file reruns no unit
    that read neither it nor a directory that held it.

    A listing input (`dir/` or `:names`) that moved counts only when `listing_sensitive` says the
    unit's hold on that listing was real; without the record's kept names snapshot it always counts,
    so a record from before snapshots existed can never be read as independent of a listing.

    `lines` is the per-file executed-line union a moved code file is judged against; None keeps every
    moved input whole-file. Every staleness caller passes the union (`stale`, `held`, and the
    `radius --base` baseline in `changed_units`), so they all judge a moved file the same way.

    A container launcher (`name` in `store.launchers`) ignores listing inputs entirely: `pending`
    propagates inside-unit staleness to it, and its own file inputs still count. That is the
    anti-smearing rule - a sibling added to a directory the launcher exec'd through must not
    start a container no inside unit needs. Propagation is one level deep (the current config's
    shape): a launcher nested inside another launcher would lose listing-only deeper changes,
    though deeper file inputs still arrive through its `TEST_IMPACT_READS` records.
    """
    moved = {path for path, was in record["inputs"].items() if now.get(path) != was}
    if name is not None and name in getattr(store, "launchers", set()):
        # A launcher's inside units judge listings themselves (pending propagates their staleness);
        # its own listing reads are exec-through noise, and a sibling added to a listed directory
        # must not smear the container awake. Its file inputs still count in full.
        moved = {path for path in moved if not path.endswith("/") and path != NAMES}
    listings = {path for path in moved if path.endswith("/") or path == NAMES}
    if listings and (before := store.snapshot(record)) is not None:
        data = _listing_data(store, record, before, now)
        moved = {path for path in moved
                 if path not in listings or _listing_sensitive_sets(path, data)}
    if lines is not None:
        moved = {path for path in moved
                 if path not in now or path.endswith("/") or path == NAMES
                 or not _line_holds(store, path, record["inputs"][path], now[path], lines.get(path))}
    why = [f"{path} (removed)" if path not in now else path for path in moved]
    if any(path.endswith("/") for path in moved):
        why += [f"{path} (removed)" for path in store.removed(record, now)
                if path not in record["inputs"] and any(d in moved for d in holders(path))]
    return sorted(why)


def stale(records: list[dict], now: dict[str, str], store: Store, name: str | None = None) -> list[str] | None:
    """None when a record still holds; else what changed for the newest record ([] for no record)."""
    if not records:
        return []
    lines = _line_union(records)
    newest = changed(records[0], now, store, lines, name)
    if not newest or any(not changed(record, now, store, lines, name) for record in records[1:]):
        return None
    return newest



def held(records: list[dict], now: dict[str, str], store: Store, name: str | None = None) -> dict | None:
    """The record that still holds for the checkout, if one does."""
    lines = _line_union(records)
    return next((record for record in records if not changed(record, now, store, lines, name)), None)



def reasons(all_units: dict[str, str], store: Store, now: dict[str, str]) -> Iterator[tuple[str, list[str]]]:
    for name, command in sorted(all_units.items()):
        why = stale(store.records(name, command), now, store, name)
        if why is not None:
            yield name, why


def subscopes(config: dict) -> list[str]:
    return sorted({entry["inside"] for entry in config.get("unit", []) if "inside" in entry})


def pending(config: dict, picked: dict[str, str], store: Store, now: dict[str, str],  # noqa: PLR0913
            files: list[str], inside: str | None = None) -> dict[str, list[str]]:
    why = dict(reasons(picked, store, now))
    if inside is None:
        for suite in subscopes(config):
            if suite in picked and suite not in why:
                children = reasons(units(config, files, suite), store, now)
                if first := next(children, None):
                    name, inputs = first
                    why[suite] = [f"nested unit {name}: {inputs[0] if inputs else 'no passing run recorded'}"]
    return dict(sorted(why.items()))


class ArchiveRefused(RuntimeError):
    """An archive or restore refused, carrying the reason the CLI prints."""



def _manifest_path(dest: Path) -> Path:
    return dest.parent / (dest.name + ".manifest.json")


def _bad_archive_path(relative: str) -> bool:
    folder, _, name = relative.partition("/")
    return (folder not in ("records", "names") or not name or "/" in name or "\\" in relative
            or name in (".", ".."))


def _manifest_files(manifest: dict) -> dict[str, str]:
    """The manifest's file digests, refused unless every name is a plain records/ or names/ entry."""
    files = manifest.get("files")
    if not isinstance(files, dict) or not all(isinstance(name, str) and isinstance(digest, str)
                                              for name, digest in files.items()):
        raise ArchiveRefused("archive manifest files are missing or malformed")
    for relative in files:
        if _bad_archive_path(relative):
            raise ArchiveRefused(f"archive manifest names a bad path: {relative}")
    return files


# Store facets: path is core (pure keying); records, add, snapshot, removed,
# line_unchanged, archive and restore are adapter (disk and lock IO).
class Store:
    """The passing records of each unit: what it read, with the hash each input had."""

    def __init__(self, root: Path, config: dict) -> None:
        self.root = root
        self.config = config
        common = (root / git(root, "rev-parse", "--git-common-dir").strip()).resolve()
        self.dir = common / "test-impact"
        # Windows-mounted Git directories often use noatime; trace clones on the user's state filesystem.
        if not times_move(common):
            state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
            key = hashlib.blake2b(os.fsencode(common), digest_size=12).hexdigest()
            self.dir = state / "test-impact" / key
        # A run a unit started (`run --inside`) keeps its records where that unit's run keeps its own: its
        # checkout is a clone, or a container, that does not last. Its clones and logs stay with it.
        outer = os.environ.get("TEST_IMPACT_STORE") if in_unit(root) else None
        self.kept = Path(outer) if outer else self.dir
        (self.dir / "records").mkdir(parents=True, exist_ok=True)
        (self.kept / "records").mkdir(parents=True, exist_ok=True)
        (self.dir / ".metadata_never_index").touch()  # Spotlight reads what it indexes, which would count as a read
        self.gone: dict[tuple[str, str], list[str]] = {}
        self.snapshots: dict[str, list[str]] = {}
        self.listing_indexes: dict[str, dict[str, tuple[set[str], list[str], dict[str, list[str]]]]] = {}
        # Line verdicts and the fetches beneath them, for this Store's lifetime (one stale_units call):
        # a hub file with a hundred readers is fetched and diffed once, however many units judge it.
        self.line_unchanged_cache: dict[tuple[Any, ...], bool] = {}
        self.blob_text_cache: dict[str, str | None] = {}
        self.blob_diff_cache: dict[tuple[str, str], str | None] = {}
        self.inputs: dict[str, list[str]] = config.get("inputs", {})
        # Files every unit reads just to start: a change is a rebuild, and the stamp unit is the one that reruns.
        stamp = config.get("stamp", {})
        self.stamp_files: set[str] = set(stamp.get("files", ()))
        self.stamp_unit: str | None = stamp.get("unit")
        # Units that read a stamped file as data keep it: their change must still rerun them.
        self.stamp_kept: set[str] = set(stamp.get("except", ()))
        # The inside image an archive is keyed to, when the config names one; None asks docker nothing.
        preflight_section = config.get("preflight")
        configured_image = preflight_section.get("docker_image") if isinstance(preflight_section, dict) else None
        self.docker_image = configured_image if isinstance(configured_image, str) and configured_image.strip() else None
        # Container launchers: judged by their own file inputs and pending()'s inside-unit
        # propagation, never by listing inputs they merely exec through (staleness smearing).
        self.launchers: set[str] = {entry["inside"] for entry in config.get("unit", []) if entry.get("inside")}
        # A record holds only for the way it was traced: one made before a cache was turned off under [env],
        # or by an older trace that missed a kind of read, lacks inputs, and would keep its unit skipped.
        self.traced = json.dumps([TRACE, config.get("env", {}), config.get("keep", [])], sort_keys=True)

    def path(self, name: str, command: str) -> Path:
        key = f"{self.traced}\0{name}\0{command}"
        if declared := self.inputs.get(name):
            key += "\0" + json.dumps(sorted(set(declared)))
        return self.kept / "records" / (hashlib.blake2b(key.encode(), digest_size=10).hexdigest() + ".json")

    def records(self, name: str, command: str) -> list[dict]:
        try:
            return json.loads(self.path(name, command).read_text())
        except (OSError, ValueError):
            return []

    # A record is exactly these fields, so the writer takes them apart rather than a bag.
    def add(self, name: str, command: str, inputs: dict[str, str | None], seconds: float, now: dict[str, str],  # noqa: PLR0913
            lines: Mapping[str, Iterable[Sequence[int]]] | None = None) -> None:
        """Record a pass: the inputs with their hashes, and the file names there were, kept once per list.

        `lines` is the optional sibling map of executed line ranges per file: `inputs` keeps its exact
        meaning and hash, so a reader that ignores it reads the record as before.
        """
        (self.kept / "names").mkdir(exist_ok=True)
        names = self.kept / "names" / now[NAMES]
        # The names lock spans the record write too: a retain names drop scanning between
        # the list write and the record write would unlink a list this record is about to
        # reference. Publishers serialize here for the length of one small write.
        names_handle = self._names_lock()
        try:
            if not names.exists():
                # Whole or not there: a list cut short would hide the files a later change removes.
                scratch = names.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")  # units end side by side
                scratch.write_text("\0".join(path for path in now if not path.endswith("/") and path != NAMES))
                scratch.replace(names)
            target = self.path(name, command)
            # Linked worktrees share records but hold separate locks while running tests.
            with target.with_suffix(".lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                record = {"inputs": inputs, "seconds": round(seconds, 2), "names": now[NAMES]}
                if executed := normalize_lines(lines or {}):
                    record["lines"] = executed
                kept = [record, *self.records(name, command)][:KEPT]
                scratch = target.with_suffix(f".{os.getpid()}.tmp")
                scratch.write_text(json.dumps(kept))
                scratch.replace(target)
        finally:
            names_handle.close()

    def _names_lock(self) -> Any:
        """The names lock, flocked EX and held by the returned handle until it closes.

        add() holds it across a whole publication and retain's names drop across its
        scan and unlinks, so the two never interleave: a record and the name list it
        references appear together as far as the drop can see.
        """
        names_dir = self.kept / "names"
        names_dir.mkdir(parents=True, exist_ok=True)
        handle = (names_dir / ".lock").open("a+")
        fcntl.flock(handle, fcntl.LOCK_EX)
        return handle

    def snapshot(self, record: dict) -> list[str] | None:
        """The file names there were when this record passed, or None when that list is gone."""
        key = record.get("names", "")
        if not key:
            return None
        if key not in self.snapshots:
            try:
                self.snapshots[key] = [name for name in
                                       (self.kept / "names" / key).read_text().split("\0") if name]
            except OSError:
                return None  # uncached: a list written later in this run must not stay invisible
        return self.snapshots[key]

    def _archive_stamp_inputs(self) -> str:
        """The stamp+inputs fingerprint an archive is keyed to: a stamp change invalidates a restore."""
        traced = json.loads(getattr(self, "traced", json.dumps([TRACE, {}, []], sort_keys=True)))
        material = [sorted(getattr(self, "stamp_files", set())), sorted(getattr(self, "stamp_kept", set())),
                    getattr(self, "stamp_unit", None), getattr(self, "docker_image", None),
                    [[unit, sorted(set(paths))] for unit, paths in sorted(getattr(self, "inputs", {}).items())],
                    traced]
        return hashlib.blake2b(json.dumps(material, sort_keys=True).encode(), digest_size=16).hexdigest()

    def _archive_image(self) -> str | None:
        """The configured docker image's Id through the probe seam; None when unconfigured or docker is silent."""
        image = getattr(self, "docker_image", None)
        if not image:
            return None
        done = _run_probe(["docker", "image", "inspect", image], self.root)
        if done.returncode != 0 or not (done.stdout or "").strip():
            return None
        try:
            shown = json.loads(done.stdout)
        except ValueError:
            return None
        if isinstance(shown, list):
            shown = shown[0] if shown else {}
        return shown.get("Id") if isinstance(shown, dict) and isinstance(shown.get("Id"), str) else None

    def _default_archive(self, host: str, interpreter: str, image: str | None, stamp_inputs: str) -> Path:
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        # The kept store identity is in the material: two stores with equal config must never
        # share a default archive (one re-archive would rmtree the other's only copy).
        material = {"version": 1, "host": host, "interpreter": interpreter, "image": image,
                    "store": str(self.kept.resolve()), "stamp_inputs": stamp_inputs,
                    "trace": getattr(self, "traced", "")}
        fingerprint = hashlib.blake2b(json.dumps(material, sort_keys=True).encode(), digest_size=16).hexdigest()[:16]
        return state / "test-impact" / "archives" / fingerprint

    def _held_record_locks(self, records: list[Path], create: bool) -> list[Any]:
        """Each record's lock taken without blocking, or a refusal naming the held lock.

        The naming is add()'s: a record's lock is its path with the suffix swapped for `.lock`.
        """
        handles: list[Any] = []
        try:
            for record in records:
                lock = record.with_suffix(".lock")
                if create or lock.exists():
                    handle = lock.open("a+")
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        handle.close()
                        raise ArchiveRefused(f"record lock held: {lock}") from None
                    handles.append(handle)
        except BaseException:
            for handle in handles:
                handle.close()
            raise
        return handles

    def archive(self, dest: Path | None = None) -> Path:
        """Copy the kept records and name lists to `dest`, with an external manifest beside it.

        Slots, logs and lock files are never archived. Refuses while any record lock is held
        and inside a unit, where the kept store is a clone's mounted store.
        """
        if in_unit(self.root):
            raise ArchiveRefused("cannot archive inside a unit")
        host, interpreter = _host_key(), _interpreter_key()
        image, stamp_inputs = self._archive_image(), self._archive_stamp_inputs()
        target = Path(dest) if dest is not None else self._default_archive(host, interpreter, image, stamp_inputs)
        if target.resolve() == self.kept.resolve():
            raise ArchiveRefused("archive destination is the kept store itself")
        if target.is_dir():
            stray = sorted(p.name for p in target.iterdir() if p.name not in ("records", "names"))
            if stray:
                raise ArchiveRefused(f"archive destination holds entries outside records/ and names/: {stray}")
        records_dir, names_dir = self.kept / "records", self.kept / "names"
        records = sorted(records_dir.glob("*.json")) if records_dir.is_dir() else []
        # Names scratch files (.tmp from a concurrent add()) are installs in flight, never archived;
        # the names lock file is synchronization, not a name list.
        names = sorted(path for path in names_dir.iterdir()
                       if path.is_file() and not path.name.endswith(".tmp") and path.name != ".lock") \
            if names_dir.is_dir() else []
        files: dict[str, str] = {}
        try:
            for folder, sources in (("records", records), ("names", names)):
                managed = target / folder
                shutil.rmtree(managed, ignore_errors=True)
                managed.mkdir(parents=True, exist_ok=True)
                for source in sources:
                    # Per-record lock-copy-release: a torn cross-record snapshot is acceptable
                    # (each record is copied atomically; verdicts fail safe on any mismatch),
                    # while holding every lock for the whole copy would starve writers.
                    data = self._copy_locked(source) if folder == "records" else source.read_bytes()
                    (managed / source.name).write_bytes(data)
                    files[f"{folder}/{source.name}"] = hashlib.sha256(data).hexdigest()
        except BaseException:
            shutil.rmtree(target, ignore_errors=True)
            raise
        manifest = {"version": 1, "host": host, "interpreter": interpreter, "image": image,
                    "stamp_inputs": stamp_inputs, "trace": getattr(self, "traced", ""), "files": files}
        _manifest_path(target).write_text(json.dumps(manifest, sort_keys=True))
        return target

    def _copy_locked(self, source: Path) -> bytes:
        """One record's bytes under its own lock, taken without blocking or the archive refuses."""
        lock = source.with_suffix(".lock")
        handle = lock.open("a+")
        try:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ArchiveRefused(f"record lock held: {lock}") from None
            return source.read_bytes()
        finally:
            handle.close()

    def _rollback_restore(self, moved_in: list[str], moved_aside: list[str],
                          aside: dict[str, Path], exc: BaseException) -> None:
        """Undo a partial swap in reverse; any rollback failure is named in the refusal."""
        failures: list[str] = []
        for folder in reversed(moved_in):
            try:
                shutil.rmtree(self.kept / folder)
            except OSError as error:
                failures.append(f"{folder} removal: {error}")
        for folder in reversed(moved_aside):
            if not (self.kept / folder).exists() and aside[folder].exists():
                try:
                    aside[folder].rename(self.kept / folder)
                except OSError as error:
                    failures.append(f"{folder} restore: {error}")
        if failures:
            raise ArchiveRefused(
                f"restore swap failed ({exc}); rollback incomplete: {failures}; "
                f"aside folders kept beside the store") from exc

    def _swap_restored(self, staging: Path) -> None:
        """Swap the staged records and names into the kept store, all-or-nothing.

        Each folder renames aside, then installs; a failure rolls back per folder in reverse
        and any rollback failure is named (aside folders then stay beside the store for recovery).
        """
        aside = {folder: self.kept / f"{folder}.restore-old-{os.getpid()}" for folder in ("records", "names")}
        moved_aside: list[str] = []
        moved_in: list[str] = []
        try:
            for folder in ("records", "names"):
                current = self.kept / folder
                if current.exists():
                    if aside[folder].exists():
                        shutil.rmtree(aside[folder])
                    current.rename(aside[folder])
                    moved_aside.append(folder)
                (staging / folder).rename(current)
                moved_in.append(folder)
        except BaseException as exc:
            self._rollback_restore(moved_in, moved_aside, aside, exc)
            raise
        for folder in moved_aside:
            shutil.rmtree(aside[folder], ignore_errors=True)

    def restore(self, src: Path | None = None) -> None:
        """Restore an archive into the kept store, staging it whole before the swap.

        Refuses, naming the mismatch, on a missing or unparseable manifest, a host,
        interpreter, image or stamp_inputs mismatch, a digest mismatch after extraction,
        a destination record lock held, or running inside a unit.
        """
        if in_unit(self.root):
            raise ArchiveRefused("cannot restore inside a unit")
        host, interpreter = _host_key(), _interpreter_key()
        image, stamp_inputs = self._archive_image(), self._archive_stamp_inputs()
        source = Path(src) if src is not None else self._default_archive(host, interpreter, image, stamp_inputs)
        files = self._restore_manifest(source, (("host", host), ("interpreter", interpreter),
                                                ("image", image), ("stamp_inputs", stamp_inputs)))
        records_dir = self.kept / "records"
        names_dir = self.kept / "names"

        def listed(folder: Path, pattern: str) -> list[str]:
            return sorted(p.name for p in folder.glob(pattern)) if folder.is_dir() else []

        existing = sorted(records_dir.glob("*.json")) if records_dir.is_dir() else []
        existing_names = [name for name in listed(names_dir, "*") if not name.endswith(".tmp")]
        incoming = sorted({self.kept / relative for relative in files if relative.startswith("records/")})
        # create=True: locks for incoming records too, so a writer finishing a brand-new record
        # mid-restore is refused by its own lock instead of being silently swapped away.
        handles = self._held_record_locks(sorted(set(existing) | set(incoming)), create=True)
        staging = self.kept.parent / f"{self.kept.name}.restore-tmp-{os.getpid()}"
        try:
            self._stage_archive(source, staging, files)
            now_records = listed(records_dir, "*.json")
            now_names = [name for name in listed(names_dir, "*") if not name.endswith(".tmp")]
            if now_records != [p.name for p in existing] or now_names != existing_names:
                raise ArchiveRefused(
                    f"store changed during restore staging: records {now_records}, names {now_names}")
            self._swap_restored(staging)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
            for handle in handles:
                handle.close()

    def _restore_manifest(self, source: Path, expected: tuple[tuple[str, Any], ...]) -> dict[str, str]:
        """The archived files of a manifest that matches this store on every keyed field, or a refusal."""
        manifest_file = _manifest_path(source)
        try:
            manifest = json.loads(manifest_file.read_text())
        except OSError:
            raise ArchiveRefused(f"missing archive manifest: {manifest_file}") from None
        except ValueError:
            raise ArchiveRefused(f"unparseable archive manifest: {manifest_file}") from None
        if not isinstance(manifest, dict):
            raise ArchiveRefused(f"unparseable archive manifest: {manifest_file}")
        if manifest.get("version") != 1:
            raise ArchiveRefused(f"unsupported archive version: {manifest.get('version')!r}")
        for field, current in expected:
            if manifest.get(field) != current:
                raise ArchiveRefused(f"{field} mismatch: archive has {manifest.get(field)!r}, "
                                     f"this store has {current!r}")
        return _manifest_files(manifest)

    def _stage_archive(self, source: Path, staging: Path, files: Mapping[str, str]) -> None:
        """Copy the archive into staging, verifying every manifest digest there before the swap."""
        shutil.rmtree(staging, ignore_errors=True)
        (staging / "records").mkdir(parents=True)
        (staging / "names").mkdir(parents=True)
        for relative, digest in sorted(files.items()):
            try:
                data = (source / relative).read_bytes()
            except OSError:
                raise ArchiveRefused(f"archived file missing: {relative}") from None
            staged = staging / relative
            staged.write_bytes(data)
            if hashlib.sha256(staged.read_bytes()).hexdigest() != digest:
                raise ArchiveRefused(f"digest mismatch for {relative}")

    def _records_at(self, path: Path) -> list | None:
        """One record file's records as a list, or None when it is not a readable record list."""
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            return None
        return data if isinstance(data, list) else None

    @staticmethod
    def _referenced_names(records: list) -> set[str]:
        return {record["names"] for record in records
                if isinstance(record, dict) and isinstance(record.get("names"), str) and record["names"]}

    def _retain_name_files(self) -> list[Path]:
        """The name lists on disk; a `.tmp` list is one an add() is installing, never litter.

        The names lock file is synchronization, not a list, so it is never planned for a drop.
        """
        names_dir = self.kept / "names"
        if not names_dir.is_dir():
            return []
        return sorted(path for path in names_dir.iterdir()
                      if path.is_file() and not path.name.endswith(".tmp") and path.name != ".lock")

    @staticmethod
    def _holder_pid(lock: Path) -> int | None:
        """The holder pid a slot lock records (its first token), or None when it records none."""
        try:
            fields = lock.read_text(errors="replace").split()
        except OSError:
            return None
        if not fields or not fields[0].isdigit():
            return None
        return int(fields[0]) or None

    def _slot_probe(self, lock: Path) -> tuple[bool, int | None, Any]:
        """Probe a slot lock without blocking: (unheld, holder pid, handle holding the probe).

        The handle is held only when the probe took the lock; a caller that will not delete
        closes it at once. Opening never creates the lock, so a dry run writes nothing here.
        A failed probe means a live holder has the clone, whatever pid the lock records.
        """
        pid = self._holder_pid(lock)
        if not lock.exists():
            return True, pid, None
        try:
            handle = lock.open("r+")
        except OSError:
            return False, pid, None
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False, pid, None
        return True, pid, handle

    def _retain_slots(self) -> list[tuple[Path, Path, int | None]]:
        """Slot clones that may expire: probe unheld and holder pid dead or unrecorded.

        Flock is released when a holder dies, so an unheld slot recording no pid has no
        live holder either; a recorded live pid (reused, or a holder between runs) keeps it.
        """
        found: list[tuple[Path, Path, int | None]] = []
        slots = self.dir / "slots"
        if not slots.is_dir():
            return found
        for cohort in sorted(entry for entry in slots.iterdir() if entry.is_dir()):
            for clone in sorted(entry for entry in cohort.iterdir()
                                if entry.is_dir() and entry.name.isdigit()):
                lock = cohort / f"{clone.name}.lock"
                unheld, pid, handle = self._slot_probe(lock)
                if handle is not None:
                    handle.close()
                if unheld and (pid is None or not alive(pid)):
                    found.append((clone, lock, pid))
        return found

    @staticmethod
    def _tree_bytes(path: Path) -> int:
        """Bytes held by a file or folder's files; a symlink counts as itself, a vanished entry 0."""
        if path.is_symlink() or not path.is_dir():
            try:
                return path.lstat().st_size
            except OSError:
                return 0
        total = 0
        for folder, _subfolders, files in os.walk(path):  # scan-ok: bytes of the one planned path being dropped
            for name in files:
                try:
                    total += (Path(folder) / name).lstat().st_size
                except OSError:
                    continue
        return total

    def _cohort_held(self, cohort: Path) -> bool:
        """Whether any slot lock in `cohort` is held now: a failed probe, or a recorded live pid."""
        if not cohort.is_dir():
            return False
        for entry in sorted(cohort.iterdir()):
            if not (entry.is_file() and entry.name.endswith(".lock") and entry.name[:-5].isdigit()):
                continue
            unheld, pid, handle = self._slot_probe(entry)
            if handle is not None:
                handle.close()
            if not unheld or (pid is not None and alive(pid)):
                return True
        return False

    @staticmethod
    def _tmp_pid(name: str) -> int | None:
        """The builder pid a `.tmp-<slot>-<pid>-<ns>` litter name records, or None."""
        fields = name.split("-")
        return int(fields[2]) if len(fields) > 2 and fields[2].isdigit() else None

    def _retain_cohort_litter(self) -> tuple[list[tuple[Path, int]], list[tuple[Path, int]], list[tuple[Path, int]]]:
        """Empty cohorts, `.tmp-*` litter and broken slot entries, each with its byte count.

        An empty cohort holds no numeric clone entry (only locks, litter or broken
        entries); it drops whole only when no slot in it is held, as do the litter
        and broken entries reported separately in a cohort that still holds clones.
        A broken entry is neither a numeric clone or lock nor `.tmp-*` litter: run()
        creates nothing else in a cohort, so anything else there is not a live slot.
        """
        cohorts: list[tuple[Path, int]] = []
        litter: list[tuple[Path, int]] = []
        broken: list[tuple[Path, int]] = []
        slots = self.dir / "slots"
        if not slots.is_dir():
            return cohorts, litter, broken
        for cohort in sorted(entry for entry in slots.iterdir() if entry.is_dir()):
            entries = sorted(cohort.iterdir())
            clones = [entry for entry in entries if entry.name.isdigit()]
            if not clones:
                if not self._cohort_held(cohort):
                    cohorts.append((cohort, self._tree_bytes(cohort)))
                continue
            if self._cohort_held(cohort):
                continue
            for entry in entries:
                if entry.name.isdigit() or (entry.name.endswith(".lock") and entry.name[:-5].isdigit()):
                    continue
                if entry.name.startswith(".tmp-"):
                    pid = self._tmp_pid(entry.name)
                    if pid is None or not alive(pid):
                        litter.append((entry, self._tree_bytes(entry)))
                else:
                    broken.append((entry, self._tree_bytes(entry)))
        return cohorts, litter, broken

    def _retain_logs(self, stems: set[str]) -> list[tuple[Path, int]]:
        """Store logs whose record stem is gone, in cohorts with no held slot, with byte counts.

        A log is named `<cohort>-<record stem>.log` by run(); `stems` holds the
        records that still exist after every deletion this plan already makes.
        """
        found: list[tuple[Path, int]] = []
        logs = self.dir / "logs"
        if not logs.is_dir():
            return found
        held: dict[str, bool] = {}
        for path in sorted(entry for entry in logs.iterdir() if entry.is_file()):
            if not path.name.endswith(".log"):
                continue
            cohort_name, separator, stem = path.name[:-4].partition("-")
            if not separator or not stem or stem in stems:
                continue
            if cohort_name not in held:
                held[cohort_name] = self._cohort_held(self.dir / "slots" / cohort_name)
            if not held[cohort_name]:
                found.append((path, self._tree_bytes(path)))
        return found

    def _retain_plan(self, addressed: set[Path] | None = None) -> dict[str, Any]:
        """What retaining would drop now: records past KEPT per file, name lists no remaining
        record references, expirable slots, and the whole-store bounds: record files no
        addressed path names (`addressed` None, a direct caller that passed none, keeps
        every record), empty slot cohorts with their litter and broken entries, and logs
        whose record is gone. One unreadable record file blocks name expiry, since its
        references cannot be judged; its own records stay untouched either way.
        """
        records_dir = self.kept / "records"
        files = sorted(records_dir.glob("*.json")) if records_dir.is_dir() else []
        unreadable_paths: set[Path] = set()
        readable: dict[Path, list] = {}
        for path in files:
            data = self._records_at(path)
            if data is None:
                unreadable_paths.add(path)
            else:
                readable[path] = data
        orphans = ([] if addressed is None else
                   [path for path in files if path not in addressed and path not in unreadable_paths])
        orphan_paths = set(orphans)
        trims: list[tuple[Path, int]] = []
        referenced: set[str] = set()
        for path, data in readable.items():
            if path in orphan_paths:
                continue
            if len(data) > KEPT:
                trims.append((path, len(data) - KEPT))
            referenced.update(self._referenced_names(data[:KEPT]))
        names = ([] if unreadable_paths else [path for path in self._retain_name_files()
                                              if path.name not in referenced])
        cohorts, litter, broken = self._retain_cohort_litter()
        stems = {path.stem for path in files} - {path.stem for path in orphans}
        generations, limit = self._store_bounds()
        return {"records": trims, "names": names, "slots": self._retain_slots(),
                "orphan_records": [(path, self._tree_bytes(path), self._file_digest(path))
                                   for path in orphans],
                "cohorts": cohorts, "litter": litter, "broken": broken,
                "logs": self._retain_logs(stems), "unreadable": bool(unreadable_paths),
                "archives": self._retain_archives(generations), "archive_generations": generations,
                "store_bytes": self._tracked_bytes(), "slot_cohorts": self._slot_cohort_count(),
                "store_limit": limit}

    @staticmethod
    def _retain_lines(plan: dict[str, Any], verb: str) -> list[str]:
        lines = []
        for path, dropped in plan["records"]:
            lines.append(f"  record {path.name}: {verb} {dropped} beyond kept count {KEPT}")
        for path in plan["names"]:
            lines.append(f"  names {path.name}: {verb} (unreferenced)")
        for clone, _lock, pid in plan["slots"]:
            holder = f"holder pid {pid} dead" if pid is not None else "no holder pid recorded"
            lines.append(f"  slot {clone}: {verb} (unheld, {holder})")
        for path, size, _digest in plan["orphan_records"]:
            lines.append(f"  orphan record {path.name}: {verb} (unaddressed, {size} bytes)")
        for path, size in plan["cohorts"]:
            lines.append(f"  empty cohort {path}: {verb} (no numeric clone, {size} bytes)")
        for path, size in plan["litter"]:
            lines.append(f"  slot litter {path}: {verb} ({size} bytes)")
        for path, size in plan["broken"]:
            lines.append(f"  broken slot dir {path}: {verb} (no numeric clone, {size} bytes)")
        for path, size in plan["logs"]:
            lines.append(f"  log {path}: {verb} (orphan, {size} bytes)")
        for path, size in plan["archives"]:
            lines.append(f"  archive {path}: {verb} (beyond {plan['archive_generations']} kept generations, {size} bytes)")
        return lines

    def _store_bounds(self) -> tuple[int, int | None]:
        """(archive generations kept besides the current archive, tracked byte limit or None) from `[store]`."""
        section = getattr(self, "config", {}).get("store") or {}
        if not isinstance(section, dict):
            section = {}
        generations = section.get("archive_generations", 3)
        if not isinstance(generations, int) or isinstance(generations, bool):
            generations = 3
        limit = section.get("max_bytes")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 0:
            limit = None
        return max(0, generations), limit

    def _archives_root(self) -> Path:
        state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
        return state / "test-impact" / "archives"

    def _current_archive(self) -> Path:
        """The fingerprint directory restore() would pick for this store right now."""
        return self._default_archive(_host_key(), _interpreter_key(), self._archive_image(),
                                     self._archive_stamp_inputs())

    def _retain_archives(self, generations: int) -> list[tuple[Path, int]]:
        """Archive fingerprint dirs beyond the newest `generations` non-current ones, oldest first.

        The current fingerprint's archive is exempt: it is the one restore() picks, and
        retain's own archive-first step may have just written it. One dir per fingerprint
        means config changes accumulate these, never generations within one fingerprint.
        """
        root = self._archives_root()
        if not root.is_dir():
            return []
        current = self._current_archive().resolve()
        folders = [entry for entry in root.iterdir() if entry.is_dir() and entry.resolve() != current]

        def mtime(entry: Path) -> float:
            try:
                return entry.stat().st_mtime
            except OSError:
                return 0.0

        folders.sort(key=mtime)
        return [(folder, self._tree_bytes(folder)) for folder in folders[:max(0, len(folders) - generations)]]

    def _drop_archives(self, planned: list[tuple[Path, int]]) -> list[tuple[Path, int]]:
        """Drop planned archive dirs still beyond the generation bound at drop time.

        A concurrent archive() writing one of these fingerprints fails loudly in its own
        cleanup; the live store is never touched here, and a dir rewritten newer than the
        plan is no longer excess and stays.
        """
        generations, _limit = self._store_bounds()
        still = {folder for folder, _size in self._retain_archives(generations)}
        dropped: list[tuple[Path, int]] = []
        for folder, size in planned:
            if folder not in still:
                continue
            shutil.rmtree(folder, ignore_errors=True)
            if not folder.exists():
                dropped.append((folder, size))
        return dropped

    def _tracked_bytes(self) -> dict[str, int]:
        """Bytes by category over the cheap-to-walk evidence categories; slot clones are not summed.

        Cohorts hold full clones (measured on the real store: 355 cohorts, 4.5M files,
        ~140s to walk): their bound is slot and cohort expiry, reported by cohort count,
        while records, names, logs and archives are summed exactly.
        """
        return {"records": self._tree_bytes(self.kept / "records"),
                "names": self._tree_bytes(self.kept / "names"),
                "logs": self._tree_bytes(self.dir / "logs"),
                "archives": self._tree_bytes(self._archives_root())}

    def _slot_cohort_count(self) -> int:
        slots = self.dir / "slots"
        return sum(1 for entry in slots.iterdir() if entry.is_dir()) if slots.is_dir() else 0

    @staticmethod
    def _store_summary(store_bytes: dict[str, int], cohorts: int, limit: int | None) -> list[str]:
        """The tracked-total lines: category bytes, the total, and any over-limit excess."""
        total = sum(store_bytes.values())
        lines = [f"store: records {store_bytes['records']} bytes, names {store_bytes['names']} bytes, "
                 f"logs {store_bytes['logs']} bytes, archives {store_bytes['archives']} bytes; "
                 f"tracked total {total} bytes across {cohorts} slot cohort(s) (slots not summed)"]
        if limit is not None:
            lines.append(f"store limit {limit} bytes: tracked total {total} bytes")
            if total > limit:
                lines.append(f"  over limit by {total - limit} bytes "
                             "(addressed records are never evicted by byte pressure)")
        return lines

    def _trim_records(self, path: Path) -> int:
        """Drop records past KEPT from one file under its lock; 0 when held or within count."""
        with path.with_suffix(".lock").open("a+") as handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return 0
            data = self._records_at(path)
            if data is None or len(data) <= KEPT:
                return 0
            scratch = path.with_suffix(f".{os.getpid()}.tmp")
            scratch.write_text(json.dumps(data[:KEPT]))
            scratch.replace(path)
            return len(data) - KEPT

    def _drop_unreferenced_names(self) -> list[Path]:
        """Unlink name lists no record on disk references now; none when a file is unreadable.

        The scan and the unlinks run under the names lock, so a publisher cannot
        reference a list between the scan that judged it unreferenced and its unlink.
        """
        records_dir = self.kept / "records"
        files = sorted(records_dir.glob("*.json")) if records_dir.is_dir() else []
        if not (self.kept / "names").is_dir():
            return []
        handle = self._names_lock()
        try:
            referenced: set[str] = set()
            for path in files:
                data = self._records_at(path)
                if data is None:
                    return []
                referenced.update(self._referenced_names(data))
            dropped = []
            for path in self._retain_name_files():
                if path.name not in referenced:
                    path.unlink()
                    dropped.append(path)
            return dropped
        finally:
            handle.close()

    def _drop_slots(self, planned: list[tuple[Path, Path, int | None]]) -> list[tuple[Path, Path, int | None]]:
        """Expire planned slots, re-probing each under the probe lock so no acquirer races the delete."""
        dropped: list[tuple[Path, Path, int | None]] = []
        for clone, lock, _pid in planned:
            unheld, holder, handle = self._slot_probe(lock)
            try:
                if not unheld or (holder is not None and alive(holder)):
                    continue
                _discard_slot(clone)
                if handle is not None:
                    handle.seek(0)
                    handle.truncate(0)
                dropped.append((clone, lock, holder))
            finally:
                if handle is not None:
                    handle.close()
        return dropped

    @staticmethod
    def _file_digest(path: Path) -> str:
        """Blake2b digest of one file's bytes, or "" when it cannot be read."""
        try:
            raw = path.read_bytes()
        except OSError:
            return ""
        return hashlib.blake2b(raw, digest_size=16).hexdigest()

    def _drop_orphan_records(self, planned: list[tuple[Path, int, str]],
                             addressed: set[Path] | None) -> list[tuple[Path, int, str]]:
        """Unlink planned orphans whose content is unchanged since the plan, each under its lock probe.

        The plan digest is the content the archive copy was taken from: a record
        republished after that copy differs under the lock and is skipped, never
        deleted sight-unseen. The lock file stays behind - unlinking a held lock
        file would let a concurrent opener mint a second lock inode for the record.
        """
        dropped: list[tuple[Path, int, str]] = []
        keep = addressed or set()
        for path, size, digest in planned:
            if path in keep or not path.is_file():
                continue
            lock = path.with_suffix(".lock")
            with lock.open("a+") as handle:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    continue
                if path in keep or not path.is_file() or self._file_digest(path) != digest:
                    continue
                path.unlink()
                dropped.append((path, size, digest))
        return dropped

    def _addressed_now(self) -> set[Path] | None:
        """Every current unit's record path in every scope, or None when it cannot be recomputed."""
        config = getattr(self, "config", None)
        if config is None:
            return None
        try:
            files = sorted(blobs(self.root))
        except Exception:  # noqa: BLE001 - best-effort insurance; the caller's addressed set still applies
            return None
        return {self.path(name, command) for scope in [None, *subscopes(config)]
                for name, command in units(config, files, scope).items()}

    def _drop_litter(self, planned: list[tuple[Path, int]]) -> list[tuple[Path, int]]:
        """Discard planned `.tmp-*` litter, rechecked under its slot lock and its cohort's probes."""
        dropped: list[tuple[Path, int]] = []
        for path, size in planned:
            if not os.path.lexists(path) or self._cohort_held(path.parent):
                continue
            pid = self._tmp_pid(path.name)
            if pid is not None and alive(pid):
                continue
            fields = path.name.split("-")
            number = fields[1] if len(fields) > 1 else ""
            if not number.isdigit():
                _discard_slot(path)
                dropped.append((path, size))
                continue
            unheld, holder, handle = self._slot_probe(path.parent / f"{number}.lock")
            try:
                if not unheld or (holder is not None and alive(holder)):
                    continue
                _discard_slot(path)
                dropped.append((path, size))
            finally:
                if handle is not None:
                    handle.close()
        return dropped

    def _drop_broken(self, planned: list[tuple[Path, int]]) -> list[tuple[Path, int]]:
        """Discard planned broken slot entries, rechecked against no slot held in their cohort."""
        dropped: list[tuple[Path, int]] = []
        for path, size in planned:
            if not os.path.lexists(path) or self._cohort_held(path.parent):
                continue
            _discard_slot(path)
            dropped.append((path, size))
        return dropped

    def _claim_cohort_locks(self, cohort: Path) -> list[Any] | None:
        """Every slot lock in `cohort` flocked, or None when the cohort is not claimable.

        Not claimable means a slot lock is held, or one records a live holder pid.
        Missing lock files are created: a worker starting after the claim finds every
        slot number held and cannot begin a clone in the cohort until the claim is
        released, so a caller can delete or unlink under it without racing a
        half-built clone. The cohort directory itself must already exist.
        """
        handles: list[Any] = []
        for number in range(SLOTS):
            try:
                handle = (cohort / f"{number}.lock").open("a+")
            except OSError:
                break
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                handle.close()
                break
            handles.append(handle)
        else:
            if not self._cohort_live_pid(cohort):
                return handles
        for handle in handles:
            handle.close()
        return None

    def _cohort_live_pid(self, cohort: Path) -> bool:
        """Whether any slot lock in `cohort` records a live holder pid."""
        for entry in sorted(cohort.iterdir()):
            if entry.is_file() and entry.name.endswith(".lock") and entry.name[:-5].isdigit():
                pid = self._holder_pid(entry)
                if pid is not None and alive(pid):
                    return True
        return False

    def _drop_claimed_cohort(self, cohort: Path) -> bool:
        """Delete a claimed cohort by renaming it aside, then removing the renamed tree.

        The rename closes the race: a run starting afterwards recreates the cohort
        path (run() mkdirs it) and builds there, disjoint from the renamed tree,
        instead of having the tree it is building in removed from under it. The
        caller holds every slot lock in the cohort throughout.
        """
        trash = cohort.parent / f".{cohort.name}.retain-{os.getpid()}"
        try:
            os.rename(cohort, trash)
            shutil.rmtree(trash)
        except OSError:
            return False
        return True

    def _drop_cohorts(self, planned: list[tuple[Path, int]]) -> list[tuple[Path, int]]:
        """Remove planned empty cohorts whole, under a claim on every slot lock."""
        dropped: list[tuple[Path, int]] = []
        for cohort, size in planned:
            if not cohort.is_dir():
                continue
            handles = self._claim_cohort_locks(cohort)
            if handles is None:
                continue
            try:
                if any(entry.name.isdigit() for entry in cohort.iterdir()):
                    continue
                if self._drop_claimed_cohort(cohort):
                    dropped.append((cohort, size))
            except OSError:
                continue
            finally:
                for handle in handles:
                    handle.close()
        return dropped

    def _unlink_claimed_logs(self, cohort: Path, items: list[tuple[Path, int, str]],
                             created: bool) -> list[tuple[Path, int]]:
        """One cohort's orphan logs unlinked under its slot-lock claim.

        A cohort dir this call created (its logs outlived it) is removed again under
        the same claim once its logs are gone, unless a clone has appeared in it.
        """
        handles = self._claim_cohort_locks(cohort)
        if handles is None:
            return []
        dropped: list[tuple[Path, int]] = []
        try:
            records_dir = self.kept / "records"
            stems = ({path.stem for path in records_dir.glob("*.json")}
                     if records_dir.is_dir() else set())
            for path, size, stem in items:
                if stem not in stems and path.is_file():
                    path.unlink(missing_ok=True)
                    dropped.append((path, size))
            if created and not any(entry.name.isdigit() for entry in cohort.iterdir()):
                self._drop_claimed_cohort(cohort)
        except OSError:
            pass
        finally:
            for handle in handles:
                handle.close()
        return dropped

    def _drop_logs(self, planned: list[tuple[Path, int]]) -> list[tuple[Path, int]]:
        """Unlink planned orphan logs under a claim on their cohort's slot locks.

        Logs are grouped by cohort and unlinked while every slot lock in the cohort
        is held, so a holder gaining the cohort mid-apply either blocks the claim
        (the logs stay) or cannot acquire a slot at all (a loud failure in its run,
        never a log unlinked under a live holder).
        """
        dropped: list[tuple[Path, int]] = []
        groups: dict[str, list[tuple[Path, int, str]]] = {}
        for path, size in planned:
            cohort_name, separator, stem = path.name[:-4].partition("-")
            if separator:
                groups.setdefault(cohort_name, []).append((path, size, stem))
        for cohort_name, items in groups.items():
            cohort = self.dir / "slots" / cohort_name
            created = not cohort.is_dir()
            if created:
                try:
                    cohort.mkdir(parents=True)
                except OSError:
                    continue
            dropped.extend(self._unlink_claimed_logs(cohort, items, created))
        return dropped

    def retain(self, applying: bool = False, addressed: set[Path] | None = None) -> list[str]:
        """Report (or, when `applying`, drop) what retention expires, as lines for the CLI.

        Count and order only, never age: records past the per-unit kept count (the newest
        kept, as add() keeps them), name lists no remaining record references, slot clones
        a non-blocking flock probe finds unheld with a dead or unrecorded holder pid, and
        the whole-store bounds: record files whose path no unit in `addressed` addresses
        (None keeps every record), empty slot cohorts with `.tmp-*` litter and broken
        entries, and logs whose record is gone. Every deletion is rechecked under a
        held flock (cohorts and their logs under a claim on every slot lock in the
        cohort, held through the delete); a planned orphan additionally revalidates
        its plan-time content digest under its lock, and `addressed` is recomputed
        from this checkout at apply time and unioned with the caller's set - units
        of a foreign checkout cannot be recomputed from here, so their protection
        is the digest recheck (a record they publish to a planned path changes its
        content and is kept). Applying archives the whole store first through
        archive(), so a refusal there drops nothing; a dry run archives nothing
        and changes no bytes.
        """
        if in_unit(self.root):
            raise ArchiveRefused("cannot retain inside a unit")
        plan = self._retain_plan(addressed)
        summary = self._store_summary(plan["store_bytes"], plan["slot_cohorts"], plan["store_limit"])
        if not applying:
            lines = self._retain_lines(plan, "would drop")
            header = (f"retain (dry-run): {len(lines)} to drop" if lines
                      else "retain (dry-run): nothing to drop")
            return [header, *lines, *summary]
        if not any(plan[key] for key in ("records", "names", "slots", "orphan_records",
                                         "cohorts", "litter", "broken", "logs", "archives")):
            return ["retain: nothing to drop", *summary]
        dest = self.archive()
        if addressed is not None and (now_addressed := self._addressed_now()) is not None:
            addressed = addressed | now_addressed
        # Orphans first: the name lists only they referenced are then unreferenced for real.
        orphan_dropped = self._drop_orphan_records(plan["orphan_records"], addressed)
        trimmed: list[tuple[Path, int]] = []
        for path, _planned in plan["records"]:
            if dropped := self._trim_records(path):
                trimmed.append((path, dropped))
        applied = {"records": trimmed, "names": self._drop_unreferenced_names(),
                   "slots": self._drop_slots(plan["slots"]),
                   "orphan_records": orphan_dropped,
                   "litter": self._drop_litter(plan["litter"]),
                   "broken": self._drop_broken(plan["broken"]),
                   "cohorts": self._drop_cohorts(plan["cohorts"]),
                   "logs": self._drop_logs(plan["logs"]),
                   "archives": self._drop_archives(plan["archives"]),
                   "archive_generations": plan["archive_generations"], "unreadable": False}
        item_lines = self._retain_lines(applied, "dropped")
        lines = [f"retain: archived {dest} first", *item_lines,
                 *self._store_summary(self._tracked_bytes(), self._slot_cohort_count(), plan["store_limit"])]
        return lines if item_lines else [*lines, "  nothing dropped (planned items were held or already gone)"]

    def removed(self, record: dict, now: dict[str, str]) -> list[str]:
        """The files there were when this record passed that are gone now."""
        key = (record.get("names", ""), now[NAMES])
        if key not in self.gone:
            # The list exists to name a removed file as the reason a `dir/` input changed; a list that
            # is gone loses that naming, and the inputs alone still decide.
            had = self.snapshot(record) or []
            self.gone[key] = sorted(path for path in had if path and path not in now)
        return self.gone[key]

    def line_unchanged(self, path: str, was: str, now: str,
                       executed: Iterable[Sequence[int]] | None) -> bool:
        """`_line_unchanged` remembered on this Store, keyed by path, both ids and the executed ranges.

        Different executed ranges against the same blobs are a different question: the verdict is
        answered afresh from the cached blob texts and diff, never served from another unit's verdict.
        """
        if not hasattr(self, "line_unchanged_cache"):  # a Store built without __init__, as some tests do
            self.line_unchanged_cache = {}
            self.blob_text_cache = {}
            self.blob_diff_cache = {}
        ranges = None if executed is None else [list(span) for span in executed]
        key: tuple[Any, ...] = (path, was, now, None if ranges is None else tuple(tuple(span) for span in ranges))
        if key not in self.line_unchanged_cache:
            self.line_unchanged_cache[key] = _line_unchanged(
                self.root, path, was, now, ranges,
                blob_cache=self.blob_text_cache, diff_cache=self.blob_diff_cache)
        return self.line_unchanged_cache[key]


class _UnitBasis(NamedTuple):
    """One unit's captured record file: its path, raw-file digest, capture status and records."""

    path: Path
    digest: str
    status: str  # ok, missing or corrupt at capture time
    records: list[dict]


class _TreeBasis(NamedTuple):
    """One tree's captured basis: the config captured under, its store, and each unit's capture."""

    tree: str
    config_digest: str
    traced: str
    store: Store | None
    units: dict[tuple[str, str], _UnitBasis]
    names_lists: dict[str, list[str] | None]
    names_digests: dict[str, str]


class _PinnedStore(Store):
    """A Store serving one captured basis: records and name lists from memory, never disk.

    The rest delegates through the copied store state: blob text and line verdicts are
    content-addressed by git id, so they cannot tear across a concurrent publication.
    """

    _basis_units: dict[tuple[str, str], _UnitBasis]
    _basis_names: dict[str, list[str] | None]
    _basis_gone: dict[tuple[str, str], list[str]]

    def records(self, name: str, command: str) -> list[dict]:
        unit = self._basis_units.get((name, command))
        if unit is None or unit.status != "ok":
            return []
        return json.loads(json.dumps(unit.records))  # a copy: a caller must not mutate the pin

    def snapshot(self, record: dict) -> list[str] | None:
        key = record.get("names", "")
        if not key:
            return None
        names = self._basis_names.get(key)
        return list(names) if names is not None else None

    def removed(self, record: dict, now: dict[str, str]) -> list[str]:
        key = (record.get("names", ""), now[NAMES])
        if key not in self._basis_gone:
            had = self.snapshot(record) or []
            self._basis_gone[key] = sorted(path for path in had if path and path not in now)
        return self._basis_gone[key]


class Basis:
    """One evaluation's captured test-impact evidence, held in memory for that evaluation only.

    Captured per tree and config: each unit's record path and raw-file digest, its status
    (ok, missing or corrupt at capture), a deep copy of its records, and the name lists
    those records reference. A verdict judged over one basis cannot be torn by another
    branch publishing records mid-evaluation, and names its basis digest so a fresh
    evaluation is recognisably a different one.
    """

    def __init__(self, captures: dict[str, _TreeBasis]) -> None:
        self.captures = captures
        self.digest = self._digest()

    def _digest(self) -> str:
        material = []
        for key in sorted(self.captures):
            captured = self.captures[key]
            units = []
            for (name, _command), unit in sorted(captured.units.items()):
                names: list[str] = sorted({captured.names_digests.get(record.get("names", ""), "")
                                           for record in unit.records if isinstance(record, dict)})
                units.append([name, unit.digest, unit.status, names])
            material.append([key, captured.config_digest, captured.traced, units,
                             sorted(captured.names_digests.items())])
        return hashlib.blake2b(json.dumps(material, sort_keys=True).encode(), digest_size=16).hexdigest()

    def _named(self, wanted: str, captured: _TreeBasis) -> list[str]:
        return sorted(name for (name, _command), unit in captured.units.items()
                      if unit.status == wanted or (wanted == "missing" and unit.status == "ok"
                                                    and not unit.records))

    def _named_everywhere(self, wanted: str) -> list[str]:
        names: set[str] = set()
        for captured in self.captures.values():
            names.update(self._named(wanted, captured))
        return sorted(names)

    def cold_units(self) -> list[str]:
        """Units with no usable record at capture in any captured tree: missing, or no records held."""
        return self._named_everywhere("missing")

    def corrupt_units(self, tree: str | None = None) -> list[str]:
        """Corrupt units in `tree`'s capture (the checkout when None), distinct from merely cold."""
        captured = self.captures.get(tree or "")
        return self._named("corrupt", captured) if captured is not None else []

    def refuse_corrupt(self, tree: str | None = None) -> None:
        """Refuse a hub evaluation over `tree`'s capture when a record there was unreadable at capture.

        A corrupt record reads as no record to the stale leg, which fails closed on its own;
        the hub counts would silently drop that unit's reads, so they refuse by name instead.
        Only `tree`'s own units fail closed: corruption captured only under another tree
        (a unit that tree never addressed) must not refuse this tree's counts.
        """
        if corrupt := self.corrupt_units(tree):
            raise ValueError("; ".join(
                f"record for unit {name} is unreadable; rerun it" for name in corrupt))

    def unit_status(self, name: str) -> str:
        """The capture status of `name` in the first captured tree that addresses it."""
        for captured in self.captures.values():
            for (unit_name, _command), unit in captured.units.items():
                if unit_name == name:
                    return unit.status
        return "missing"

    def changed_vs(self, other: Basis) -> list[str]:
        """Unit names whose captured record digest or status differs from `other`'s basis."""
        changed = set()
        for key in set(self.captures) | set(other.captures):
            mine = self.captures.get(key)
            theirs = other.captures.get(key)
            names = ({name for name, _command in mine.units} if mine else set()) | \
                ({name for name, _command in theirs.units} if theirs else set())
            for name in names:
                def fingerprint(captured: _TreeBasis | None, unit_name: str) -> tuple[str, str] | None:
                    found = [(unit.digest, unit.status) for (n, _c), unit in
                             (captured.units.items() if captured else []) if n == unit_name]
                    return found[0] if found else None

                if fingerprint(mine, name) != fingerprint(theirs, name):
                    changed.add(name)
        return sorted(changed)

    def describe(self) -> str:
        """The basis disclosure for gate output: digest and the cold and corrupt sets over every tree."""
        units = {name for captured in self.captures.values() for name, _command in captured.units}
        cold, corrupt = self.cold_units(), self._named_everywhere("corrupt")
        text = (f"basis {self.digest}: {len(units)} unit(s) captured, {len(cold)} cold "
                f"({', '.join(cold) or 'none'})")
        if corrupt:
            text += f", {len(corrupt)} corrupt ({', '.join(corrupt)})"
        return text

    def store_for(self, tree: str | None, config_text: str | None = None) -> Store | None:
        """The pinned store view for `tree`, or None when this basis captured no such tree.

        A config text whose digest differs from the captured one (a checkout edited since
        capture) also serves no pin: judging new units over old records would tear the
        other way. Callers fall back to a live store only in that case.
        """
        captured = self.captures.get(tree or "")
        if captured is None or captured.store is None:
            return None
        if config_text is not None and hashlib.blake2b(
                config_text.encode(), digest_size=16).hexdigest() != captured.config_digest:
            return None
        view = object.__new__(_PinnedStore)
        view.__dict__.update(captured.store.__dict__)
        view._basis_units = captured.units
        view._basis_names = captured.names_lists
        view._basis_gone = {}
        return view


def _capture_names(store: Store, records: list[dict],
                   names_lists: dict[str, list[str] | None], names_digests: dict[str, str],
                   shared_names: dict[Path, tuple[list[str] | None, str]]) -> None:
    """The name lists `records` reference, filled into this tree's dicts, each list read once per evaluation.

    `shared_names` is keyed by the resolved names-file path, so a key another tree already
    captured is served from memory: a publication between the trees' captures cannot tear
    the two apart over a list they share.
    """
    for record in records:
        if not isinstance(record, dict):
            continue
        key = record.get("names", "")
        if not key or key in names_lists:
            continue
        path = store.kept / "names" / key
        cached = shared_names.get(path)
        if cached is None:
            try:
                raw_names = path.read_bytes()
            except OSError:
                cached = (None, "")
            else:
                digest = hashlib.blake2b(raw_names, digest_size=16).hexdigest()
                try:
                    cached = ([name_ for name_ in raw_names.decode().split("\0") if name_], digest)
                except UnicodeDecodeError:
                    cached = (None, digest)
            shared_names[path] = cached
        names_lists[key], names_digests[key] = cached


def _capture_unit(store: Store, name: str, command: str,
                  names_lists: dict[str, list[str] | None], names_digests: dict[str, str],
                  shared_names: dict[Path, tuple[list[str] | None, str]]) -> _UnitBasis:
    """One unit's capture: raw bytes digested first, parsed second, so corrupt is corrupt, not cold.

    A missing or corrupt file keeps its per-leg meaning through an empty record list
    (stale and work: fail closed as no usable record; hub counts over a basis refuse by
    name, see `Basis.refuse_corrupt`), and its status stays named in the basis instead of
    dissolving into that emptiness. `parsed` needs no copy: it was created here and
    nothing else aliases it.
    """
    path = store.path(name, command)
    try:
        raw = path.read_bytes()
    except OSError:
        return _UnitBasis(path, "", "missing", [])
    digest = hashlib.blake2b(raw, digest_size=16).hexdigest()
    try:
        parsed = json.loads(raw)
    except ValueError:
        return _UnitBasis(path, digest, "corrupt", [])
    if not isinstance(parsed, list):
        return _UnitBasis(path, digest, "corrupt", [])
    _capture_names(store, parsed, names_lists, names_digests, shared_names)
    return _UnitBasis(path, digest, "ok", parsed)


def capture_basis(root: Path, trees: Iterable[str | None] = (None,)) -> Basis:
    """Capture the record files of every unit in every scope at each of `trees`, in memory only.

    No lock is taken and nothing is written beyond the store directories a Store already
    creates. One record identity is captured once for the whole evaluation and shared by
    every tree that addresses it: two trees read the same underlying file, so capturing it
    per tree would let a publication between the captures tear one evaluation into two
    vintages (and double the capture's memory). A record first read by a later tree is
    still frozen from that read on.
    """
    captures: dict[str, _TreeBasis] = {}
    shared_units: dict[Path, _UnitBasis] = {}
    shared_names: dict[Path, tuple[list[str] | None, str]] = {}
    for tree in trees:
        key = tree or ""
        if key in captures:
            continue
        text = settings(root, tree)
        if text is None:
            captures[key] = _TreeBasis(key, "", "", None, {}, {}, {})
            continue
        config = tomllib.loads(text)
        files = sorted(blobs(root, tree))
        store = Store(root, config)
        names_lists: dict[str, list[str] | None] = {}
        names_digests: dict[str, str] = {}
        addressed = {pair for scope in [None, *subscopes(config)]
                     for pair in units(config, files, scope).items()}
        captured_units: dict[tuple[str, str], _UnitBasis] = {}
        for pair in sorted(addressed):
            path = store.path(pair[0], pair[1])
            unit = shared_units.get(path)
            if unit is None:
                unit = _capture_unit(store, pair[0], pair[1], names_lists, names_digests, shared_names)
                shared_units[path] = unit
            else:
                _capture_names(store, unit.records, names_lists, names_digests, shared_names)
            captured_units[pair] = unit
        captures[key] = _TreeBasis(
            key, hashlib.blake2b(text.encode(), digest_size=16).hexdigest(), store.traced, store,
            captured_units, names_lists, names_digests)
    return Basis(captures)


def cleaned_env(base: Mapping[str, str] | None = None,
                overrides: Mapping[str, str] | None = None) -> dict[str, str]:
    """`base` (else os.environ) plus `overrides`, with every git-steering variable taken out."""
    env = {name: value for name, value in (os.environ if base is None else base).items()
           if name not in GIT_STEERING_VARS}
    env.update({name: value for name, value in (overrides or {}).items()
                if name not in GIT_STEERING_VARS})
    return env


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True,
                          env=cleaned_env()).stdout


def regular(root: Path, name: str) -> bool:
    """Whether `name` in `root` is a file or a symlink and not a directory. An untracked nested checkout
    is listed by git as one directory entry, and it holds nothing of this checkout."""
    path = root / name
    return os.path.lexists(path) and (path.is_symlink() or not path.is_dir())


def listed(root: Path) -> list[str]:
    """Every file of the checkout that git tracks or would track, as it is on disk."""
    names = git(root, "ls-files", "-co", "--exclude-standard", "-z").split("\0")
    return sorted({name for name in names if name and regular(root, name)})


def file_id(root: Path, name: str, indexed_mode: str | None) -> str:
    """A file's mode and the id git gives its content, so a chmod reruns its readers as a rewrite does."""
    path = root / name
    if path.is_symlink():
        data = os.fsencode(os.readlink(path))
        return "120000:" + hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()
    mode = indexed_mode or ("100755" if path.stat().st_mode & 0o100 else "100644")
    return f"{mode}:{git(root, 'hash-object', f'--path={name}', '--', name).strip()}"


def blobs(root: Path, tree: str | None = None) -> dict[str, str]:
    """Each file's mode and content id: of commit `tree`, or of the checkout as it is on disk."""
    if tree:
        rows = (row.split("\t", 1) for row in git(root, "ls-tree", "-r", "-z", tree).split("\0") if row)
        return {name: f"{meta.split()[0]}:{meta.split()[2]}" for meta, name in rows
                if meta.split()[1] == "blob"}  # a gitlink's mode and sha say nothing of a file's content
    rows = (row.split("\t", 1) for row in git(root, "ls-files", "-s", "-z").split("\0") if row)
    found = {name: f"{meta.split()[0]}:{meta.split()[1]}" for meta, name in rows if meta.split()[0] != "160000"}
    edited = git(root, "diff-files", "--name-only", "-z").split("\0") + git(root, "ls-files", "-o", "--exclude-standard", "-z").split("\0")
    edits = sorted(set(filter(None, edited)))
    tracks_mode = not edits or git(root, "config", "--type=bool", "--default=true", "--get", "core.filemode").strip() == "true"
    for name in edits:
        if not os.path.lexists(root / name):
            found[name] = ""
        elif regular(root, name):
            indexed_mode = None if tracks_mode else (found.get(name, "100644").split(":", 1)[0])
            found[name] = file_id(root, name, indexed_mode)
        else:
            found.pop(name, None)  # a nested checkout is no file of this tree
    return {name: found[name] for name in sorted(found) if found[name]}


def state(found: dict[str, str]) -> dict[str, str]:
    """The blob ids, and per directory (`dir/`) a hash of the names in it, so a file added or removed changes
    the list of names of the directory that held it."""
    files = sorted(found)
    found = dict(found)
    children: dict[str, set[str]] = {}
    for name in files:
        parts = name.split("/")
        for depth in range(len(parts)):
            children.setdefault("/".join(parts[:depth]) + "/", set()).add(parts[depth])
    for folder, names in children.items():
        found[folder.lstrip("/") or "./"] = hashlib.blake2b("\0".join(sorted(names)).encode(), digest_size=16).hexdigest()
    found[NAMES] = hashlib.blake2b("\0".join(files).encode(), digest_size=16).hexdigest()
    return found


def match(path: str, glob: str) -> bool:
    """Standard glob semantics: `*` and `?` match within a `/`-separated segment, `**` crosses it.
    fnmatch lets `*` cross, which surprised a second repo: `tests/test_*.py` matched
    `tests/test_utils/__init__.py`. A `**` that shares its segment is a `*`."""
    @cache
    def take(rest: tuple[str, ...], left: tuple[str, ...]) -> bool:
        if not left:
            return not rest
        if left[0] == "**":
            return take(rest, left[1:]) or (bool(rest) and take(rest[1:], left))
        return bool(rest) and fnmatch.fnmatchcase(rest[0], left[0]) and take(rest[1:], left[1:])

    return take(tuple(path.split("/")), tuple(glob.split("/")))


def _file_members(entries: list[dict], files: list[str]) -> list[tuple[dict, list[str]]]:
    """Expand file units once; an opted-in fallback yields only files no other unit selects."""
    fallbacks = [entry for entry in entries if entry.get("exclude_units")]
    if len(fallbacks) > 1:
        raise ValueError("only one exclude_units fallback is allowed in a unit scope")
    memberships: dict[str, list[dict]] = {}
    for entry in entries:
        if "files" not in entry:
            continue
        for name in files:
            if (any(match(name, glob) for glob in entry["files"])
                    and not any(match(name, glob) for glob in entry.get("exclude", ()))):
                memberships.setdefault(name, []).append(entry)
    for name, owners in memberships.items():
        specialized = [owner for owner in owners if not owner.get("exclude_units")]
        if len(specialized) > 1:
            raise ValueError(f"{name}: selected by overlapping file units")
    return [(entry, [name for name, owners in memberships.items()
                     if any(owner is entry for owner in owners) and (not entry.get("exclude_units")
                                             or all(owner is entry for owner in owners))])
            for entry in entries if "files" in entry]


def units(config: dict, files: list[str], inside: str | None = None) -> dict[str, str]:
    """Each unit's name and command; a `files` entry makes one unit per matching file, named after it.
    Only the units that run inside the unit named `inside`, or with none, only the ones that run here."""
    found: dict[str, str] = {}
    entries = [entry for entry in config.get("unit", []) if entry.get("inside") == inside]
    members = _file_members(entries, files)
    for entry in entries:
        if "files" in entry:
            names = next(names for owner, names in members if owner is entry)
            for name in names:
                found[name] = entry["run"].replace("{file}", shlex.quote(name))
        else:
            found[entry["name"]] = entry["run"]
    return found



def _blob_text(root: Path, sha: str) -> str | None:
    """The text of a recorded blob id, or None when git no longer holds it (gc) or cannot read it."""
    shown = subprocess.run(["git", "-C", str(root), "cat-file", "blob", sha], capture_output=True,
                           check=False, env=cleaned_env())
    return shown.stdout.decode("utf-8", "replace") if shown.returncode == 0 else None


def _blob_text_cached(root: Path, sha: str, cache: dict[str, str | None] | None) -> str | None:
    """`_blob_text` remembered by blob id: one hub blob is fetched once per Store, not once per reader."""
    if cache is None:
        return _blob_text(root, sha)
    if sha not in cache:
        cache[sha] = _blob_text(root, sha)
    return cache[sha]


def _blob_diff(root: Path, old_sha: str, new_sha: str,
               cache: dict[tuple[str, str], str | None] | None) -> str | None:
    """The zero-context diff of two blobs, or None when git cannot diff them; remembered by blob pair."""
    key = (old_sha, new_sha)
    if cache is not None and key in cache:
        return cache[key]
    diff = subprocess.run(["git", "-C", str(root), "diff", "--unified=0", "--no-color", "--no-ext-diff",
                           "--no-textconv", old_sha, new_sha], capture_output=True, text=True,
                          check=False, env=cleaned_env())
    text = diff.stdout if diff.returncode == 0 else None
    if cache is not None:
        cache[key] = text
    return text



def times_move(folder: Path) -> bool:
    """Check both content reads and directory listings before trusting access times."""
    with tempfile.TemporaryDirectory(dir=folder) as directory:
        listing = Path(directory)
        probe = listing / "probe"
        probe.write_bytes(b"probe")
        os.utime(probe, (OLD, probe.stat().st_mtime))
        os.utime(listing, (OLD, listing.stat().st_mtime))
        probe.read_bytes()
        list(listing.iterdir())
        return was_read(probe) and was_read(listing)


def commit_all(slot: Path, message: str) -> None:
    """Commit what the clone holds beyond its HEAD, with no hook, signature or identity of the machine's."""
    git(slot, "add", "-A")
    if git(slot, "status", "--porcelain"):
        git(slot, "-c", "user.name=test-impact", "-c", "user.email=test-impact@localhost", "-c", "commit.gpgsign=false",
            "-c", "core.hooksPath=/dev/null", "commit", "-q", "--no-verify", "-m", message)


def sweep(slot: Path, names: set[str], keep: list[str]) -> None:
    """Remove from the clone what is not a file of the checkout, ignored files too: a cache one unit left
    (a .pyc) would answer the next unit's read with no file being read. `keep` names what may stay."""
    folders = {str(parent) for name in names for parent in Path(name).parents}
    for folder, subfolders, files in os.walk(slot):
        inside = Path(folder).relative_to(slot)
        for name in [*subfolders, *files]:
            path = (inside / name).as_posix()
            if path == ".git" or any(match(path, glob) for glob in keep):
                subfolders[:] = [sub for sub in subfolders if sub != name]
            elif path not in names and path not in folders:  # a tracked link to a directory is a name
                target = slot / path
                shutil.rmtree(target) if target.is_dir() and not target.is_symlink() else target.unlink()
                subfolders[:] = [sub for sub in subfolders if sub != name]


class SnapshotChanged(RuntimeError):
    pass


def sync_file(source: Path, target: Path, blob: str) -> float:
    mtime = 0.0
    if source.is_symlink() or not target.is_file() or target.is_symlink() or not filecmp.cmp(source, target, shallow=False):
        target.parent.mkdir(parents=True, exist_ok=True)
        if os.path.lexists(target):
            target.unlink()
        shutil.copy2(source, target, follow_symlinks=False)
        mtime = os.lstat(target).st_mtime
    if not target.is_symlink():
        mode = target.stat().st_mode
        wanted = mode | 0o100 if blob.startswith("100755:") else mode & ~0o111
        if mode != wanted:
            target.chmod(wanted)
    return mtime


def _discard_slot(slot: Path) -> None:
    """Remove a slot clone whole: a half-synced clone cannot be trusted field by field."""
    if slot.is_dir() and not slot.is_symlink():
        shutil.rmtree(slot)
    elif os.path.lexists(slot):
        slot.unlink()


def _slot_healthy(slot: Path) -> bool:
    """Whether an existing slot can be synced where it stands.

    Healthy means git resolves its directory, HEAD or BASE verifies, and no index or HEAD lock sits
    there. The caller holds this slot's lock and owns its git, so a lock file here is a crashed
    holder's, never a live one's; anything unhealthy is discarded and rebuilt by the caller.
    """
    if not slot.is_dir():
        return False
    resolved = subprocess.run(["git", "-C", str(slot), "rev-parse", "--absolute-git-dir"],
                              capture_output=True, text=True, check=False, env=cleaned_env())
    if resolved.returncode != 0:
        return False
    git_dir = Path(resolved.stdout.strip())
    if (git_dir / "index.lock").exists() or (git_dir / "HEAD.lock").exists():
        return False
    return any(
        (verified := subprocess.run(["git", "-C", str(slot), "rev-parse", "-q", "--verify", ref],
                                     capture_output=True, text=True, check=False, env=cleaned_env())).returncode == 0
        and verified.stdout.strip()
        for ref in ("HEAD", BASE))


def _sync_once(slot: Path, root: Path, files: list[str], keep: list[str], now: dict[str, str]) -> None:
    """One sync attempt: discard an unhealthy slot on sight, build a missing one atomically, then match it."""
    file_names = files
    if os.path.lexists(slot) and not _slot_healthy(slot):
        _discard_slot(slot)
    fresh = not os.path.lexists(slot)
    if fresh:
        slot.parent.mkdir(parents=True, exist_ok=True)
        # Build beside the slot and rename in only when complete, so a crash mid-clone leaves .tmp
        # litter for sync() to remove, never a canonical slot whose .git alone looked finished.
        building = slot.parent / f".tmp-{slot.name}-{os.getpid()}-{time.time_ns()}"
        try:
            # No template: the machine's hooks have no place in a clone that only runs tests.
            subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", "--template=", str(root),
                            str(building)], check=True, env=cleaned_env())
            # A reset access time moves the change time, and git would read every file to see what changed.
            git(building, "config", "core.trustctime", "false")
            # Background maintenance after a fetch or a checkout reads the index while a unit is being traced.
            git(building, "config", "gc.auto", "0")
            git(building, "config", "maintenance.auto", "false")
            # Only this slot's holder builds here, so a slot appearing now is debris to replace.
            if os.path.lexists(slot):
                _discard_slot(slot)
            os.rename(building, slot)
        except BaseException:
            shutil.rmtree(building, ignore_errors=True)
            raise
    head = git(root, "rev-parse", "HEAD").strip()
    was = subprocess.run(["git", "-C", str(slot), "rev-parse", "-q", "--verify", BASE], capture_output=True,
                         text=True, check=False, env=cleaned_env())
    moved = fresh or was.stdout.strip() != head
    common = (root / git(root, "rev-parse", "--git-common-dir").strip()).resolve()
    git(slot, "fetch", "-q", "--no-tags", str(common), "+refs/remotes/origin/*:refs/remotes/origin/*")
    if moved:
        git(slot, "checkout", "-q", "-f", "--detach", head)
        git(slot, "update-ref", BASE, head)
    else:
        git(slot, "reset", "-q", "--soft", head)  # the last run's commit on top goes; its files stay to be compared
    sweep(slot, set(files), keep)
    newest = time.time() if moved else 0.0
    if in_unit(root):
        if git(slot, "status", "--porcelain"):
            git(slot, "reset", "-q", "--hard", head)
            newest = time.time()
        files = []
    for name in files:
        newest = max(newest, sync_file(root / name, slot / name, now[name]))
    # Files written in the same second as git's index look changed to it, and it reads them to check.
    time.sleep(max(0.0, min(1.1, newest + 1.1 - time.time())))
    commit_all(slot, "the checkout's uncommitted files")
    # The caller can edit the checkout between selecting units and preparing a slot.
    if blobs(slot, "HEAD") != {name: now[name] for name in file_names}:
        raise SnapshotChanged("checkout changed while preparing the test clone")
    subprocess.run(["git", "-C", str(slot), "update-index", "-q", "--refresh"], check=False, capture_output=True,
                   env=cleaned_env())


def sync(slot: Path, root: Path, files: list[str], keep: list[str], now: dict[str, str]) -> None:
    """Make the clone at `slot` match the checkout, discarding a corrupt clone and retrying once.

    The match is the checkout's commit, its refs, and every uncommitted file, which a commit on top
    holds, so a unit can take any file from git (`git archive HEAD`) without reading it. A checkout
    that is a unit's clone has every file committed already, and is not read: a read there would
    count as that unit's. A git failure discards the slot and retries the whole sync once from a
    fresh clone, so corruption heals itself; a second failure propagates chained from the first, so
    both commands stay visible in the traceback, and a checkout that changed mid-sync
    (`SnapshotChanged`) is no corruption and is never retried.
    """
    # Litter from a process killed mid-clone. Only this slot's: another run may be building another
    # number in the same directory, and its half-built clone is not this holder's to remove.
    if slot.parent.is_dir():
        for litter in slot.parent.glob(f".tmp-{slot.name}-*"):
            with contextlib.suppress(OSError):
                _discard_slot(litter)
    first_failure: subprocess.CalledProcessError | None = None
    for attempt in range(2):
        try:
            _sync_once(slot, root, files, keep, now)
            return
        except subprocess.CalledProcessError as error:
            if attempt:
                raise error from first_failure
            first_failure = error
            _discard_slot(slot)


def acquire_slot(slots: Path) -> tuple[int, Any]:
    """The lowest free slot number and the handle holding its lock, to close when its tenure ends.

    Probing with LOCK_NB needs no allocator lock: the kernel hands each number to one holder.
    flock is released by the OS when the holder dies, so a crashed run leaves no stale lock to clear.
    """
    for number in range(SLOTS):
        handle = (slots / f"{number}.lock").open("a+")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            continue
        return number, handle
    raise RuntimeError(f"test-impact: all {SLOTS} slots in {slots} are in use; "
                       "wait for a run holding one to finish")


def set_back(paths: list[Path], still: float = 0.15) -> None:
    """Give each path an access time that a read will move."""
    # A time that SETTLE did not wait out moves again shortly after, so set the times back until they stay
    # back for `still` seconds.
    for _ in range(20):
        for path in paths:
            with contextlib.suppress(OSError):
                os.utime(path, (OLD, os.lstat(path).st_mtime), follow_symlinks=False)
        time.sleep(still)
        paths = [path for path in paths if was_read(path)]
        if not paths:
            break


def was_read(path: Path) -> bool:
    return os.path.lexists(path) and os.lstat(path).st_atime > OLD + 1


def in_unit(root: Path) -> bool:
    """Whether `root` is the clone a unit is running in: a repository one of its tests made is not."""
    clone = os.environ.get("TEST_IMPACT_ROOT")
    return bool(clone and os.environ.get("TEST_IMPACT_READS") and os.path.exists(clone) and os.path.samefile(root, clone))


def committed(root: Path) -> list[str]:
    """Every file and directory (`dir/`) of the checkout's commit, asked of git in a way that reads no file and no index."""
    names = [name for name in git(root, "ls-tree", "-r", "-z", "--name-only", "HEAD").split("\0") if name]
    return sorted({*names, *(str(parent) + "/" for name in names for parent in Path(name).parents)})


def copy_checkout(root: Path, copy: Path) -> None:
    """A copy at `copy` of what `git add -A` would commit of the checkout at `root`, for a test that runs in one.

    Inside a unit the files come from git, so the copy is not a read of every file; mark_unread() and
    report_reads() then tell which of them the test read. Outside one, they are copied as they are on disk.
    """
    copy.mkdir(parents=True, exist_ok=True)
    if not in_unit(root):
        for name in listed(root):
            (copy / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / name, copy / name, follow_symlinks=False)
        return
    with subprocess.Popen(["git", "-C", str(root), "archive", "HEAD"], stdout=subprocess.PIPE,
                          env=cleaned_env()) as archive:
        subprocess.run(["tar", "-x", "-C", str(copy)], stdin=archive.stdout, check=True, env=cleaned_env())
    if archive.returncode:
        raise subprocess.CalledProcessError(archive.returncode, archive.args)


def mark_unread(root: Path, copy: Path) -> None:
    """From here on a read in the copy counts. Call it once the copy is set up: after a step that reads all of
    it for no result of its own (`git add`), and before the first step whose reads a test depends on."""
    if in_unit(root):
        # Every file of the copy was written a moment ago, so the late moves get longer to stop than in a clone.
        time.sleep(SETTLE)
        set_back([copy / name for name in committed(root)], still=SETTLE / 2.5 or 0.15)


class Head(NamedTuple):
    """The commit a copy was taken from: its second, and each file's mode and content id there."""

    taken: int
    blobs: dict[str, str]


def copy_written(root: Path, copy: Path, name: str, stamp: os.stat_result, head: Head) -> bool:
    """Whether the test wrote this copy file: its mtime left the commit's second, or, in that second,
    its content or mode is no longer the commit's."""
    if int(stamp.st_mtime) != head.taken:
        return True
    entry = head.blobs.get(name)
    if entry is None:
        return False
    mode, blob = entry.split(":", 1)
    path = copy / name
    if os.path.islink(path) or mode == "120000":
        try:
            target = subprocess.run(["git", "-C", str(root), "show", f"HEAD:{name}"],
                                    capture_output=True, check=True, env=cleaned_env()).stdout.decode()
            return os.readlink(path) != target
        except (OSError, subprocess.CalledProcessError, UnicodeDecodeError):
            return True
    if not path.is_file() or bool(stamp.st_mode & 0o100) != (mode == "100755"):
        return True
    digest = hashlib.sha1(usedforsecurity=False)
    digest.update(b"blob %d\0" % stamp.st_size)
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return True
    return digest.hexdigest() != blob


def report_reads(root: Path, copy: Path) -> None:
    """Tell test-impact what was read in the copy since it was made or marked; call it before the copy goes."""
    if in_unit(root):
        # A file the test wrote in the copy counts too: what it holds now came from the checkout's file. Every
        # other file still has the time of the commit it was taken from. In that commit's own second the
        # mtime cannot tell a written file from an untouched one, so there the content decides.
        taken = int(git(root, "show", "-s", "--format=%ct", "HEAD"))
        names = committed(root)
        # Snapshot first: comparing contents below reads copy files, which would move their access times.
        stamps = {name: os.lstat(copy / name) for name in names if os.path.lexists(copy / name)}
        head = Head(taken, blobs(root, "HEAD"))
        read = [name for name in names if name in stamps and (stamps[name].st_atime > OLD + 1
                or (not name.endswith("/") and copy_written(root, copy, name, stamps[name], head)))]
        with open(os.environ["TEST_IMPACT_READS"], "a") as out:
            out.write("".join(f"{name}\n" for name in read))


def scramble(slot: Path, root: Path, keep: set[str], files: list[str]) -> set[str]:
    """For `prove`: in the clone, every file outside `keep` gets content no unit can use, and HEAD holds that.
    Returns the files that now hold it."""
    scrambled = set()
    for name in files:
        target = slot / name
        # git's own files stay: a clone that ignores nothing would commit the caches a unit left in it.
        if target.is_symlink() or Path(name).name in (".gitignore", ".gitattributes"):
            continue
        if name in keep:
            if not filecmp.cmp(root / name, target, shallow=False):
                shutil.copy2(root / name, target)
        else:
            scrambled.add(name)
            if target.read_bytes() != SCRAMBLED:
                target.write_bytes(SCRAMBLED)
                os.utime(target, (OLD, OLD + 2))  # not the second git writes its index in, or git reads it to check
    commit_all(slot, "prove: every file that is not an input, scrambled")
    subprocess.run(["git", "-C", str(slot), "update-index", "-q", "--refresh"], check=False, capture_output=True,
                   env=cleaned_env())
    return scrambled


def limit(config: dict, name: str) -> float:
    """The seconds a unit may run: its own `timeout` when it is a named unit, else the config's, else TIMEOUT."""
    own = next((entry["timeout"] for entry in config.get("unit", []) if entry.get("name") == name and "timeout" in entry), None)
    return float(own if own is not None else config.get("timeout", TIMEOUT))


def descendants(root: int) -> list[int]:
    """The processes started under `root`, by what ps says of each one's parent."""
    listed = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True, check=False,
                            env=cleaned_env()).stdout
    children: dict[int, list[int]] = {}
    for pid, parent in (map(int, line.split()) for line in listed.splitlines() if len(line.split()) == 2):
        children.setdefault(parent, []).append(pid)
    found, queue = [], [root]
    while queue:
        found += (below := children.get(queue.pop(), []))
        queue += below
    return found


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def ended(command: str, seconds: float, **given: Any) -> int:
    """The exit status of a shell command, 124 when it is stopped for running past `seconds`. It is asked to
    end first, so a runner's own trap can stop what it started; a unit that hangs would hold its slot's lock
    for good, and later runs with it."""
    given["env"] = cleaned_env(given["env"]) if given.get("env") is not None else cleaned_env()
    with subprocess.Popen(command, shell=True, **given) as process:
        def stop() -> None:
            # Everything under the shell, listed while it still has a parent to be found by: a test left
            # running would go on reading and writing in a clone the next unit is given. The command keeps
            # the caller's session and process group: in one of its own, access times in the clone moved
            # late and units were recorded as reading files they had not (seen on macOS, cause not found).
            doomed = [process.pid, *descendants(process.pid)]
            for sig in (signal.SIGTERM, signal.SIGKILL):
                for pid in doomed:
                    with contextlib.suppress(ProcessLookupError, PermissionError):
                        os.kill(pid, sig)
                until = time.monotonic() + GRACE
                while time.monotonic() < until and (process.poll() is None or any(alive(pid) for pid in doomed[1:])):
                    time.sleep(0.05)

        try:
            return process.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            stop()
            given["stdout"].write(f"\ntest-impact: stopped, no end in {seconds:g} s\n")
            return 124


def removed(scratch: tempfile.TemporaryDirectory[str]) -> None:
    """Remove a unit's scratch directory as TemporaryDirectory does, which gives back the write permission a
    unit took from what it left. A process the unit started can outlive its shell and still be
    writing there (a server, a .pyc under PYTHONPYCACHEPREFIX), more so when runs overlap and the machine is
    slow, so removal can find a directory refilled between listing it and removing it. That one error is
    retried until GRACE runs out, then what is left stays for the system's temp cleanup; any other error is raised."""
    until = time.monotonic() + GRACE
    while True:
        try:
            scratch.cleanup()
            return
        except OSError as error:
            if error.errno != errno.ENOTEMPTY:
                raise
            if time.monotonic() >= until:
                return
            time.sleep(0.05)


def _clone_relative(path: str, slot: Path) -> str | None:
    """A recorded absolute path as a clone-relative one, or None when it is not in the clone.

    Coverage records the paths Python saw, which are under the slot as the command was given it; a
    symlinked scratch or checkout root can make that spelling differ from the slot's, so the resolved
    spelling is tried too. Anything still outside the clone (the interpreter's own libraries) is not
    a tracked file and proves nothing here.
    """
    for root in (slot, slot.resolve()):
        rel = os.path.relpath(path, root)
        if rel != ".." and not rel.startswith(".." + os.sep):
            return Path(rel).as_posix()
    return None


def _coverage_json_lines(report: object, slot: Path, tracked: set[str]) -> dict[str, list[int]]:
    """Executed lines from a coverage json report, filtered to tracked clone-relative Python files."""
    found: dict[str, list[int]] = {}
    files = report.get("files") if isinstance(report, Mapping) else None
    for path, info in (files or {}).items():
        rel = _clone_relative(str(path), slot)
        if rel is None or rel not in tracked or _file_suffix(rel) not in LINE_SUFFIXES:
            continue
        numbers = info.get("executed_lines") if isinstance(info, Mapping) else None
        lines = {int(number) for number in numbers or [] if isinstance(number, int)}
        lines.discard(0)
        source = slot / rel
        if source.is_file():
            total = len(source.read_bytes().splitlines())
            lines = {line for line in lines if line <= total}
        if lines:
            found[rel] = sorted(lines)
    return found


def _coverage_via_api(slot: Path, declared: Path, tracked: set[str]) -> tuple[dict[str, list[int]], bool] | None:
    """Executed lines via coverage's public combine+json route, or None when it cannot run here.

    The clone keeps its `.venv` ([env]/keep), whose interpreter ran the unit under coverage, so it
    has the package this process may not; a clone with no `.venv` (a kit repo running plain
    `python3`) falls back to this process's interpreter, whose combine fails cleanly when it has
    no coverage either. `coverage combine` merges the parallel data files with coverage's own
    logic and `coverage json` reports the plain executed set, including branch runs. None (a
    failed run, or an unreadable report) leaves the caller with no line data and whole-file
    invalidation."""
    python = slot / ".venv" / "bin" / "python"
    if not python.is_file():
        python = slot / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        python = Path(sys.executable)
    candidates = [declared] if declared.is_file() else []
    if declared.parent.is_dir():
        candidates += sorted(p for p in declared.parent.glob(declared.name + ".*") if p.is_file())
    if not candidates:
        return {}, False
    env = cleaned_env(overrides={"COVERAGE_FILE": str(declared)})
    out = declared.parent / "impact-coverage.json"
    for argv in ([str(python), "-m", "coverage", "combine"], [str(python), "-m", "coverage", "json", "-o", str(out)]):
        try:
            done = subprocess.run(argv, cwd=declared.parent, capture_output=True, text=True, timeout=120,
                                  check=False, env=env)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode != 0:
            return None
    try:
        report = json.loads(out.read_text())
    except (OSError, ValueError):
        return None
    return _coverage_json_lines(report, slot, tracked), True


def _coverage_lines(slot: Path, declared: Path, tracked: set[str]) -> tuple[dict[str, list[int]], bool]:
    """Executed lines from coverage's public route, or no lines when it cannot run.

    Missing, unreadable, or unsupported coverage leaves no line data, so callers retain the
    conservative whole-file rule. Coverage's private storage format is intentionally not read.
    """
    return _coverage_via_api(slot, declared, tracked) or ({}, False)


def _mapping(value: object) -> Mapping:
    """`value` when it is a mapping, else an empty one: a report is another tool's output."""
    return value if isinstance(value, Mapping) else {}


def _span_lines(start: object, end: object, total: int) -> range:
    """Lines `start`..`end` inclusive within a file of `total` lines, clamped to its end.

    Empty when `start` is no line; an `end` that is no line, or before `start`, counts as `start`.
    """
    if not isinstance(start, int) or start < 1:
        return range(0)
    if not isinstance(end, int) or end < start:
        end = start
    return range(start, min(end, total) + 1) if total else range(start, start + 1)


def _loc_lines(loc: Mapping, total: int) -> range:
    """The lines one istanbul location spans, from its start and end line numbers."""
    return _span_lines(_mapping(loc.get("start")).get("line"), _mapping(loc.get("end")).get("line"), total)


def _branch_lines(branch: Mapping, counts: object, total: int) -> set[int]:
    """Lines a taken branch outcome ran in a file of `total` lines.

    An outcome contributes its location's lines, or the branch's own line when its location
    carries none, as v8's empty locations do.
    """
    found: set[int] = set()
    raw_locations = branch.get("locations")
    locations: list[Any] = raw_locations if isinstance(raw_locations, list) else []
    for index, hits in enumerate(counts if isinstance(counts, list) else []):
        if not isinstance(hits, int) or hits <= 0:
            continue
        taken = _loc_lines(_mapping(locations[index] if index < len(locations) else {}), total)
        found.update(taken or _span_lines(branch.get("line"), branch.get("line"), total))
    return found


def _vitest_coverage_lines(report: object, slot: Path, tracked: set[str]) -> dict[str, list[int]]:
    """Executed lines from a vitest coverage-final report, filtered to tracked clone-relative JS files.

    The report maps each source path to istanbul data converted from v8 coverage: `statementMap`/
    `s` (each statement's line range and hit count), `branchMap`/`b` (each branch outcome's
    location and hits) and `fnMap`/`f` (each function's declaration line and hits). A line is
    executed when any of these saw a hit on it: a statement contributes every line it spans (a
    multi-line call or JSX element runs as one statement, so the run reached its later lines
    too), a taken branch contributes its outcome's lines - or the branch's own line when the
    outcome's location carries none, as v8's empty locations do - and a called function
    contributes its declaration line, which no statement range covers (a function declaration
    has no statement of its own). Lines past the file's end contribute nothing.
    """
    found: dict[str, list[int]] = {}
    for path, info in _mapping(report).items():
        entry = _mapping(info)
        rel = _clone_relative(str(entry.get("path") or path), slot)
        if rel is None or rel not in tracked or _file_suffix(rel) not in JS_SUFFIXES:
            continue
        source = slot / rel
        total = len(source.read_bytes().splitlines()) if source.is_file() else 0
        lines: set[int] = set()
        statements, branches = _mapping(entry.get("statementMap")), _mapping(entry.get("branchMap"))
        for statement_id, hits in _mapping(entry.get("s")).items():
            if isinstance(hits, int) and hits > 0:
                lines.update(_loc_lines(_mapping(statements.get(statement_id)), total))
        for branch_id, counts in _mapping(entry.get("b")).items():
            lines.update(_branch_lines(_mapping(branches.get(branch_id)), counts, total))
        functions = _mapping(entry.get("fnMap"))
        for function_id, hits in _mapping(entry.get("f")).items():
            if isinstance(hits, int) and hits > 0:
                function = _mapping(functions.get(function_id))
                declared = function.get("line") or _mapping(function.get("decl")).get("line") \
                    or _mapping(_mapping(function.get("decl")).get("start")).get("line")
                lines.update(_span_lines(declared, declared, total))
        if lines:
            found[rel] = sorted(lines)
    return found


def _js_coverage_lines(slot: Path, declared: Path, tracked: set[str]) -> tuple[dict[str, list[int]], bool]:
    """Executed JS lines per tracked file from the vitest report at `declared`.

    `declared` is the VITEST_COVERAGE_FILE a unit's [env] named (its {scratch} already
    substituted): the one coverage-final report the run left there. No file there is no data;
    a file that does not read as JSON contributes nothing, so the whole-file rule stands.
    """
    if not declared.is_file():
        return {}, False
    try:
        report = json.loads(declared.read_text())
    except (OSError, ValueError):
        return {}, True
    return _vitest_coverage_lines(report, slot, tracked), True


def traced(slot: Path, names: list[str], command: str, env: dict[str, str], log: Path, seconds: float = float("inf")) -> tuple[int, list[str], float, list[str], dict[str, list[int]], float | None]:  # noqa: PLR0913
    """Run one unit in its clone, which holds `names`, for at most `seconds`: its exit status, the paths it
    read, the seconds it took, the files and directories (`dir/`) of the clone it wrote to or removed, the
    executed lines coverage left when [env] declared COVERAGE_FILE or VITEST_COVERAGE_FILE ({} otherwise),
    and the seconds that reading them took (None when no coverage data was there to read)."""
    folders = sorted({str(parent) + "/" for name in names for parent in Path(name).parents})
    index = slot / ".git/index"  # no git call here: git maps its index into memory, and that moves the time again later
    paths = [slot / name for name in [*names, *folders]]
    set_back([index, *paths])
    written = [os.lstat(path).st_mtime_ns if os.path.lexists(path) else 0 for path in paths]
    scratch = tempfile.TemporaryDirectory(prefix="test-impact-")
    lines: dict[str, list[int]] = {}
    coverage_seconds: float | None = None
    try:
        with log.open("w") as out:
            reported = Path(scratch.name) / "reads"
            reported.touch()
            given = {key: value.replace("{scratch}", scratch.name) for key, value in env.items()}
            # Coverage in a child the unit starts (a helper, an xdist worker) starts itself from
            # COVERAGE_PROCESS_START; the config it needs is parallel-mode data beside the main
            # run's, so it is written here when the declared path is in this run's scratch - a path
            # naming a committed config is the caller's to own and is left alone.
            if given.get("COVERAGE_FILE"):
                start_file = Path(given.get("COVERAGE_PROCESS_START") or Path(scratch.name) / "process.ini")
                given["COVERAGE_PROCESS_START"] = str(start_file)
                if start_file.is_relative_to(scratch.name) and not start_file.exists():
                    start_file.write_text("[run]\nparallel = true\n")
            start = time.monotonic()
            code = ended(command.replace("{scratch}", scratch.name), seconds, cwd=slot, stdout=out, stderr=subprocess.STDOUT,
                         env=cleaned_env(overrides={**given, "TEST_IMPACT_READS": str(reported),
                                                    "TEST_IMPACT_ROOT": str(slot)}))
            seconds = time.monotonic() - start
            if code == 0 and given.get("COVERAGE_FILE"):
                tick = time.monotonic()
                lines, found = _coverage_lines(slot, Path(given["COVERAGE_FILE"]), set(names))
                coverage_seconds = time.monotonic() - tick if found else None
            if code == 0 and given.get("VITEST_COVERAGE_FILE"):
                tick = time.monotonic()
                js_lines, js_found = _js_coverage_lines(slot, Path(given["VITEST_COVERAGE_FILE"]), set(names))
                for path, nums in js_lines.items():
                    lines[path] = sorted(set(lines.get(path, [])) | set(nums))
                if js_found:
                    coverage_seconds = (coverage_seconds or 0.0) + time.monotonic() - tick
            said = {line.strip() for line in reported.read_text().split("\n")} - {""}
    finally:
        removed(scratch)
    read = {name for name in [*names, *folders] if was_read(slot / name)}
    if was_read(index):
        read.add(NAMES)
    wrote = [name for name, path, was in zip([*names, *folders], paths, written, strict=True)
             if was != (os.lstat(path).st_mtime_ns if os.path.lexists(path) else 0)]
    return code, sorted(read | {name if name == "./" else name.removeprefix("./") for name in said}), seconds, wrote, lines, coverage_seconds



def unit_inputs(store: Store, name: str, read: Iterable[str]) -> set[str]:
    """What a passing unit records: what it read and declared, less the files it only started on.

    A stamped file is read by every unit's `uv run`, and a change reruns the stamp unit, so recording it here
    would make every unit stale for a pyproject or uv.lock edit. A unit that reads it as data declares it.
    """
    inputs = set(read).union(store.inputs.get(name, ()))
    if name != store.stamp_unit and name not in store.stamp_kept:
        inputs -= store.stamp_files
    return inputs



def batch_templates(config: dict, files: list[str], inside: str | None = None) -> dict[str, tuple[str, str]]:
    """Each unit that may share a process with its directory's siblings: name -> (before the file, after it).

    A unit opts in with `batch = true` and names its file once, as `{file}`. Everything else runs one unit per
    process, which is what keeps a targeted record exact. `prove` does not batch: it scrambles per unit.
    """
    found: dict[str, tuple[str, str]] = {}
    entries = [entry for entry in config.get("unit", []) if entry.get("inside") == inside]
    for entry, names in _file_members(entries, files):
        if not entry.get("batch"):
            continue
        before, sep, after = entry["run"].partition("{file}")
        if sep:
            found.update({name: (before, after) for name in names})
    return found


def scheduled(wanted: dict[str, str], templates: dict[str, tuple[str, str]], config: dict) -> list[Job]:
    """The processes a run starts: one per unit, unless enough batchable units of one directory share a command."""
    policy = config.get("batch", {})
    least, most = int(policy.get("least", 4)), int(policy.get("most", 20))
    jobs: list[Job] = []
    groups: dict[tuple[str, str, str], list[str]] = {}
    for name, command in wanted.items():
        if name in templates:
            before, after = templates[name]
            groups.setdefault((str(Path(name).parent), before, after), []).append(name)
        else:
            jobs.append(Job((name,), command))
    for group in groups.values():
        group.sort()
        for start in range(0, len(group), most) if len(group) >= least else ():
            chunk = group[start:start + most]
            if len(chunk) < 2:
                jobs.extend(Job((name,), wanted[name]) for name in chunk)
                continue
            before, after = templates[chunk[0]]
            jobs.append(Job(tuple(chunk), before + " ".join(shlex.quote(name) for name in chunk) + after))
        if len(group) < least:
            jobs.extend(Job((name,), wanted[name]) for name in group)
    return jobs


def plan(config: dict, wanted: dict[str, str], store: Store, files: list[str], prove: bool) -> list[Job]:
    """The processes a run starts, slowest first; `prove` judges one unit's reads, so it never batches them."""
    templates = {} if prove else batch_templates(config, files)

    def slowest(job: Job) -> float:
        """The longest its members have taken; a job with a unit never timed goes first."""
        return max((next(iter(store.records(name, wanted[name])), {}).get("seconds", float("inf"))
                    for name in job.names), default=float("inf"))

    return sorted(scheduled(wanted, templates, config), key=lambda job: (-slowest(job), job.names[0]))


def record(store: Store, wanted: dict[str, str], job: Job, read: Iterable[str], seconds: float,  # noqa: PLR0913
           now: dict[str, str], lines: Mapping[str, Iterable[int]] | None = None,
           coverage_seconds: float | None = None) -> None:
    """One record per member of a passing job, its siblings' own files left out of its reads.

    A batch imports its siblings, so their files are not this unit's reads: keeping them would make every
    sibling edit rerun the batch. `prove` catches one that is both a sibling and a file the unit opens.
    The executed lines are filtered the same way, to this member's own inputs: a batch shares one
    coverage dataset, so a sibling test file's lines would otherwise be credited to every member.
    """
    siblings = set(job.names)
    for member in job.names:
        inputs = unit_inputs(store, member, set(read) - (siblings - {member}))
        # Coverage gives line numbers; a record stores ranges, so each line is its own range here
        # and Store.add merges the neighbours.
        own = {path: [[line, line] for line in nums] for path, nums in (lines or {}).items() if path in inputs}
        store.add(member, wanted[member], {path: now.get(path) for path in sorted(inputs)}, seconds, now,
                  lines=own or None)
        suffix = f" (+{coverage_seconds:.1f}s coverage)" if coverage_seconds is not None else ""
        print(f"pass {member} {seconds:.1f}s{suffix}", flush=True)


def _env_positive_int(name: str) -> int | None:
    """The positive integer in env `name`, or None when unset or not one: garbage is ignored, never fatal."""
    raw = os.environ.get(name)
    if raw is None:
        return None
    try:
        value = int(raw)
    except ValueError:
        return None
    return value if value > 0 else None


def worker_count(config: dict, planned: int) -> int:
    """Workers for a run: `jobs` and the planned count, capped by `max_processes` when set.

    On the config path half the CPUs cap workers too. TEST_IMPACT_JOBS and
    TEST_IMPACT_MAX_PROCESSES (positive integers) replace the config values, and an explicit
    override of either drops the half-CPU ceiling: the operator accepts that risk knowingly.
    """
    jobs_override = _env_positive_int("TEST_IMPACT_JOBS")
    cap_override = _env_positive_int("TEST_IMPACT_MAX_PROCESSES")
    jobs = jobs_override if jobs_override is not None else int(config.get("jobs", 4))
    limits = [jobs, max(planned, 1)]
    if jobs_override is None and cap_override is None:
        limits.append(max(os.cpu_count() or 1, 1) // 2)
    workers = max(1, min(limits))
    cap = cap_override if cap_override is not None else config.get("max_processes")
    if isinstance(cap, int) and not isinstance(cap, bool) and cap > 0:
        workers = max(1, min(workers, cap))
    return workers


def sharing(job: Job) -> str:
    """How many more units a failed batch's log covers."""
    return f" (and {len(job.names) - 1} more in one process)" if len(job.names) > 1 else ""


def run(root: Path, config: dict, store: Store, wanted: dict[str, str], now: dict[str, str], files: list[str],
        prove: bool = False) -> int:
    """Run each unit in a clone and record a pass; or, to prove, run it with every file its record does not
    list scrambled, which it must not notice. Returns how many failed."""
    slots = store.dir / "slots" / hashlib.blake2b(str(root).encode(), digest_size=6).hexdigest()
    (store.dir / "logs").mkdir(exist_ok=True)
    slots.mkdir(parents=True, exist_ok=True)
    # For a unit that runs units of its own (`run --inside`): where to keep their records, and whether to prove them.
    env = {**{key: str(value) for key, value in config.get("env", {}).items()},
           "TEST_IMPACT_STORE": str(store.kept), "TEST_IMPACT_PROVE": "1" if prove else ""}
    keep, names = list(config.get("keep", [])), set(files)
    # The slowest first, so the last worker to finish is not one that started a long job late. One iterator,
    # shared by the workers: each takes the next job, and next() on an iterator is atomic.
    planned = plan(config, wanted, store, files, prove)
    queue = iter(planned)
    failed: list[str] = []

    def worker() -> None:
        # No run-wide lock: a worker holds only its own slot's lock from here to its exit, so two
        # runs in one checkout overlap on disjoint numbers. Leftover slots past this run's numbers
        # stay harmless: health-checked on their next use.
        number, held_handle = acquire_slot(slots)
        slot = slots / str(number)
        quiet = None  # when the clone is as the checkout: the time by which no access time in it moves by itself
        try:
            for job in queue:
                name = job.names[0]
                if quiet is None:
                    sync(slot, root, files, keep, now)
                    quiet = time.monotonic() + SETTLE
                log = store.dir / "logs" / f"{slots.name}-{store.path(name, job.command).stem}.log"
                if prove:
                    inputs = set((held(store.records(name, wanted[name]), now, store, name) or {"inputs": {}})["inputs"])
                    # A stamped file is only read to start the unit: kept, since scrambling it would stop the run itself.
                    scrambled = scramble(slot, root, inputs | store.stamp_files, files)
                    quiet = time.monotonic() + SETTLE
                time.sleep(max(0.0, quiet - time.monotonic()))
                # Name the job before it runs, so a slow unit is not read as a hung run.
                print(f"run {name}{sharing(job)}", flush=True)
                code, read, seconds, wrote, lines, coverage_seconds = traced(
                    slot, files, job.command, env, log, max(limit(config, n) for n in job.names))
                if any(not path.endswith("/") for path in wrote):
                    quiet = None  # the next unit gets the files back as they were
                else:
                    sweep(slot, names, keep)
                    if wrote or NAMES in read:  # something was left in a directory, or git's index was read
                        quiet = time.monotonic() + SETTLE
                if prove:
                    # Only a scrambled file counts. A directory holds the names it held, so a listing the record
                    # lacks is nothing this run can judge, and on macOS a directory's time was seen to move in a
                    # unit that lists none.
                    strays = sorted(scrambled.intersection(read))
                    if code == 0 and not strays:
                        print(f"proved {name} {seconds:.1f}s", flush=True)
                        continue
                    failed.append(name)
                    why = f"read what its record does not list: {', '.join(strays[:10])}" if strays else "read nothing new"
                    tail = "\n".join(log.read_text(errors="replace").splitlines()[-30:]) if code else ""
                    print(f"unproved {name} (exit {code}, {why}){'; the end of ' + str(log) + ':' if code else ''}\n{tail}".rstrip(), flush=True)
                elif code == 0:
                    record(store, wanted, job, read, seconds, now, lines, coverage_seconds)
                else:
                    failed.extend(job.names)
                    tail = "\n".join(log.read_text(errors="replace").splitlines()[-30:])
                    print(f"fail {name} {seconds:.1f}s{sharing(job)} (exit {code}); the end of {log}:\n{tail}", flush=True)
        finally:
            held_handle.close()  # releases the slot flock; the OS does the same if this process dies

    # Each clone runs its own unit's subprocesses: half the host's CPUs keeps a 4-core Pi 400 at
    # two, where four made a pwsh start and a popup's 5 s poll miss under the load (issue #961).
    jobs = worker_count(config, len(planned))
    with ThreadPoolExecutor(max_workers=max(jobs, 1)) as pool:
        for outcome in [pool.submit(worker) for _ in range(jobs)]:
            outcome.result()
    return len(failed)


def _tree_names(root: Path, tree: str) -> list[str]:
    # -z: git quotes names with non-ASCII or special bytes, which would hide a nested config.
    shown = subprocess.run(["git", "-C", str(root), "ls-tree", "-r", "-z", "--name-only", tree],
                           capture_output=True, check=False, env=cleaned_env())
    return [name for name in shown.stdout.decode(errors="replace").split("\0") if name] \
        if shown.returncode == 0 else []


def _config_from_names(names: list[str]) -> str:
    nested = [name for name in names if name.count("/") == 1 and name.endswith("/" + CONFIG)]
    return CONFIG if CONFIG in names or len(nested) != 1 else nested[0]


def config_path(root: Path, tree: str | None = None) -> str:
    """The config's own location: at the root, else alone in a direct subdirectory.

    This generic tool cannot name that subdirectory: spelling it would make this base module read
    the folder that owns the config. A tree with a root config keeps the root contract.
    """
    if tree:
        return _config_from_names(_tree_names(root, tree))
    if (root / CONFIG).is_file():
        return CONFIG
    nested = sorted(path.relative_to(root).as_posix() for path in root.glob(f"*/{CONFIG}"))
    return nested[0] if len(nested) == 1 else CONFIG


def _fragment_home(folder: str) -> str:
    """The folder a config in `folder` keeps its fragments in: `test-impact.d/` beside it."""
    frag = CONFIG.removesuffix(".toml") + ".d"
    return f"{folder}/{frag}" if folder else frag


def _classify_fragments(names: Iterable[str], folder: str) -> tuple[list[str], list[str], list[str]]:
    """(direct, deep, outside) fragment paths among `names`, each relative to the checkout root.

    A fragment is a `.toml` file directly in the config folder's fragment folder. A `.toml` below
    that folder is deep; a fragment folder anywhere else holds fragments outside their folder.
    """
    frag = CONFIG.removesuffix(".toml") + ".d"
    direct: list[str] = []
    deep: list[str] = []
    outside: list[str] = []
    for name in sorted(set(names)):
        parts = name.split("/")
        if frag not in parts or not parts[-1].endswith(".toml"):
            continue
        at = parts.index(frag)
        if "/".join(parts[:at]) == folder:
            (direct if len(parts) - at == 2 else deep).append(name)
        else:
            outside.append(name)
    return direct, deep, outside


def _checkout_fragment_names(root: Path, folder: str) -> list[str]:
    """Fragment-looking paths on disk in the checkout.

    The config folder's fragment folder whole, plus the root's and each direct subdirectory's:
    config selection itself looks no deeper, so a stray fragment folder further down is not this
    config's to refuse.
    """
    frag = CONFIG.removesuffix(".toml") + ".d"
    found = set()
    for home in {_fragment_home(folder), frag, f"*/{frag}"}:
        for pattern in (f"{home}/*.toml", f"{home}/**/*.toml"):
            for path in root.glob(pattern):
                if path.is_file():
                    found.add(path.relative_to(root).as_posix())
    return sorted(found)


def _conflict_name(key: str, root_value: object, frag_value: object) -> str:
    """The first differing leaf under a restated scalar, sorted so the refusal is stable."""
    if isinstance(root_value, dict) and isinstance(frag_value, dict):
        for sub in sorted(set(root_value) | set(frag_value)):
            if root_value.get(sub) != frag_value.get(sub):
                return f"{key}.{sub}"
    return key


def _check_units(entries: object, origin: str, named: dict, file_units: dict) -> None:
    """Refuse duplicate units among `entries`, recording each in `named` or `file_units`.

    A name repeats nowhere in its scope, and no file unit repeats its files, command and
    excludes: either would let one spelling silently drop the other, record key and all.
    """
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        raise ValueError(f"{origin}: unit is not a list of [[unit]] entries")
    for entry in entries:
        if "name" in entry:
            key = (entry.get("inside"), str(entry["name"]))
            if key in named:
                raise ValueError(f"duplicate unit {entry['name']!r} in {origin} (already in {named[key]})")
            named[key] = origin
        elif "files" in entry:
            if not isinstance(entry["files"], list):
                raise ValueError(f"{origin}: a unit's files is not a list")
            if "exclude_units" in entry and not isinstance(entry["exclude_units"], bool):
                raise ValueError(f"{origin}: exclude_units must be true or false")
            file_key = (entry.get("inside"), tuple(entry["files"]), entry.get("run"),
                        tuple(entry.get("exclude", ())), entry.get("exclude_units", False))
            if file_key in file_units:
                raise ValueError(f"duplicate unit files={entry['files']!r} run={entry.get('run')!r} "
                                 f"in {origin} (already in {file_units[file_key]})")
            file_units[file_key] = origin
        else:
            raise ValueError(f"{origin}: a unit names neither name nor files")


def _fragment_config_text(path: str, root_text: str, fragments: list[tuple[str, str]]) -> str:
    """The root text with validated fragments' `[[unit]]` entries appended after it.

    A fragment carries `[[unit]]` only: any other key is a scalar, refused named, as a conflict
    when it restates the root's value differently.
    """
    root = tomllib.loads(root_text)
    named: dict[tuple[object, str], str] = {}
    file_units: dict[tuple[object, ...], str] = {}
    _check_units(root.get("unit", []), path, named, file_units)
    texts = [root_text]
    for name, text in fragments:
        frag = tomllib.loads(text)
        for key, value in frag.items():
            if key == "unit":
                continue
            if key in root and root[key] != value:
                leaf = _conflict_name(key, root[key], value)
                raise ValueError(f"{name}: conflicting scalar {leaf!r} differs from {path}; "
                                 "scalars stay in the root file")
            raise ValueError(f"{name}: {key!r} is not [[unit]]; fragments carry [[unit]] only "
                             f"and scalars stay in {path}")
        _check_units(frag.get("unit", []), name, named, file_units)
        texts.append(text)
    return "\n".join(text.rstrip("\n") for text in texts) + "\n"


def _settings_source(root: Path, tree: str | None) -> tuple[str, str | None, list[str], list[str], list[str], Any]:
    """(config path, root text, direct/deep/outside fragments, reader) for one mode.

    Tree mode reads through git (`ls-tree` names, `show` texts); checkout mode reads the disk,
    where a fragment symlinked out of its folder counts as outside it.
    """
    if tree:
        names = _tree_names(root, tree)
        path = _config_from_names(names)
        folder = path.rsplit("/", 1)[0] if "/" in path else ""

        def read(name: str) -> str:
            shown = subprocess.run(["git", "-C", str(root), "show", f"{tree}:{name}"], capture_output=True,
                                   text=True, check=False, env=cleaned_env())
            if shown.returncode != 0:
                raise ValueError(f"{name}: cannot read it from {tree}")
            return shown.stdout

        try:
            root_text: str | None = read(path)
        except ValueError:
            root_text = None
        direct, deep, outside = _classify_fragments(names, folder)
        return path, root_text, direct, deep, outside, read
    path = config_path(root)
    folder = path.rsplit("/", 1)[0] if "/" in path else ""
    root_text = (root / path).read_text() if (root / path).is_file() else None
    direct, deep, outside = _classify_fragments(_checkout_fragment_names(root, folder), folder)
    home_dir = (root / _fragment_home(folder)).resolve()
    for name in list(direct):
        candidate = root / name
        if candidate.is_symlink() and not candidate.resolve().is_relative_to(home_dir):
            direct.remove(name)
            outside.append(name)
    return path, root_text, direct, deep, outside, lambda name: (root / name).read_text()


def settings(root: Path, tree: str | None = None) -> str | None:
    """The selected config text in the checkout, or in commit `tree`; None when there is none.

    The one loader behind every config read: fragments directly in the config folder's
    `test-impact.d/` folder merge their `[[unit]]` entries into this text, in either mode,
    while every scalar stays in the root file. Deep or out-of-folder fragments, conflicting
    scalars and duplicate units refuse (see `_fragment_config_text`), and so does a tree
    holding fragments but no root file: the old single-file read returned None there, dropping
    every unit the fragments named. With no fragments the root text is returned as it stands.
    """
    path, root_text, direct, deep, outside, read = _settings_source(root, tree)
    folder = path.rsplit("/", 1)[0] if "/" in path else ""
    home = _fragment_home(folder)
    if deep:
        raise ValueError(f"{deep[0]}: fragment deeper than one level below {home}; "
                         f"fragments sit directly in {home}")
    if root_text is None:
        if direct or outside:
            present = ", ".join(sorted([*direct, *outside]))
            raise ValueError(f"{path}: fragments {present} but no root config file; a fragment-only "
                             f"tree refuses rather than dropping its units, since scalars stay in {path}")
        return None
    if outside:
        raise ValueError(f"{outside[0]}: fragment outside its folder ({folder or '.'}); "
                         f"fragments sit in {home}")
    if not direct:
        _check_units(tomllib.loads(root_text).get("unit", []), path, {}, {})
        return root_text
    return _fragment_config_text(path, root_text, [(name, read(name)) for name in direct])


def config_label(root: Path, tree: str | None = None) -> str:
    return config_path(root, tree)


def extra_gate(root: Path, tree: str | None = None) -> tuple[str, list[str]] | None:
    """The extra gate in the selected config of commit `tree`, or of the checkout when no tree is given:
    (source prefix, smoke argv), or None when the gate does not run. Callers pass the base tree, so a
    candidate cannot author its own evidence rule by rewriting its config.

    A tree naming no [extra_gates] section has no gate (None). In checkout mode a missing section refuses:
    the caller asked in a checkout, so a gate is expected there, and passing silently would read as disabled.
    A present section runs unless `enabled = false` is explicit, the one silent skip. An enabled section
    missing a required key refuses naming it; the smoke command must be a non-empty argv list."""
    text = settings(root, tree)
    section = tomllib.loads(text).get("extra_gates") if text else None
    if section is None:
        if tree:
            return None
        raise ValueError(f"{config_label(root, tree)}: [extra_gates] is missing, so the extra gate cannot be checked")
    if not isinstance(section, dict):
        raise ValueError(f"{config_label(root, tree)}: [extra_gates] is not a table")
    enabled = section.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError(f"{config_label(root, tree)}: [extra_gates] enabled is not a boolean")
    if not enabled:
        return None
    source = section.get("source")
    if not source:
        raise ValueError(f"{config_label(root, tree)}: [extra_gates] source is missing, so the extra gate cannot be checked")
    if not isinstance(source, str):
        raise ValueError(f"{config_label(root, tree)}: [extra_gates] source is not a path")
    smoke = section.get("smoke")
    if not smoke:
        raise ValueError(f"{config_label(root, tree)}: [extra_gates] smoke is missing, so the extra gate cannot be checked")
    if not isinstance(smoke, list) or not all(isinstance(word, str) and word for word in smoke):
        raise ValueError(f"{config_label(root, tree)}: [extra_gates] smoke is not a command list")
    return source, list(smoke)


def _host_key() -> str:
    return f"{platform.node()}|{platform.system()}|{platform.machine()}"


def _interpreter_key() -> str:
    # platform.implementation() is platform.python_implementation() on current Pythons.
    return f"{platform.python_version()}|{platform.python_implementation()}"



DOCKER_REMEDY = "start Docker Desktop or colima start"  # the remedy tests/container/run.sh names for a dead engine


def _run_probe(argv: list[str], cwd: Path, timeout: float = 15) -> subprocess.CompletedProcess[str]:
    """One read-only probe process, through this seam so tests can stub argv results.

    A missing tool or a timeout is a failed probe (a non-zero result), never an exception a caller
    has to distinguish from the tool answering badly.
    """
    try:
        return subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout,
                              check=False, env=cleaned_env())
    except (OSError, subprocess.TimeoutExpired) as error:
        return subprocess.CompletedProcess(argv, 127, stdout="", stderr=str(error))


def _docker_daemon_problem(cwd: Path) -> str | None:
    if _run_probe(["docker", "info"], cwd).returncode != 0:
        return f"docker is unreachable: {DOCKER_REMEDY}"
    return None


def docker_daemon_problem() -> str | None:
    """Whether docker answers now, or the one problem naming its remedy; None when it answers."""
    return _docker_daemon_problem(Path.cwd())


def preflight(root: Path, config: dict, wanted: Mapping[str, str],
              tree_files: Iterable[str] | None = None) -> list[str]:
    """Read-only precondition problems for a run about to execute `wanted`, each naming its remedy.

    `wanted` is a name->command mapping: names drive the docker leg, commands the uv leg, and no
    other form can drive both. Docker is probed only when a wanted unit is a container launcher: a
    launcher (the `Store.launchers` derivation: a config entry carrying `inside`) in a config that
    declares `[preflight] docker_image`. A nested-suite launcher with no container image is not one,
    and probing Docker for it refuses runs that need no engine. The configured image
    only once the daemon answers. The uv cache is probed only when uv, pyproject.toml and uv.lock
    are all there and a wanted command runs uv, by a `--dry-run --offline` sync whose `Would
    download` line (or a non-zero exit) says the locked environment is not cached. Nothing here
    syncs, starts a service, writes state or probes DNS, and there is no switch to skip it.

    `tree_files`, when given (the pushed tree's names from `preflight_for_tree`), gates the uv leg
    on that tree's pyproject.toml/uv.lock presence; the dry-run itself still executes in `root`,
    whose cache is machine-level, so a pushed lockfile *content* change is not what is probed.
    This leg only ever surfaces a remedy - no verdict depends on it.
    """
    names, commands = set(wanted), [str(command) for command in wanted.values()]
    present = set(tree_files) if tree_files is not None else None
    problems: list[str] = []
    launchers = {entry["inside"] for entry in config.get("unit", []) if entry.get("inside")}
    section = config.get("preflight")
    if not isinstance(section, dict):
        section = {}
    image = section.get("docker_image")
    if names & launchers and isinstance(image, str) and image.strip():
        if problem := _docker_daemon_problem(root):
            problems.append(problem)
        elif _run_probe(["docker", "image", "inspect", image], root).returncode != 0:
            warm = section.get("docker_image_warm")
            remedy = (warm if isinstance(warm, str) and warm.strip()
                      else f"build the {image} image once before running")
            problems.append(f"docker image {image} is absent; warm it with: {remedy}")
    lockfiles = present if present is not None else {
        name for name in ("pyproject.toml", "uv.lock") if (root / name).is_file()}
    if (shutil.which("uv") and {"pyproject.toml", "uv.lock"} <= lockfiles
            and any(re.search(r"\buv\s+(?:run|sync)\b", command) for command in commands)):
        done = _run_probe(["uv", "sync", "--frozen", "--dry-run", "--offline"], root, timeout=60)
        if done.returncode != 0 or "Would download" in (done.stdout or "") + (done.stderr or ""):
            problems.append("the uv cache does not hold the locked environment; "
                            "run `uv sync --frozen` once with network")
    return problems


def preflight_for_tree(root: Path, tree: str) -> list[str]:
    """`preflight` for a commit: that tree's own config, with every unit of the tree wanted."""
    text = settings(root, tree)
    if text is None:
        return []
    config = tomllib.loads(text)
    found = blobs(root, tree)
    return preflight(root, config, units(config, sorted(found)), tree_files=set(found))



def launchers_at(root: Path, tree: str | None = None) -> set[str]:
    """The subscope launcher names of the checkout's, or of commit `tree`'s, selected config:
    the units an `inside` entry names, exactly as `Store.launchers` derives them."""
    text = settings(root, tree)
    if text is None:
        return set()
    config = tomllib.loads(text)
    return {entry["inside"] for entry in config.get("unit", []) if entry.get("inside")}


def _basis_store(root: Path, tree: str | None, config: dict, text: str,
                 basis: Basis | None) -> Store:
    """The pinned store for `tree` when `basis` captured it, else a live one (today's behaviour)."""
    if basis is not None and (pinned := basis.store_for(tree, text)) is not None:
        return pinned
    return Store(root, config)


def launcher_own_reasons(root: Path, tree: str | None = None, basis: Basis | None = None) -> dict[str, list[str]]:
    """Per launcher of the checkout or commit `tree`, why its own record is stale without any
    input an inside unit also read, so the push gate can tell a launcher's own change from
    staleness `pending` propagated from inside. Sharing is judged over each inside unit's
    newest record only (`reader_counts`' basis); an inside unit with no record shares nothing,
    and a launcher with no record blocks as unproven. Never parses stale reason strings."""
    text = settings(root, tree)
    if text is None:
        return {}
    found = blobs(root, tree)
    config = tomllib.loads(text)
    files = sorted(found)
    store, now = _basis_store(root, tree, config, text, basis), state(found)
    top = units(config, files)
    by_launcher: dict[str, list[str]] = {}
    for launcher in sorted(launchers_at(root, tree)):
        command = top.get(launcher)
        records = store.records(launcher, command) if command is not None else []
        if not records:
            by_launcher[launcher] = ["no passing run recorded"]
            continue
        why = stale(records, now, store, launcher)
        if why is None:
            by_launcher[launcher] = []
            continue
        shared: set[str] = set()
        for name, inside_command in units(config, files, launcher).items():
            inside_records = store.records(name, inside_command)
            if inside_records:
                shared.update(inside_records[0].get("inputs", {}))
        alone = sorted({path.removesuffix(" (removed)") for path in why} - shared)
        by_launcher[launcher] = alone
    return by_launcher


def _newest_reads(root: Path, tree: str | None = None,
                  basis: Basis | None = None) -> tuple[dict[str, str], dict[str, dict[str, str]]] | None:
    """The tree's `state()` and each top-level unit's newest record inputs, or None exactly as
    `stale_units`: no config, or a config whose units name no file there is. A unit with no
    record at all is absent, its reads unknown until it runs. The newest record is the one
    basis both counts below share (see `reader_counts`). Over a captured `basis`, a record
    corrupt at capture in `tree` refuses by name (`Basis.refuse_corrupt`): the hub counts must
    not silently drop that unit's reads, unlike the stale leg, which fails closed on its own.
    Corruption only in another captured tree's unit set does not refuse this tree."""
    text = settings(root, tree)
    if text is None:
        return None
    found = blobs(root, tree)
    config = tomllib.loads(text)
    files = sorted(found)
    all_units = units(config, files)
    if not all_units:
        return None
    if basis is not None:
        basis.refuse_corrupt(tree)
    store = _basis_store(root, tree, config, text, basis)
    reads: dict[str, dict[str, str]] = {}
    for name, command in sorted(all_units.items()):
        records = store.records(name, command)
        if records:
            reads[name] = records[0].get("inputs", {})
    return state(found), reads


def reader_counts(root: Path, tree: str | None = None,
                  basis: Basis | None = None) -> dict[str, list[str]] | None:
    """Each tracked file of the checkout or of commit `tree` mapped to the sorted top-level units
    whose newest record reads it; None without a config, exactly as stale_units. A unit counts as
    a reader of its own file, and a unit with no record at all is skipped rather than guessed at:
    its reads are unknown until it runs.

    The newest record (`records[0]`, the basis `radius` already uses) is the canonical basis,
    not whichever kept record happens to hold for the judged tree. `held()` vintage is a
    property of the tree being judged, so the same unit could count at one tree from an old
    record and at the next from a newer one, swinging a hub count by units nobody added or
    removed. The newest record is still a choice, but it is the most recent evidence of what
    the unit reads: refreshing a unit changes its count because its reads changed, and a unit
    that narrows its reads shows it immediately, at the next count.

    Display and cap share this one basis: the counts report prints from it and the push
    gate's cap refusal judges the same counts, so a cap can neither miss a newest reader
    nor resurrect one a newer record narrowed away. There is no union-over-kept basis for
    caps: that would keep counting a reader until its wide record aged out of the kept
    window, and the cap would refuse on reads the newest evidence says are gone.
    Staleness is the different question `held()` answers - whether any kept record still
    holds for this tree - and keeps its own basis. Over a captured basis a corrupt-at-capture
    record refuses by name instead of counting as absent (see `_newest_reads`); a live read
    keeps the old skip.
    """
    counted = _newest_reads(root, tree, basis)
    if counted is None:
        return None
    now, reads = counted
    files = sorted(name for name in now if not name.endswith("/") and name != NAMES)
    counts: dict[str, list[str]] = {name: [] for name in files}
    for name in sorted(reads):
        if name in counts:
            counts[name].append(name)
        for path in reads[name]:
            if path in counts and path != name:
                counts[path].append(name)
    return {path: sorted(units_) for path, units_ in counts.items()}


def dir_reader_counts(root: Path, tree: str | None = None,
                      basis: Basis | None = None) -> dict[str, list[str]] | None:
    """Each listing input of the checkout or of commit `tree` mapped to the sorted top-level
    units whose newest record records it: every `dir/` key of the tree's state (`./` for the
    root listing, `folder/` for a folder) and `:names` for the repo-wide name list; None
    without a config, exactly as `reader_counts`, whose newest-record basis this shares.
    A unit is listed under a folder only when its newest record holds that `dir/` input: a
    unit does not count for the folder its own file sits in, only for listings it took."""
    counted = _newest_reads(root, tree, basis)
    if counted is None:
        return None
    now, reads = counted
    listings = sorted(name for name in now if name.endswith("/") or name == NAMES)
    counts: dict[str, list[str]] = {name: [] for name in listings}
    for name in sorted(reads):
        for path in reads[name]:
            if path in counts:
                counts[path].append(name)
    return {path: sorted(units_) for path, units_ in counts.items()}




def stale_units(root: Path, tree: str | None = None, basis: Basis | None = None) -> dict[str, list[str]] | None:
    """Each stale unit of the checkout, or of commit `tree`, with its changed inputs; None without a config,
    or with one whose units name no file there is: no unit is stale then, and nothing was tested either.
    With `basis`, the records judged are the captured ones for `tree`."""
    text = settings(root, tree)
    if text is None:
        return None
    found = blobs(root, tree)
    config = tomllib.loads(text)
    files = sorted(found)
    all_units = units(config, files)
    store = _basis_store(root, tree, config, text, basis)
    return pending(config, all_units, store, state(found), files) if all_units else None


def work_report(root: Path, tree: str | None = None, basis: Basis | None = None) -> dict | None:
    """The judged tree's stale, covered, cold and smeared counts, or None exactly as `stale_units`.

    `smeared` covers stamp reasons only: listing-input precision is enforced inside
    `changed()` and has no separate count here. A cold unit (no record) is stale
    but never covered, so a smeared 0 over cold units claims nothing. Without a
    `basis` this report captures its own, so its covered count is read from the
    same records `pending` judged, never re-read a second time.
    """
    text = settings(root, tree)
    if text is None:
        return None
    found = blobs(root, tree)
    config = tomllib.loads(text)
    files = sorted(found)
    all_units = units(config, files)
    if not all_units:
        return None
    store = _basis_store(root, tree, config, text, basis or capture_basis(root, (tree,)))
    return _work_counts(config, all_units, store, state(found), files)


def _work_counts(config: dict, all_units: dict[str, str], store: Store, now: dict[str, str],
                 files: list[str]) -> dict:
    """`work_report`'s counts over units already judged for this tree; the `work` verb prints these."""
    why = pending(config, all_units, store, now, files)
    by_input: dict[str, int] = {}
    for paths in why.values():
        key = paths[0] if paths else "no passing run recorded"
        by_input[key] = by_input.get(key, 0) + 1
    covered = sum(1 for name, command in all_units.items() if store.records(name, command))
    # A nested suite's reason is a sentence, not a path, so it never reads as a stamp file.
    smeared = sum(1 for name, paths in why.items()
                  if name != store.stamp_unit and name not in store.stamp_kept and paths
                  and all(path.removesuffix(" (removed)") in store.stamp_files for path in paths))
    return {"units": len(all_units), "covered": covered, "cold": len(all_units) - covered,
            "stale": len(why), "smeared": smeared,
            "by_input": {key: by_input[key] for key in sorted(by_input)}}



# The runner that keeps a long job out of the terminal, and the line it writes for one. A catch-up is a job
# of its own, so two pushes never run the same units twice.
LONGRUN = Path(__file__).resolve().with_name("longrun.sh")

# The serial class every catch-up launches through (`longrun.sh start impact --serial impact:2 -- ...`):
# at most two catch-up runs host-wide at once, so concurrent checkouts cannot stack unbounded worker
# pools on one host. The class is per user/host (longrun's lock_path), never per checkout; `running()`
# below stays the per-checkout fast path ahead of this queue.
CATCHUP_SERIAL = "impact:2"

STARTED = re.compile(r"^longrun: impact in (.+?): .*impact\.py\b.* run\b")


def log_dir(root: Path) -> Path:
    """This checkout's longrun log directory, resolved as longrun.sh does: $LONGRUN_DIR, else the toplevel."""
    return Path(os.environ.get("LONGRUN_DIR") or root / ".agent-local/logs")


def job_alive(log: Path) -> bool:
    """longrun.sh's own test, so a job it would report dead is dead here too: <log>.pid holds the pid and
    the start time ps gave it; a killed job never writes .exit, and its pid may be reused since."""
    pid_file = log.with_name(log.name + ".pid")
    fields = pid_file.read_text(errors="replace").split(maxsplit=3) if pid_file.is_file() else []
    if len(fields) < 3 or not fields[0].isdigit():
        return False
    try:
        os.kill(int(fields[0]), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    if len(fields) < 4:
        return True
    started = subprocess.run(["ps", "-o", "lstart=", "-p", fields[0]], capture_output=True, text=True,
                             env=cleaned_env()).stdout
    return started.split() == fields[3].split()


def running(root: Path) -> tuple[Path, str] | None:
    """The newest `impact run` longrun started in this checkout and is still running, with its state line;
    None when the newest one there ended, so a caller can start a fresh run."""
    logs = log_dir(root)
    if not logs.is_dir():
        return None
    for log in sorted(logs.glob("impact-*.log"), key=lambda path: path.stat().st_mtime, reverse=True):
        try:
            state_line, command = log.read_text(errors="replace").splitlines()[:2]
        except (OSError, ValueError):
            continue
        match = STARTED.match(command)
        if not match or os.path.realpath(match[1]) != os.path.realpath(root):
            continue
        if log.with_name(log.name + ".exit").is_file() or not job_alive(log):
            return None
        return log, state_line
    return None


def start(root: Path) -> Path | None:
    """Start `impact run` through longrun's serial class and give its log; None when longrun would not start one."""
    done = subprocess.run([str(LONGRUN), "start", "impact", "--serial", CATCHUP_SERIAL, "--", sys.executable, "-B",
                           str(Path(__file__).resolve()), "run"],
                          cwd=root, capture_output=True, text=True, check=False, env=cleaned_env())
    found = re.search(r"log=(\S+)", done.stdout)
    return Path(found[1]) if found else None


def primary(root: Path) -> bool:
    """False in a linked worktree, whose branch content is its own business; dt's hook uses the same rule."""
    out = subprocess.run(["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-dir",
                          "--git-common-dir"], capture_output=True, text=True, env=cleaned_env())
    dirs = out.stdout.splitlines()
    return out.returncode != 0 or len(dirs) != 2 or os.path.realpath(dirs[0]) == os.path.realpath(dirs[1])


def catch_up(root: Path) -> int:
    """Start the queued run when this checkout has stale units, so a later push meets records and not a wall
    of units another merge invalidated. Silent when there is nothing to do, and one job at a time."""
    if not primary(root):
        return 0
    stale = stale_units(root)
    if not stale:
        return 0
    job = running(root)
    if job:
        print(f"test-impact: {len(stale)} unit(s) stale; the catch-up started earlier is still running ({job[0]})")
        return 0
    log = start(root)
    print(f"test-impact: {len(stale)} unit(s) stale; started the catch-up ({log})" if log else
          f"test-impact: {len(stale)} unit(s) stale; longrun could not start the catch-up")
    return 0



def _reason_groups(why: dict[str, list[str]]) -> list[tuple[str, list[str]]]:
    """Stale units grouped by the first input `pending()` named for each, largest group first.

    A unit with no passing record has no reason, so it groups under that absence; a nested
    suite's one `nested unit ...` reason is its whole key.
    """
    groups: dict[str, list[str]] = {}
    for name, paths in why.items():
        key = paths[0] if paths else "no passing run recorded"
        groups.setdefault(key, []).append(name)
    return sorted(groups.items(), key=lambda item: (-len(item[1]), item[0]))


def _print_stale(args: argparse.Namespace, why: dict[str, list[str]]) -> None:
    """`stale` grouped by input (or its `--full` list), and `why` per unit: one printer for both verdicts."""
    if args.action == "stale" and not args.full:
        if why:
            print("stale by input:")
            for key, names in _reason_groups(why):
                print(f"  {key}: {len(names)} {'unit' if len(names) == 1 else 'units'}")
        return
    for name, paths in why.items():
        shown = paths if args.action == "why" else paths[:1]
        more = f" and {len(paths) - 1} more" if len(paths) > 1 and args.action == "stale" else ""
        print(f"{name}: {', '.join(shown) + more if paths else 'no passing run recorded'}")


def readers(config: dict, store: Store, files: list[str], paths: list[str]) -> dict[str, list[str]]:
    """The units whose newest record lists one of `paths`, or that are one of them, each with what it read:
    every unit, the ones inside another too, and stale or not, since a stale unit still read what it read."""
    insides = [None, *subscopes(config)]
    everywhere = {name: command for inside in insides for name, command in units(config, files, inside).items()}
    found = {}
    for name, command in sorted(everywhere.items()):
        read: dict[str, str] = next(iter(store.records(name, command)), {"inputs": {}})["inputs"]
        if name in paths or any(path in read for path in paths):
            found[name] = sorted(read)
    return found


def radius(all_units: dict[str, str], store: Store, files: list[str]) -> str:
    """How far one file's change reaches, from each unit's newest record: the sign of a suite that is
    turning back into "run everything"."""
    reruns = dict.fromkeys(files, 0)
    unknown = 0
    for name, command in all_units.items():
        records = store.records(name, command)
        unknown += not records
        for path in records[0]["inputs"] if records else ():
            if path in reruns:
                reruns[path] += 1
    if not reruns:
        return f"{len(all_units)} units; no files in this tree"
    counts = sorted(reruns.values())
    middle = counts[len(counts) // 2] if len(counts) % 2 else (counts[len(counts) // 2 - 1] + counts[len(counts) // 2]) / 2
    wide = sorted(((count, path) for path, count in reruns.items() if count > len(all_units) / 2), reverse=True)
    lines = [f"{len(all_units)} units; a change to one file reruns {sum(counts) / len(counts):.1f} of them on average (median {middle:g})"]
    if wide:
        lines += ["files that rerun more than half of the units:", *(f"  {count:4d}  {path}" for count, path in wide)]
    if unknown:
        lines.append(f"{unknown} units have no passing record; counts use recorded reads only")
    return "\n".join(lines)


def changed_units(revisions: tuple[tuple[Store, dict[str, str]], tuple[Store, dict[str, str]]],
                  previous: dict[str, str], current: dict[str, str]) -> tuple[dict[str, str], set[str]]:
    (before_store, before), (store, now) = revisions
    affected: dict[str, str] = {}
    missing: set[str] = set()
    for name, command in sorted(current.items()):
        if name not in previous or before_store.path(name, previous[name]) != store.path(name, command):
            affected[name] = "new or changed unit configuration"
            continue
        # The baseline holds at `before` exactly as held() judges it there, line union included:
        # a record holding only by that rule must not read as missing baseline evidence.
        records = store.records(name, command)
        lines = _line_union(records)
        baseline = [record for record in records if not changed(record, before, store, lines, name)]
        why = stale(baseline, now, store, name)
        if why:
            affected[name] = ", ".join(why)
        elif why == []:
            missing.add(name)
    return affected, missing


def revision_radius(root: Path, base: str, config: dict, store: Store, now: dict[str, str],
                    files: list[str], inside: str | None) -> str:
    before_config = tomllib.loads(settings(root, base) or "")
    before_store = Store(root, before_config)
    before_blobs = blobs(root, base)
    before_files = sorted(before_blobs)
    revisions = ((before_store, state(before_blobs)), (store, now))
    scopes = [inside] if inside is not None else [*subscopes(config), None]
    reports: dict[str | None, list[str]] = {}
    nested: dict[str, str | None] = {}
    for scope in scopes:
        previous = units(before_config, before_files, scope)
        current = units(config, files, scope)
        affected, missing = changed_units(revisions, previous, current)
        if scope is None:
            for suite, reason in nested.items():
                if suite in current and suite not in affected:
                    if reason:
                        affected[suite] = reason
                    else:
                        missing.add(suite)
            missing.difference_update(affected)
        elif affected or missing:
            nested[scope] = f"nested unit {next(iter(affected))} affected" if affected else None
        label = "top-level" if scope is None else f"inside {scope}"
        reports[scope] = [f"{label}: {len(affected)} affected, {len(missing)} without baseline evidence, {len(current)} total",
                          *(f"  {name}: {reason}" for name, reason in sorted(affected.items())),
                          *(f"  {name}: no passing baseline record" for name in sorted(missing))]
    return "\n".join(line for scope in reversed(scopes) for line in reports[scope])


def arguments(argv: list[str]) -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    parser = argparse.ArgumentParser(prog="test-impact", description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("action", choices=("run", "stale", "why", "inputs", "radius", "readers", "prove", "copy",
                                           "reads", "catch-up", "archive", "restore", "work", "retain"))
    parser.add_argument("names", nargs="*", metavar="UNIT")
    parser.add_argument("--all", action="store_true", help="run: every unit, stale or not")
    parser.add_argument("--full", action="store_true", help="stale: the per-unit list, not the grouping by input")
    parser.add_argument("--tree", metavar="REV", help="stale: judge this commit, not the checkout")
    parser.add_argument("--base", metavar="REV", help="radius: compare against passing records for this revision")
    parser.add_argument("--inside", metavar="UNIT", help="the units that run inside this one, for its command to run")
    parser.add_argument("--apply", action="store_true",
                        help="retain: drop what the dry run reports (archives the whole store first)")
    # An option may sit between the action and its units (`run --all one.check`).
    args = parser.parse_intermixed_args(argv)
    if args.tree and args.action not in {"stale", "why", "inputs", "radius", "readers", "work"}:
        parser.error("--tree is only supported by read-only commands")
    if args.base and (args.action != "radius" or args.names):
        parser.error("--base requires radius without unit names")
    if args.full and args.action != "stale":
        parser.error("--full is only supported by stale")
    if args.apply and args.action != "retain":
        parser.error("--apply is only supported by retain")
    if args.action == "retain" and args.names:
        parser.error("retain takes no unit names")
    return parser, args


def resolve_revisions(root: Path, parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    for option in ("base", "tree"):
        if revision := getattr(args, option):
            try:
                setattr(args, option, git(root, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{tree}}").strip())
            except subprocess.CalledProcessError:
                parser.error(f"--{option}: cannot resolve {revision!r} to a Git tree")


def _retain_addressed(action: str, config: dict, store: Store, files: list[str]) -> set[Path] | None:
    """Every current unit's record path in every scope for retain; None for the other actions.

    Every scope, whatever --inside narrowed the picked units to: a record any current
    unit addresses is live, even one running inside another unit.
    """
    if action != "retain":
        return None
    return {store.path(name, command) for scope in [None, *subscopes(config)]
            for name, command in units(config, files, scope).items()}


def archive_restore(args: argparse.Namespace, store: Store,
                    addressed: set[Path] | None = None) -> int:
    """`archive`/`restore` with one optional directory, and `retain` beside them.

    A refusal prints its reason and exits 2; retain prints its lines (dry-run unless `--apply`).
    `addressed` is every current unit's record path in every scope, for retain's orphan bound.
    """
    if len(args.names) > 1:
        print(f"test-impact: {args.action}: takes at most one directory", file=sys.stderr)
        return 2
    place = Path(args.names[0]) if args.names else None
    try:
        if args.action == "retain":
            print("\n".join(store.retain(applying=args.apply, addressed=addressed)))
        elif args.action == "archive":
            store.archive(place)
        else:
            store.restore(place)
    except ArchiveRefused as error:
        print(f"test-impact: {args.action}: {error}", file=sys.stderr)
        return 2
    return 0


def report(args: argparse.Namespace, root: Path, config: dict, store: Store, now: dict[str, str],
           files: list[str], all_units: dict[str, str]) -> int | None:
    """The actions that print a report and finish before a unit runs; None means a unit is picked."""
    if args.action in ("archive", "restore", "retain"):
        return archive_restore(args, store, _retain_addressed(args.action, config, store, files))
    if args.action == "readers":
        print("".join(f"{name}\n" for name in readers(config, store, files, args.names)), end="")
        return 0
    if args.action == "work":
        if args.names:
            print(f"test-impact: work takes no unit names: {', '.join(args.names)}", file=sys.stderr)
            return 2
        if not all_units:
            print(f"test-impact: no {config_label(root, args.tree)} in this git checkout", file=sys.stderr)
            return 2
        print(json.dumps(_work_counts(config, all_units, store, now, files), sort_keys=True))
        return 0
    unknown = sorted(set(args.names) - set(all_units))
    if unknown:
        print(f"test-impact: no unit named {', '.join(unknown)}", file=sys.stderr)
        return 2
    if args.action == "radius":
        print(revision_radius(root, args.base, config, store, now, files, args.inside) if args.base
              else radius(all_units, store, files))
        return 0
    if args.action == "inputs":
        picked = {name: all_units[name] for name in args.names} if args.names else all_units
        for name, command in picked.items():
            record: dict[str, Any] = next(iter(store.records(name, command)), {"inputs": {}})
            print("".join(f"{path}\n" for path in sorted(record["inputs"])), end="")
        return 0
    return None


def main(argv: list[str]) -> int:
    parser, args = arguments(argv)
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False,
                         env=cleaned_env())
    root = Path(top.stdout.strip())
    if args.action in ("copy", "reads"):
        if top.returncode != 0 or len(args.names) != 1:
            parser.error(f"{args.action} takes one directory, inside a git checkout")
        if args.action == "reads":
            report_reads(root, Path(args.names[0]))
        else:
            copy_checkout(root, Path(args.names[0]))
            mark_unread(root, Path(args.names[0]))
        return 0
    if args.action == "catch-up":
        if top.returncode != 0:
            print(f"test-impact: no {config_label(root)} in this git checkout", file=sys.stderr)
            return 2
        return catch_up(root)
    if top.returncode == 0:
        resolve_revisions(root, parser, args)
    text = settings(root, args.tree) if top.returncode == 0 else None
    if text is None:
        print(f"test-impact: no {config_label(root)} in this git checkout", file=sys.stderr)
        return 2
    config = tomllib.loads(text)
    # Run by a unit, in its clone: every file is committed there, and asking git's index would count as that unit's read.
    nested = args.inside is not None and in_unit(root)
    found = blobs(root, "HEAD" if nested else args.tree)
    files = sorted(found)
    all_units, store, now = units(config, files, args.inside), Store(root, config), state(found)
    done = report(args, root, config, store, now, files, all_units)
    if done is not None:
        return done
    picked = {name: all_units[name] for name in args.names} if args.names else all_units
    why = pending(config, picked, store, now, files, args.inside)
    if args.action in ("stale", "why"):
        _print_stale(args, why)
        return 0
    return run_selected(args, root, config, store, picked, now, files, why, nested)


def _run_problems(root: Path, config: dict, picked: dict[str, str]) -> list[str]:
    """Why an outer run must not start: the host preflight."""
    return preflight(root, config, picked)


def run_selected(args: argparse.Namespace, root: Path, config: dict, store: Store, picked: dict[str, str],
                 now: dict[str, str], files: list[str], why: dict[str, list[str]], nested: bool) -> int:
    # Outer runs only, before any unit or record write: an inside run is already inside the
    # environment this probe checks the host for, so it never probes.
    if args.inside is None and not nested:
        if problems := _run_problems(root, config, picked):
            for problem in problems:
                print(f"test-impact: preflight: {problem}", file=sys.stderr)
            return 2
    if not times_move(store.dir):
        print("test-impact: this filesystem does not move access times (mounted noatime?), so reads cannot be seen", file=sys.stderr)
        return 2
    start = time.monotonic()
    proving = args.action == "prove" or (nested and bool(os.environ.get("TEST_IMPACT_PROVE")))
    if proving:
        for name in why:
            print(f"stale {name}: run it first")
        wanted = {name: picked[name] for name in picked if name not in why}
    else:
        wanted = picked if args.all else {name: picked[name] for name in why}
    try:
        failures = run(root, config, store, wanted, now, files, prove=proving) if wanted else 0
    except SnapshotChanged as error:
        print(f"test-impact: {error}", file=sys.stderr)
        return 2
    if proving:
        print(f"test-impact: {len(wanted) - failures} proved, {failures + len(why)} not in {time.monotonic() - start:.0f}s")
        return 1 if failures or why else 0
    print(f"test-impact: {len(wanted) - failures} passed, {failures} failed, {len(picked) - len(wanted)} unchanged "
          f"in {time.monotonic() - start:.0f}s")
    if nested and not failures:
        # What the unit that runs this depends on: every input of every unit inside, run just now or not.
        records = (held(store.records(name, command), now, store, name)
                   for name, command in units(config, files, args.inside).items())
        with open(os.environ["TEST_IMPACT_READS"], "a") as out:
            out.write("".join(f"{path}\n" for record in records if record for path in record["inputs"]))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
