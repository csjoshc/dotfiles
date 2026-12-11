"""Continuing an agent whose turn ended with the task not done: the listener of an agent's status
(`status`), put in its list (hooks.py) by act/landing.py.

A task's agent that ended its own turn (an idle status with no `reason`), asked nothing with it (no
`asks`), has nothing queued to prompt and tracks no open or draft pull request is prompted
`AUTO_CONTINUE_TEXT`, as a Reply is prompted — a chat request on the task's subject — at most
`AUTO_CONTINUES` times in a row. The next such end sends nothing, the task shows Needs you, as every
ended turn does, and the agent's feed gets one turn entry naming the count and its last message, so a
wedged turn reads differently from one still working. The count is the server's memory only, so a restart starts it again, and it
starts again when the user sends the task something (`reset`, called by a press in act/landing.py
and by a Reply in messages.py) or a turn ends with a question. A reviewer's key ends in `:review`
and is left alone, and a task that is closed sends nothing. A turn that ended with a question is
remembered (`_ASKED`): the end of a turn a merge's update began after it (`behind.is_update`) earns
no continue, so the question stands — the task shows Needs you once the update's turn ends.

What waits — reading the task, asking gh, the prompt — runs on a thread of its own, so the teller's
thread is never held (hooks.py); the status is read again before the send, since the one told is the
one at the change and the task may have moved on. The pull requests are read as gh lists them now
(`pulls.now`), never the cache: a pull request the turn opened is there already. An end is continued
once: the last "turn" entry of the agent's activity names it, and the send is marked against it under
the lock, so two workers told of ends near one another send at most once. The task's state is read once
more in the tracker first, before the lock so the lock holds memory reads alone: the send goes only
while the judged end is still the last one, the status the idle one judged and the task still live at
that read, so a Reply, a newer turn, a question or a close that came meanwhile stops it. A close in
the instant between that read and the send may still get one continue.

Of the act modules it imports behind and press alone.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from avlib import deliver, pulls, runs, sweep
from avlib.acp import supervisor
from avlib.act import behind, press
from avlib.board import paths

AUTO_CONTINUE_TEXT = "Continue until the task is done, tests pass and a PR is open; ask if you're blocked."
# Continues a task gets in a row before the next quiet end is the user's again.
AUTO_CONTINUES = runs.CONTINUES_CAP

_LOCK = threading.Lock()
# (project, bead) -> the activity id of the end last continued, and the continues sent in a row.
_ENDED: dict[tuple[str, str], str] = {}
_COUNT: dict[tuple[str, str], int] = {}
# (project, bead) whose last end asked a question: the end of a turn the update began after it is not
# continued. The flag is spent at the end that is judged after it, and the user's send clears it.
_ASKED: set[tuple[str, str]] = set()
# (project, bead) the user sent something since this process read the count: the kept count is not a
# floor for its next end, whatever an earlier process left on the bead.
_RESET: set[tuple[str, str]] = set()
# ((project, bead), activity id of an end) already labelled as out of continues: one note per end.
_EXHAUSTED: set[tuple[tuple[str, str], str]] = set()


def exhausted(count: int, message: str) -> str:
    """The chip of a task whose continues ran out: how many were sent in a row, and the agent's last
    message, so a wedged turn reads differently from one still working. "" while it has continues left."""
    if count < AUTO_CONTINUES:
        return ""
    return f"Continues exhausted after {count}" + (f": {message}" if message else "")


def reset(project: Path, bead: str) -> None:
    """The user sent the task something: its next quiet end is the first of AUTO_CONTINUES again, and
    a question it had open is answered. Memory alone, so the status teller thread never waits on bd;
    the count kept on the bead stops being a floor here (`_RESET`)."""
    key = (str(project), bead)
    with _LOCK:
        _COUNT.pop(key, None)
        _ASKED.discard(key)
        _RESET.add(key)


def status(project: Path, key: str, status: dict | None) -> None:
    """An agent's status changed. A turn that ended asking starts the count again and is remembered;
    one that ended quietly is weighed for a continue on a thread of its own, which this teller's
    thread never waits on. Any other key or status follows nothing."""
    if ":" in key or not isinstance(status, dict) or status.get("status") != "idle":
        return
    if status.get("asks"):
        reset(project, key)
        with _LOCK:
            _ASKED.add((str(project), key))
        # The kept write waits on a thread of its own: this teller thread serves every task.
        threading.Thread(target=_kept_asked, args=(project, key), daemon=True).start()
        return
    if "reason" in status:
        return  # a turn that ended another way than its own end is never continued
    threading.Thread(target=_continue, args=(project, key), daemon=True).start()


def _quiet(status: dict | None) -> bool:
    """The status is a turn's own end: idle, asking nothing, and ended by the agent itself."""
    return isinstance(status, dict) and status.get("status") == "idle" and not status.get("asks") and "reason" not in status


def _held_by_question(key: tuple[str, str], log: list[dict], ended: str, asked: bool) -> bool:
    """The end before this one asked (`asked`, in memory or kept on the bead): its flag is spent now that
    this end is judged. True when the turn that began `ended` is the update's (`behind.is_update` on its
    `you` note) — its message is no answer to the question, so the question stands and the end is
    continued never."""
    if not asked:
        return False
    _ASKED.discard(key)
    place = next((i for i in range(len(log) - 1, -1, -1) if log[i]["id"] == ended), -1)
    began = next((e.get("text", "") for e in reversed(log[:place]) if e.get("kind") == "you"), "")
    return behind.is_update(began)


def _pull(issue: dict, run: runs.Run | None, known: dict[int, dict]) -> dict | None:
    """The task's pull request among the repo's, when it is open or a draft, as the board matches it
    (tracked_pulls): the one its `gh-<number>` external_ref names, else the open one, else the newest,
    whose head branch is the run's."""
    if (number := pulls.number(issue.get("external_ref"))) is not None:
        found = known.get(number)
    else:
        heads = [p for p in known.values() if run is not None and p.get("branch") == run.branch]
        found = max(heads, key=lambda p: (p["state"] in ("open", "draft"), p["number"])) if heads else None
    return found if found is not None and found["state"] in ("open", "draft") else None


def _kept_state(project: Path, bead: str, issue: dict) -> tuple[bool, int]:
    """(whether the end before this one asked, the continues kept before this process). A kept question
    is not spent here: it is spent at the judgement under the lock (`_sends`), so an end aborted before
    it keeps its protection - here and across a restart. A task the user sent something since this
    process read its count starts at 0."""
    return runs.asked(issue), 0 if (str(project), bead) in _RESET else runs.continues(issue)


def _counted(project: Path, bead: str, count: int) -> None:
    """Keep the continues sent in a row, so a restarted server carries the run on."""
    if refused := runs.count_continue(project, bead, count):
        print(f"av: {bead}: its continue count was not kept ({refused.said})", flush=True)


def _after_the_judgement(project: Path, bead: str, sends: bool, spent: bool, count: int) -> bool:
    """The kept writes a judged end leaves, outside the lock: a question the judgement spent is
    forgotten on the bead whether this end is continued or held by it, and a sent continue is
    counted before it is sent. True when the continue goes."""
    if spent and (unforgotten := runs.clear_ops(project, bead, [runs.ASKED])):
        print(f"av: {bead}: its kept question was not forgotten ({unforgotten.said})", flush=True)
    if not sends:
        return False
    _counted(project, bead, count + 1)
    return True


def _kept_asked(project: Path, bead: str) -> None:
    """Keep that the last end asked a question, so a restarted server does not continue over it.
    On its own thread, like `_counted`'s write: the teller thread never waits on bd."""
    if refused := runs.set_asked(project, bead):
        print(f"av: {bead}: its question was not kept ({refused.said})", flush=True)


def _sends(project: Path, bead: str, key: tuple[str, str], ended: str, now: dict | None,
           log: list[dict], agent: Any, asked: bool, count: int) -> tuple[bool, bool, bool]:
    """(whether the end judged is still the one to continue, whether a kept question was spent judging
    it, whether the cap alone stopped it): the task's last end, the status still the idle one judged, the
    agent holding it with an empty queue, no end already continued, and no question-end before it when
    this end's turn is the update's. A third True means every other rule held and only the cap of
    AUTO_CONTINUES was reached, so the caller can say why nothing was sent. The question is judged last,
    as it was in memory before it was kept: reached, it is spent (`_held_by_question` spends the in-memory
    flag there), and the kept flag is spent with it - by the caller, after the lock, so the lock holds
    memory alone."""
    last = next((e["id"] for e in reversed(log) if e.get("kind") == "turn"), None)
    if not (last == ended and supervisor.statuses(project).get(bead) == now and agent is not None
            and not agent.turn and agent.texts.empty() and _ENDED.get(key) != ended):
        return False, False, False
    if count >= AUTO_CONTINUES:
        return False, False, True
    return not _held_by_question(key, log, ended, asked or key in _ASKED), asked, False


def _continue(project: Path, bead: str) -> None:
    """Prompt the continue when the end still earns one, all of it read again now: the status the
    listener was told is the change's, and the task may have moved on before this worker ran."""
    now = supervisor.statuses(project).get(bead)
    if not _quiet(now):
        return
    try:
        issue, _ = press.task(project, bead)
    except press.Refused:
        return
    if issue.get("status") not in sweep.LIVE:
        return
    ended = next((e["id"] for e in reversed(supervisor.activity(project, bead)) if e.get("kind") == "turn"), None)
    if ended is None:
        return
    run = runs.read(issue)
    known = pulls.now(project)
    if known is None or _pull(issue, run, known):
        return  # gh gave no answer, or the task has its pull request: send nothing
    # The tracker is read once more now that gh answered, before the lock is taken: a task closed
    # while the pull requests were asked sends nothing. One closed in the instant between this read
    # and the send may still get one continue; that is accepted, so the lock covers memory alone.
    try:
        still = press.beads(project).get(bead) or {}
    except press.Refused as refused:
        print(f"av: {bead}: no continue was sent: {refused}.", flush=True)
        return
    if still.get("status") not in sweep.LIVE:
        return
    # What an earlier process kept: a restart continues the run of continues where it stopped, and a
    # question it left open is asked once, at the end this judgement reaches - not spent yet.
    key = (str(project), bead)
    asked, sent_before = _kept_state(project, bead, still)
    # The agent itself is last: a turn that took up, or a text still queued for it, is the user's.
    agent = supervisor.holding(run.session) if run is not None and run.session else None
    if agent is None or agent.turn or not agent.texts.empty():
        return
    sends, spent, count = _judged(project, bead, key, ended, now, run, asked, sent_before)
    # A kept question the judgement spent goes now, outside the lock with the other kept writes:
    # the lock covers memory alone, so a bd write stall blocks neither `reset` nor another
    # bead's telling.
    if not _after_the_judgement(project, bead, sends, spent, count):
        return
    deliver.submit_request(paths.task_subject(project, bead), "chat", AUTO_CONTINUE_TEXT)


def _judged(project: Path, bead: str, key: tuple[str, str], ended: str, now: dict | None,
            run: runs.Run | None, asked: bool, sent_before: int) -> tuple[bool, bool, int]:
    """(whether the end is continued, whether its judgement spent a kept question, the continues
    sent in a row it is). Everything that waited is asked; under the lock the end is sent only
    while it is still the task's last end and the status still the idle one judged, the agent's
    queue still empty: a Reply, a newer turn or a question that came meanwhile stops it, as do
    an end continued already, the cap reached, and a question-end before it when this end's turn
    is the update's. An end the cap alone stopped is labelled once in the agent's feed, outside
    the lock, with the count and the agent's last message."""
    with _LOCK:
        log = supervisor.activity(project, bead)
        agent = supervisor.holding(run.session) if run is not None and run.session else None
        count = max(_COUNT.get(key, 0), sent_before)
        sends, spent, capped = _sends(project, bead, key, ended, now, log, agent, asked, count)
        if sends:
            _ENDED[key] = ended
            _COUNT[key] = count + 1
            _RESET.discard(key)
        # Said once per end, outside the lock: the note is the agent's, not this judgement's memory.
        note = capped and (key, ended) not in _EXHAUSTED
        if note:
            _EXHAUSTED.add((key, ended))
        message = next((e.get("text", "") for e in reversed(log) if e.get("kind") == "agent" and e.get("text")), "")
    if note and agent is not None:
        agent.annotate("turn", exhausted(count, message))
    return sends, spent, count
