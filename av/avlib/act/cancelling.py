"""Cancel and Reopen of a task, and what the panel shows before a Cancel's Confirm (`cancel_plan`).

Cancel stops the agent, closes the pull request, removes the worktree (teardown.py), keeps the branch and
closes the task; it tells the ENDED listeners and Reopen the REOPENED ones (hooks.py). A task still starting
is put in lifecycle.py's CANCELLED, under its LOCK, so its agent is stopped once it has started. A test
replaces `on_origin` on this module.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from avlib import runs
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
    if state.handed(issue) and (refused := runs.forget(project, bead, [runs.TERMINAL])):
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
    status, out = ask(project, ["bd", "reopen", bead])
    if status:
        return Answer(False, f"Not reopened: {out}")
    run = runs.read(issue)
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
    } | ({} if under is None else {"children": [{"id": i["id"], "title": i["title"]} for i in under]})
