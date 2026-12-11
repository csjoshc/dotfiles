"""Reply, Allow and Deny and View changes: `reply`, the step `answer`, `view_changes`; and `tell`, the one
message the server itself files for a task's agent on the same path. New task's two entry points (`create`,
`create_plan`) are the act package's, which run `avlib.tasks`.

Two presses carry text the user typed in av's panel, and they alone: a Reply's arrives as a request filed
on the task's subject (deliver), the path a comment takes; a New task's title, details and parent reach
`bd create` as the values of its options, each one element of one argv and never read by a shell.

- Allow and Deny answer the permission request the task's agent waits on, the one the card showed and
  no newer one, with its once-only options (permissions.card); a request no longer open answers nothing.
- Reply files its text on the task's subject, bound to the task's session, so it reaches the agent as a
  prompt (next, during a turn); a task with a run and no agent has its session resumed for it first, so the
  reply is the agent's next message. View changes writes the task's diff, uncommitted changes included, as
  a page beside its subject and bound to the same session, and answers its address.
- New task creates an open task from a title and details, a child of the parent the page names if any, with
  the harness the panel picked kept in its metadata (`av_harness`) when it is not the default, so Start
  preselects it; the task shows Ready. The rules and the `bd create` call are the write service's
  (`avlib.tasks`, which `av task create` runs too); a press adds the board refresh after it.

The `press` argument of `answer` hides the module of that name inside it: `_changed`, which takes none,
is the one that reads `press.call`. Of the act modules it imports press and lifecycle, the second for the
resume a Reply makes (`continue_session`), and autocontinue, whose count a Reply starts again (`reset`).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import deliver, diff, kinds, runs, tasks
from avlib.acp import supervisor
from avlib.act import autocontinue, press
from avlib.act.lifecycle import continue_session
from avlib.act.press import NOT_OPEN, Answer, Press, Refused, named, offered, show
from avlib.board import paths, state

TITLE_CAP = tasks.TITLE_CAP  # characters of a new task's title
DETAILS_CAP = tasks.DETAILS_CAP  # characters of a new task's details: as many as any text a page files


def answer(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Allow or Deny: the request the card showed, when it is the one the agent waits on now, answered with
    the card's option for the press. Raises Refused for any other id: answered, withdrawn or another."""
    request = (data["agents"].get(press.bead) or {}).get("request")
    run = runs.read(issue)
    if not isinstance(request, dict) or str(request["id"]) != press.request or not run or not run.session:
        raise Refused(f"{NOT_OPEN}: the agent waits on another one or none")
    refused = supervisor.answer(run.session, request["id"], request[press.verb])
    if refused:
        return Answer(False, f"Nothing answered: {refused.said}.")
    if press.verb == "allow":
        return Answer(True, "Allowed once: the agent goes on with it.")
    return Answer(True, "Denied: the agent was told no.")


def still(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Still working: the silent turn is told it is still going, so its silence count starts again and
    Needs you clears. Nothing is sent to the agent; a turn no longer silent, or no agent of the server
    holding it, answers nothing."""
    if "still" not in state.actions(issue, data):
        return Answer(False, f"{press.bead}: its turn is no longer marked silent.")
    run = runs.read(issue)
    agent = supervisor.holding(run.session) if run is not None and run.session else None
    if agent is None or not agent.still_working():
        return Answer(False, f"{press.bead}: no silent turn is running to clear.")
    return Answer(True, "Still working: the silence count started again.")


def reply(project: Path, bead: Any, text: Any, changed: Callable[[Path], None] | None = None) -> dict:
    """File `text`, what the user typed in the panel's Reply section, as a chat request on the task's subject.
    It reaches the agent the subject is bound to as any request does (deliver): a prompt to an agent this server
    holds, next after a turn that runs, and held for one that cannot be reached. A task with a run and no agent
    (Stopped, or In review with none) has its session resumed first, as Resume does but with no text of its own,
    so the reply is the agent's next message. Answers {done, said, agentConnected}. Raises Refused, having filed
    and run nothing, for a bead that is not one the tracker holds and a state that offers no Reply, and
    ValueError for a text the kinds registry refuses (empty, or over its cap)."""
    bead = named(bead)
    kinds.check([{"kind": "chat", "text": text}])
    issue, data = offered(project, bead, "reply")
    run, resumed = runs.read(issue), ""
    try:
        # A session handed to a terminal is the TUI's there: the reply reaches it through the harness's delivery.
        if run and not data["agents"].get(bead) and not state.handed(issue):
            back = continue_session(project, issue, run, "", changed or show)
            if not back.done:
                return {"done": False, "said": f"Nothing sent: {back.said}", "agentConnected": False}
            resumed = f"{back.said} "
        sent = deliver.submit_request(paths.task_subject(project, bead), "chat", text)
    finally:
        show(project)
    autocontinue.reset(project, bead)  # what the user sent starts the count again
    if sent["agentConnected"]:
        said = f"Sent to the agent on {bead}: it reads it now, or next once its turn ends."
    else:
        said = f"Held: the agent on {bead} cannot be reached now, and gets the reply once it can."
    return {"done": True, "said": resumed + said, "agentConnected": sent["agentConnected"]}


def tell(project: Path, issue: dict, data: dict, text: str) -> None:
    """File `text`, one message the server sends a task's agent, as a chat request on the task's subject:
    a Reply's path, with no press and no page's words behind it. It reaches the held session as a prompt,
    a task in a terminal through its harness's own delivery, and a task with a run and no agent has its
    session resumed for it first, the message its next turn's text; an agent that cannot be reached has
    it held, as a reply is, until it can."""
    bead = issue["id"]
    run = runs.read(issue)
    try:
        # A session handed to a terminal is the TUI's there: the message reaches it through the delivery.
        if run and not data["agents"].get(bead) and not state.handed(issue):
            continue_session(project, issue, run, "", show)
        deliver.submit_request(paths.task_subject(project, bead), "chat", text)
    finally:
        show(project)


def create(project: Path, title: Any, details: Any, harness: Any = None, parent: Any = None) -> dict:
    """Create an open task in the project's tracker from what the user typed in the panel's New task section, and
    answer {done, said, bead}: the new bead's id once bd printed one. `harness` is the one the panel picked; "" or
    None is the default. `parent` is the bead id of the epic the task joins, "" or None for none; whether the
    tracker holds it and takes a child for it is bd's to answer. The rules and the one `bd create` call are the
    write service's (`avlib.tasks.create`, which `av task create` runs too); a press adds the board refresh, made
    once a call ran. Raises Refused, having refreshed nothing, for what that service refuses. A bd that refuses,
    is missing or runs out of time is an answer, its words unchanged. The board page is refreshed before the
    answer, and shows the task Ready."""
    made = tasks.create(project, title, details, harness, parent)
    show(project)
    return {"done": made["ok"], "said": made["said"], "bead": made["bead"]}


def _nothing(why: str) -> dict:
    return {"done": False, "said": f"Nothing to show: {why}.", "url": ""}


def _changed(run: runs.Run, page: Path, title: str) -> diff.Built | str:
    """The run's worktree diffed against the merge base of its branch and origin's base, what is not
    committed and what git does not track included, written as the page; or why there is none to show."""
    request = diff.Request(
        worktree=Path(run.worktree),
        root=Path(run.worktree),
        page=page,
        title=title,
        subject=f"{run.branch} against origin/{run.base}, with what is not committed yet",
        merge_base=f"origin/{run.base}",
        untracked=True,
    )
    try:
        made = diff.build(request, run=press.call)
    except diff.Error as e:
        return str(e)
    return made if made.files else f"{run.branch} has no changes against origin/{run.base} yet"


def view_changes(project: Path, bead: Any) -> dict:
    """Write what the task's branch changed as a diff page, and answer {done, said, url}: the page's address,
    which the shell opens in a new tab. The diff is of its worktree, uncommitted changes included, against the
    merge base of its branch and origin's base. The page is written under the project beside the task's
    subject, never in the worktree, where a file under .agent-local/ would keep it at a teardown; its thread is
    bound to the session the task's subject is, so a comment on it reaches the task's agent. A task with no
    run, a worktree that is gone, a git that refuses and a branch with no change answer that there is nothing
    to show. Raises Refused for a bead the tracker does not hold and a state that offers no View changes."""
    bead = named(bead)
    issue, _ = offered(project, bead, "diff")
    run = runs.read(issue)
    if run is None:
        return _nothing(f"{bead} was not started from the board, so it has no worktree")
    if not Path(run.worktree).is_dir():
        return _nothing(f"the worktree of {bead} is gone; Resume brings it back from {run.branch}")
    subject = paths.task_subject(project, bead)
    page = Path(subject).with_name(f"{bead}-diff.html")
    title = f"Changes of {bead}: {issue.get('title') or '(untitled)'}"
    built = _changed(run, page, title)
    if isinstance(built, str):
        return _nothing(built)
    url, session = deliver.show_bound(page, subject)
    goes = "go to its agent" if session else "wait for an agent: none was bound to it"
    noun = "file" if len(built.files) == 1 else "files"
    return {"done": True, "said": f"The changes of {bead} ({len(built.files)} {noun}) open in a new tab; comments on them {goes}.", "url": url}
