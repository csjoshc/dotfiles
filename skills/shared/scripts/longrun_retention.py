#!/usr/bin/env python3
"""Report completed longrun log bundles past their 30-day retention window."""

import argparse
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

RETENTION_SECONDS = 30 * 86400


def worktree_log_dirs(repo: Path) -> list[Path]:
    listing = subprocess.check_output(["git", "-C", str(repo), "worktree", "list", "--porcelain", "-z"])
    return [
        Path(os.fsdecode(record.removeprefix(b"worktree "))) / ".agent-local" / "logs"
        for record in listing.split(b"\0")
        if record.startswith(b"worktree ")
    ]


def expired_bundle(log: Path, cutoff: float) -> bool:
    pid = log.with_suffix(".log.pid")
    result = log.with_suffix(".log.exit")
    pin = log.with_suffix(".log.keep")
    try:
        if pin.exists() or pin.is_symlink():
            return False
        if not all(stat.S_ISREG(path.lstat().st_mode) for path in (log, pid, result)):
            return False
        if result.stat().st_mtime >= cutoff:
            return False
        with result.open("rb") as stream:
            if not re.fullmatch(rb"-?[0-9]+\s*", stream.read(32)):
                return False
        with log.open("rb") as stream:
            return stream.readline(256).startswith(b"state=") and stream.readline(32).startswith(b"longrun: ")
    except FileNotFoundError:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--repo", type=Path, help="report default log directories across this repository's worktrees")
    source.add_argument("--dir", type=Path, action="append", help="report an explicit log directory, repeatable")
    args = parser.parse_args()
    directories = worktree_log_dirs(args.repo) if args.repo else args.dir
    cutoff = time.time() - RETENTION_SECONDS
    count = 0
    for directory in sorted(set(directories)):
        for log in sorted(directory.glob("*.log")):
            if expired_bundle(log, cutoff):
                print(log)
                count += 1
    print(f"Longrun retention report: {count} unpinned bundles completed more than 30 days ago.", file=sys.stderr)


if __name__ == "__main__":
    main()
