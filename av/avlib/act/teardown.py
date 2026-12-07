"""The end of a task's worktree: `remove` it unless a process still works in it, naming the processes
(`still`) and the files that are not committed (`kept_files`). Cancel, a merge's clean-up and a retry owed
after either call it."""

from __future__ import annotations

from pathlib import Path

from avlib import procs, runs

USERS_SHOWN = 5  # processes a kept worktree's sentence names, at most


def kept_files(worktree: Path) -> list[str]:
    """The files that would keep a task's worktree at a teardown, as runs.teardown finds them."""
    files = runs.uncommitted(worktree)
    return files if isinstance(files, list) else [f"(they could not be listed: {files.said})"]


def remove(project: Path, run: runs.Run, delete_branch: bool, own: str | None = None) -> tuple[str, str]:
    """(runs.teardown's sentence, why the worktree stayed), unless a process still has its working directory in
    the worktree: then the worktree and its branch are kept, and the processes named. Why it stayed is what an
    end's listeners are told (hooks.ENDED): "process" for that, or when the processes could not be listed,
    "files" when runs.teardown kept it for files that are not committed, else "". A worktree already gone is
    runs.teardown's to say. `own` is the branch the caller vouches for, handed to runs.teardown as it is: None
    for the task's own."""
    if Path(run.worktree).exists():
        users = procs.users(Path(run.worktree))
        if isinstance(users, str):
            return f"The worktree at {run.worktree} and its branch were kept: {users}.", "process"
        if users:
            return f"The worktree and its branch were kept: {still(users, run.worktree)}.", "process"
    torn = runs.teardown(project, run, delete_branch=delete_branch, own=own)
    return torn.said, "files" if torn.kept else ""


def still(users: list[tuple[str, int]], worktree: Path | str) -> str:
    """The processes that work in `worktree`, as a refusal names them: the first USERS_SHOWN, and how many more."""
    named = ", ".join(f"{name} (pid {pid})" for name, pid in users[:USERS_SHOWN])
    more = f" and {len(users) - USERS_SHOWN} more" if len(users) > USERS_SHOWN else ""
    return f"{named}{more} still {'runs' if len(users) == 1 else 'run'} in {worktree}"
