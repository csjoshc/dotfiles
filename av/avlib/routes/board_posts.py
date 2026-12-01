"""What a board page's shell posts.

Each POST takes the page's stored row and the post's body and answers a JSON object; `POSTS`, which
the shell handler's table of POSTs holds, names them by route: a step (`_step`), what the panel shows before a Start or
a Cancel (`_plan`) and before a New task (`_create_plan`), the pull request before a merge with its
passkey step (`_pull`), the merge (`_merge`), the registration of a passkey (`_register`), a Reply
(`_reply`), View changes (`_changes`) and New task (`_create`). A board is told by the page's subject
(`_board_project`), never by anything the page says, and each POST raises ValueError for a page that
is no board. act does the work and checks the bead and the task's state, a merge's passkey step and a
registration included.

A step and a Reply hand act `refresher.changed`, the board's refresh after an agent's
change (board/refresher.py).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import act, board, core, subjects
from avlib.board import refresher
from avlib.routes import board_repos


def _board_project(row: str, body: dict[str, Any]) -> Path | None:
    """The project a post on a board page acts on. On the one board the post's body names it
    (`board_repos.project`); on a repo's own board page it is the file `av board` writes there, told
    by the page's subject, never by anything the page says."""
    if board_repos.is_board(row):
        return board_repos.project(body)
    subject = subjects.read(row)
    return board.project_of(Path(subject.path)) if isinstance(subject, subjects.File) else None


def _is_board(row: str) -> bool:
    return _board_project(row, {}) is not None


def _step(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act run the step a board's shell posted, in that board's project, and answer what came of it:
    a task's action or a fix. Raises ValueError when the page is no board, and when act refuses the verb,
    the bead or the task's state. The verb, the bead, for a Start the harness and the folder shown, and for
    an Allow or a Deny the request the card showed, are read: nothing else a post holds reaches act. A
    Cancel is posted by the panel's Confirm alone."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page runs a step")
    answer = act.step(project, body.get("verb"), body.get("bead"), body.get("harness"), body.get("folder"), refresher.changed,
                      body.get("request"))
    return {"done": answer.done, "said": answer.said}


def _plan(row: str, body: dict[str, Any], read: Callable[[Path, Any], dict]) -> dict[str, Any]:
    """What a board's panel shows before a Start or a Cancel, read by act for the posted bead: nothing runs.
    Raises ValueError when the page is no board, and when act refuses the bead or the task's state."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page starts or cancels a task")
    return read(project, body.get("bead"))


def _merging(row: str, body: dict[str, Any]) -> Path:
    """The project of the board whose shell asks about a merge. Raises ValueError for any other page."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page merges a pull request")
    return project


def _pull(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """What a board's panel shows before a merge, read by act for the posted bead (act.merge_plan): only
    the bead is read from the post. Raises ValueError when the page is no board, and when act refuses."""
    return act.merge_plan(_merging(row, body), body.get("bead"))


def _merge(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act merge the pull request a board's panel showed, for its Confirm, and answer what came of
    it. Only the bead, the number and the passkey challenge are read from the post; act reads everything
    else again, and waits for the passkey window's answer. Raises ValueError when the page is no board,
    and when act refuses the bead or the number."""
    answer = act.merge(_merging(row, body), body.get("bead"), body.get("number"), body.get("ticket"))
    return {"done": answer.done, "said": answer.said}


def _register(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act register the passkey the window made for the posted registration challenge
    (act.register_passkey): what a board panel's Register a passkey waits on. Raises ValueError when the
    page is no board."""
    _merging(row, body)
    answer = act.register_passkey(body.get("ticket"))
    return {"done": answer.done, "said": answer.said}


def _reply(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act file the text of a board panel's Reply section on the posted bead's task, for its agent: the one
    post that carries page text to an agent besides a request. Only the bead and the text are read; act checks
    the bead and the task's state, and the kinds registry the text. Raises ValueError when the page is no board,
    and when act refuses."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page replies to a task's agent")
    return act.reply(project, body.get("bead"), body.get("text"), refresher.changed)


def _changes(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act write the posted bead's changes as a diff page bound to its agent, and answer its address.
    Raises ValueError when the page is no board, and when act refuses the bead or the task's state."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page shows a task's changes")
    return act.view_changes(project, body.get("bead"))


def _creating(row: str, body: dict[str, Any]) -> Path:
    """The project of the board whose shell creates a task. Raises ValueError for any other page."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page creates a task")
    return project


def _create(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act create a task from what a board panel's New task section posted: the one post besides a Reply that
    carries page text to a call. Only the title, the details, the harness and the parent (the epic of the lane it
    was added in) are read; act checks each against its rules and hands them to bd as option values. Raises
    ValueError when the page is no board, and when act refuses."""
    return act.create(_creating(row, body), body.get("title"), body.get("details"), body.get("harness"), body.get("parent"))


def _create_plan(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """What a board's panel shows before a New task: the harnesses and the caps, read by act. Nothing runs."""
    _creating(row, body)
    return act.create_plan()


# What a board page's shell posts, by route: each reads the page's row and the post's body and answers a
# JSON object. The shell listener's table of POSTs holds these, beside the posts of any page.
POSTS: dict[str, Callable[[str, dict[str, Any]], dict[str, Any]]] = {
    "/act": _step,
    "/cancel-plan": lambda row, body: _plan(row, body, act.cancel_plan),
    "/create": _create,
    "/create-plan": _create_plan,
    "/diff": _changes,
    "/merge": _merge,
    "/pull": _pull,
    "/register": _register,
    "/reply": _reply,
    "/start-plan": lambda row, body: _plan(row, body, act.start_plan),
}
