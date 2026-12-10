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
from pathlib import Path

MERGEABLE_WAIT = float(os.environ.get("SIDE_PANE_MERGEABLE_WAIT", "2"))
RUN_TIMEOUT = 30.0  # seconds one gh or rex call may take
MANAGED = Path(__file__).resolve().parents[3] / "lib" / "tools" / "managed_merge.py"  # link-ok: base package owns the repository tooling
# A merge method or an auto/admin switch would change or skip the commit the candidate checked.
ALTERS = {"--squash": "--squash", "-s": "--squash", "--rebase": "--rebase", "-r": "--rebase",
          "--auto": "--auto", "--admin": "--admin", "--disable-auto": "--disable-auto"}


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


def managed_command(cmd: str) -> str:
    """The managed merge a staged `gh pr merge` becomes: the same selector, through the shared engine.
    An option that would land another commit (squash, rebase, auto, admin) is refused, not reinterpreted."""
    words = shlex.split(cmd.split("gh pr merge", 1)[1])
    if altered := next((ALTERS[word] for word in words if word.split("=")[0] in ALTERS), None):
        raise ValueError(f"{altered} would change or skip the commit the candidate checks; stage a plain merge")
    kept: list[str] = []
    picked = selector(cmd)
    i = 0
    while i < len(picked):
        if picked[i] in ("-R", "--repo"):
            kept += ["--repo", picked[i + 1] if i + 1 < len(picked) else ""]
            i += 2
        else:
            kept.append(picked[i])
            i += 1
    return shlex.join(["python3", str(MANAGED), "merge", *kept])


def contains_base(repo: str, base: str, head: str) -> int:
    """A MERGEABLE PR still lands untested when its head lacks the base's newer commits, so the
    merged main differs from what the branch's tests ran on; refuse unless GitHub's compare says 0."""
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
        # One read answers both checks. gh pr view has no base-repository field; the PR url's
        # owner/repo is the base, even for -R.
        proc = _run(["gh", "pr", "view", *selector(cmd), "--json", "mergeable,url,baseRefName,headRefOid",
                     "--jq", '[.mergeable, (.url | split("/")[3:5] | join("/")), .baseRefName, .headRefOid]'
                     ' | join(" ")'])
        if proc.returncode:
            break
        state, repo, base, head = (proc.stdout.split() + ["", "", "", ""])[:4]
        if state == "MERGEABLE":
            return contains_base(repo, base, head)
        if state == "CONFLICTING":
            print("side-pane: PR has merge conflicts; resolve them, then stage the merge", file=sys.stderr)
            return 1
        time.sleep(MERGEABLE_WAIT)
    print(f"side-pane: could not prove the PR is conflict-free ({state or 'no answer'}); not staged", file=sys.stderr)
    return 1


def _session_args() -> list[str]:
    """-s only when the environment names it, so a block id can find its own session.

    A harness shell or launcher can keep REX_BLOCK and drop REX_SESSION; rex resolves the
    session from the block, and only a flag Rex was not given can be wrong.
    """
    session = os.environ.get("REX_SESSION")
    return ["-s", session] if session else []


def _prompt_drawn(pane: str) -> bool:
    """Any non-blank line on the new pane. login(1)'s "Last login" lands before the
    prompt draws, so that line alone must not end the wait."""
    proc = _run(["rex", "capture", *_session_args(), "-b", pane, "--trim"])
    return any(line.strip() for line in proc.stdout.splitlines() if not line.startswith("Last login: "))


def _live_block(block: str) -> bool:
    """A harness shell can hold a block id from a closed pane, and rex refuses a dead anchor."""
    return _run(["rex", "block", "inspect", block, "--json", "--autostart=false"]).returncode == 0


def rex(mode: str, cmd: str) -> int:
    block = os.environ.get("REX_BLOCK")
    # Without a session the block is unchecked, so a stale one is dropped for Rex's focused block.
    if block and not os.environ.get("REX_SESSION") and not _live_block(block):
        block = None
    shell = os.environ.get("SHELL", "/bin/sh")
    split = [
        "rex", "split", *_session_args(), *(["-b", block] if block else []),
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
            if _prompt_drawn(pane):
                break
            time.sleep(0.1)
        _run(["rex", "send", *_session_args(), "-b", pane, "--", cmd])
    print(f"side-pane: Rex pane {pane} ({mode})")
    return 0


def main() -> int:
    if sys.argv[1:2] == ["mergeable"] and len(sys.argv) == 3:
        return mergeable(sys.argv[2])
    if sys.argv[1:2] == ["managed"] and len(sys.argv) == 3:
        try:
            print(managed_command(sys.argv[2]))
        except ValueError as error:
            print(f"side-pane: {error}", file=sys.stderr)
            return 3
        return 0
    if sys.argv[1:2] == ["rex"] and len(sys.argv) == 4 and sys.argv[2] in ("run", "stage"):
        return rex(sys.argv[2], sys.argv[3])
    print("usage: side_pane.py mergeable <cmd> | managed <cmd> | rex run|stage <cmd>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
