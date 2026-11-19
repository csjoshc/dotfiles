"""What the av server writes: the actions of a board's tasks, the one `bd` call each fix in Needs
attention runs, and the merge of a pull request a task tracks.

Every write the server makes goes through this module (and the `runs` and `acp` modules it calls), and
server.py only routes and checks who asks. A press names a verb and a bead id the project's tracker
holds, and nothing else a page wrote reaches a call: a Start may name a harness of acp's table, which is
checked against it, a Trust and start the folder the panel showed, and an Allow or a Deny the permission
request the card showed, each compared and never run. Two presses carry text the user typed in av's panel,
and they alone: a Reply's reaches a call only as a request filed on the task's subject (deliver), the path a
comment takes; a New task's title and details reach `bd create` as the values of its options, each one
element of one argv and never read by a shell, after `create` checked them against their rules.

A task's actions (`ACTIONS`) run only in the states that offer them: before anything runs, the task's
state is read as the board computes it (board.collect, then board.task_state and board.actions), and a
press the state does not offer is refused with the state named, so a stale page runs nothing.

- Start and Trust and start set the task in progress only while it is open (`--if-status open`: a
  second press finds it started and does nothing), make its worktree (runs), record the run, write the
  brief to the task's subject and start its agent there in the background (acp). The session is
  recorded and the task's subject bound to it, so av requests on the task reach the agent. A worktree
  that cannot be made sets the task back to open; a start that fails leaves the worktree and the run,
  and the task shows Failed. An agent whose session bd will not record is stopped at once, since no press
  could reach it: the task shows Stopped, and Resume starts a fresh one.
- Copy attach command hands the task's session over to the harness's own TUI in whatever terminal the
  user pastes it in: the server's agent is released before the answer, so one process writes the session
  at a time, and the answer is the command, `(cd '<worktree>' && <the row's resume command>)`, which the
  panel puts on the clipboard. The hand-off is recorded (board.TERMINAL, "copied") and the task shows
  Handed to a terminal until Resume takes it back. A Reply reaches the TUI through the harness's own
  delivery (deliver, harness.py), since no agent of the server holds the session. Where the row has no
  resume command, a press is refused with the reason the board shows (board.no_terminal). No terminal
  tab is opened: terminal.py is kept for a later button.
- Stop ends the agent; the task shows Stopped. Resume continues its session in its harness, the
  worktree brought back from its branch when it was removed; when the conversation cannot be
  continued a fresh agent is briefed from the task's notes and its changes, and the answer says so.
- Try again starts a failed start again, or sends a failed turn's message again.
- Allow and Deny answer the permission request the task's agent waits on, the one the card showed and
  no newer one, with its once-only options (acp.card); a request no longer open answers nothing.
- Reply files its text on the task's subject, bound to the task's session, so it reaches the agent as a
  prompt (next, during a turn); a task with a run and no agent has its session resumed for it first, so the
  reply is the agent's next message. View changes writes the task's diff, uncommitted changes included, as
  a page beside its subject and bound to the same session, and answers its address.
- New task creates an open task from a title and details, with the harness the panel picked kept in its
  metadata (`av_harness`) when it is not the default, so Start preselects it; the task shows Ready.
- Cancel, from the panel's Confirm alone, stops the agent, closes the task's open pull request, removes
  its worktree unless files there are not committed or a process still works in it (`_using`), keeps its
  branch, and closes the task with board.CANCEL_REASON. Reopen opens it again, its worktree brought back when it has a run.

While an agent runs, its task's update time moves once an hour (`HEARTBEAT`), so the sweep's
stale-claim rule never releases a task whose agent is alive.

A fix of Needs attention (`_CALLS`) is one bd call, undone by bd itself, which is why one press runs it.

A merge is not undone. `merge` runs gh's merge call only for the number of the pull the task tracks
as the board finds it (the tracker's own ref, else the pull on its run's branch), after reading the
pull again and checking it, and server.py reaches it only from the Confirm button of av's own panel.
Nothing a page says but a bead id is part of it. A local process can post what that button posts, so
the Confirm is not proof of who pressed it: the last thing before the call is the owner's passkey
(passkey.py), an assertion over a challenge issued for that pull's repo, number and head.

A merge that answered done is followed by its clean-up (`_cleaned`), each step a sentence and never an
exception: the task's agent is ended; its worktree is torn down with its local branch (runs.teardown),
unless the agent would not end, a process still works in it (`_using`) or files there are not committed;
its branch is deleted on origin, and
only a branch named for the task (`task/<bead>`); then `fast_forward`: one fast-forward-only pull in the
project's primary checkout, or a sentence saying why that checkout was left alone. The pull moves a
branch only forward to what origin holds, and the push deletes only the task's own branch.

A press whose call ran brings the project's board page up to date before it answers (`_show`), so
the open board shows it with no watcher running: the server's directory watch reloads the page.
"""

from __future__ import annotations

import json
import os
import subprocess
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import acp, board, deliver, diff, kinds, passkey, pulls, registry, runs
from avlib.act import lifecycle, press
from avlib.act.handoff import COPIED, _terminal
from avlib.act.lifecycle import (
    HEARTBEAT,
    RESUME_TEXT,
    START_WAIT,
    USERS_SHOWN,
    _cancel,
    _continue,
    _reopen,
    _resume,
    _start,
    _stop,
    _teardown,
    _try_again,
    cancel_plan,
    reattach,
    start_plan,
)
from avlib.act.press import (
    FETCH_TIMEOUT,
    MISMATCH,
    NOT_OPEN,
    SAID_CAP,
    TIMEOUT,
    Answer,
    Refused,
    _held,
    _offered,
    _Press,
    _said,
    _show,
)

# Re-exported: what the modules of this package define that other code reads as `act.<name>`.
__all__ = [
    "Answer",
    "COPIED",
    "FETCH_TIMEOUT",
    "HEARTBEAT",
    "MISMATCH",
    "NOT_OPEN",
    "RESUME_TEXT",
    "Refused",
    "SAID_CAP",
    "START_WAIT",
    "TIMEOUT",
    "USERS_SHOWN",
    "cancel_plan",
    "reattach",
    "start_plan",
]

MERGE_TIMEOUT = 60  # seconds gh is given to merge
TITLE_CAP = 200  # characters of a new task's title
DETAILS_CAP = kinds.TEXT_CAP  # characters of a new task's details: as many as any text a page files
# bd wants a reason with a close; a press types none.
REASON = "Closed from the board"

# The fixes of Needs attention, each one bd call on one bead.
_CALLS: dict[str, Callable[[str], list[str]]] = {
    "close": lambda bead: ["bd", "close", bead, "--reason", REASON],
    "reclaim": lambda bead: ["bd", "reclaim", "--id", bead],
    # A task in progress that carries no lease is one bd's reclaim never takes: its status and its
    # assignee are set back, whoever is named on it.
    "release": lambda bead: ["bd", "update", bead, "--status", "open", "--assignee", "", "--force"],
}
# A task's actions this module runs, by the board's action words (board.ACTIONS). Merge has its own route.
ACTIONS = ("start", "trust_start", "stop", "resume", "try_again", "allow", "deny", "cancel", "reopen", "terminal")

# What a board's shell is told (pages._client): the verbs a press may name, and the most characters
# each field of a press may hold. `detail` is what the button shows beside it; no call is built from it.
# `request` is the id of the permission request an Allow or a Deny answers, as the card showed it.
CLIENT = {"verbs": [*_CALLS, *ACTIONS], "caps": {"verb": 16, "bead": 200, "detail": 2048, "request": 200}}


def step(project: Path, verb: Any, bead: Any, harness: Any = None, folder: Any = None,
         changed: Callable[[Path], None] | None = None, request: Any = None) -> Answer:
    """Run `verb` on `bead` in `project`, and answer what came of it. Raises Refused, having run
    nothing, for a verb that is neither a task's action nor a fix, and for a bead that is not, whole,
    an id the tracker holds: bd resolves part of an id and reads a leading dash as a flag, so it is
    handed neither. A task's action is refused too when the task's state does not offer it now
    (`_action`). `harness` is the one a Start chose (else the task's own), `folder` the one a Trust and
    start showed, `request` the id of the permission request an Allow or a Deny answers; no other press
    reads them. `changed` is told the project when an agent's status changes (the server refreshes the
    board on it).
    A release is refused on a bead that is not in progress or that carries a lease: it sets a task's
    status back whoever is named on it, which would open a closed one again, and a claim with a lease
    is bd's reaper's to take, once its worker is gone.
    A tool that refuses, is missing or runs out of time is an answer, not an exception. Once a call
    was made the board page is refreshed, before the answer."""
    if not isinstance(verb, str) or (verb not in _CALLS and verb not in ACTIONS):
        raise Refused(f"a step is one of: {', '.join(CLIENT['verbs'])}")
    held = _held(project)
    if not isinstance(bead, str) or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    if verb in ACTIONS:
        if not all(value is None or isinstance(value, str) for value in (harness, folder)):
            raise Refused("a harness and a folder are names")
        if verb in ("allow", "deny") and not (isinstance(request, str) and request):
            raise Refused("an Allow or a Deny names the permission request the card showed")
        asked = request if verb in ("allow", "deny") else None
        return _action(project, _Press(verb, bead, harness or None, folder, changed or _show, asked))
    if verb == "release" and held[bead].get("status") != "in_progress":
        raise Refused(f"{bead} is not in progress: there is nothing to release")
    if verb == "release" and held[bead].get("lease_expires_at"):
        raise Refused(f"{bead} is claimed with a lease: bd reclaim takes it once the lease is dead")
    try:
        status, said = _said(project, _CALLS[verb](bead))
    finally:
        _show(project)
    return Answer(status == 0, said)


def _action(project: Path, press: _Press) -> Answer:
    issue, data = _offered(project, press.bead, press.verb)
    try:
        return _RUN[press.verb](project, issue, data, press)
    finally:
        _show(project)


def _answer(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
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


_RUN: dict[str, Callable[[Path, dict, dict, _Press], Answer]] = {
    "start": _start,
    "trust_start": _start,
    "stop": _stop,
    "resume": _resume,
    "try_again": _try_again,
    "allow": _answer,
    "deny": _answer,
    "cancel": _cancel,
    "reopen": _reopen,
    "terminal": _terminal,
}


def reply(project: Path, bead: Any, text: Any, changed: Callable[[Path], None] | None = None) -> dict:
    """File `text`, what the user typed in the panel's Reply section, as a chat request on the task's subject.
    It reaches the agent the subject is bound to as any request does (deliver): a prompt to an agent this server
    holds, next after a turn that runs, and held for one that cannot be reached. A task with a run and no agent
    (Stopped, or In review with none) has its session resumed first, as Resume does but with no text of its own,
    so the reply is the agent's next message. Answers {done, said, agentConnected}. Raises Refused, having filed
    and run nothing, for a bead that is not one the tracker holds and a state that offers no Reply, and
    ValueError for a text the kinds registry refuses (empty, or over its cap)."""
    if not isinstance(bead, str) or bead not in _held(project):
        raise Refused("the project's tracker holds no such bead")
    kinds.check([{"kind": "chat", "text": text}])
    issue, data = _offered(project, bead, "reply")
    run, resumed = runs.read(issue), ""
    try:
        # A session handed to a terminal is the TUI's there: the reply reaches it through the harness's delivery.
        if run and not data["agents"].get(bead) and not board.handed(issue):
            back = _continue(project, issue, run, "", changed or _show)
            if not back.done:
                return {"done": False, "said": f"Nothing sent: {back.said}", "agentConnected": False}
            resumed = f"{back.said} "
        sent = deliver.submit_request(board.task_subject(project, bead), "chat", text)
    finally:
        _show(project)
    if sent["agentConnected"]:
        said = f"Sent to the agent on {bead}: it reads it now, or next once its turn ends."
    else:
        said = f"Held: the agent on {bead} cannot be reached now, and gets the reply once it can."
    return {"done": True, "said": resumed + said, "agentConnected": sent["agentConnected"]}


def create_plan() -> dict:
    """What the panel's New task section shows: every harness of acp's table with why it cannot start here ("" when
    it can), the default one, and the caps of the title and the details. Reads, and runs nothing."""
    harnesses = [{"name": name, "available": row.available()} for name, row in acp.HARNESSES.items()]
    return {"harnesses": harnesses, "default": board.DEFAULT_HARNESS, "caps": {"title": TITLE_CAP, "details": DETAILS_CAP}}


def _new_task(title: Any, details: Any, harness: Any) -> list[str]:
    """The one bd call a New task makes. Raises Refused naming the rule a title, the details or a harness broke."""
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
    argv = ["bd", "create", "--title", title, "--description", details, "--silent"]
    # A new bead holds no metadata yet, so --metadata, which replaces all of it, loses nothing.
    if harness and harness != board.DEFAULT_HARNESS:
        argv += ["--metadata", json.dumps({"av_harness": harness})]
    return argv


def create(project: Path, title: Any, details: Any, harness: Any = None) -> dict:
    """Create an open task in the project's tracker from what the user typed in the panel's New task section, and
    answer {done, said, bead}: the new bead's id once bd printed one. `harness` is the one the panel picked; "" or
    None is the default. The title and the details are each the value of an option of one `bd create` argv, so a
    title that starts with a dash is text; no shell reads them. Raises Refused, having run nothing, for a title
    that is empty, over its cap or holds a control character, details over their cap, and a harness that is not a
    row of acp's table. A bd that refuses, is missing or runs out of time, and one that prints no bead id, are an
    answer. The board page is refreshed before the answer, and shows the task Ready."""
    argv = _new_task(title, details, harness)
    try:
        status, said = _said(project, argv)
    finally:
        _show(project)
    if status:
        return {"done": False, "said": f"Nothing created: {said}", "bead": ""}
    bead = said.strip()
    if not runs._BEAD.fullmatch(bead):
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
        status, said = press._run(worktree, ["git", "merge-base", "HEAD", f"origin/{run.base}"], TIMEOUT)
        if status == 0:
            status, said = press._run(worktree, [*_DIFF, said.strip()], TIMEOUT)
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
    if not isinstance(bead, str) or bead not in _held(project):
        raise Refused("the project's tracker holds no such bead")
    issue, _ = _offered(project, bead, "diff")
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


def _tracked(project: Path, bead: Any) -> tuple[int, dict]:
    """(the number of the pull request `bead` tracks, the bead's row), found as the board finds it
    (board.tracked_pulls): the one its ref names, else the one whose head branch is its run's branch. Only
    a bead with no ref asks gh's list. Raises Refused for a bead that is not, whole, an id the tracker
    holds, and for one with neither a ref naming a pull request nor a pull on its run's branch."""
    held = _held(project)
    if not isinstance(bead, str) or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    issue, ref = held[bead], held[bead].get("external_ref")
    number = pulls.number(ref if isinstance(ref, str) else None)
    if number is None and (run := board.state._run_of(issue)):
        found = board.tracked_pulls(project, [issue], {bead: run}, board.page_path(project).with_name(pulls.CACHE))
        number = found[bead]["number"] if bead in found else None
    if number is None:
        raise Refused(f"{bead} tracks no pull request")
    return number, issue


def pull_of(project: Path, bead: Any) -> dict:
    """The pull request `bead` tracks, as gh shows it now (pulls.one): what the panel shows before a
    merge. Raises Refused for a bead `_tracked` refuses, and when gh cannot read the pull."""
    number, _ = _tracked(project, bead)
    pull = pulls.one(project, number)
    if pull is None:
        raise Refused(f"gh could not read pull request #{number}")
    return pull


def _stopped(project: Path, pull: dict) -> str:
    """Why the pull request `pull` (pulls.one) is not merged now, or "" when every check holds: it is open, not a
    draft, gh calls it mergeable, and its head contains its base. The last is asked of git after a
    fetch of both, the base into its remote-tracking ref as any fetch leaves it and the head into no
    ref at all: no branch of the checkout moves. A check that could not be made stops the merge too."""
    number = pull["number"]
    if pull["state"] != "open":
        return f"pull request #{number} is {'a draft' if pull['state'] == 'draft' else pull['state']}."
    if pull["mergeable"] == "UNKNOWN":
        return f"GitHub has not yet said whether pull request #{number} can merge; try again in a moment."
    if pull["mergeable"] != "MERGEABLE":
        return f"GitHub says pull request #{number} is not mergeable ({pull['mergeable'].lower()})."
    base, tip = pull["base"], f"refs/remotes/origin/{pull['base']}"
    fetch = ["git", "fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{base}:{tip}", f"refs/pull/{number}/head"]
    timeout = FETCH_TIMEOUT
    try:
        status, printed = press._run(project, fetch, timeout)
        if status:
            failed = f"the fetch of {base} and pull request #{number} failed: {printed.strip()[:SAID_CAP]}"
            return f"{failed}. Whether it contains its base could not be checked."
        timeout = TIMEOUT
        status, printed = press._run(project, ["git", "merge-base", "--is-ancestor", tip, pull["head"]], timeout)
    except subprocess.TimeoutExpired:
        return f"git did not answer within {timeout} seconds, so whether it contains its base could not be checked."
    except OSError as e:
        return f"git could not be started ({e.strerror or e}), so whether it contains its base could not be checked."
    if status == 1:
        return f"pull request #{number} does not contain its base, {base}: bring its branch up to date first."
    if status:
        failed = f"git could not compare pull request #{number} with {base}: {printed.strip()[:SAID_CAP]}"
        return f"{failed}. Whether it contains its base could not be checked."
    return ""


def _git(checkout: Path, *args: str, timeout: float = TIMEOUT) -> tuple[int, str]:
    """One git call of `fast_forward` in `checkout`: its exit status and what it said, cut for the page."""
    status, printed = press._run(checkout, ["git", *args], timeout)
    return status, printed.strip()[:SAID_CAP]


def _words(said: str) -> str:
    """What git said, as the end of a sentence that closes with its own full stop."""
    return said.rstrip(".") or "it said nothing"


def _commit(checkout: Path) -> str:
    """The commit `checkout` is at, as git names it in short, or "" when git does not say."""
    try:
        status, said = _git(checkout, "rev-parse", "--short", "HEAD")
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return "" if status else said


def fast_forward(project: Path, base: str) -> str:
    """Fast-forward the primary checkout of `project` after a pull request merged into `base`, and say
    in one sentence what became of it. The primary checkout is the first one git lists for the
    project: the project itself unless that is a linked worktree. One fast-forward-only pull of its
    branch from origin runs there, and only when all of this holds: it is on a branch, that branch is
    origin's default one (main when origin names none), the pull request merged into that branch, and
    no tracked file has a change, staged or not. Files git does not track are not asked about: a
    fast-forward keeps them, and git refuses by itself one that would overwrite one. The pull names
    --no-rebase, so it fast-forwards or does nothing whatever the owner's git config says. Every call
    is fixed but for the branch name git itself reported, which was found equal to `base` first.
    A git that refuses, is missing or runs out of time, and a project that is no checkout, are each a
    sentence, never an exception."""
    left, pulling = "The checkout was left alone: ", False
    try:
        status, said = _git(project, "worktree", "list", "--porcelain")
        first = said.splitlines()[0] if said else ""
        if status or not first.startswith("worktree "):
            return f"{left}git could not name the project's primary checkout: {_words(said)}."
        primary = Path(first.removeprefix("worktree "))
        left = f"The checkout at {primary} was left alone: "
        status, branch = _git(primary, "symbolic-ref", "--short", "HEAD")
        if status or not branch:
            return f"{left}it is on no branch."
        status, said = _git(primary, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
        default = said.removeprefix("origin/") if status == 0 and said.startswith("origin/") else "main"
        if branch != default:
            return f"{left}it is on {branch}, not {default}."
        if base != default:
            return f"{left}the pull request merged into {base}, not {default}."
        status, said = _git(primary, "status", "--porcelain", "--untracked-files=no")
        if status:
            return f"{left}git could not say whether it has changes: {_words(said)}."
        if said:
            return f"{left}it has uncommitted changes."
        pulling = True
        status, said = _git(primary, "pull", "--ff-only", "--no-rebase", "origin", branch, timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        if pulling:
            return f"The checkout at {primary} may have moved: git did not finish the fast-forward within {e.timeout:g} seconds: look at it."
        return f"{left}git did not answer within {e.timeout:g} seconds."
    except OSError as e:
        return f"{left}git could not be started ({e.strerror or e})."
    if status:
        return f"{left}git refused the fast-forward: {_words(said)}."
    commit = _commit(primary)
    return f"The checkout at {primary} was fast-forwarded{' to ' + commit if commit else ''}."


def merge(project: Path, bead: Any, number: Any, ticket: Any = None) -> Answer:
    """Merge the pull request `bead` tracks, for a Confirm in av's panel that showed pull request
    `number`, with the passkey challenge `ticket` the panel's read of the pull answered (server._pull).
    Everything is read again now, and gh's merge call runs only when all of it holds: the bead's ref
    still names that number, the challenge was issued for a merge, `_stopped` finds nothing, the pull's
    head is the one the challenge was bound to, and the passkey window's answer to it, waited for until
    the challenge expires, is the owner's for that repo, number and head (passkey.verify). The call is for
    that number alone, as a merge commit, and pinned to the head commit the checks read: after a push in
    between, gh merges nothing. Raises Refused, having read no pull from gh, for a bead `_tracked` refuses
    and a number that is not a positive whole number. Any other outcome is an answer that says what
    happened: the check that failed, gh's own error, or the result. A merge that ran is done whatever
    follows: its answer is gh's line, then what its clean-up (`_cleaned`) and `fast_forward` say became of
    the task's agent, worktree and branches and of the primary checkout, one sentence each.
    Once the merge call was made, and after the fast-forward, the board page is refreshed from a fresh
    answer of gh, before this answers."""
    if type(number) is not int or number < 1:
        raise Refused("a merge names the number of the pull request the panel showed")
    tracked, issue = _tracked(project, bead)
    if tracked != number:
        return Answer(False, f"Nothing merged: the task now tracks another pull request, #{tracked}, not #{number}.")
    if unready := passkey.available():
        return Answer(False, f"Nothing merged: {unready}")
    issued = passkey.bound(ticket)
    if issued is None or issued[0] != "merge" or not isinstance(issued[1], tuple):
        return Answer(False, "Nothing merged: no passkey was asked for this merge; press Merge on the board again.")
    pull = pulls.one(project, number)
    if pull is None:
        return Answer(False, f"Nothing merged: gh could not read pull request #{number}, so it could not be checked.")
    if stopped := _stopped(project, pull):
        return Answer(False, f"Nothing merged: {stopped}")
    if unconfirmed := _unconfirmed(ticket, issued[1], (pull["repo"], number, pull["head"])):
        return Answer(False, f"Nothing merged: {unconfirmed}")
    try:
        return _merged(project, pull, issue)
    finally:
        _show(project, merged=True)


def _unconfirmed(ticket: str, bound: tuple, shown: tuple) -> str:
    """Why the owner's passkey did not confirm the merge of the pull `shown` as (repo, number, head), or ""
    when it did. The challenge `ticket` was bound to `bound` when the panel read the pull: a head that moved
    since is refused before anything is waited for. Then the passkey window's answer is waited for until the
    challenge expires, and checked (passkey.verify)."""
    if bound[:2] == shown[:2] and bound[2] != shown[2]:
        moved = f"{str(bound[2])[:7]} to {shown[2][:7]}"
        return (f"pull request #{shown[1]}'s head moved since the passkey was asked for ({moved}); "
                "press Merge on the board again to see it.")
    assertion = passkey.awaited(ticket)
    if assertion is None:
        return f"no passkey answered within {passkey.TTL:g} seconds."
    if isinstance(cannot := assertion.get("error"), str):
        return f"this browser cannot use a passkey here ({cannot[:SAID_CAP]}); merge from one that can."
    if refused := passkey.verify(assertion, passkey.origin(), shown):
        return f"the passkey was refused: {refused}."
    return ""


def _merged(project: Path, pull: dict, issue: dict) -> Answer:
    """Make gh's merge call for `pull` (pulls.one), which `merge` checked and the owner's passkey confirmed, and
    answer what came of it, the clean-up of the task `issue` and the fast-forward included."""
    number = pull["number"]
    try:
        call = ["gh", *pulls.MERGE, str(number), "--merge", "--match-head-commit", pull["head"]]
        status, printed = press._run(project, call, MERGE_TIMEOUT)
    except subprocess.TimeoutExpired:
        unknown = f"it is not known whether pull request #{number} merged"
        return Answer(False, f"gh did not answer within {MERGE_TIMEOUT} seconds, so {unknown}: look at it before trying again.")
    except OSError as e:
        return Answer(False, f"Not merged. gh could not be started: {e.strerror or e}")
    said = printed.strip()[:SAID_CAP]
    if status:
        return Answer(False, f"Not merged. gh said: {said or 'nothing'}")
    said = said or f"Merged pull request #{number}"
    steps = [*_cleaned(project, issue, pull["head"]), fast_forward(project, pull["base"])]
    return Answer(True, f"{said}{' ' if said.endswith('.') else '. '}{' '.join(steps)}")


def _cleaned(project: Path, issue: dict, head: str) -> list[str]:
    """What became of the task's agent, its worktree and local branch, and its branch on origin, after its
    pull request merged: one sentence each, in that order, the agent ended first. A worktree whose agent
    would not end is kept, with its branch; a task never started from the board has none of them, and
    nothing is said of them. The branch on origin goes even when the worktree stays: the pull merged, so
    it holds nothing its base lacks, and what kept the worktree is in the worktree. `head` is the commit
    that merged: origin's branch is deleted only while it is still there."""
    run = runs.read(issue)
    if run is None:
        return []
    said, ended = _ended(project, issue, run)
    kept = _teardown(project, run, delete_branch=True) if ended else ""
    return [said, *([kept] if kept else []), _deleted_on_origin(project, issue["id"], run, head)]


def _ended(project: Path, issue: dict, run: runs.Run) -> tuple[str, bool]:
    """Stop the agent this server holds on the task after its merge. (what was done, whether no agent of this
    server runs in the worktree now). A process that outlives its stop still runs there. An agent still
    starting is stopped once it has started, as at a Cancel. A session handed to a terminal is not this
    server's to end: what still runs in the worktree keeps it (`_teardown`)."""
    bead, worktree, kept = issue["id"], run.worktree, "so the worktree and its branch were kept"
    if run.session and acp.holds(run.session):
        pid = acp.release(run.session)
        if isinstance(pid, acp.Refusal):
            return f"Its agent still runs in {worktree}: it was not stopped ({pid.said}), {kept}.", False
        if _outlives(pid):
            return f"Its agent still runs in {worktree}: its process ({pid}) did not end when it was stopped, {kept}.", False
        return "Its agent was stopped.", True
    if (acp.statuses(project).get(bead) or {}).get("status") == "starting":
        with lifecycle._LOCK:
            lifecycle._CANCELLED.add((str(project), bead))
        return f"Its agent still runs in {worktree}: it was starting, and is stopped once it has started, {kept}.", False
    if board.handed(issue):
        return "Its conversation was handed to a terminal: no agent of this server ran it.", True
    return "No agent was running on it.", True


def _outlives(pid: int) -> bool:
    """Whether a process of the group a stopped agent led (acp._Group) is still there. What tests replace."""
    if pid <= 0:  # 0 would name this server's own group
        return False
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # there, or it cannot be told: either way the worktree is kept
        return True
    return True


def _deleted_on_origin(project: Path, bead: str, run: runs.Run, head: str) -> str:
    """Delete the task's branch on origin after its pull merged at `head`, and say what became of it. Only the
    branch runs.make names for the task is deleted, checked as a branch name gh gives is (pulls._BRANCH): a run
    record is metadata any local process can write, and it must not name origin's default branch here. The
    lease deletes it only while origin's branch is at `head`: a commit pushed after the merge keeps it."""
    branch = run.branch
    if branch != runs.BRANCH + bead or not pulls._BRANCH.fullmatch(branch):
        return f"Nothing was deleted on origin: {branch!r} is not the task's branch, {runs.BRANCH}{bead}."
    push = ["git", "push", f"--force-with-lease=refs/heads/{branch}:{head}", "origin", "--delete", branch]
    status, said = _said(project, push, FETCH_TIMEOUT)
    if status == 0:
        return f"The branch {branch} was deleted on origin."
    if "remote ref does not exist" in said:  # GitHub deletes a merged pull's branch itself when the repo says so
        return f"The branch {branch} was gone from origin already."
    if "stale info" in said:  # the lease: origin's branch is no longer at the merged head
        return f"The branch {branch} was not deleted on origin: it holds commits pushed after the merge."
    return f"The branch {branch} was not deleted on origin: {_words(' '.join(said.split()))}."
