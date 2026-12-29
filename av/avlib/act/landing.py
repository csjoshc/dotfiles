"""The merge of the pull request a task tracks, and what follows it: `merge_plan` for what the panel shows
before a merge with its passkey step, `merge`, its clean-up (cancelling's `cleaned`) and `fast_forward`; and
`register_passkey`, the registration a first merge needs. The passkey challenge a merge spends is issued
and checked here alone, bound to one pull by `_binding`.

A merge is not undone. `merge` runs gh's merge call only for the number of the pull the task tracks as the board
finds it (the tracker's own ref, else the pull on its run's branch), after reading the pull again and checking
it, and routes/board_posts.py reaches it only from the Confirm button of av's own panel. Nothing a page says
but a bead id is part of it. A local process can post what that button posts, so the Confirm is not proof of
who pressed it: the last thing before the call is the owner's passkey (passkey.py), an assertion over a
challenge issued for that pull's repo, number and head.

A merge that answered done is followed by its clean-up (cancelling's `cleaned`), each step a sentence and never an exception:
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
says what the panel's New task section shows): landing already sits on lifecycle and, through cancelling, on plans, and none of
the submodules a press runs (`cancelling`, `handoff`, `messages`, `review`) imports landing, so the
dispatch lives here rather than in a new module. The split rule: hooks wires on first use every listener
whose module does not import hooks, so an import that never reaches this module still tells every
listener hooks wires; landing registers review's listeners here, because review was the back-edge.
The landing-first invariant: every production entry loads this module (via server/board_posts)
before any tell, and a new entry that can tell a hooks list must do the same, or review's
listeners are absent from its lists.

`outlives` is cancelling's, read there by that name, so a test replaces it on that module. Of the act modules it
imports press, hooks, lifecycle and refresher, and for the dispatch autocontinue, cancelling,
handoff, messages and review: refresher's refresh is wired into press here
(`press.set_refresh`) and called here after a merge (`_after_merge`), so press reads no act module;
the tasks cancelled while starting (`lifecycle.LOCK`, `lifecycle.CANCELLED`) are lifecycle's, the removal of a
worktree (`teardown.remove`, called from cancelling's cleaned) cancelling's, and the branch a plan's clean-up may delete and the rule for a plain
branch name (`_other_ref`) are plans'.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import passkey, pulls, runs
from avlib.acp import harnesses
from avlib.act import autocontinue, hooks, lifecycle, press, refresher, review
from avlib.act.cancelling import cancel, cleaned, reopen, warned
from avlib.act.handoff import confirm, open_in_terminal, prepare, reclaim
from avlib.act.lifecycle import resume, start, stop, try_again
from avlib.act.messages import DETAILS_CAP, TITLE_CAP, answer, still
from avlib.act.press import FETCH_TIMEOUT, SAID_CAP, TIMEOUT, Answer, Press, Refused, ask, beads, named, offered, show
from avlib.board import inputs, paths, state

# The one merge implementation, shared with staged terminal commands; the import is a read of lib/.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib" / "tools"))  # link-ok: base package owns the repository tooling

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
        return None, f"The checkout was left alone: git could not name the project's primary checkout: {warned(said)}."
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
        return f"{left}git could not say whether it has changes: {warned(said)}.", branch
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
        return f"{left}git refused the fast-forward: {warned(said)}."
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
    what its clean-up (`cleaned`) and `fast_forward` say became of the task's agent, worktree and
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


def submit_merge(project: Path, pr: str, *, base: str, head: str, repo: str) -> Any:
    # Loading board actions should not load the evidence engine until a merge is requested.
    import managed_merge  # link-ok: the shared managed merge is the only merge path

    return managed_merge.merge(project, pr, base=base, head=head, repo=repo)


def _merged(project: Path, pull: dict, issue: dict) -> Answer:
    """Hand `pull` (pulls.one), checked by `merge` and confirmed by the owner's passkey, to the shared managed
    merge: it rechecks the candidate under the machine's merge lock, submits the head this passkey authorized,
    and releases the lock before the clean-up of the task `issue` and the fast-forward, then what the
    listeners of a task's end say (hooks.ENDED): they are told only once gh merged."""
    number = pull["number"]
    outcome = submit_merge(project, str(number), base=pull["base"], head=pull["head"], repo=pull["repo"])
    if not outcome.merged:
        return Answer(False, f"Not merged. {outcome.said}")
    said = outcome.said or f"Merged pull request #{number}"
    gone, kept = cleaned(project, issue, pull["head"])
    steps = [*gone, fast_forward(project, pull["base"])]
    steps += hooks.task_ended(project, issue, "merge", kept)
    return Answer(True, f"{said}{' ' if said.endswith('.') else '. '}{' '.join(steps)}")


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


def _open_link(run: runs.Run, row: harnesses.Harness, cut: bool, bead: str) -> str | Answer:
    """The av-attach link for `run`, cut carrying the fixed continue word; a Refusal is nothing opened.
    The dispatch supplies this render, so handoff reads no attach module."""
    # Imported here, so a test that imports this module reaches no attach module and the
    # import-closure ratchet does not grow by opening a task.
    from avlib import attach

    written = attach.link(attach.identity(), run.worktree, row.name, run.session,
                          prompt="continue" if cut else "")
    if isinstance(written, attach.Refusal):
        return Answer(False, f"Nothing to open: a link could not be written for {bead} ({written.field}: {written.said}).")
    return written


def _open(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Open: handoff's hand-off, answered with the av-attach link the panel launches next."""
    return open_in_terminal(project, issue, data, press, _open_link)


def _terminal(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Copy attach command as one server-side step: prepare, then confirm with its own token, so the
    step verb lands a hand-off only through the same guarded confirm the panel's copy uses."""
    answer, token = prepare(project, issue, data, press)
    if not answer.done:
        return answer
    return confirm(project, issue, data, press, token)


def prepare_handoff(project: Path, bead: Any) -> dict[str, Any]:
    """Ready a Copy attach command for the panel's clipboard, without landing it: the command and the
    token its confirm names. Refused as a step is when the state offers no Copy attach command."""
    bead = named(bead)
    issue, data = offered(project, bead, "terminal")
    answer, token = prepare(project, issue, data, Press("terminal", bead, None, None, show))
    return {"done": answer.done, "said": answer.said, "token": token}


def confirm_handoff(project: Path, bead: Any, token: Any) -> dict[str, Any]:
    """Land a prepared copy whose command reached the clipboard, and refresh the board after it."""
    bead = named(bead)
    if not isinstance(token, str) or not token:
        raise Refused("a confirmed copy names the token its prepare gave")
    issue, data = offered(project, bead, "terminal")
    try:
        answer = confirm(project, issue, data, Press("terminal", bead, None, None, show), token)
    finally:
        show(project)
    return {"done": answer.done, "said": answer.said}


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
    "terminal": _terminal,
    "open": _open,
    "take_back": reclaim,
    "review": review.request_review,
    "still": still,
}


def create_plan() -> dict:
    """What the panel's New task section shows: every harness of acp's table with why it cannot start here ("" when
    it can), the default one, and the caps of the title and the details. Reads, and runs nothing."""
    rows = [{"name": name, "available": row.available()} for name, row in harnesses.HARNESSES.items()]
    return {"harnesses": rows, "default": state.DEFAULT_HARNESS, "caps": {"title": TITLE_CAP, "details": DETAILS_CAP}}
