#!/usr/bin/env python3
"""test-impact: rerun only the tests whose inputs changed, in any git repo and for any language.

A unit is one command: a test file, or a whole suite. When a unit passes, the files it read are recorded with
their content hashes, and it is skipped for as long as every one of them is unchanged. A read is taken from
file access times, not from parsing code: each unit runs in a private clone of the checkout whose access
times were set back, and a file or directory is an input when its time moved. A unit's inputs can only grow
through a change to an input it already has, and that change reruns it, so a skipped unit would pass again.
A unit that asks git what the checkout holds (`git ls-files`, `git status`) reads the index, so the list of
file names is an input of that unit too. A unit may also depend on a file it never opens (it checks that the
file exists, or links to it), so a file that is removed or renamed reruns every unit; a new file does not.
Not seen: anything outside the checkout (tool versions, the network, the clock), and a read that a cache
answers. Turn such caches off under [env]; a full run stays the backstop.

test-impact.toml at the root of the repo:
  jobs = 4                        # clones that run units at the same time
  [env]                           # set for every unit; {scratch}, here and in `run`, is a directory made for that one run
  PYTHONPYCACHEPREFIX = "{scratch}/pyc"   # a cached .pyc answers an import without the source being read
  [[unit]]
  files = ["tests/*_test.py"]     # one unit per tracked file that matches; `*` crosses `/`
  exclude = ["tests/slow/*"]      # but not these
  run = "python3 -m pytest -q {file}"
  [[unit]]
  name = "lint"
  run = "make lint"
A command that runs its tests in a sandbox of its own (a container) writes the paths they read, one per
line, to the file $TEST_IMPACT_READS names.

test-impact run [--all] [UNIT...]  run the stale units, or every one with --all; exit 1 when a unit fails
test-impact stale [--tree REV]     the stale units, each with the first input that changed; with --tree, for
                                   that commit and its own test-impact.toml (what a push gate asks)
test-impact why UNIT               every input of one unit that changed
test-impact inputs UNIT            what its last passing run read
test-impact radius                 how many units a change to one file reruns, and the files that rerun most
Records live under the repo's git directory (test-impact/), shared by its worktrees.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import filecmp
import fnmatch
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CONFIG = "test-impact.toml"
OLD = 946684800  # 2000-01-01: a read moves an access time that is older than the modification time
NAMES = ":names"  # the input that stands for the list of file names, for a unit that read git's index
KEPT = 8  # passing records kept per unit, so switching between branches does not rerun what passed there


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout


def listed(root: Path) -> list[str]:
    """Every file of the checkout that git tracks or would track, as it is on disk."""
    names = git(root, "ls-files", "-co", "--exclude-standard", "-z").split("\0")
    return sorted({name for name in names if name and os.path.lexists(root / name)})


def blob_id(path: Path) -> str:
    """The id git gives this file's content, so a record made in a checkout holds for the commit of it."""
    data = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def blobs(root: Path, tree: str | None = None) -> dict[str, str]:
    """Each file's blob id: of commit `tree`, or of the checkout as it is on disk."""
    if tree:
        rows = (row.split("\t", 1) for row in git(root, "ls-tree", "-r", "-z", tree).split("\0") if row)
        return {name: meta.split()[2] for meta, name in rows}
    rows = (row.split("\t", 1) for row in git(root, "ls-files", "-s", "-z").split("\0") if row)
    found = {name: meta.split()[1] for meta, name in rows}
    edited = git(root, "diff-files", "--name-only", "-z").split("\0") + git(root, "ls-files", "-o", "--exclude-standard", "-z").split("\0")
    for name in filter(None, edited):
        found[name] = blob_id(root / name) if os.path.lexists(root / name) else ""
    return {name: found[name] for name in sorted(found) if found[name]}


def state(found: dict[str, str]) -> dict[str, str]:
    """The blob ids, and per directory (`dir/`) a hash of the names in it, so a new file changes its directory."""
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


def units(config: dict, files: list[str]) -> dict[str, str]:
    """Each unit's name and command; a `files` entry makes one unit per matching file, named after it."""
    found: dict[str, str] = {}
    for entry in config.get("unit", []):
        if "files" in entry:
            for name in files:
                if (any(fnmatch.fnmatchcase(name, glob) for glob in entry["files"])
                        and not any(fnmatch.fnmatchcase(name, glob) for glob in entry.get("exclude", ()))):
                    found[name] = entry["run"].replace("{file}", shlex.quote(name))
        else:
            found[entry["name"]] = entry["run"]
    return found


class Store:
    """The passing records of each unit: what it read, with the hash each input had."""

    def __init__(self, root: Path) -> None:
        self.dir = (root / git(root, "rev-parse", "--git-common-dir").strip()).resolve() / "test-impact"
        (self.dir / "records").mkdir(parents=True, exist_ok=True)
        (self.dir / ".metadata_never_index").touch()  # Spotlight reads what it indexes, which would count as a read
        self.gone: dict[str, list[str]] = {}

    def path(self, name: str, command: str) -> Path:
        return self.dir / "records" / (hashlib.blake2b(f"{name}\0{command}".encode(), digest_size=10).hexdigest() + ".json")

    def records(self, name: str, command: str) -> list[dict]:
        try:
            return json.loads(self.path(name, command).read_text())
        except (OSError, ValueError):
            return []

    def add(self, name: str, command: str, inputs: dict[str, str], seconds: float, now: dict[str, str]) -> None:
        """Record a pass: the inputs with their hashes, and the file names there were, kept once per list."""
        (self.dir / "names").mkdir(exist_ok=True)
        names = self.dir / "names" / now[NAMES]
        if not names.exists():
            names.write_text("\0".join(path for path in now if not path.endswith("/") and path != NAMES))
        kept = [{"inputs": inputs, "seconds": round(seconds, 2), "names": now[NAMES]}, *self.records(name, command)][:KEPT]
        target = self.path(name, command)
        scratch = target.with_suffix(f".{os.getpid()}.tmp")
        scratch.write_text(json.dumps(kept))
        scratch.replace(target)

    def removed(self, record: dict, now: dict[str, str]) -> list[str]:
        """The files there were when this record passed that are gone now."""
        key = record.get("names", "")
        if key not in self.gone:
            try:
                had = (self.dir / "names" / key).read_text().split("\0")
            except OSError:
                had = []
            self.gone[key] = sorted(path for path in had if path and path not in now)
        return self.gone[key]


def changed(record: dict, now: dict[str, str], store: Store) -> list[str]:
    return sorted(path for path, was in record["inputs"].items() if now.get(path) != was) + [
        f"{path} (removed)" for path in store.removed(record, now) if path not in record["inputs"]]


def stale(records: list[dict], now: dict[str, str], store: Store) -> list[str] | None:
    """None when a record still holds; else what changed for the newest record ([] for no record)."""
    if any(not changed(record, now, store) for record in records):
        return None
    return changed(records[0], now, store) if records else []


def times_move(folder: Path) -> bool:
    """Whether this filesystem moves an access time on a read; a noatime mount does not."""
    with tempfile.NamedTemporaryFile(dir=folder) as probe:
        probe.write(b"x")
        probe.flush()
        os.utime(probe.name, (OLD, os.stat(probe.name).st_mtime))
        Path(probe.name).read_bytes()
        return os.stat(probe.name).st_atime > OLD + 1


def sync(slot: Path, root: Path, files: list[str]) -> None:
    """Make the clone at `slot` match the checkout: its commit, its refs, and every uncommitted file."""
    fresh = not (slot / ".git").exists()
    if fresh:
        slot.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "-q", "--shared", "--no-checkout", str(root), str(slot)], check=True)
        # A reset access time moves the change time, and git would read every file to see what changed.
        git(slot, "config", "core.trustctime", "false")
        # Background maintenance after a fetch or a checkout reads the index while a unit is being traced.
        git(slot, "config", "gc.auto", "0")
        git(slot, "config", "maintenance.auto", "false")
    head = git(root, "rev-parse", "HEAD").strip()
    moved = fresh or git(slot, "rev-parse", "HEAD").strip() != head
    common = (root / git(root, "rev-parse", "--git-common-dir").strip()).resolve()
    git(slot, "fetch", "-q", "--no-tags", str(common), "+refs/remotes/origin/*:refs/remotes/origin/*")
    git(slot, "checkout", "-q", "-f", "--detach", head)
    git(slot, "clean", "-q", "-fd")
    for name in files:
        source, target = root / name, slot / name
        if source.is_symlink() or not target.is_file() or target.is_symlink() or not filecmp.cmp(source, target, shallow=False):
            target.parent.mkdir(parents=True, exist_ok=True)
            if os.path.lexists(target):
                target.unlink()
            shutil.copy2(source, target, follow_symlinks=False)
    for name in set(listed(slot)) - set(files):
        (slot / name).unlink()
    if moved:
        # Files git wrote in the same second as its index look changed to it, and it reads them to check.
        time.sleep(1.1)
    subprocess.run(["git", "-C", str(slot), "update-index", "-q", "--refresh"], check=False, capture_output=True)


def traced(slot: Path, command: str, env: dict[str, str], log: Path) -> tuple[int, list[str], float]:
    """Run one unit in its clone; its exit status, the paths it read, and the seconds it took."""
    names = listed(slot)
    folders = sorted({str(parent) + "/" for name in names for parent in Path(name).parents})
    index = Path(git(slot, "rev-parse", "--git-dir").strip()) / "index"
    index = index if index.is_absolute() else slot / index
    paths = [index, *(slot / name for name in [*names, *folders])]
    # A file written a moment ago gets its access time moved again shortly after (seen on APFS, about 0.1 s
    # later), which would read as the unit's doing. So set the times back until they stay back.
    for _ in range(20):
        for path in paths:
            with contextlib.suppress(OSError):
                os.utime(path, (OLD, os.lstat(path).st_mtime), follow_symlinks=False)
        time.sleep(0.15)
        paths = [path for path in paths if os.path.lexists(path) and os.lstat(path).st_atime > OLD + 1]
        if not paths:
            break
    with tempfile.TemporaryDirectory(prefix="test-impact-") as scratch, log.open("w") as out:
        reported = Path(scratch) / "reads"
        reported.touch()
        given = {key: value.replace("{scratch}", scratch) for key, value in env.items()}
        start = time.monotonic()
        code = subprocess.run(command.replace("{scratch}", scratch), shell=True, cwd=slot, stdout=out, stderr=subprocess.STDOUT, check=False,
                              env={**os.environ, **given, "TEST_IMPACT_READS": str(reported)}).returncode
        seconds = time.monotonic() - start
        said = reported.read_text().split("\n")
    read = {name for name in [*names, *folders] if os.path.lexists(slot / name) and os.lstat(slot / name).st_atime > OLD + 1}
    if index.stat().st_atime > OLD + 1:  # checked before any git call of ours reads it
        read.add(NAMES)
    return code, sorted(read | {name.strip().removeprefix("./") for name in said if name.strip()}), seconds


def run(root: Path, config: dict, store: Store, wanted: dict[str, str], now: dict[str, str], files: list[str]) -> int:
    slots = store.dir / "slots" / hashlib.blake2b(str(root).encode(), digest_size=6).hexdigest()
    (store.dir / "logs").mkdir(exist_ok=True)
    slots.mkdir(parents=True, exist_ok=True)
    env = {key: str(value) for key, value in config.get("env", {}).items()}
    queue = iter(sorted(wanted.items()))
    failed: list[str] = []

    def worker(number: int) -> None:
        slot = slots / str(number)
        ready = False
        for name, command in queue:  # each worker takes the next unit; next() on an iterator is atomic
            if not ready:
                sync(slot, root, files)
                ready = True
            log = store.dir / "logs" / (store.path(name, command).stem + ".log")
            code, read, seconds = traced(slot, command, env, log)
            if code == 0:
                store.add(name, command, {path: now[path] for path in read if path in now}, seconds, now)
                print(f"pass {name} {seconds:.1f}s", flush=True)
            else:
                failed.append(name)
                tail = "\n".join(log.read_text(errors="replace").splitlines()[-30:])
                print(f"fail {name} {seconds:.1f}s (exit {code}); the end of {log}:\n{tail}", flush=True)

    with (slots / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # one run per checkout: its clones are not shared
        jobs = min(int(config.get("jobs", 4)), len(wanted))
        with ThreadPoolExecutor(max_workers=max(jobs, 1)) as pool:
            for outcome in [pool.submit(worker, number) for number in range(jobs)]:
                outcome.result()
    return len(failed)


def settings(root: Path, tree: str | None = None) -> str | None:
    """The text of test-impact.toml in the checkout, or in commit `tree`; None when there is none."""
    if tree:
        shown = subprocess.run(["git", "-C", str(root), "show", f"{tree}:{CONFIG}"], capture_output=True, text=True, check=False)
        return shown.stdout if shown.returncode == 0 else None
    return (root / CONFIG).read_text() if (root / CONFIG).is_file() else None


def stale_units(root: Path, tree: str | None = None) -> dict[str, list[str]] | None:
    """Each stale unit of the checkout, or of commit `tree`, with its changed inputs; None without a config."""
    text = settings(root, tree)
    if text is None:
        return None
    found = blobs(root, tree)
    return dict(reasons(units(tomllib.loads(text), sorted(found)), Store(root), state(found)))


def reasons(all_units: dict[str, str], store: Store, now: dict[str, str]) -> Iterator[tuple[str, list[str]]]:
    for name, command in sorted(all_units.items()):
        why = stale(store.records(name, command), now, store)
        if why is not None:
            yield name, why


def radius(all_units: dict[str, str], store: Store, files: list[str]) -> str:
    """How far one file's change reaches, from each unit's newest record: the sign of a suite that is
    turning back into "run everything"."""
    readers = dict.fromkeys(files, 0)
    for name, command in all_units.items():
        for path in next(iter(store.records(name, command)), {"inputs": {}})["inputs"]:
            if path in readers:
                readers[path] += 1
    counts = sorted(readers.values())
    middle = counts[len(counts) // 2] if len(counts) % 2 else (counts[len(counts) // 2 - 1] + counts[len(counts) // 2]) / 2
    wide = sorted(((count, path) for path, count in readers.items() if count > len(all_units) / 2), reverse=True)
    lines = [f"{len(all_units)} units; a change to one file reruns {sum(counts) / len(counts):.1f} of them on average (median {middle:g})"]
    if wide:
        lines += ["files that rerun more than half of the units:", *(f"  {count:4d}  {path}" for count, path in wide)]
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="test-impact", description=(__doc__ or "").split("\n", 1)[0])
    parser.add_argument("action", choices=("run", "stale", "why", "inputs", "radius"))
    parser.add_argument("names", nargs="*", metavar="UNIT")
    parser.add_argument("--all", action="store_true", help="run: every unit, stale or not")
    parser.add_argument("--tree", metavar="REV", help="stale: judge this commit, not the checkout")
    args = parser.parse_args(argv)
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=False)
    root = Path(top.stdout.strip())
    text = settings(root, args.tree) if top.returncode == 0 else None
    if text is None:
        print(f"test-impact: no {CONFIG} at the root of a git checkout here", file=sys.stderr)
        return 2
    config = tomllib.loads(text)
    found = blobs(root, args.tree)
    files = sorted(found)
    all_units, store, now = units(config, files), Store(root), state(found)
    unknown = sorted(set(args.names) - set(all_units))
    if unknown:
        print(f"test-impact: no unit named {', '.join(unknown)}", file=sys.stderr)
        return 2
    picked = {name: all_units[name] for name in args.names} if args.names else all_units
    if args.action == "radius":
        print(radius(all_units, store, files))
        return 0
    if args.action == "inputs":
        for name, command in picked.items():
            print("".join(f"{path}\n" for path in sorted(next(iter(store.records(name, command)), {"inputs": {}})["inputs"])), end="")
        return 0
    why = dict(reasons(picked, store, now))
    if args.action in ("stale", "why"):
        for name, paths in why.items():
            shown = paths if args.action == "why" else paths[:1]
            more = f" and {len(paths) - 1} more" if len(paths) > 1 and args.action == "stale" else ""
            print(f"{name}: {', '.join(shown) + more if paths else 'no passing run recorded'}")
        return 0
    if not times_move(store.dir):
        print("test-impact: this filesystem does not move access times (mounted noatime?), so reads cannot be seen", file=sys.stderr)
        return 2
    wanted = picked if args.all else {name: picked[name] for name in why}
    start = time.monotonic()
    failures = run(root, config, store, wanted, now, files) if wanted else 0
    print(f"test-impact: {len(wanted) - failures} passed, {failures} failed, {len(picked) - len(wanted)} unchanged "
          f"in {time.monotonic() - start:.0f}s")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
