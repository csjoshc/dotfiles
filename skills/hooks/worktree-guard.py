#!/usr/bin/env python3
"""PreToolUse (file edits): agents edit in a worktree, never in the primary checkout on main.

Mode: halt (exit 2; harnesses relay stderr to the agent). A primary checkout on a feature branch
is allowed, and so is `.agent-local/` or `.handoff/` in the primary: per-checkout planning state
belongs there (AGENTS.md, "Parallel work"). A linked worktree is always allowed.

Fails open when the path is outside git, git cannot answer, or the payload names no edit tool:
this routes work, it is not the history boundary (that is merge-gate.py). A crash here must not
make every edit in every repository impossible.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

PROTECTED = {"main", "master", "dev", "trunk"}
EXEMPT = (".agent-local", ".handoff")
PATCH_MARKS = ("*** Update File: ", "*** Add File: ", "*** Move to: ", "*** Delete File: ")
BUDGET = 2.0  # seconds for both git probes, inside every harness's 5 s hook timeout
EDIT_TOOLS = {
    "ast_edit", "apply_patch", "create_file", "edit", "edit_file", "multiedit", "multi_edit",
    "notebook_edit", "notebookedit", "patch", "str_replace", "write", "write_file",
}


def _git(repo: str, *args: str) -> str | None:
    """Stdout of a probe, or None when git cannot answer (allowed: this guard fails open)."""
    try:
        run = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                             timeout=BUDGET, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def _patch_targets(patch: str) -> list[str]:
    targets: list[str] = []
    for line in patch.splitlines():
        for mark in PATCH_MARKS:
            if line.startswith(mark):
                path = line[len(mark):].strip()
                if path:
                    targets.append(path)
                break
    return targets


def _targets(payload: dict) -> list[str]:
    """Every edited path the payload names; apply_patch carries them in its headers."""
    args = payload.get("tool_input")
    if not isinstance(args, dict):
        return []
    found: list[str] = []
    for key in ("file_path", "filePath", "path", "notebook_path"):
        value = args.get(key)
        if isinstance(value, str) and value:
            found.append(value)
    paths = args.get("paths")
    if isinstance(paths, list):
        found.extend(p for p in paths if isinstance(p, str) and p)
    patch = args.get("patch") if isinstance(args.get("patch"), str) else args.get("input")
    if isinstance(patch, str):
        found.extend(_patch_targets(patch))
    return list(dict.fromkeys(found))


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath((os.path.abspath(path), os.path.abspath(root))) == os.path.abspath(root)
    except ValueError:  # different drives (Windows): cannot be inside
        return False


def _existing_dir(path: str, fallback: str) -> str:
    cur = path if os.path.isdir(path) else os.path.dirname(path) or fallback
    while cur and not os.path.isdir(cur):
        parent = os.path.dirname(cur)
        if parent == cur:
            return fallback
        cur = parent
    return cur or fallback


def _protected_primary(root: str) -> str | None:
    dirs = _git(root, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    lines = dirs.splitlines() if dirs else []
    if len(lines) != 2 or lines[0] != lines[1]:
        return None  # a linked worktree (or unreadable): nothing to route
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    if not branch or branch == "HEAD" or branch not in PROTECTED:
        return None
    return (f"{root} is the primary checkout on {branch}, so a write here races every other "
            f"session. Create a worktree and edit there: `git worktree add .worktrees/<slug> "
            f"-b <branch>`, or start this session in one (`treehouse get`).")


def _reason_for_target(target: str | None, session: str) -> str | None:
    if target:
        target = os.path.expanduser(target)
        if not os.path.isabs(target):
            target = os.path.join(session, target)
        target = os.path.realpath(target)
        start = _existing_dir(target, session)
    else:
        start = session
    root = _git(start, "rev-parse", "--show-toplevel")
    if not root:
        return None  # not a git checkout, or git could not answer
    if target:
        if not _inside(target, root):
            return None  # another checkout entirely; its own repository decides
        relative = os.path.relpath(os.path.abspath(target), root)
        if relative.split(os.sep)[0] in EXEMPT:
            return None  # planning and handoff state is per checkout and lives in the primary
    return _protected_primary(root)


def reason(payload: dict) -> str | None:
    tool = str(payload.get("tool_name", "")).lower()
    if tool not in EDIT_TOOLS:
        return None
    session = str(payload.get("cwd") or os.environ.get("DEVIN_PROJECT_DIR")
                  or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    targets = _targets(payload)
    if not targets:
        return _reason_for_target(None, session)
    for target in targets:
        found = _reason_for_target(target, session)
        if found:
            return found
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
        found = reason(payload) if isinstance(payload, dict) else None
    except Exception:
        return 0  # fail open; a routing guard must not stop every edit
    if not found:
        return 0
    print(f"BLOCKED [worktree-guard]: {found}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
