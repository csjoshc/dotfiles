#!/usr/bin/env python3
"""Show the worktree an agent pane claimed as the $worktree token in Herdr's agent rows.

An agent's cwd stays at the repository root when it claims a worktree, so Herdr cannot see the
claim; agents and clone/fanout report it here. Outside Herdr this is a silent no-op.
"""
import argparse
import fcntl
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

from herdr_backend import Client, active, runtime_directory

SOURCE = "dotfiles:worktree"
LIMIT = 80  # Herdr truncates token values to 80 characters.


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, check=True, timeout=5).stdout.strip()


def toplevel(path):
    try:
        return str(Path(git(path, "rev-parse", "--show-toplevel")).resolve())
    except (OSError, subprocess.SubprocessError):
        raise ValueError(f"not a git worktree: {path}") from None


def alive(path):
    try:
        return toplevel(path) == path
    except ValueError:
        return False


def render(claims):
    if not claims:
        return None
    branch = git(claims[0], "branch", "--show-current") or git(claims[0], "rev-parse", "--short", "HEAD")
    suffix = f" +{len(claims) - 1}" if len(claims) > 1 else ""
    return f"{Path(claims[0]).name}@{branch}"[:LIMIT - len(suffix)] + suffix


def change(claims, mode, path):
    if mode == "clear":
        return {"primary": None, "extras": []}
    if mode == "release":
        return {"primary": None if claims["primary"] == path else claims["primary"],
                "extras": [item for item in claims["extras"] if item != path]}
    if mode == "extra":
        return dict(claims, extras=[*claims["extras"], path])
    return dict(claims, primary=path)


def state_file(client, pane):
    # The server identity and terminal id keep a reissued pane id from inheriting old claims.
    key = hashlib.sha256(f"{client.identity}|{pane['pane_id']}|{pane['terminal_id']}".encode()).hexdigest()[:32]
    return runtime_directory(client.env) / "worktrees" / f"{key}.json"


def load(state):
    return json.loads(state.read_text()) if state.exists() else {"primary": None, "extras": []}


def claimed(client, pane):
    """The pane's live claims, the one its $worktree label names first; reads only."""
    claims = load(state_file(client, pane))
    return [item for item in (claims["primary"], *claims["extras"]) if item and alive(item)]


def update(client, pane, mode, path=None):
    """Apply one claim change to the pane, drop dead worktrees and report what is left."""
    pane = client.get(pane)
    state = state_file(client, pane)
    state.parent.mkdir(mode=0o700, exist_ok=True)
    lock = os.open(state.parent.parent / "worktrees.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock, "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        claims = change(load(state), mode, path)
        claims["primary"] = claims["primary"] if claims["primary"] and alive(claims["primary"]) else None
        claims["extras"] = [item for item in dict.fromkeys(claims["extras"])
                            if item != claims["primary"] and alive(item)]
        shown = render([item for item in (claims["primary"], *claims["extras"]) if item])
        client.call("pane.report_metadata", pane_id=pane["pane_id"], source=SOURCE, tokens={"worktree": shown})
        if shown:
            # Replace, never rewrite in place: a torn file would block every later call.
            state.with_suffix(".tmp").write_text(json.dumps(claims))
            os.replace(state.with_suffix(".tmp"), state)
        else:
            state.unlink(missing_ok=True)
    return shown


def announce(client, pane, path):
    """Label a pane that clone or fanout started in a leased worktree; a failure only warns."""
    try:
        update(client, pane, "primary", toplevel(path))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"herdr-worktree: no label on {pane}: {error}", file=sys.stderr)


def main(argv, env, client=None):
    parser = argparse.ArgumentParser(prog="herdr-worktree", description=(
        "Show PATH (default: the current directory's worktree) as this Herdr pane's worktree."))
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--extra", action="store_true", help="add a subagent's worktree, shown as +N")
    modes.add_argument("--release", action="store_true", help="drop PATH from this pane")
    modes.add_argument("--clear", action="store_true", help="drop every worktree from this pane")
    parser.add_argument("path", nargs="?", default=".")
    args = parser.parse_args(argv)
    if not active(env):
        return 0
    mode = "clear" if args.clear else "release" if args.release else "extra" if args.extra else "primary"
    try:
        path = None
        if mode != "clear":
            try:
                path = toplevel(args.path)
            except ValueError:
                if mode != "release":
                    raise
                # A released worktree may already be gone; match it by its absolute path.
                path = str(Path(args.path).resolve())
        client = client or Client(env)
        shown = update(client, client.current()["pane_id"], mode, path)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"herdr-worktree: {error}", file=sys.stderr)
        return 1
    print(f"herdr-worktree: {shown or '(none)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], dict(os.environ)))
