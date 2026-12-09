#!/usr/bin/env python3
"""The main-side parent of a merge, for ratchets that judge a commit against a base.

A branch that merges main in carries main's own lines: complexity, module length, budget
entries, links. Judged against the branch's parent those look new, and the merge is refused for
work main already accepted. The narrow exemption: a two-parent merge whose second parent is an
ancestor of origin/main is judged against that parent - main's side of the merge - so only the
branch's delta is held to the ratchet. A branch merged into main has no such parent (the branch
is not an ancestor of main), so it is judged as before, and a plain commit is too. The ratchets
stay absolute; this only moves the base a merge is measured from.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

MAIN = "origin/main"


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, check=False)


def _has(root: Path, rev: str) -> bool:
    return _git(root, "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}").returncode == 0


def _ancestor(root: Path, commit: str, of: str) -> bool:
    """Whether `commit` is an ancestor of (or equal to) `of`, the condition the owner set."""
    return _git(root, "merge-base", "--is-ancestor", commit, of).returncode == 0


def main_parent(root: Path, rev: str = "HEAD", main_ref: str = MAIN) -> str | None:
    """`rev`'s second parent when `rev` is a two-parent merge and that parent is an ancestor of
    `main_ref`; None otherwise, so the caller keeps its usual base. The second parent is the one
    a merge brought in, so a branch merged into main (the branch is the second parent there) is
    not exempt."""
    if not _has(root, main_ref):
        return None
    parents = _git(root, "rev-list", "--parents", "-n", "1", rev).stdout.split()[1:]
    if len(parents) != 2:
        return None
    return parents[1] if _ancestor(root, parents[1], main_ref) else None


def staged_main_parent(root: Path, main_ref: str = MAIN) -> str | None:
    """The main parent of a merge in progress (the index), or None: MERGE_HEAD, when it is an
    ancestor of `main_ref`. HEAD is the first parent of that merge, MERGE_HEAD the second."""
    if not _has(root, main_ref):
        return None
    other = _git(root, "rev-parse", "--verify", "--quiet", "MERGE_HEAD").stdout.split()
    if len(other) != 1:
        return None
    return other[0] if _ancestor(root, other[0], main_ref) else None
