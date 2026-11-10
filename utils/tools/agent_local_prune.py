#!/usr/bin/env python3
"""List, and with --apply remove, old logs and known scratch in a .agent-local directory.

Durable paths are never touched, and anything the rules do not name is only reported.
plan() decides without touching anything; act() removes, re-checking each path first.
tests/repo/agent_local_prune_test.py drives both against temp directories.
Keeps to Python 3.9, like git/tidy.py.
"""
from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DAY = 86400
LOG_SUFFIXES = (".log", ".log.exit", ".log.pid")
# Directories whose entries are scratch; the directory itself stays.
SCRATCH_PARENTS = ("recovery", "snapshots", "tmp")
# Entries removed whole: (glob, must be a directory).
SCRATCH_ENTRIES = (
    ("*-squash-body.md", False),
    ("c3-omp-*", True),
    ("herdr-*", True),
    ("orca-*", True),
    ("pr*.md", False),
    ("pr-bodies", True),
)


def _durable() -> frozenset[str]:
    # One list of durable paths: git tidy's, so the two cannot drift apart.
    spec = importlib.util.spec_from_file_location("git_tidy_durable", ROOT / "git/tidy.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return frozenset(name.rstrip("/") for name in module.DURABLE)


DURABLE = _durable()


@dataclass(frozen=True)
class Entry:
    path: Path
    category: str  # "log" or "scratch"; "recent" and "unclassified" are never removed
    age_days: int


def newest(path: Path) -> float:
    """Latest mtime under path, without following links."""
    latest = path.lstat().st_mtime
    if path.is_dir() and not path.is_symlink():
        for dirpath, dirs, files in os.walk(path):
            for name in dirs + files:
                try:
                    latest = max(latest, os.lstat(os.path.join(dirpath, name)).st_mtime)
                except OSError:
                    pass
    return latest


def classify(path: Path, is_child: bool) -> str | None:
    """'log', 'scratch', or None for an entry no rule names."""
    name = path.name
    if is_child:
        return "scratch"
    if name.endswith(LOG_SUFFIXES) and not path.is_dir():
        return "log"
    for pattern, dirs_only in SCRATCH_ENTRIES:
        if fnmatch.fnmatchcase(name, pattern):
            # A link named like scratch is listed so apply can refuse it by name.
            return "scratch" if path.is_symlink() or path.is_dir() or not dirs_only else None
    return None


def plan(target: Path, days: int, now: float | None = None) -> dict[str, list[Entry]]:
    """Group the entries of target: remove (old), recent (rule matches, too new) and unclassified."""
    now = time.time() if now is None else now
    out: dict[str, list[Entry]] = {"remove": [], "recent": [], "unclassified": []}
    for path in sorted(target.iterdir()):
        if path.name in DURABLE:
            continue
        if path.name in SCRATCH_PARENTS:
            if path.is_symlink() or not path.is_dir():
                candidates = [(path, False)]
            else:
                candidates = [(child, True) for child in sorted(path.iterdir())]
        else:
            candidates = [(path, False)]
        for item, is_child in candidates:
            category = classify(item, is_child) if item.name not in SCRATCH_PARENTS or is_child else "scratch"
            if category is None:
                out["unclassified"].append(Entry(item, "unclassified", 0))
                continue
            age = int((now - newest(item)) // DAY)
            bucket = "remove" if age >= days else "recent"
            out[bucket].append(Entry(item, category, age))
    return out


def unsafe(target: Path, path: Path) -> str | None:
    """Why path may not be removed, or None: it must sit under target with no link on the way."""
    try:
        rel = path.relative_to(target)
    except ValueError:
        return "outside the target directory"
    current = target
    for part in rel.parts:
        current = current / part
        if current.is_symlink():
            return f"symlink at {current.relative_to(target)}"
    return None


def act(target: Path, entries: list[Entry], days: int, now: float | None = None) -> int:
    """Remove the listed entries, re-checking each; returns how many were refused."""
    now = time.time() if now is None else now
    refused = 0
    for entry in entries:
        rel = entry.path.relative_to(target) if entry.path.is_relative_to(target) else entry.path
        reason = unsafe(target, entry.path)
        if reason is None and not entry.path.exists():
            continue
        if reason is None and (now - newest(entry.path)) // DAY < days:
            reason = "changed since the dry run"
        if reason:
            print(f"refused {rel}: {reason}")
            refused += 1
            continue
        try:
            if entry.path.is_dir():
                shutil.rmtree(entry.path)
            else:
                entry.path.unlink()
        except OSError as error:
            print(f"refused {rel}: {error.strerror or error}")
            refused += 1
            continue
        print(f"removed {rel}")
    return refused


def primary_agent_local() -> Path:
    common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True, check=True).stdout.strip()
    return Path(common).parent / ".agent-local"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="List old logs and known scratch in .agent-local; --apply removes them.",
        epilog="Durable paths (handoff, memory.md, notes, plan, tickets) are never touched.",
    )
    parser.add_argument("target", nargs="?", type=Path,
                        help="the .agent-local directory (default: the primary checkout's)")
    parser.add_argument("--days", type=int, default=14, help="remove entries untouched this long (default: 14)")
    parser.add_argument("--apply", action="store_true", help="remove the listed entries; without it nothing is deleted")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.days < 0:
        print("--days must be 0 or more", file=sys.stderr)
        return 2
    target = (args.target or primary_agent_local()).resolve()
    if not target.is_dir():
        print(f"not a directory: {target}", file=sys.stderr)
        return 2
    groups = plan(target, args.days)
    verb = "removing" if args.apply else "would remove"
    for entry in groups["remove"]:
        print(f"{verb} [{entry.category}] {entry.path.relative_to(target)} ({entry.age_days}d)")
    for entry in groups["unclassified"]:
        print(f"unclassified {entry.path.relative_to(target)}")
    counts = {category: sum(1 for e in groups["remove"] if e.category == category) for category in ("log", "scratch")}
    print(f"summary: log={counts['log']} scratch={counts['scratch']} "
          f"recent={len(groups['recent'])} unclassified={len(groups['unclassified'])}")
    if not args.apply:
        return 0
    return 1 if act(target, groups["remove"], args.days) else 0


if __name__ == "__main__":
    sys.exit(main())
