"""The clean-up a merge or a Cancel still owes a task whose worktree it kept: the listeners of the task's end
(`ended`), of its reopen (`reopened`) and of a look at the board (`looked`), put in their lists (hooks.py) by
act/__init__.py.

A clean-up that keeps the worktree for a process still running in it — the user's own, or the agent a merge
could not end — marks the bead `av_cleanup` (runs.CLEANUP) with how the task ended, "merge" or "cancel". Each
look at the board retries it on the closed tasks that carry the mark (`looked`): the same teardown the press
ran (`teardown.remove`), asked to delete the task's branch for a merge and to keep it for a cancel, a
plan's DAG branch for a plan's epic (`plans.branch`). Whether that branch goes is the teardown's to decide, as
at the press, and nothing here helps it: git deletes a branch only where it finds it merged, in its upstream
or, with none to ask (the merge deleted the task's branch on origin), in the HEAD of the project's checkout,
which holds what merged once the merge fast-forwarded it. A branch git keeps stays, and the log says so. A
process still there, or one the system cannot list, changes nothing and the mark stays for the next look; a
worktree already gone only forgets it; anything else — removed, or kept with its files that are not committed
named in the server's log — ends the debt and the mark is forgotten, so a worktree is removed at most once.
Files that are not committed keep the worktree as at any clean-up, and alone they owe nothing: those are the
user's. A Reopen forgets the mark without a retry: a cancelled task brought back keeps what it held.

A retry removes a worktree with no press, on the word of a record any process that can write the tracker can
write. So nothing is removed unless the worktree is the run's own (`_foreign`), and that is found before any
git call: the retry itself fetches nothing, writes no git config and asks origin nothing. The look read the
board a while ago, so the task is read again just before the teardown (`_retry`): one that is open again keeps
its worktree. It never forces, deletes no branch a Cancel kept, touches nothing of origin's — a merge deleted
its branch at the press — and acts on a closed task only: a mark a local process wrote on a live one removes
nothing. What a retry did is said in the server's log alone (`av: <bead>: ...`); the board's page and the
press's answers say nothing of it.

Of the act modules it imports plans, press and teardown.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path

from avlib import procs, runs, sweep
from avlib.act import plans, press, teardown


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """A Cancel or a merge ended the task, `how` ("cancel" or "merge"), and `kept` is why its worktree stayed
    (hooks.ENDED). A worktree kept for a process or an agent is owed the clean-up: mark the bead with how it
    ended, so a look retries it once nothing runs there. Files that are not committed owe nothing. No sentence:
    the press's own said the worktree was kept."""
    if kept not in ("process", "agent"):
        return []
    if refused := runs.mark(project, issue["id"], runs.CLEANUP, how):
        print(f"av: {issue['id']}: the clean-up it is owed could not be marked ({refused.said}).", flush=True)
    return []


def reopened(project: Path, issue: dict) -> list[str]:
    """A Reopen opened the task again: the clean-up it was owed is cancelled with it. The mark is forgotten;
    the worktree a cancelled task kept is the reopened task's own. No sentence."""
    _forget(project, issue["id"])
    return []


def looked(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """The server looked at the board, and `data` is what the look read: retry the clean-up each closed task's
    mark still owes, once its worktree is found the run's own and no process works in it. A process still
    there, or one the system cannot list, changes nothing and the mark stays: the next look tries again. A
    live task is left alone whatever its record says: a mark a local process wrote removes nothing."""
    idle = []
    # One listing of the processes serves every closed task of the look; each retry's teardown lists again.
    with procs.one_listing():
        for issue in data["issues"]:
            how = runs.marks(issue).get(runs.CLEANUP, "")
            if how not in runs.CLEANUPS or issue.get("status") in sweep.LIVE:
                continue
            run = _owned(project, issue, data["issues"])
            if run is not None and procs.users(Path(run.worktree)) == []:
                idle.append(issue["id"])
    for bead in idle:
        _retry(project, bead)


def _retry(project: Path, bead: str) -> None:
    """Run again the clean-up `bead` is owed, now that nothing runs in its worktree: the teardown the press ran
    (`teardown.remove`), for the task as the tracker holds it now. The look read the board before it listed
    the processes: a Reopen, a Start or another look may have come since. A task that is open again keeps its
    worktree, and a mark still on it is forgotten; one the tracker no longer answers for, or whose mark is gone,
    is left as it is, as it is while the tracker cannot be read, which is logged in one line. A process that
    reached the worktree since changes nothing and the mark stays; anything else the teardown did is logged
    in one line and ends the debt."""
    try:
        held = press.beads(project)
    except press.Refused as refused:
        print(f"av: {bead}: the clean-up it is owed waits: {refused}.", flush=True)
        return
    issue = held.get(bead)
    if issue is None:
        return
    how = runs.marks(issue).get(runs.CLEANUP, "")
    if issue.get("status") in sweep.LIVE:
        if how:
            print(f"av: {bead}: it is open again: its worktree stays, and what it was owed is forgotten.", flush=True)
            _forget(project, bead)
        return
    run = _owned(project, issue, held.values()) if how in runs.CLEANUPS else None
    if run is None:
        return
    # As the press asked: a merge deletes the branch it vouches for, where git finds it merged; a Cancel none.
    merged = how == "merge"
    own = plans.branch(project, issue) if merged else None
    torn, kept = teardown.remove(project, run, delete_branch=merged, own=own)
    if kept == "process":  # a process reached it between the listing and the teardown
        return
    print(f"av: {bead}: the clean-up it was owed ran again. {' '.join(torn.split())}", flush=True)
    _forget(project, bead)


def _owned(project: Path, issue: dict, issues: Iterable[dict]) -> runs.Run | None:
    """The run of `issue` when a clean-up may remove its worktree: the worktree is there, and among the rows
    `issues` it is the run's own. Else None, and the mark is forgotten: the task has no run, its worktree is
    gone already, or it is not the run's own (`_foreign`), which the log says in one line. Starts no process."""
    bead, run = issue["id"], runs.read(issue)
    if run is None or not Path(run.worktree).exists():
        _forget(project, bead)
        return None
    if why := _foreign(project, bead, run, issues):
        print(f"av: {bead}: the clean-up it was owed is forgotten, and nothing was removed: {why}.", flush=True)
        _forget(project, bead)
        return None
    return run


def _foreign(project: Path, bead: str, run: runs.Run, issues: Iterable[dict]) -> str:
    """Why the worktree `run` names is not `bead`'s to have removed, "" when it is. Nothing ties a record's
    worktree to its bead but this: it passes the check every teardown makes (`runs.owned`: a folder directly
    under the project's worktrees directory, reached through no symbolic link, so never the primary checkout),
    and no other bead's run among `issues` names the same folder, however its path is spelled."""
    worktree = runs.owned(project, run)
    if isinstance(worktree, runs.Refusal):
        return worktree.said
    for other in issues:
        theirs = runs.read(other) if other["id"] != bead else None
        if theirs and _same(project / theirs.worktree, worktree):
            return f"{run.worktree} is the worktree of {other['id']}'s run"
    return ""


def _same(one: Path, other: Path) -> bool:
    """Whether two paths name one folder: as they resolve, or, where both are there, as the file system holds
    them, which may ignore the case of a letter."""
    try:
        return one.resolve() == other.resolve() or one.samefile(other)
    except (OSError, RuntimeError, ValueError):  # one is not there, cannot be followed, or is no path at all
        return False


def _forget(project: Path, bead: str) -> None:
    """Forget the bead's mark. A write bd refuses is logged: the mark stays, and the next look asks again."""
    if refused := runs.forget(project, bead, [runs.CLEANUP]):
        print(f"av: {bead}: the mark of the clean-up it was owed could not be forgotten ({refused.said}).", flush=True)
