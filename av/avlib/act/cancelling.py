"""Cancel and Reopen of a task, and what the panel shows before a Cancel's Confirm (`cancel_plan`).

Cancel stops the agent, closes the pull request, removes the worktree (teardown.py), keeps the branch and
closes the task; it tells the ENDED listeners and Reopen the REOPENED ones (hooks.py). A task still starting
is put in lifecycle.py's CANCELLED, under its LOCK, so its agent is stopped once it has started. A test
replaces `on_origin` on this module.

A merge's clean-up of the task it ended is here beside Cancel's (`cleaned`): the hand-off forgotten, the
agent ended, the worktree removed and the task's branch deleted on origin, each a sentence landing's merge
answers with. The two endings stop an agent the same way and remove the same worktree, so they share this
module rather than landing's merge.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from avlib import pulls, runs
from avlib.acp import supervisor
from avlib.act import hooks, plans, sent, teardown
from avlib.act.lifecycle import CANCELLED, LOCK
from avlib.act.press import FETCH_TIMEOUT, Answer, Press, ask, bring_back, named, offered
from avlib.board import state


def on_origin(project: Path, branch: str) -> bool:
    """Whether origin holds `branch`, as `git ls-remote` finds it now. A remote that cannot be asked holds
    none: Cancel then says nothing of origin rather than claim a branch stays there."""
    status, said = ask(project, ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], FETCH_TIMEOUT)
    return status == 0 and any(line.split("\t")[-1] == f"refs/heads/{branch}" for line in said.splitlines())


def cancel(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Stop the agent, close the task's open pull request, remove its worktree (kept with its files
    named when it holds any not committed), keep its branch, and close the task as cancelled. The answer
    says the branch stays on origin only when origin has it: a branch never pushed is not there. A hand-off
    to a terminal is forgotten first, or nothing is cancelled: the task is closed last, and a look that came
    meanwhile would take the conversation of a live task back (takeback.py)."""
    bead, run, said = press.bead, runs.read(issue), []
    if state.handed(issue) and (refused := runs.forget(project, bead, [runs.TERMINAL, runs.HANDOFF_AGENT, runs.HANDOFF_LEADERS])):
        return Answer(False, f"Nothing was cancelled: its hand-off to a terminal could not be forgotten ({refused.said}). Cancel tries again.")
    agent = data["agents"].get(bead)
    if run and run.session and supervisor.holds(run.session):
        refused = supervisor.stop(run.session)
        said.append(f"Its agent was not stopped: {refused.said}." if refused else "Its agent was stopped.")
    elif agent and agent.get("status") == "starting":
        with LOCK:
            CANCELLED.add((str(project), bead))
        said.append("Its agent was still starting: it is stopped once it has started.")
    pull = data["pulls"].get(bead)
    if pull and pull["state"] in ("open", "draft"):
        status, out = ask(project, ["gh", "pr", "close", str(pull["number"])])
        said.append(f"Pull request #{pull['number']} was closed." if status == 0 else f"Pull request #{pull['number']} was not closed: {out}")
    kept = ""
    if run:
        gone, kept = teardown.remove(project, run, delete_branch=False)
        said.append(gone)
        if on_origin(project, run.branch):
            said.append(f"Nothing was deleted on origin: {run.branch} stays there too.")
    # A plan's live tickets are closed before its epic: bd closes no parent over a live child.
    said += plans.cancelling(project, issue, data)
    status, out = ask(project, ["bd", "close", bead, "--reason", state.CANCEL_REASON])
    if status:
        return Answer(False, " ".join([*said, f"The task was not closed: {out}"]))
    sent.drop(project, bead)  # the task ended: nothing is left to retry
    return Answer(True, " ".join([f"{bead} was cancelled.", *said, *hooks.task_ended(project, issue, "cancel", kept)]))


def reopen(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    bead = press.bead
    run = runs.read(issue)
    # Before anything is reopened: a merged task's branch was deleted with the merge, so opening
    # the bead would strand it in Stopped with no branch to resume from. It stays closed.
    if run is not None and state.merged(issue, data):
        return Answer(False, f"Not reopened: {bead} already merged, and its branch was deleted with the merge: "
                             "reopening it would strand it open with no branch to resume from.")
    status, out = ask(project, ["bd", "reopen", bead])
    if status:
        return Answer(False, f"Not reopened: {out}")
    if run is None:
        said = f"{bead} is open again and Ready: it never started."
    elif isinstance(restored := bring_back(project, run), Answer):
        said = f"{bead} is open again, but {restored.said[0].lower()}{restored.said[1:]}. Resume tries again."
    else:
        said = f"{bead} is open again. {restored}It shows Stopped: Resume continues its agent."
    return Answer(True, " ".join([said, *hooks.task_reopened(project, issue)]))


def cancel_plan(project: Path, bead: Any) -> dict:
    """What a Cancel of `bead` would do, as the panel shows it before its Confirm: whether an agent is
    stopped, the pull request closed, the worktree removed or kept with the files that keep it, and the
    branch that stays, and for a plan's epic the live tickets closed with it (`children`, as {id, title}).
    Reads, and runs nothing. Raises Refused as a press would be."""
    bead = named(bead)
    issue, data = offered(project, bead, "cancel")
    run, agent, pull = runs.read(issue), data["agents"].get(bead), data["pulls"].get(bead)
    kept = teardown.kept_files(Path(run.worktree)) if run and Path(run.worktree).exists() else []
    under = plans.live_tickets(project, issue, data)
    return {
        "agent": bool(agent) and agent.get("status") != "failed",
        "pull": {"number": pull["number"], "url": pull["url"]} if pull and pull["state"] in ("open", "draft") else None,
        "worktree": run.worktree if run and Path(run.worktree).exists() else "",
        "kept": kept,
        "branch": run.branch if run else "",
        # Whether origin holds the branch: the panel promises GitHub only where this is true.
        "origin": bool(run and on_origin(project, run.branch)),
    } | ({} if under is None else {"children": [{"id": i["id"], "title": i["title"]} for i in under]})


def words(said: str) -> str:
    """What git said, as the end of a sentence that closes with its own full stop."""
    return said.rstrip(".") or "it said nothing"


def warned(said: str) -> str:
    """What git said of a step after a merge that went through, as `words` gives it, without git's own
    "fatal:" or "error:" before it: the merge stands, so it reads as a warning. The fast-forward of the
    primary checkout and the deletion of the branch on origin say it so."""
    return words(re.sub(r"^(?:fatal|error): ", "", said.strip()))


def cleaned(project: Path, issue: dict, head: str) -> tuple[list[str], str]:
    """What became of the task's agent, its worktree and local branch, and its branch on origin, after its
    pull request merged: one sentence each, in that order, the agent ended first. A worktree whose agent
    would not end is kept, with its branch; a task never started from the board has none of them, and
    nothing is said of them. The branch on origin goes even when the worktree stays: the pull merged, so
    it holds nothing its base lacks, and what kept the worktree is in the worktree. `head` is the commit
    that merged: origin's branch is deleted only while it is still there. With the sentences comes why the
    worktree stayed, for the listeners of the task's end (hooks.ENDED): "agent" when its agent would not
    end, else `teardown`'s word, and "" for a task with no run. The one branch deleted, here and on origin, is
    the task's own, or for a plan's epic the one its DAG names now (plans.branch): never the one a run record
    alone names. A hand-off to a terminal is forgotten before any of it, and a sentence comes first only when
    bd would not forget it."""
    run = runs.read(issue)
    if run is None:
        return [], ""
    # The task is closed only after the clean-up: a look that came meanwhile would find a live task whose
    # terminal ended, and take its conversation back into the worktree being removed (takeback.py).
    unforgotten = []
    if state.handed(issue) and (refused := runs.forget(project, issue["id"], [runs.TERMINAL, runs.HANDOFF_AGENT, runs.HANDOFF_LEADERS])):
        unforgotten = [f"Its hand-off to a terminal could not be forgotten ({refused.said})."]
    own = plans.branch(project, issue)
    said, ended = stop_agent(project, issue, run)
    torn, kept = teardown.remove(project, run, delete_branch=True, own=own) if ended else ("", "agent")
    return [*unforgotten, said, *([torn] if torn else []), deleted_on_origin(project, issue["id"], run, head, own)], kept


def stop_agent(project: Path, issue: dict, run: runs.Run) -> tuple[str, bool]:
    """Stop the agent this server holds on the task after its merge. (what was done, whether no agent of this
    server runs in the worktree now). A process that outlives its stop still runs there. An agent still
    starting is stopped once it has started, as at a Cancel. A session handed to a terminal is not this
    server's to end: what still runs in the worktree keeps it (`teardown`)."""
    bead, worktree, kept = issue["id"], run.worktree, "so the worktree and its branch were kept"
    if run.session and supervisor.holds(run.session):
        pid = supervisor.release(run.session)
        if isinstance(pid, supervisor.Refusal):
            return f"Its agent still runs in {worktree}: it was not stopped ({pid.said}), {kept}.", False
        if outlives(pid):
            return f"Its agent still runs in {worktree}: its process ({pid}) did not end when it was stopped, {kept}.", False
        return "Its agent was stopped.", True
    if (supervisor.statuses(project).get(bead) or {}).get("status") == "starting":
        with LOCK:
            CANCELLED.add((str(project), bead))
        return f"Its agent still runs in {worktree}: it was starting, and is stopped once it has started, {kept}.", False
    if state.handed(issue):
        return "Its conversation was handed to a terminal: no agent of this server ran it.", True
    return "No agent was running on it.", True


def outlives(pid: int) -> bool:
    """Whether a process of the group a stopped agent led (supervisor._Group) is still there. What tests replace."""
    if pid <= 0:  # 0 would name this server's own group
        return False
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # there, or it cannot be told: either way the worktree is kept
        return True
    return True


def deleted_on_origin(project: Path, bead: str, run: runs.Run, head: str, own: str | None = None) -> str:
    """Delete the task's branch on origin after its pull merged at `head`, and say what became of it. Only the
    branch runs.make names for the task is deleted, or `own`, the branch the caller vouches for in its place (a
    plan's, plans.branch), checked as a branch name gh gives is (pulls.is_branch): a run record is metadata any
    local process can write, and it must not name origin's default branch here. A name vouched for is asked
    plans' rule again (plans.other_ref): one git could read as another ref, as `heads/main` or `origin/main`,
    is no plain branch, and nothing is deleted for it. The push names the branch's full ref and its lease the
    same one, so the lease guards the one ref the push can delete: a short name is whatever ref git fits it to,
    a tag or a notes ref where origin holds no branch of it. The lease deletes the branch only while
    origin has it at `head`: a commit pushed after the merge keeps it."""
    branch, task = run.branch, own or runs.BRANCH + bead
    if branch != task or not pulls.is_branch(branch):
        return f"Nothing was deleted on origin: {branch!r} is not the task's branch, {task}."
    if own and (why := plans.other_ref(project, branch)):
        return f"Nothing was deleted on origin: the branch {branch} {why}."
    ref = f"refs/heads/{branch}"
    push = ["git", "push", f"--force-with-lease={ref}:{head}", "origin", "--delete", ref]
    status, said = ask(project, push, FETCH_TIMEOUT)
    if status == 0:
        return f"The branch {branch} was deleted on origin."
    if "stale info" not in said:
        return f"The branch {branch} was not deleted on origin: {warned(' '.join(said.split()))}."
    # The lease refused: origin's branch is not at the merged head. Of a ref named in full git says that of one
    # that is gone too, as when GitHub deletes a merged pull's branch itself, so origin is asked which it is.
    # The question is this call's own, since its failure is no answer: of the branch nothing is known then.
    status, said = ask(project, ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], FETCH_TIMEOUT)
    if status:
        return f"The branch {branch} was not deleted on origin: origin could not be asked whether it is still there ({warned(' '.join(said.split()))})."
    if any(line.split("\t")[-1] == f"refs/heads/{branch}" for line in said.splitlines()):
        return f"The branch {branch} was not deleted on origin: it holds commits pushed after the merge."
    return f"The branch {branch} was gone from origin already."
