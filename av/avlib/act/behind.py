"""The tasks a merge leaves behind their base: the listener of a task's end (`ended`), put in its list
(hooks.py) by act/__init__.py. What a task marked behind is told when its agent is continued is
lifecycle.py's (`owed`, `after`), which reads the same text (`runs.UPDATE_TEXT`) this module tells a
running task with now.

A merge made from the board moves the branch its pull request merged into, so each other live task of the
project with a run cut from that branch is behind it (`_left`). One whose agent runs (this server holds it,
or its conversation was handed to a terminal) is sent `runs.UPDATE_TEXT` as a Reply is sent: one chat request on
the task's subject. One with no agent (Stopped, Failed, In review with none) gets the mark `runs.BEHIND`, the
pull request's number, and no message: its Stopped chip says so, and lifecycle.py sends the text with
whatever it next continues the task with, then takes the mark off. A task a drive holds (av_driver) is left
to it whether or not a plan stands above it, and a plan's tickets are left to their drive, whose epic is
told. The merged task, a closed one and a reviewer's agent are told nothing, and another project's tasks
are never read.

Nobody watches these messages go out, so nothing a task or a bead holds is part of one. The text is a
constant but for the pull request's number and its base branch, and both are gh's own answer about that pull
request, asked now (`pulls.one`) and used only when gh says it merged and its base is a plain branch name.
What a bead holds, its ref, its run or its mark, only says which pull request gh is asked about, and is
compared with the answer.

A task is sent the text of one pull request once. Before anything is filed or marked the task's thread is
read for that text, and the thread is on disk: a merge's end told twice files nothing more, in this server's
life or the next one's. A text that went out with a Resume leaves no such record once its mark is off, so an
end told again after that Resume would tell or mark the task again; no code tells an end twice. A task behind
two merges is sent one message for each while it runs; while it has no agent it carries the last one's number
alone, and is told of that one. Telling is best effort: a send or a mark that fails is a sentence in the
merge's answer, and stops no other task's.

Of the act modules it imports press alone.
"""

from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from avlib import deliver, pulls, runs, sweep, threads
from avlib.act import press
from avlib.board import inputs, paths, plans, state

# The update's first words, before its number is filled in: a turn begun by them was begun by a merge's
# telling, which is how autocontinue knows it.
_UPDATE_HEAD = runs.UPDATE_TEXT.split("{number}")[0]
# One task is read and told at a time: two tellings of one merge's end cannot both find it untold.
_LOCK = threading.Lock()


def _moved(project: Path, number: int) -> dict | None:
    """The pull request `number` as gh shows it now (pulls.one), when it merged into a branch with a plain
    name; None when gh gives no answer or another one."""
    pull = pulls.one(project, number)
    return pull if pull and pull["state"] == "merged" and runs.is_plain_branch(pull["base"]) else None


def is_update(text: str) -> bool:
    """Whether `text` is a merge's update, as a turn's prompt holds it: the request `_tell` files renders
    its text after `comment:` (kinds.render), or the text is the update itself."""
    return f"comment: {_UPDATE_HEAD}" in text or text.startswith(_UPDATE_HEAD)


@dataclass(frozen=True)
class _Left:
    """One task a merge left behind: its bead and row, and whether an agent runs it."""
    bead: str
    task: dict
    running: bool


@dataclass(frozen=True)
class _Report:
    """One merge's update: the pull request's number, and the text that tells it."""
    number: str
    text: str


def _left(data: dict, merged: str, base: str) -> list[_Left]:
    """The tasks a merge into `base` left behind: each live task of the board's `data` with a run cut from
    `base`, but the merged one, a task a drive holds, and a plan's tickets, which their drive moves. An agent
    runs a task this server holds one for, unless it failed, and one whose conversation was handed to a terminal."""
    by_id = {task["id"]: task for task in data["issues"]}
    left = []
    for task in data["issues"]:
        bead, run = task["id"], runs.read(task)
        if bead == merged or task.get("status") not in sweep.LIVE or run is None or run.base != base:
            continue
        if runs.marks(task).get(runs.DRIVER) == runs.TODO_DRIVE:
            continue  # a task a /todo drive holds is the drive's to move, whether or not a plan is above it
        epic = by_id.get(data["parents"].get(bead, ""))
        if epic and plans.plan_of(epic, data):
            continue  # a plan's ticket: its drive's epic is told
        agent = data["agents"].get(bead)
        left.append(_Left(bead, task, state.handed(task) or bool(agent and agent.get("status") != "failed")))
    return left


def _tell(project: Path, left: _Left, report: _Report) -> str:
    """Send a running task `report`'s text on its subject, or mark one with no agent its number: "told" or
    "marked", and "" when its thread holds the text already or it carries that mark. Raises when it could do neither."""
    subject = paths.task_subject(project, left.bead)
    with _LOCK:
        if any(request.text == report.text for request in threads.Thread(subject).requests.values()):
            return ""  # told of this pull request already, by an earlier telling of this end
        if left.running:
            deliver.submit_request(subject, "chat", report.text)
            return "told"
        if runs.marks(left.task).get(runs.BEHIND) == report.number:
            return ""
        if refused := runs.mark(project, left.bead, runs.BEHIND, report.number):
            raise OSError(refused.said)
        return "marked"


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """A merge ended the task `issue`: tell or mark each task it left behind, and answer the sentences that
    join the merge's answer: how many were told and marked, and each one that could not be. A Cancel moves
    no branch, and follows nothing here."""
    if how != "merge":
        return []
    merged = issue["id"]
    untold = "No task was told to update its branch"
    # Most merges leave no other started task: the tracker's export says so, and nothing more is read.
    try:
        rows = press.beads(project).values()
    except press.Refused:
        return [f"{untold}: the project's tracker could not be read."]
    if not any(row["id"] != merged and row.get("status") in sweep.LIVE and runs.read(row) for row in rows):
        return []
    got = inputs.collect(project)
    if got is None:
        return [f"{untold}: the project's tracker could not be read."]
    found = got[1]["pulls"].get(merged)
    pull = _moved(project, found["number"]) if found else None
    if pull is None:
        return [f"{untold}: gh did not show the pull request of {merged} merged into a branch with a plain name."]
    number, text = str(pull["number"]), runs.UPDATE_TEXT.format(number=pull["number"], base=pull["base"])
    did: Counter[str] = Counter()
    failed: list[str] = []
    for left in _left(got[1], merged, pull["base"]):
        try:
            did[_tell(project, left, _Report(number, text))] += 1
        except Exception as e:  # whatever one task's send or mark raises is its sentence, never the next task's
            why = str(e)[: press.SAID_CAP]
            failed.append(f"{left.bead} {'was not told' if left.running else 'does not show Behind main'}: {why}.")
    told, marked = did["told"], did["marked"]
    if not (told or marked):
        return failed
    tasks = "1 running task to update its branch" if told == 1 else f"{told} running tasks to update their branch"
    shows = "1 stopped task shows" if marked == 1 else f"{marked} stopped tasks show"
    return [f"Told {tasks}; {shows} Behind main.", *failed]
