"""The merge of the pull request a task tracks, and what follows it: `merge_plan` for what the panel shows
before a merge with its passkey step, `merge`, its clean-up (`_cleaned`) and `fast_forward`; and
`register_passkey`, the registration a first merge needs. The passkey challenge a merge spends is issued
and checked here alone, bound to one pull by `_binding`.

A merge is not undone. `merge` runs gh's merge call only for the number of the pull the task tracks as the board
finds it (the tracker's own ref, else the pull on its run's branch), after reading the pull again and checking
it, and routes/board_posts.py reaches it only from the Confirm button of av's own panel. Nothing a page says
but a bead id is part of it. A local process can post what that button posts, so the Confirm is not proof of
who pressed it: the last thing before the call is the owner's passkey (passkey.py), an assertion over a
challenge issued for that pull's repo, number and head.

A merge that answered done is followed by its clean-up (`_cleaned`), each step a sentence and never an exception:
a hand-off to a terminal is forgotten, which says nothing unless bd refuses; the task's agent is ended; its
worktree is torn down with its local branch (runs.teardown), unless the agent would not end, a process still
works in it (`procs.users`) or files there are not committed; its branch is deleted on origin, and only a branch
named for the task (`task/<bead>`), or for a plan's epic the branch its DAG names now (plans.branch), which is
never origin's default branch; then `fast_forward`: one fast-forward-only pull in the project's primary
checkout, or a sentence saying why that checkout was left alone. The pull moves a branch only forward to
what origin holds, and the push deletes only the task's own branch, named by its full ref as its lease is.

A merge that merged tells its listeners last (hooks.ENDED), after the clean-up and the fast-forward, with
why the worktree stayed; their sentences follow the fast-forward's.

It also holds the one dispatch every board press goes through (`step` runs a verb on a bead, `create_plan`
says what the panel's New task section shows): landing already sits on lifecycle and plans, and none of
the submodules a press runs (`cancelling`, `handoff`, `messages`, `review`) imports landing, so the
dispatch lives here rather than in a new module. The split rule: hooks wires on first use every listener
whose module does not import hooks, so an import that never reaches this module still tells every
listener hooks wires; landing registers review's listeners here, because review was the back-edge.
The landing-first invariant: every production entry loads this module (via server/board_posts)
before any tell, and a new entry that can tell a hooks list must do the same, or review's
listeners are absent from its lists.

`_outlives` is read here by that name, so a test replaces it on this module. Of the act modules it
imports press, hooks, plans, lifecycle, teardown and refresher, and for the dispatch autocontinue, cancelling,
handoff, messages and review: refresher's refresh is wired into press here
(`press.set_refresh`) and called here after a merge (`_after_merge`), so press reads no act module;
the tasks cancelled while starting (`lifecycle.LOCK`, `lifecycle.CANCELLED`) are lifecycle's, the removal of a
worktree (`teardown.remove`) teardown's, and the branch a plan's clean-up may delete and the rule for a plain
branch name (`_other_ref`) are plans'.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import passkey, pulls, runs
from avlib.acp import harnesses, supervisor
from avlib.act import autocontinue, hooks, lifecycle, plans, press, refresher, review, teardown
from avlib.act.cancelling import cancel, reopen
from avlib.act.handoff import hand_off, open_in_terminal, reclaim
from avlib.act.lifecycle import resume, start, stop, try_again
from avlib.act.messages import DETAILS_CAP, TITLE_CAP, answer, still
from avlib.act.press import FETCH_TIMEOUT, SAID_CAP, TIMEOUT, Answer, Press, Refused, ask, beads, named, offered, show
from avlib.board import inputs, paths, state

# The one merge implementation, shared with staged terminal commands; the import is a read of lib/.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib" / "tools"))  # link-ok: base package owns the repository tooling
import managed_merge  # link-ok: the shared managed merge is the only merge path

# A press asks for its board refresh through press.show; landing, the dispatch that runs presses,
# wires refresher's refresh in here, so press itself reads no act module.
press.set_refresh(refresher.refresh)

# landing registers review's listeners at their indices: review was the hooks back-edge, so
# hooks does not import it; every production entry loads landing before any tell (see above).
hooks.register("STATUS", 1, review.status)
hooks.register("ENDED", 0, review.ended)


def _tracked(project: Path, bead: Any) -> tuple[int, dict]:
    """(the number of the pull request `bead` tracks, the bead's row), found as the board finds it (board.tracked_pulls):
    the one its ref names, else the one whose head branch is its run's branch. Only a bead with no ref asks gh's
    list. Raises Refused when the tracker cannot be read, for a bead that is not, whole, an id the tracker holds,
    and for one with neither a ref naming a pull request nor a pull on its run's branch."""
    held = beads(project)
    if not isinstance(bead, str) or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    issue, ref = held[bead], held[bead].get("external_ref")
    number = pulls.number(ref if isinstance(ref, str) else None)
    if number is None and (run := state.run_record(issue)):
        found = inputs.tracked_pulls(project, [issue], {bead: run}, paths.page_path(project).with_name(pulls.CACHE))
        number = found[bead]["number"] if bead in found else None
    if number is None:
        raise Refused(f"{bead} tracks no pull request")
    return number, issue


def _binding(pull: dict) -> tuple:
    """What a merge's passkey challenge is bound to, as `merge_plan` issues it and `merge` checks it: the
    pull's repo, number and head as gh read them (pulls.one)."""
    return (pull["repo"], pull["number"], pull["head"])


def merge_plan(project: Path, bead: Any) -> dict:
    """What the panel shows before a merge: the pull request `bead` tracks, as gh shows it now (pulls.one),
    its mergeability verdict, head commit and checks, why it may not merge ("" when it may), and the
    passkey step of its Confirm. Each value is text for the panel, never markup. `blocked` is
    `_preflight`'s reason: while it is not "", no passkey window is opened. `passkey` holds why Merge
    cannot run here ("" when it can), whether a passkey is registered, the challenge a Confirm's window
    answers, bound to the pull (`_binding`), and while none is registered the challenge of the window
    that registers one. Raises Refused for a bead `_tracked` refuses, and when gh cannot read the pull."""
    number, _ = _tracked(project, bead)
    pull = pulls.one(project, number)
    if pull is None:
        raise Refused(f"gh could not read pull request #{number}")
    shown = {name: pull[name] for name in ("repo", "base", "number", "title", "state")}
    held = passkey.registered()
    step = {
        "ready": passkey.available(), "registered": held,
        "ticket": passkey.challenge("merge", _binding(pull))["challenge"],
        "register": "" if held else passkey.challenge("register")["publicKey"]["challenge"], }
    return shown | {
        "mergeable": pull["mergeable"], "head": pull["head"],
        "checks": pull.get("checks") or [], "blocked": _preflight(pull), "passkey": step,
    }


def register_passkey(ticket: Any) -> Answer:
    """Wait for the passkey window's answer to the registration challenge `ticket`, and have passkey store
    the passkey it made: what a board panel's Register a passkey waits on."""
    answer, cannot = _answered(ticket)
    if answer is None:
        return Answer(False, f"No passkey was registered: the window did not answer within {passkey.TTL:g} seconds.")
    if cannot is not None:
        return Answer(False, f"No passkey was registered: this browser cannot use a passkey here ({cannot}).")
    refused = passkey.register(answer.get("credential"), passkey.origin(), answer.get("assertion"), waited=ticket)
    return Answer(not refused, f"No passkey was registered: {refused}." if refused else "Passkey registered.")


def _answered(ticket: Any) -> tuple[dict | None, str | None]:
    """The passkey window's answer to `ticket`, waited for until the challenge expires (None when none
    came), and the browser's own error when it said it cannot use a passkey here, cut to SAID_CAP."""
    answer = passkey.awaited(ticket)
    cannot = answer.get("error") if answer is not None else None
    return answer, cannot[:SAID_CAP] if isinstance(cannot, str) else None


# The most check names a refusal lists before it counts the rest.
NAMED_CHECKS = 3


def _named(names: list[str]) -> str:
    """Check names as a sentence lists them: the first few, then how many more there are."""
    shown = ", ".join(names[:NAMED_CHECKS])
    return shown if len(names) <= NAMED_CHECKS else f"{shown} and {len(names) - NAMED_CHECKS} more"


def _preflight(pull: dict) -> str:
    """Why the pull request `pull` (pulls.one) may not be merged now, or "" when the checks gh answered
    hold: it is open, not a draft, gh calls it mergeable, and none of its checks failed or still runs.
    Asked before any passkey window opens, and again before gh's merge call."""
    number = pull["number"]
    if pull["state"] != "open":
        return f"pull request #{number} is {'a draft' if pull['state'] == 'draft' else pull['state']}."
    if pull["mergeable"] == "UNKNOWN":
        return f"GitHub has not yet said whether pull request #{number} can merge; try again in a moment."
    if pull["mergeable"] != "MERGEABLE":
        return f"GitHub says pull request #{number} is not mergeable ({pull['mergeable'].lower()})."
    checks = pull.get("checks") or []
    if failed := [check["name"] for check in checks if check["state"] == "fail"]:
        return f"pull request #{number} has failing checks: {_named(failed)}."
    if running := [check["name"] for check in checks if check["state"] == "pending"]:
        return f"pull request #{number} has checks still running: {_named(running)}."
    return ""


def _stopped(project: Path, pull: dict) -> str:
    """Why the pull request `pull` (pulls.one) is not merged now, or "" when every check holds: `_preflight`
    finds nothing, and its head contains its base. The last is asked of git after a fetch of both, the
    base into its remote-tracking ref as any fetch leaves it and the head into no ref at all: no branch
    of the checkout moves. A check that could not be made stops the merge too."""
    if stopped := _preflight(pull):
        return stopped
    number = pull["number"]
    base, tip = pull["base"], f"refs/remotes/origin/{pull['base']}"
    fetch = ["git", "fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{base}:{tip}", f"refs/pull/{number}/head"]
    timeout = FETCH_TIMEOUT
    try:
        status, printed = press.call(project, fetch, timeout)
        if status:
            failed = f"the fetch of {base} and pull request #{number} failed: {printed.strip()[:SAID_CAP]}"
            return f"{failed}. Whether it contains its base could not be checked."
        timeout = TIMEOUT
        status, printed = press.call(project, ["git", "merge-base", "--is-ancestor", tip, pull["head"]], timeout)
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
    status, printed = press.call(checkout, ["git", *args], timeout)
    return status, printed.strip()[:SAID_CAP]


def _words(said: str) -> str:
    """What git said, as the end of a sentence that closes with its own full stop."""
    return said.rstrip(".") or "it said nothing"


def _warned(said: str) -> str:
    """What git said of a step after a merge that went through, as `_words` gives it, without git's own
    "fatal:" or "error:" before it: the merge stands, so it reads as a warning. The fast-forward of the
    primary checkout and the deletion of the branch on origin say it so."""
    return _words(re.sub(r"^(?:fatal|error): ", "", said.strip()))


def _commit(checkout: Path) -> str:
    """The commit `checkout` is at, as git names it in short, or "" when git does not say."""
    try:
        status, said = _git(checkout, "rev-parse", "--short", "HEAD")
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return "" if status else said


def _primary(project: Path) -> tuple[Path | None, str]:
    """The primary checkout of `project`, the first one git lists for it, and the sentence prefix for
    what became of it. When git cannot name it, the checkout is None and the prefix is the whole
    sentence saying so."""
    status, said = _git(project, "worktree", "list", "--porcelain")
    first = said.splitlines()[0] if said else ""
    if status or not first.startswith("worktree "):
        return None, f"The checkout was left alone: git could not name the project's primary checkout: {_warned(said)}."
    primary = Path(first.removeprefix("worktree "))
    return primary, f"The checkout at {primary} was left alone: "


def _reuse_reason(primary: Path, base: str, left: str) -> tuple[str | None, str]:
    """Why `primary` may not be pulled, as the sentence `left` completes, or None when it may, with
    the branch it is on either way: it must be on a branch, that branch must be origin's default one
    (main when origin names none), `base` must be that branch, and no tracked file may have a change."""
    status, branch = _git(primary, "symbolic-ref", "--short", "HEAD")
    if status or not branch:
        return f"{left}it is on no branch.", branch
    status, said = _git(primary, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    default = said.removeprefix("origin/") if status == 0 and said.startswith("origin/") else "main"
    if branch != default:
        return f"{left}it is on {branch}, not {default}.", branch
    if base != default:
        return f"{left}the pull request merged into {base}, not {default}.", branch
    status, said = _git(primary, "status", "--porcelain", "--untracked-files=no")
    if status:
        return f"{left}git could not say whether it has changes: {_warned(said)}.", branch
    if said:
        return f"{left}it has uncommitted changes.", branch
    return None, branch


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
        primary, left = _primary(project)
        if primary is None:
            return left
        reason, branch = _reuse_reason(primary, base, left)
        if reason is not None:
            return reason
        pulling = True
        status, said = _git(primary, "pull", "--ff-only", "--no-rebase", "origin", branch, timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        if pulling:
            return f"The checkout at {primary} may have moved: git did not finish the fast-forward within {e.timeout:g} seconds: look at it."
        return f"{left}git did not answer within {e.timeout:g} seconds."
    except OSError as e:
        return f"{left}git could not be started ({e.strerror or e})."
    if status:
        return f"{left}git refused the fast-forward: {_warned(said)}."
    commit = _commit(primary)
    return f"The checkout at {primary} was fast-forwarded{' to ' + commit if commit else ''}."


def _still_running(bead: str) -> str:
    return f"A merge of {bead} is still running: the board shows it when it finishes."


def merge(project: Path, bead: Any, number: Any, ticket: Any = None) -> Answer:
    """Merge the pull request `bead` tracks, for a Confirm in av's panel that showed pull request
    `number`, with the passkey challenge `ticket` the panel's read of the pull answered (`merge_plan`).
    A merge of the bead that still runs is answered first: a second press is told so, whatever its
    challenge now is, instead of reading a state the first merge is moving. Then the bead's ref, the
    number and the challenge are read, which refuses what they say is wrong before anything runs, and
    the merge is claimed until it answers (press.claim).
    Raises Refused, having read no pull from gh, for a bead `_tracked` refuses and a number that is not
    a positive whole number. A merge that ran is done whatever follows: its answer is gh's line, then
    what its clean-up (`_cleaned`) and `fast_forward` say became of the task's agent, worktree and
    branches and of the primary checkout, one sentence each. Once the merge call was made, and after
    the fast-forward, the board page is refreshed from a fresh answer of gh, before this answers."""
    if type(number) is not int or number < 1:
        raise Refused("a merge names the number of the pull request the panel showed")
    if isinstance(bead, str) and press.running(project, bead, "merge"):
        return Answer(False, _still_running(bead))
    tracked, issue = _tracked(project, bead)
    if tracked != number:
        return Answer(False, f"Nothing merged: the task now tracks another pull request, #{tracked}, not #{number}.")
    if unready := passkey.available():
        return Answer(False, f"Nothing merged: {unready}")
    issued = passkey.bound(ticket)
    if issued is None or issued[0] != "merge" or not isinstance(issued[1], tuple):
        return Answer(False, "Nothing merged: no passkey was asked for this merge; press Merge on the board again.")
    if not press.claim(project, bead, "merge"):
        return Answer(False, _still_running(bead))
    try:
        return _merge(project, issue, number, ticket, issued)
    finally:
        press.release(project, bead, "merge")


def _merge(project: Path, issue: dict, number: int, ticket: str, issued: tuple) -> Answer:
    """The merge whose bead, number and challenge `merge` read: the pull read again and checked, the
    passkey's answer waited for and checked, and gh's merge call made, then the page refreshed."""
    pull = pulls.one(project, number)
    if pull is None:
        return Answer(False, f"Nothing merged: gh could not read pull request #{number}, so it could not be checked.")
    if stopped := _stopped(project, pull):
        return Answer(False, f"Nothing merged: {stopped}")
    if unconfirmed := _unconfirmed(ticket, issued[1], _binding(pull)):
        return Answer(False, f"Nothing merged: {unconfirmed}")
    try:
        return _merged(project, pull, issue)
    finally:
        _after_merge(project)


def _after_merge(project: Path) -> None:
    """Drop the pulls the board keeps for a minute, so gh is asked what became of the pull, then
    refresh the page from that fresh answer (refresher.refresh, seen=True). Where the kept pulls
    cannot be dropped, no page can be written either, and the page is left as it was."""
    try:
        paths.page_path(project).with_name(pulls.CACHE).unlink(missing_ok=True)
    except OSError:
        return
    refresher.refresh(project, seen=True)


def _unconfirmed(ticket: str, bound: tuple, shown: tuple) -> str:
    """Why the owner's passkey did not confirm the merge of the pull `shown` as (repo, number, head), or ""
    when it did. The challenge `ticket` was bound to `bound` when the panel read the pull: a head that moved
    since is refused before anything is waited for. Then the passkey window's answer is waited for until the
    challenge expires, and checked (passkey.verify)."""
    if bound[:2] == shown[:2] and bound[2] != shown[2]:
        moved = f"{str(bound[2])[:7]} to {shown[2][:7]}"
        return (f"pull request #{shown[1]}'s head moved since the passkey was asked for ({moved}); "
                "press Merge on the board again to see it.")
    assertion, cannot = _answered(ticket)
    if assertion is None:
        return f"no passkey answered within {passkey.TTL:g} seconds."
    if cannot is not None:
        return f"this browser cannot use a passkey here ({cannot}); merge from one that can."
    if refused := passkey.verify(assertion, passkey.origin(), shown, waited=ticket):
        return f"the passkey was refused: {refused}."
    return ""


def _merged(project: Path, pull: dict, issue: dict) -> Answer:
    """Hand `pull` (pulls.one), checked by `merge` and confirmed by the owner's passkey, to the shared managed
    merge: it rechecks the candidate under the machine's merge lock, submits the head this passkey authorized,
    and releases the lock before the clean-up of the task `issue` and the fast-forward, then what the
    listeners of a task's end say (hooks.ENDED): they are told only once gh merged."""
    number = pull["number"]
    outcome = managed_merge.merge(project, str(number), base=pull["base"], head=pull["head"],
                                  repo=pull["repo"])
    if not outcome.merged:
        return Answer(False, f"Not merged. {outcome.said}")
    said = outcome.said or f"Merged pull request #{number}"
    cleaned, kept = _cleaned(project, issue, pull["head"])
    steps = [*cleaned, fast_forward(project, pull["base"])]
    steps += hooks.task_ended(project, issue, "merge", kept)
    return Answer(True, f"{said}{' ' if said.endswith('.') else '. '}{' '.join(steps)}")


def _cleaned(project: Path, issue: dict, head: str) -> tuple[list[str], str]:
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
    if state.handed(issue) and (refused := runs.forget(project, issue["id"], [runs.TERMINAL])):
        unforgotten = [f"Its hand-off to a terminal could not be forgotten ({refused.said})."]
    own = plans.branch(project, issue)
    said, ended = _ended(project, issue, run)
    torn, kept = teardown.remove(project, run, delete_branch=True, own=own) if ended else ("", "agent")
    return [*unforgotten, said, *([torn] if torn else []), _deleted_on_origin(project, issue["id"], run, head, own)], kept


def _ended(project: Path, issue: dict, run: runs.Run) -> tuple[str, bool]:
    """Stop the agent this server holds on the task after its merge. (what was done, whether no agent of this
    server runs in the worktree now). A process that outlives its stop still runs there. An agent still
    starting is stopped once it has started, as at a Cancel. A session handed to a terminal is not this
    server's to end: what still runs in the worktree keeps it (`teardown`)."""
    bead, worktree, kept = issue["id"], run.worktree, "so the worktree and its branch were kept"
    if run.session and supervisor.holds(run.session):
        pid = supervisor.release(run.session)
        if isinstance(pid, supervisor.Refusal):
            return f"Its agent still runs in {worktree}: it was not stopped ({pid.said}), {kept}.", False
        if _outlives(pid):
            return f"Its agent still runs in {worktree}: its process ({pid}) did not end when it was stopped, {kept}.", False
        return "Its agent was stopped.", True
    if (supervisor.statuses(project).get(bead) or {}).get("status") == "starting":
        with lifecycle.LOCK:
            lifecycle.CANCELLED.add((str(project), bead))
        return f"Its agent still runs in {worktree}: it was starting, and is stopped once it has started, {kept}.", False
    if state.handed(issue):
        return "Its conversation was handed to a terminal: no agent of this server ran it.", True
    return "No agent was running on it.", True


def _outlives(pid: int) -> bool:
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


def _deleted_on_origin(project: Path, bead: str, run: runs.Run, head: str, own: str | None = None) -> str:
    """Delete the task's branch on origin after its pull merged at `head`, and say what became of it. Only the
    branch runs.make names for the task is deleted, or `own`, the branch the caller vouches for in its place (a
    plan's, plans.branch), checked as a branch name gh gives is (pulls.is_branch): a run record is metadata any
    local process can write, and it must not name origin's default branch here. A name vouched for is asked
    plans' rule again (plans.other_ref): one git could read as another ref, as `heads/main` or `origin/main`,
    is no plain branch, and nothing is deleted for it. The push names the branch's full ref and its lease the
    same one, so the lease guards the one ref the push can delete: a short name is whatever ref git fits it
    to, a tag or a notes ref where origin holds no branch of it. The lease deletes the branch only while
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
        return f"The branch {branch} was not deleted on origin: {_warned(' '.join(said.split()))}."
    # The lease refused: origin's branch is not at the merged head. Of a ref named in full git says that of one
    # that is gone too, as when GitHub deletes a merged pull's branch itself, so origin is asked which it is.
    # The question is this call's own, since its failure is no answer: of the branch nothing is known then.
    status, said = ask(project, ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], FETCH_TIMEOUT)
    if status:
        return f"The branch {branch} was not deleted on origin: origin could not be asked whether it is still there ({_warned(' '.join(said.split()))})."
    if any(line.split("\t")[-1] == f"refs/heads/{branch}" for line in said.splitlines()):
        return f"The branch {branch} was not deleted on origin: it holds commits pushed after the merge."
    return f"The branch {branch} was gone from origin already."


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
ACTIONS = ("start", "trust_start", "stop", "resume", "try_again", "allow", "deny", "cancel", "reopen", "terminal", "open", "take_back",
           "review", "still")

# The most characters the permission request of an Allow or a Deny may hold: the cap a board's shell
# cuts a press to (a bead's is press.BEAD_CAP). A longer one is refused before the tracker is read. A
# verb needs none: only a verb of the table is taken.
_REQUEST_CAP = 200


def step(project: Path, verb: Any, bead: Any, harness: Any = None, folder: Any = None,  # noqa: PLR0913
         changed: Callable[[Path], None] | None = None, request: Any = None,
         pid: Any = None, confirm: Any = None) -> Answer:
    """Run `verb` on `bead` in `project`, and answer what came of it. Raises Refused, having run
    nothing, for a verb that is neither a task's action nor a fix, when the tracker cannot be read, and
    for a bead that is not, whole, an id the tracker holds: bd resolves part of an id and reads a
    leading dash as a flag, so it is handed neither. A task's action is refused too when the task's
    state does not offer it now (`_action`). `harness` is the one a Start chose (else the task's own),
    `folder` the one a Trust and start showed, `request` the id of the permission request an Allow or a
    Deny answers, and for the override_blocker verb `pid` the process it names and `confirm` its confirm;
    no other press reads them. `changed` is told the project when an agent's status
    changes (the server refreshes the board on it).
    A bead or a request over its cap (`press.BEAD_CAP`, `_REQUEST_CAP`) is refused as one the tracker
    does not hold or the card did not show. A task's action reads the tracker once before its call, in
    `offered`, which finds the bead and its state together.
    A release is refused on a bead that is not in progress or that carries a lease: it sets a task's
    status back whoever is named on it, which would open a closed one again, and a claim with a lease
    is bd's reaper's to take, once its worker is gone.
    A tool that refuses, is missing or runs out of time is an answer, not an exception. Once a call
    was made the board page is refreshed, before the answer."""
    if not isinstance(verb, str) or (verb not in _CALLS and verb not in ACTIONS and verb != lifecycle.OVERRIDE):
        raise Refused(f"a step is one of: {', '.join((*_CALLS, *ACTIONS, lifecycle.OVERRIDE))}")
    bead = named(bead)
    if verb in ACTIONS:
        if not all(value is None or isinstance(value, str) for value in (harness, folder)):
            raise Refused("a harness and a folder are names")
        if verb in ("allow", "deny") and not (isinstance(request, str) and 0 < len(request) <= _REQUEST_CAP):
            raise Refused("an Allow or a Deny names the permission request the card showed")
        asked = request if verb in ("allow", "deny") else None
        return _action(project, Press(verb, bead, harness or None, folder, changed or show, asked))
    if verb == lifecycle.OVERRIDE:
        # No state offers this verb: a blocker is read from the system, not the task's state, so the
        # service checks the tracker, the pid and the confirm itself (`lifecycle.override_blocker`).
        try:
            return lifecycle.override_blocker(project, bead, pid, confirm)
        finally:
            show(project)
    held = beads(project)
    if bead not in held:
        raise Refused("the project's tracker holds no such bead")
    if verb == "release" and (why := state.release_refusal(held[bead])):
        raise Refused(f"{bead}: {why}")
    try:
        status, said = ask(project, _CALLS[verb](bead))
    finally:
        show(project)
    return Answer(status == 0, said)


# The presses that send the task something: each starts the continue's count again.
_SENDS = ("resume", "try_again", "allow", "deny")


def _action(project: Path, press: Press) -> Answer:
    issue, data = offered(project, press.bead, press.verb)
    try:
        answer = _RUN[press.verb](project, issue, data, press)
    finally:
        show(project)
    if answer.done and press.verb in _SENDS:
        autocontinue.reset(project, press.bead)
    return answer


_RUN: dict[str, Callable[[Path, dict, dict, Press], Answer]] = {
    "start": start,
    "trust_start": start,
    "stop": stop,
    "resume": resume,
    "try_again": try_again,
    "allow": answer,
    "deny": answer,
    "cancel": cancel,
    "reopen": reopen,
    "terminal": hand_off,
    "open": open_in_terminal,
    "take_back": reclaim,
    "review": review.request_review,
    "still": still,
}


def create_plan() -> dict:
    """What the panel's New task section shows: every harness of acp's table with why it cannot start here ("" when
    it can), the default one, and the caps of the title and the details. Reads, and runs nothing."""
    rows = [{"name": name, "available": row.available()} for name, row in harnesses.HARNESSES.items()]
    return {"harnesses": rows, "default": state.DEFAULT_HARNESS, "caps": {"title": TITLE_CAP, "details": DETAILS_CAP}}
