#!/usr/bin/env python3
"""Open Freebuff in a claimed worktree when started from the primary checkout.

Freebuff has no tool-call hook, so this launcher is the enforcement point for `fbs`.
A linked worktree, a non-repository directory, a feature branch, `login`/`doctor`,
`--help`/`--version`, or an explicit `--cwd` pass through. The primary on
main claims a treehouse lease (falling back to .worktrees/) and opens Freebuff with
--cwd there, and only when a Freebuff exists to run: a lease for a binary that cannot
start would never be released. The lease is held as `freebuff`; nothing here learns when
Freebuff ends, so the sweep in herdr/program_clone_lease.py returns it once it is idle.
A Freebuff that fails to start gives its claim back here.
`--continue` on the primary on main is refused: Freebuff works in the directory it is
started from (`--cwd` defaults to it), so the session would go on in the primary, and a
freshly claimed worktree holds none of the work it would go on with.
"""

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROTECTED = frozenset({"main", "master", "trunk", "dev"})
PASSTHROUGH = frozenset({"login", "doctor", "-h", "--help", "-v", "--version"})  # not a new session: no claim


def git(repo: Path, *args: str) -> str | None:
    try:
        run = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return run.stdout.strip() if run.returncode == 0 else None


def is_linked(repo: Path) -> bool:
    """True when `repo` is a linked worktree, not the shared primary checkout."""
    dirs = git(repo, "rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir")
    if not dirs:
        return False
    lines = dirs.splitlines()
    return len(lines) == 2 and lines[0] != lines[1]


def run(cmd: list[str], cwd: Path, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    """A command that could not start or did not end reads as one that failed, and says which."""
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(cmd, 1, "", f"{Path(cmd[0]).name}: {exc}")


def claim(repo: Path) -> tuple[Path, list[list[str]]]:
    """Lease a worktree, or cut one under .worktrees; never returns the primary.

    With the path come the commands that give the claim back, for a Freebuff that then fails to start.
    """
    stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}"
    branch = f"freebuff/{stamp}"
    errors: list[str] = []
    treehouse = os.environ.get("TREEHOUSE_BIN") or shutil.which("treehouse")
    if treehouse:
        leased = run([treehouse, "get", "--lease", "--no-fetch", "--lease-holder", "freebuff",
                      "-b", branch], repo)
        if leased.returncode == 0:
            printed = leased.stdout.strip().splitlines()
            path = Path(printed[-1]) if printed else None
            if path and path.is_dir():
                return path, [[treehouse, "return", str(path), "--if-lease-holder=freebuff"]]
        errors.append(leased.stderr.strip() or f"treehouse exited {leased.returncode}")
    # No pool, or treehouse refused: a fresh worktree still keeps this session out of the primary.
    path = repo / ".worktrees" / f"freebuff-{stamp}"
    cut = run(["git", "-C", str(repo), "worktree", "add", str(path), "-b", branch], repo)
    if cut.returncode == 0:
        # Neither is forced: both refuse once the worktree holds work.
        return path, [["git", "-C", str(repo), "worktree", "remove", str(path)],
                      ["git", "-C", str(repo), "branch", "-d", branch]]
    errors.append(cut.stderr.strip() or f"git worktree add exited {cut.returncode}")
    raise RuntimeError("; ".join(errors))


def binary() -> str | None:
    """The Freebuff to run, only when it exists: a claim made for a binary that cannot start leaks its lease."""
    return shutil.which(os.environ.get("FREEBUFF_BIN") or "freebuff")


def launch_here(argv: list[str]) -> int:
    executable = binary()
    if not executable:
        print("freebuff-worktree: freebuff is not on PATH", file=sys.stderr)
        return 1
    args = argv if "--trust-agents" in argv else ["--trust-agents", *argv]
    os.execvpe(executable, [executable, *args], os.environ)
    return 1


def open_claimed(executable: str, path: Path, argv: list[str]) -> int:
    herdr = shutil.which("herdr-worktree")
    if herdr:
        labelled = run([herdr, str(path)], path, timeout=10)
        if labelled.returncode != 0:
            print(f"freebuff-worktree: herdr-worktree: {labelled.stderr.strip()}", file=sys.stderr)
    os.chdir(path)
    os.execvpe(executable, [executable, "--cwd", str(path), "--trust-agents", *argv], os.environ)
    return 1


def main(argv: list[str]) -> int:
    if (any(arg in PASSTHROUGH for arg in argv)
            or any(arg == "--cwd" or arg.startswith("--cwd=") for arg in argv)):
        return launch_here(argv)
    cwd = Path.cwd()
    root = git(cwd, "rev-parse", "--show-toplevel")
    if not root:
        return launch_here(argv)
    repo = Path(root)
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    if is_linked(repo) or (branch is not None and branch not in PROTECTED):
        return launch_here(argv)
    if "--continue" in argv:
        print("freebuff-worktree: --continue here would go on in the primary checkout; run it in the "
              "session's worktree, or name that with --cwd", file=sys.stderr)
        return 1
    executable = binary()
    if not executable:
        print("freebuff-worktree: freebuff is not on PATH", file=sys.stderr)
        return 1
    try:
        path, undo = claim(repo)
    except (OSError, RuntimeError) as error:
        print(f"freebuff-worktree: cannot claim a worktree: {error}", file=sys.stderr)
        return 1
    print(f"freebuff-worktree: {path}", file=sys.stderr)
    try:
        return open_claimed(executable, path, argv)
    except OSError:
        # Nothing runs in the claim, and the sweep never sees a .worktrees one: give it back now.
        for command in undo:
            undone = run(command, repo)
            if undone.returncode != 0:
                print(f"freebuff-worktree: {path} is still claimed: {undone.stderr.strip()}", file=sys.stderr)
                break
        raise


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except OSError as error:
        print(f"freebuff-worktree: {error}", file=sys.stderr)
        sys.exit(1)
