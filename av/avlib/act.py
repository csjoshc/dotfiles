"""What the av server writes: the one `bd` call each step button of a board runs, and the merge of a
pull request a task tracks.

Every write the server makes goes through this module, and server.py only routes and checks who
asks. A call is built here from a verb of the table and a bead id the project's tracker holds, and
from nothing else: no text a page wrote is ever part of one. Each bd call is undone by its opposite
(claim by unclaim, close by reopen), which is why one press runs it with no confirmation.

A merge is not undone. `merge` runs gh's merge call only for the number the tracker's own ref names,
after reading the pull again and checking it, and server.py reaches it only from the Confirm button
of av's own panel. Nothing a page says but a bead id is part of it. A local process can post what that
button posts, so the Confirm is not proof of who pressed it: the last thing before the call is a
dialog on the machine's own screen, and only its Merge button lets the call run.

A merge that ran is followed by `fast_forward`: one fast-forward-only pull in the project's primary
checkout, or a sentence saying why that checkout was left alone. It is the only git call here that
moves a branch, and it moves one only forward to what origin holds.

A press whose call ran brings the project's board page up to date before it answers (`_show`), so
the open board shows it with no watcher running: the server's directory watch reloads the page.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avlib import board, pulls

TIMEOUT = 15  # seconds bd is given, and git to compare two commits it holds
FETCH_TIMEOUT = 30  # seconds a fetch is given: push_gate.py's, for the same network call
MERGE_TIMEOUT = 60  # seconds gh is given to merge
ASK_TIMEOUT = 120  # seconds the owner has to answer the dialog before it gives up
ASK_GRACE = 10  # seconds more its process is given, for a dialog that did not give up by itself
SAID_CAP = 500  # characters of bd's, git's or gh's answer that reach the page
# bd wants a reason with a close; a press types none.
REASON = "Closed from the board"

_CALLS: dict[str, Callable[[str], list[str]]] = {
    "claim": lambda bead: ["bd", "update", bead, "--claim"],
    "close": lambda bead: ["bd", "close", bead, "--reason", REASON],
    "unclaim": lambda bead: ["bd", "unclaim", bead],
    "reopen": lambda bead: ["bd", "reopen", bead],
    "reclaim": lambda bead: ["bd", "reclaim", "--id", bead],
    # A task in progress that carries no lease is one bd's reclaim never takes: its status and its
    # assignee are set back, whoever is named on it.
    "release": lambda bead: ["bd", "update", bead, "--status", "open", "--assignee", "", "--force"],
}

# The dialog a merge waits on, for macOS's osascript. The text is fixed: what it shows of a pull are
# the arguments after it (repo, base, number, title), joined as text and never read as script.
# Cancel is the button Return presses, and Esc presses it too. It prints the button pressed, or
# "No answer" once it gave up.
_DIALOG = f"""on run argv
	set {{theRepo, theBase, theNumber, theTitle}} to argv
	set theQuestion to "Merge pull request #" & theNumber & " into " & theBase & " of " & theRepo & "?" & return & return & theTitle
	try
		set theAnswer to display dialog theQuestion with title "av: merge a pull request" buttons {{"Cancel", "Merge"}} default button "Cancel" cancel button "Cancel" with icon caution giving up after {ASK_TIMEOUT}
	on error number -128
		return "Cancel"
	end try
	if gave up of theAnswer then return "No answer"
	return button returned of theAnswer
end run"""

# What a board's shell is told (pages._client): the verbs a press may name, and the most characters
# each field of a press may hold. `detail` is what the button shows beside it; no call is built from it.
CLIENT = {"verbs": list(_CALLS), "caps": {"verb": 16, "bead": 200, "detail": 2048}}


class Refused(ValueError):
    """Nothing was written: the verb is not in the table, the tracker holds no such bead, the bead tracks
    no pull request gh can read, or a merge names no number."""


@dataclass(frozen=True)
class Answer:
    done: bool  # whether bd did it
    said: str  # what bd printed, or why it gave no answer


def _run(project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
    """Run one call in the project: its exit status and what it printed, its errors when it refused.
    The one place this module starts a process, and what tests replace. It raises what subprocess
    does; `step` and `merge` answer that."""
    out = subprocess.run(argv, cwd=project, capture_output=True, text=True, timeout=timeout)
    return out.returncode, out.stdout if out.returncode == 0 else out.stderr or out.stdout


def _ask(argv: list[str], timeout: float) -> tuple[int, str]:
    """Show the dialog `argv` starts on this machine's screen and wait for its answer: its exit status
    and what it printed, its errors when it failed. The one place this module asks the owner, and
    what tests replace, so no test shows a dialog. It raises what subprocess does; `_unconfirmed`
    answers that."""
    out = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    return out.returncode, out.stdout if out.returncode == 0 else out.stderr or out.stdout


def _bd(project: Path, argv: list[str]) -> tuple[int, str]:
    """One bd call of a step. Tests of the steps replace this, as they replace board._bd."""
    return _run(project, argv, TIMEOUT)


def _held(project: Path) -> dict[str, dict]:
    """The project's beads by id, from the tracker's export, read as the board reads it."""
    exported = board._bd(project, "export")
    try:
        rows = [json.loads(line) for line in (exported or "").splitlines() if line.strip()]
        return {row["id"]: row for row in rows if row.get("_type", "issue") == "issue"}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def _show(project: Path, merged: bool = False) -> None:
    """Bring the project's board page up to date after a call that ran, whatever it answered: one
    refresh, as the board's watcher makes it, the sweep's fixes included. After a merge call the
    pulls the board keeps for a minute are dropped first, so gh is asked what became of the pull.
    The call is done by now and its answer is not this function's to change: a tracker that cannot be
    read, a page that cannot be written and anything a refresh raises all leave the page as it was."""
    try:
        if merged:
            board.page_path(project).with_name(pulls.CACHE).unlink(missing_ok=True)
        board.refresh(project)
    except Exception:  # whatever it is: the next refresh tries again
        pass


def step(project: Path, verb: Any, bead: Any) -> Answer:
    """Run the call of `verb` on `bead` in `project`, and answer what bd said. Raises Refused, having
    run nothing, for a verb outside the table and for a bead that is not, whole, an id the tracker
    holds: bd resolves part of an id and reads a leading dash as a flag, so it is handed neither.
    A release is refused on a bead that is not in progress or that carries a lease: it sets a task's
    status back whoever is named on it, which would open a closed one again, and a claim with a lease
    is bd's reaper's to take, once its worker is gone.
    A bd that refuses, is missing or runs out of time is an answer, not an exception. Once the call
    was made the board page is refreshed, before the answer."""
    if not isinstance(verb, str) or verb not in _CALLS:
        raise Refused(f"a step is one of: {', '.join(_CALLS)}")
    held = _held(project)
    if not isinstance(bead, str) or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    if verb == "release" and held[bead].get("status") != "in_progress":
        raise Refused(f"{bead} is not in progress: there is nothing to release")
    if verb == "release" and held[bead].get("lease_expires_at"):
        raise Refused(f"{bead} is claimed with a lease: bd reclaim takes it once the lease is dead")
    try:
        status, printed = _bd(project, _CALLS[verb](bead))
    except subprocess.TimeoutExpired:
        return Answer(False, f"bd did not answer within {TIMEOUT} seconds")
    except OSError as e:
        return Answer(False, f"bd could not be started: {e.strerror or e}")
    finally:
        _show(project)
    said = printed.strip()[:SAID_CAP]
    return Answer(status == 0, said or ("" if status == 0 else "bd refused and said nothing"))


def _tracked(project: Path, bead: Any) -> int:
    """The number of the pull request `bead` tracks, as the tracker says it now. Raises Refused for a
    bead that is not, whole, an id the tracker holds, and for one whose ref names no pull request."""
    held = _held(project)
    if not isinstance(bead, str) or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    ref = held[bead].get("external_ref")
    number = pulls.number(ref if isinstance(ref, str) else None)
    if number is None:
        raise Refused(f"{bead} tracks no pull request")
    return number


def pull_of(project: Path, bead: Any) -> dict:
    """The pull request `bead` tracks, as gh shows it now (pulls.one): what the panel shows before a
    merge. Raises Refused for a bead `_tracked` refuses, and when gh cannot read the pull."""
    number = _tracked(project, bead)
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
        status, printed = _run(project, fetch, timeout)
        if status:
            failed = f"the fetch of {base} and pull request #{number} failed: {printed.strip()[:SAID_CAP]}"
            return f"{failed}. Whether it contains its base could not be checked."
        timeout = TIMEOUT
        status, printed = _run(project, ["git", "merge-base", "--is-ancestor", tip, pull["head"]], timeout)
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
    status, printed = _run(checkout, ["git", *args], timeout)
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


def _unconfirmed(pull: dict) -> str:
    """Why the owner did not confirm the merge of `pull` (pulls.one) at the machine, or "" when the
    dialog's Merge button was pressed. Cancel, a dialog closed or left unanswered, and a machine that
    cannot show one (no osascript, no one at its screen) are each a reason: only the word of the
    Merge button is a confirmation."""
    shown = [pull["repo"], pull["base"], str(pull["number"]), pull["title"]]
    try:
        status, printed = _ask(["osascript", "-e", _DIALOG, *shown], ASK_TIMEOUT + ASK_GRACE)
    except subprocess.TimeoutExpired:
        printed, status = "No answer", 0
    except OSError as e:
        return f"the owner could not be asked at the machine (osascript could not be started: {e.strerror or e})."
    said = printed.strip()
    if status == 0 and said == "Merge":
        return ""
    if status == 0 and said == "Cancel":
        return "the dialog at the machine was cancelled or closed."
    if status == 0 and said == "No answer":
        return f"the dialog at the machine got no answer within {ASK_TIMEOUT} seconds."
    return f"the owner could not be asked at the machine: osascript said {said[:SAID_CAP] or 'nothing'}."


def merge(project: Path, bead: Any, number: Any) -> Answer:
    """Merge the pull request `bead` tracks, for a Confirm in av's panel that showed pull request
    `number`. Everything is read again now, and gh's merge call runs only when all of it holds: the
    bead's ref still names that number, `_stopped` finds nothing, and then the owner, asked last and
    only about a merge that would run, presses Merge in the dialog at the machine. The call is for that number
    alone, as a merge commit, and pinned to the head commit the checks read: after a push in between,
    gh merges nothing. Raises Refused, having read nothing from gh, for a bead `_tracked` refuses and a
    number that is not a positive whole number. Any other outcome is an answer that says what
    happened: the check that failed, gh's own error, or the result. A merge that ran is done whatever
    follows: its answer is gh's line, then what `fast_forward` says became of the primary checkout.
    Once the merge call was made, and after the fast-forward, the board page is refreshed from a fresh
    answer of gh, before this answers."""
    if type(number) is not int or number < 1:
        raise Refused("a merge names the number of the pull request the panel showed")
    tracked = _tracked(project, bead)
    if tracked != number:
        return Answer(False, f"Nothing merged: the task now tracks another pull request, #{tracked}, not #{number}.")
    pull = pulls.one(project, number)
    if pull is None:
        return Answer(False, f"Nothing merged: gh could not read pull request #{number}, so it could not be checked.")
    if stopped := _stopped(project, pull):
        return Answer(False, f"Nothing merged: {stopped}")
    if unconfirmed := _unconfirmed(pull):
        return Answer(False, f"Nothing merged: {unconfirmed}")
    try:
        return _merged(project, pull)
    finally:
        _show(project, merged=True)


def _merged(project: Path, pull: dict) -> Answer:
    """Make gh's merge call for `pull` (pulls.one), which `merge` checked and the owner confirmed, and
    answer what came of it, the fast-forward included."""
    number = pull["number"]
    try:
        call = ["gh", *pulls.MERGE, str(number), "--merge", "--match-head-commit", pull["head"]]
        status, printed = _run(project, call, MERGE_TIMEOUT)
    except subprocess.TimeoutExpired:
        unknown = f"it is not known whether pull request #{number} merged"
        return Answer(False, f"gh did not answer within {MERGE_TIMEOUT} seconds, so {unknown}: look at it before trying again.")
    except OSError as e:
        return Answer(False, f"Not merged. gh could not be started: {e.strerror or e}")
    said = printed.strip()[:SAID_CAP]
    if status:
        return Answer(False, f"Not merged. gh said: {said or 'nothing'}")
    said = said or f"Merged pull request #{number}"
    return Answer(True, f"{said}{' ' if said.endswith('.') else '. '}{fast_forward(project, pull['base'])}")
