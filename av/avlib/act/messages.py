"""Reply, Allow and Deny, View changes and New task: `reply`, the step `answer`, `view_changes`, and
`create` with what its panel shows first (`create_plan`); and `tell`, the one message the server itself
files for a task's agent on the same path.

Two presses carry text the user typed in av's panel, and they alone: a Reply's reaches a call only as a
request filed on the task's subject (deliver), the path a comment takes; a New task's title, details and
parent reach `bd create` as the values of its options, each one element of one argv and never read by a shell,
after `create` checked them against their rules (a parent only as a whole bead id, `_under`).

- Allow and Deny answer the permission request the task's agent waits on, the one the card showed and
  no newer one, with its once-only options (acp.card); a request no longer open answers nothing.
- Reply files its text on the task's subject, bound to the task's session, so it reaches the agent as a
  prompt (next, during a turn); a task with a run and no agent has its session resumed for it first, so the
  reply is the agent's next message. View changes writes the task's diff, uncommitted changes included, as
  a page beside its subject and bound to the same session, and answers its address.
- New task creates an open task from a title and details, a child of the parent the page names if any, with
  the harness the panel picked kept in its metadata (`av_harness`) when it is not the default, so Start
  preselects it; the task shows Ready.

The `press` argument of `answer` hides the module of that name inside it: `_changed`, which takes none,
is the one that reads `press.call`. Of the act modules it imports press and lifecycle, the second for the
resume a Reply makes (`continue_session`), and autocontinue, whose count a Reply starts again (`reset`).
"""

from __future__ import annotations

import json
import subprocess
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import acp, board, deliver, diff, kinds, registry, runs
from avlib.act import autocontinue, press
from avlib.act.lifecycle import continue_session
from avlib.act.press import NOT_OPEN, SAID_CAP, TIMEOUT, Answer, Press, Refused, ask, named, offered, show

TITLE_CAP = 200  # characters of a new task's title
DETAILS_CAP = kinds.TEXT_CAP  # characters of a new task's details: as many as any text a page files


def answer(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Allow or Deny: the request the card showed, when it is the one the agent waits on now, answered with
    the card's option for the press. Raises Refused for any other id: answered, withdrawn or another."""
    request = (data["agents"].get(press.bead) or {}).get("request")
    run = runs.read(issue)
    if not isinstance(request, dict) or str(request["id"]) != press.request or not run or not run.session:
        raise Refused(f"{NOT_OPEN}: the agent waits on another one or none")
    refused = acp.answer(run.session, request["id"], request[press.verb])
    if refused:
        return Answer(False, f"Nothing answered: {refused.said}.")
    if press.verb == "allow":
        return Answer(True, "Allowed once: the agent goes on with it.")
    return Answer(True, "Denied: the agent was told no.")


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
        if run and not data["agents"].get(bead) and not board.handed(issue):
            back = continue_session(project, issue, run, "", changed or show)
            if not back.done:
                return {"done": False, "said": f"Nothing sent: {back.said}", "agentConnected": False}
            resumed = f"{back.said} "
        sent = deliver.submit_request(board.task_subject(project, bead), "chat", text)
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
        if run and not data["agents"].get(bead) and not board.handed(issue):
            continue_session(project, issue, run, "", show)
        deliver.submit_request(board.task_subject(project, bead), "chat", text)
    finally:
        show(project)


def create_plan() -> dict:
    """What the panel's New task section shows: every harness of acp's table with why it cannot start here ("" when
    it can), the default one, and the caps of the title and the details. Reads, and runs nothing."""
    harnesses = [{"name": name, "available": row.available()} for name, row in acp.HARNESSES.items()]
    return {"harnesses": harnesses, "default": board.DEFAULT_HARNESS, "caps": {"title": TITLE_CAP, "details": DETAILS_CAP}}


def _under(parent: Any) -> list[str]:
    """The options that make a new task a child of `parent`, none for None or "". The parent is text from the page:
    only a whole bead id reaches the argv, so it cannot be a flag or a path. Raises Refused for any other."""
    if parent in (None, ""):
        return []
    if not runs.is_bead(parent):
        raise Refused("a task's parent is the id of a bead, such as dotfiles-1a4")
    return ["--parent", parent]


def _new_task(title: Any, details: Any, harness: Any, parent: Any = None) -> list[str]:
    """The one bd call a New task makes. Raises Refused naming the rule a title, the details, a harness or a parent
    broke."""
    if not isinstance(title, str) or not title.strip():
        raise Refused("a new task needs a title")
    if len(title) > TITLE_CAP:
        raise Refused(f"a task's title holds at most {TITLE_CAP} characters")
    if any(unicodedata.category(c) == "Cc" for c in title):
        raise Refused("a task's title is one line: no line break or other control character")
    details = "" if details is None else details
    if not isinstance(details, str):
        raise Refused("a task's details are text")
    if len(details) > DETAILS_CAP:
        raise Refused(f"a task's details hold at most {DETAILS_CAP} characters")
    if "\0" in details:  # no argv carries one
        raise Refused("a task's details hold no NUL character")
    if harness not in (None, "") and (not isinstance(harness, str) or harness not in acp.HARNESSES):
        raise Refused(f"{harness!r} is no harness av starts; one of {', '.join(acp.HARNESSES)}")
    argv = ["bd", "create", "--title", title, "--description", details, "--silent", *_under(parent)]
    # A new bead holds no metadata yet, so --metadata, which replaces all of it, loses nothing.
    if harness and harness != board.DEFAULT_HARNESS:
        argv += ["--metadata", json.dumps({runs.HARNESS: harness})]
    return argv


def create(project: Path, title: Any, details: Any, harness: Any = None, parent: Any = None) -> dict:
    """Create an open task in the project's tracker from what the user typed in the panel's New task section, and
    answer {done, said, bead}: the new bead's id once bd printed one. `harness` is the one the panel picked; "" or
    None is the default. `parent` is the bead id of the epic the task joins, "" or None for none; whether the
    tracker holds it and takes a child for it is bd's to answer. The title and the details are each the value of an option of one `bd create` argv, so a
    title that starts with a dash is text; no shell reads them. Raises Refused, having run nothing, for a title
    that is empty, over its cap or holds a control character, details over their cap, a harness that is not a
    row of acp's table, and a parent that is not a bead id. A bd that refuses, is missing or runs out of time, and one that prints no bead id, are an
    answer. The board page is refreshed before the answer, and shows the task Ready."""
    argv = _new_task(title, details, harness, parent)
    try:
        status, said = ask(project, argv)
    finally:
        show(project)
    if status:
        return {"done": False, "said": f"Nothing created: {said}", "bead": ""}
    bead = said.strip()
    if not runs.is_bead(bead):
        return {"done": False, "said": f"bd printed no bead id ({bead[:80]!r}): look at the board before you create it again.", "bead": ""}
    chosen = f" Start runs {harness} on it." if harness and harness != board.DEFAULT_HARNESS else ""
    return {"done": True, "said": f"Created {bead}: it shows Ready on the board.{chosen}", "bead": bead}


# git's diff as `av diff` asks for it (av.py, cmd_diff): fixed prefixes and no colour or external tool, whatever
# the user's git config says, so the output is the shape diff.parse reads.
_DIFF = ["git", "-c", "core.quotePath=false", "-c", "diff.suppressBlankEmpty=false", "diff", "--no-color",
         "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/"]


def _nothing(why: str) -> dict:
    return {"done": False, "said": f"Nothing to show: {why}.", "url": ""}


def _changed(run: runs.Run) -> list[diff.File] | str:
    """The files the run's worktree changed against the merge base of its branch and origin's base, what is
    not committed included, or why there are none to show."""
    worktree = Path(run.worktree)
    try:
        status, said = press.call(worktree, ["git", "merge-base", "HEAD", f"origin/{run.base}"], TIMEOUT)
        if status == 0:
            status, said = press.call(worktree, [*_DIFF, said.strip()], TIMEOUT)
    except subprocess.TimeoutExpired:
        return f"git did not answer within {TIMEOUT} seconds"
    except OSError as e:
        return f"git could not be started: {e.strerror or e}"
    if status:
        return f"git could not diff {run.branch} against origin/{run.base}: {said.strip()[:SAID_CAP]}"
    return diff.parse(said) or f"{run.branch} has no changes against origin/{run.base} yet"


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
    files = _changed(run)
    if isinstance(files, str):
        return _nothing(files)
    subject = board.task_subject(project, bead)
    page = Path(subject).with_name(f"{bead}-diff.html")
    title = f"Changes of {bead}: {issue.get('title') or '(untitled)'}"
    try:
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(diff.page(files, title, f"{run.branch} against origin/{run.base}, with what is not committed yet"))
    except OSError as e:
        return _nothing(f"the page could not be written: {e.strerror or e}")
    # Bound here rather than through show's session_id, which notes the session again and drops what its
    # row holds (its cwd, an omp inbox's socket).
    session = registry.bound(subject)
    if session:
        registry.bind(deliver.thread_key(str(page)), session)
    url = deliver.show(str(page), None, None, None, None, None)["url"]
    goes = "go to its agent" if session else "wait for an agent: none was bound to it"
    noun = "file" if len(files) == 1 else "files"
    return {"done": True, "said": f"The changes of {bead} ({len(files)} {noun}) open in a new tab; comments on them {goes}.", "url": url}
