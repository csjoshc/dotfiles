"""A review of a task's pull request by an agent of its own, which acp holds as `<bead>:review`: the
press (`request_review`), the worktree it reviews in (`make`), and the listeners that follow the reviewer's
status (`status`) and the task's end (`ended`), put in their lists (hooks.py) by act/__init__.py.

The reviewer runs the default harness in `.worktrees/review-<bead>`, a worktree detached at the pull
request's head: it is on no branch, so nothing it commits lands on the task's, and it is not the
task's worktree. When its turn ends idle the reviewer is ended, its worktree removed, and the task's
agent told, once, to fix the findings with pr-fix (`_finish`). A reviewer whose turn fails is ended
too, its worktree removed or kept and named as a finished review's, so the next press starts a
reviewer again. A Cancel or a merge ends the reviewer the client holds, the record's or one no
record names, and removes its worktree. Of the act modules it imports hooks, lifecycle (the heartbeat
and the bounded start), messages (the path a message to the agent takes) and press.
"""

from __future__ import annotations

import re
import threading
from collections.abc import Callable
from pathlib import Path

from avlib import acp, board, pulls, runs, sweep
from avlib.act import hooks, lifecycle, messages, press
from avlib.act.press import FETCH_TIMEOUT, Answer, _Press, _said
from avlib.board.reviews import REVIEW

# The reviews this server holds, (project, reviewer key) -> what an end follows: the task's bead, the
# worktree to remove, the pull the message names, and the session to stop once the start has answered
# it (`started` is set then). Written before the start runs, so an idle turn that ends before the
# start answered still finds the record.
_REVIEWS: dict[tuple[str, str], dict] = {}
_REVIEW_START = threading.Lock()


def request_review(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    with _REVIEW_START:
        if (str(project), f"{press.bead}{REVIEW}") in _REVIEWS:
            return Answer(False, "A review of this task is already running.")
        return _request_review(project, issue, data, press)


def _request_review(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    """Request review: the worktree, then the reviewer of the default harness on the pull request the
    task tracks, held under `<bead>:review`. The press is refused when the harness asks a trust the
    task's run does not carry, and answered undone when a worktree an earlier review left holds
    changes, when the pull's head cannot be fetched or the worktree made, or the agent cannot start."""
    bead, pull, number = press.bead, data["pulls"][press.bead], data["pulls"][press.bead]["number"]
    name = board.DEFAULT_HARNESS
    row, why = lifecycle._row(name)
    if row is None:
        return Answer(False, f"Nothing started: {why}.")
    worktree = project.absolute() / runs.WORKTREES / f"review-{bead}"
    offer = row.trust_offer(worktree)
    run = runs.read(issue)
    # A run carries the trust its own start was pressed with: that harness's, not the reviewer's.
    trusted = run is not None and run.harness == name
    if offer and not trusted:
        return Answer(False, f"Nothing started: {name} does not trust {offer['folder']} yet: Trust and start asks first.")
    made = make(project, bead, number)
    if isinstance(made, runs.Refusal):
        return Answer(False, f"Nothing started: {made.said}")
    key = f"{bead}{REVIEW}"
    record = {"key": (str(project), key), "bead": bead, "worktree": str(made), "number": number,
              "session": None, "started": threading.Event()}
    _REVIEWS[record["key"]] = record
    got = lifecycle._background(
        lambda: acp.start(project, key, made, _brief(made, pull), name, trusted, **_callbacks(project, press.changed)),
        lambda session: _holding(record, session),
    )
    if got is None:
        return Answer(True, f"{name} is starting on the review of pull request #{number} for {bead}; the board shows reviewing.")
    if isinstance(got, acp.Refusal):
        _clear(project, made)
        return Answer(False, f"{name} did not start the review: {got.said}. The board shows the review failed.")
    return Answer(True, f"{name} is reviewing pull request #{number} in {made}; its findings go to {bead}'s agent when its turn ends.")


def _brief(worktree: Path, pull: dict) -> str:
    """What the reviewer is told: review the pull request with the pr-review skill in PR mode, post the
    findings as review comments on it, fix and push nothing, work only in its folder, and end the turn
    once the review is posted."""
    matched = pulls._URL.fullmatch(pull["url"])
    repo = matched[1] if matched else pull["url"]
    return "\n".join([
        f"Review pull request #{pull['number']} of {repo} with the pr-review skill in PR mode: /pr-review {repo} {pull['number']}.",
        "Post the findings as review comments on the pull request.",
        "Review only: fix nothing, commit nothing, push nothing.",
        f"Work only in {worktree}: change nothing outside it.",
        "End your turn once the review is posted.",
        "",
    ])


def make(project: Path, bead: str, number: int) -> Path | runs.Refusal:
    """The worktree the review of pull request `number` runs in: `.worktrees/review-<bead>`, detached at
    the pull's head, fetched as `refs/pull/<number>/head` so no ref of the checkout moves. A worktree an
    earlier review left is removed first when clean; when it holds changes it stays and the answer names
    them, as a teardown's does — never forced. The path, or why it could not be made."""
    worktree = project.absolute() / runs.WORKTREES / f"review-{bead}"
    if why := _clear(project, worktree):
        return runs.Refusal(f"the review worktree an earlier review left stays at {worktree}: {why}")
    status, said = _said(project, ["git", "fetch", "--porcelain", "--no-tags", "--refmap=", "origin", f"refs/pull/{number}/head"], FETCH_TIMEOUT)
    if status:
        return runs.Refusal(f"the pull request's head could not be fetched: {said}")
    # Another fetch can replace FETCH_HEAD. Use the object id this fetch actually reported.
    fields = said.split()
    if len(fields) != 4 or fields[3] != "FETCH_HEAD" or not re.fullmatch(r"[0-9a-f]{40,64}", fields[2]):
        return runs.Refusal("git did not report the fetched pull request head")
    status, said = _said(project, ["git", "worktree", "add", "--detach", str(worktree), fields[2]])
    if status:
        return runs.Refusal(f"the review worktree could not be made: {said}")
    return worktree


def _clear(project: Path, worktree: Path) -> str:
    """"" when `worktree` is gone — it was removed here, clean — else why it stays: the files it holds
    that are not committed, as a teardown names them, or why git would not remove it. Never forced."""
    if not worktree.exists():
        return ""
    kept = lifecycle._uncommitted(worktree)
    if kept:
        return f"it holds files that are not committed: {', '.join(kept)}"
    status, said = _said(project, ["git", "worktree", "remove", str(worktree)])
    return "" if status == 0 else f"git would not remove it: {said}"


def _callbacks(project: Path, changed: Callable[[Path], None]) -> dict[str, Callable[[str], None]]:
    """What the reviewer tells the server: its status changed, as a task agent's does; and it is alive —
    a heartbeat on the task's bead, the part of its key before the colon, which is all `runs.touch`
    takes."""

    def on_change(key: str) -> None:
        changed(project)
        hooks.status_changed(project, key, acp.statuses(project).get(key))

    return {"on_change": on_change, "on_alive": lambda key: lifecycle._alive(project, key.partition(":")[0])}


def _holding(record: dict, session: str | None) -> acp.Refusal | None:
    """A reviewer's start answered: its session is recorded, or the record of a refused start is
    dropped. When the record is already gone — the task's end, or the review's own, took it while the
    start ran — the reviewer the start opened is ended at once, or nothing would hold it. `started` is
    set either way, so an end that found the record first does not wait on it."""
    if session is None:
        _REVIEWS.pop(record["key"], None)
    elif record["key"] in _REVIEWS:
        record["session"] = session
    else:
        acp.stop(session)
    record["started"].set()
    return None


def status(project: Path, key: str, status: dict | None) -> None:
    """An agent's status changed: a reviewer's turn that ended idle ends the review — the reviewer is
    ended, its worktree removed and the task's agent told, once, on a thread of its own, so this
    teller's thread waits on neither an end nor a resume. A turn that failed ends the reviewer the
    same way but for the tell, so a later press is not refused by an agent still held; an agent that
    is gone leaves a worktree to remove. Another key, or a reviewer still working, follows nothing."""
    record = _REVIEWS.get((str(project), key))
    if record is None:
        return
    state = status.get("status") if status else ""
    if state == "idle":
        if _REVIEWS.pop((str(project), key), None) is not None:
            threading.Thread(target=_finish, args=(project, record), daemon=True).start()
    elif status is None:
        _REVIEWS.pop((str(project), key), None)
        _clear(project, Path(record["worktree"]))
    elif state == "failed":
        if _REVIEWS.pop((str(project), key), None) is not None:
            threading.Thread(target=_failed, args=(project, record), daemon=True).start()


def _finish(project: Path, record: dict) -> None:
    """The end of a reviewer's turn, on a thread of its own: the reviewer is ended once its session is
    recorded (its start may still be answering it), its worktree removed, and the task's agent told,
    once, to fix the findings with pr-fix."""
    record["started"].wait(lifecycle.START_WAIT)
    if record["session"]:
        refused = acp.stop(record["session"])
        if refused:
            print(f"av: the reviewer of {record['bead']} was not ended: {refused.said}", flush=True)
    _clear(project, Path(record["worktree"]))
    try:
        issue, data = press._task(project, record["bead"])
    except press.Refused:
        return  # the task or the tracker is gone: there is no agent to tell
    if issue.get("status") not in sweep.LIVE:
        return  # the task ended meanwhile: its end already ended the review
    messages.tell(
        project,
        issue,
        data,
        f"A review of pull request #{record['number']} was posted. "
        "Run pr-fix on its comments, push the fixes, then end your turn.",
    )


def _failed(project: Path, record: dict) -> None:
    """The end of a failed reviewer's turn, on a thread of its own as a finish is: the reviewer is
    ended once its session is recorded (its start may still be answering it) and its worktree removed
    as a finished review's is — kept, and named by the next press, when it holds uncommitted work.
    There is nothing to fix, so the task's agent is not told."""
    record["started"].wait(lifecycle.START_WAIT)
    if record["session"]:
        refused = acp.stop(record["session"])
        if refused:
            print(f"av: the reviewer of {record['bead']} was not ended: {refused.said}", flush=True)
    _clear(project, Path(record["worktree"]))


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """A Cancel or a merge ended the task: a review of it that still runs ends with it — the reviewer is
    stopped and its worktree removed as a teardown removes one, kept and named when it holds changes.
    The reviewer is found by the record a press wrote, else by what the client still holds: a record
    dropped by a failure, or a start still answering, leaves one nothing names. The sentences join the
    press's answer."""
    key = f"{issue['id']}{REVIEW}"
    record = _REVIEWS.pop((str(project), key), None)
    session = None
    if record is not None:
        record["started"].wait(lifecycle.START_WAIT)
        session = record["session"]
    held = None
    if session is None:
        held = next((a for a in acp.live() if a["bead"] == key and a["project"] == acp._key(project)), None)
        session = held["session"] if held else None
    if record is not None:
        worktree = Path(record["worktree"])
    elif held is not None:
        worktree = Path(held["worktree"])
    else:
        return []
    if session is not None:
        refused = acp.stop(session)
        said = ["Its reviewer was stopped." if refused is None else f"Its reviewer was not stopped: {refused.said}."]
    elif record is not None and not record["started"].is_set():
        # Its start still answers: the session is ended once it is recorded (_holding).
        said = ["Its reviewer was still starting: it is stopped once it has started."]
    else:
        said = ["Its reviewer was stopped."]
    why = _clear(project, worktree)
    said.append(f"The review worktree at {worktree} was kept: {why}." if why
                else f"The review worktree at {worktree} was removed.")
    return said
