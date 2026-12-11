#!/usr/bin/env python3
"""Merged-ancestor audit: PRs marked merged whose merge commit is not on the default branch.

A stacked PR can be merged into its parent branch and read as landed when nothing reached
origin/main. This audit lists exactly those: it reads the merged pull requests with gh
(`pr list --state merged`, merge commit included) and judges each merge commit against the
default branch with `git merge-base --is-ancestor`. It runs where the ledgers are updated,
before a status is rewritten from them, so a merged-into-a-stack pull is never restated as
done on the default branch.

Usage: ancestor_audit.py [--repo DIR] [--base REF]   (REF defaults to origin/main)
Exit 0 is clean, 1 lists pulls off the default branch, 2 is an audit that could not run
(gh or git refused, or the page of merged pulls may be cut short). The base ref is judged
as the local checkout holds it; fetch first when it may be stale. A pull gh reports with
no merge commit cannot be placed on the default branch, so it is listed, not passed over.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import impact

MAIN = "origin/main"
PR_FIELDS = "number,title,baseRefName,mergeCommit"
# gh lists one page; an audit that cannot see every merged pull must refuse rather than
# report a partial list as clean.
PR_LIMIT = 1000
GH_TIMEOUT = 120


class AuditError(Exception):
    """The audit could not run: gh or git refused, or the merged-pull page may be cut short."""


def _run(root: Path, argv: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, cwd=str(root), capture_output=True, text=True, timeout=GH_TIMEOUT,
                          env=impact.cleaned_env())


def merged_pulls(root: Path) -> list[dict[str, Any]]:
    """Every merged pull request as gh lists it, or a refusal when the page may be cut short."""
    done = _run(root, ["gh", "pr", "list", "--state", "merged", "--json", PR_FIELDS,
                       "--limit", str(PR_LIMIT)])
    if done.returncode:
        raise AuditError(f"gh pr list failed: {done.stderr.strip()[:300] or done.stdout.strip()[:300]}")
    try:
        pulls = json.loads(done.stdout or "[]")
    except ValueError as error:
        raise AuditError(f"gh pr list printed no pull request list: {error}") from error
    if not isinstance(pulls, list):
        raise AuditError("gh pr list printed something other than a list")
    if len(pulls) >= PR_LIMIT:
        raise AuditError(f"gh listed {len(pulls)} merged pull requests, the whole page, so more may "
                         f"exist; the audit refuses rather than report a partial list as clean")
    return pulls


def merge_oid(pull: Mapping[str, Any]) -> str | None:
    """The merge commit gh reported for a pull, or None when it reported none."""
    commit = pull.get("mergeCommit")
    if isinstance(commit, Mapping):
        oid = commit.get("oid")
        return oid if isinstance(oid, str) and oid else None
    return commit if isinstance(commit, str) and commit else None


def _is_ancestor(root: Path, commit: str, of: str) -> bool:
    """Whether `commit` is an ancestor of (or equal to) `of`; any other git verdict refuses."""
    done = subprocess.run(["git", "-C", str(root), "merge-base", "--is-ancestor", commit, of],
                          capture_output=True, text=True, timeout=GH_TIMEOUT, env=impact.cleaned_env())
    if done.returncode == 0:
        return True
    if done.returncode == 1:
        return False
    raise AuditError(f"git merge-base --is-ancestor {commit} {of} failed in {root}: "
                     f"{done.stderr.strip()[:300]}")


def flagged(root: Path, pulls: Sequence[Mapping[str, Any]], base: str = MAIN) -> list[dict[str, Any]]:
    """The merged pulls whose merge commit is not an ancestor of `base`, each with its reason:
    judged by `git merge-base --is-ancestor`, or listed when gh reported no merge commit."""
    if subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}"],
                      capture_output=True, text=True, timeout=GH_TIMEOUT,
                      env=impact.cleaned_env()).returncode:
        raise AuditError(f"no commit at {base} in {root}; fetch the default branch, then rerun")
    found: list[dict[str, Any]] = []
    for pull in pulls:
        oid = merge_oid(pull)
        if oid is None:
            reason = "gh reported no merge commit for it"
        elif _is_ancestor(root, oid, base):
            continue
        else:
            reason = f"its merge commit is not an ancestor of {base}"
        found.append({"number": pull.get("number"), "title": pull.get("title", ""),
                      "baseRefName": pull.get("baseRefName", ""), "oid": oid, "reason": reason})
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="the checkout to audit (default: here)")
    parser.add_argument("--base", default=MAIN, help=f"the default-branch ref (default: {MAIN})")
    args = parser.parse_args(argv)
    root = Path(args.repo)
    try:
        pulls = merged_pulls(root)
        off = flagged(root, pulls, args.base)
    except (AuditError, subprocess.TimeoutExpired, OSError) as error:
        print(f"ancestor-audit: {error}", file=sys.stderr)
        return 2
    for pull in off:
        where = f"merged into {pull['baseRefName']}" if pull["baseRefName"] else "marked merged"
        at = f" at {pull['oid'][:12]}" if pull["oid"] else ""
        print(f"PR #{pull['number']} \"{pull['title']}\" {where}{at}: {pull['reason']}")
    if off:
        print(f"ancestor audit: {len(off)} of {len(pulls)} merged PR(s) are not on {args.base}")
        return 1
    print(f"ancestor audit: {len(pulls)} merged PR(s) checked against {args.base}: clean")
    return 0


if __name__ == "__main__":
    sys.exit(main())
