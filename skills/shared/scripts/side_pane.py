#!/usr/bin/env python3
"""side-pane.sh backends that parse, retry or speak JSON.

The script keeps env detection and the adapters that are just a subprocess; it execs
here for what was fragile in bash: block ids regex-parsed out of `rex split --json`,
and the `gh pr merge` mergeable check a staged command has to pass first.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time

MERGEABLE_WAIT = float(os.environ.get("SIDE_PANE_MERGEABLE_WAIT", "2"))
RUN_TIMEOUT = 30.0  # seconds one gh or rex call may take


def _run(args: list[str]) -> subprocess.CompletedProcess:
    """A call that stalls reads as one that failed: the gate does not stage what it could not prove."""
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=RUN_TIMEOUT)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(args, 124, "", f"{args[0]}: no answer in {RUN_TIMEOUT:g} s")


def selector(cmd: str) -> list[str]:
    """The `gh pr view` selector args inside a staged `gh pr merge ...`: -R/--repo
    pairs and the first bare word (the PR number or branch)."""
    words = cmd.split("gh pr merge", 1)[1].split()
    sel: list[str] = []
    picked = False
    i = 0
    while i < len(words):
        w = words[i]
        if w in ("-R", "--repo"):
            sel += [w, words[i + 1] if i + 1 < len(words) else ""]
            i += 2
        elif w.startswith("-"):
            i += 1
        elif not picked:
            sel.append(w)
            picked = True
            i += 1
        else:
            i += 1
    return sel


def contains_base(cmd: str) -> int:
    """A MERGEABLE PR still lands untested when its head lacks the base's newer commits, so the
    merged main differs from what the branch's tests ran on; refuse unless GitHub's compare says 0."""
    # gh pr view has no base-repository field; the PR url's owner/repo is the base, even for -R.
    proc = _run(["gh", "pr", "view", *selector(cmd), "--json", "url,baseRefName,headRefOid",
                 "--jq", '[(.url | split("/")[3:5] | join("/")), .baseRefName, .headRefOid] | join(" ")'])
    repo, base, head = (proc.stdout.split() + ["", "", ""])[:3] if proc.returncode == 0 else ("", "", "")
    behind = ""
    if head:
        proc = _run(["gh", "api", f"repos/{repo}/compare/{base}...{head}", "--jq", ".behind_by"])
        behind = proc.stdout.strip() if proc.returncode == 0 else ""
    if behind == "0":
        return 0
    if behind.isdigit():
        print(f"side-pane: PR is {behind} commits behind {base}; run git rebase origin/{base} and re-push, "
              "then stage the merge", file=sys.stderr)
    else:
        print(f"side-pane: could not prove the PR contains {base or 'its base'}; not staged", file=sys.stderr)
    return 1


def mergeable(cmd: str) -> int:
    """Staged `gh pr merge` runs only when GitHub reports the PR MERGEABLE and its head contains
    the base; UNKNOWN means GitHub is still computing it, so retry then refuse (fail closed)."""
    state = ""
    for _ in range(5):
        proc = _run(["gh", "pr", "view", *selector(cmd), "--json", "mergeable", "--jq", ".mergeable"])
        if proc.returncode:
            break
        state = proc.stdout.strip()
        if state == "MERGEABLE":
            return contains_base(cmd)
        if state == "CONFLICTING":
            print("side-pane: PR has merge conflicts; resolve them, then stage the merge", file=sys.stderr)
            return 1
        time.sleep(MERGEABLE_WAIT)
    print(f"side-pane: could not prove the PR is conflict-free ({state or 'no answer'}); not staged", file=sys.stderr)
    return 1


def _prompt_drawn(session: str, pane: str) -> bool:
    """Any non-blank line on the new pane. login(1)'s "Last login" lands before the
    prompt draws, so that line alone must not end the wait."""
    proc = _run(["rex", "capture", "-s", session, "-b", pane, "--trim"])
    return any(line.strip() for line in proc.stdout.splitlines() if not line.startswith("Last login: "))


def rex(mode: str, cmd: str) -> int:
    session = os.environ["REX_SESSION"]
    block = os.environ["REX_BLOCK"]
    shell = os.environ.get("SHELL", "/bin/sh")
    split = [
        "rex", "split", "-s", session, "-b", block,
        "--split=right", "--ratio", "50", "--focus=false",
        "--cwd", os.getcwd(), "--json",
    ]
    if mode == "run":
        split += ["--", shell, "-lc", f"{cmd}; exec {shlex.quote(shell)}"]
    proc = _run(split)
    if proc.returncode:
        sys.stderr.write(proc.stderr)
        print("side-pane: rex split failed; run this yourself:", file=sys.stderr)
        print(f"  {cmd}", file=sys.stderr)
        return 1
    # The reply names the anchor block too; the new pane is block_ids' first entry.
    try:
        pane = json.loads(proc.stdout)["block_ids"][0]
    except (ValueError, KeyError, IndexError):
        print("side-pane: rex split printed no block id; a pane may have opened", file=sys.stderr)
        return 1
    if mode == "stage":
        for _ in range(30):
            if _prompt_drawn(session, pane):
                break
            time.sleep(0.1)
        _run(["rex", "send", "-s", session, "-b", pane, "--", cmd])
    print(f"side-pane: Rex pane {pane} ({mode})")
    return 0


def main() -> int:
    if sys.argv[1:2] == ["mergeable"] and len(sys.argv) == 3:
        return mergeable(sys.argv[2])
    if sys.argv[1:2] == ["rex"] and len(sys.argv) == 4 and sys.argv[2] in ("run", "stage"):
        return rex(sys.argv[2], sys.argv[3])
    print("usage: side_pane.py mergeable <cmd> | rex run|stage <cmd>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
