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


def git_output(repo: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    env = {key: value for key, value in os.environ.items()
           if key not in {"GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_DIR",
                          "GIT_INDEX_FILE", "GIT_NAMESPACE", "GIT_OBJECT_DIRECTORY", "GIT_WORK_TREE"}}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=False, env=env)


def git_common_dir(repo: Path) -> Path | None:
    marker = repo / ".git"
    if not marker.exists():
        return None
    result = git_output(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if result.returncode:
        return None
    if not marker.is_dir():
        result_link = git_output(repo, "rev-parse", "--path-format=absolute", "--git-path", "gitdir")
        if result_link.returncode:
            return None
        backlink = Path(os.fsdecode(result_link.stdout.removesuffix(b"\n")))
        try:
            target = os.fsdecode(backlink.read_bytes().removesuffix(b"\n"))
        except OSError:
            return None
        if (backlink.parent / target).resolve() != marker.resolve():
            return None
    return Path(os.fsdecode(result.stdout.removesuffix(b"\n"))).resolve()


def worktree_log_dirs(repo: Path) -> list[Path]:
    common_dir = git_common_dir(repo)
    if common_dir is None:
        raise SystemExit(f"Cannot find Git metadata for checkout {repo}.")
    listing = git_output(repo, "worktree", "list", "--porcelain", "-z")
    if listing.returncode:
        raise SystemExit(os.fsdecode(listing.stderr).strip())
    directories = []
    for record in listing.stdout.split(b"\0"):
        if record.startswith(b"worktree "):
            worktree = Path(os.fsdecode(record.removeprefix(b"worktree ")))
            logs = worktree / ".agent-local" / "logs"
            # A stale registration can point to another checkout installed at the same path.
            if logs.is_dir() and git_common_dir(worktree) == common_dir:
                directories.append(logs)
    return directories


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
    except OSError as error:
        print(f"Skipped log bundle {log}: {error}", file=sys.stderr)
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
