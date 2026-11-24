"""What a board page's shell posts, and the refresh of a board after an agent's change.

Each POST takes the page's stored row and the post's body and answers a JSON object; `POSTS`, which
the shell handler's table of POSTs holds, names them by route: a step (`_step`), what the panel shows before a Start or
a Cancel (`_plan`) and before a New task (`_create_plan`), the pull request before a merge with its
passkey step (`_pull`), the merge (`_merge`), the registration of a passkey (`_register`), a Reply
(`_reply`), View changes (`_changes`) and New task (`_create`). A board is told by the page's subject
(`_board_project`), never by anything the page says, and each POST raises ValueError for a page that
is no board. act does the work and checks the bead and the task's state, a merge's passkey step and a
registration included.

`board_changed` is what an agent's status change calls (acp's on_change): it is handed to act with a
step, a Reply and a reattach. Code outside this module reads it as `board_posts.board_changed`, since
a test replaces it here. `_refresh_board` is the server's one look at a board: its rounds look
through it too, and what a look read is kept (`_SEEN`), so `attended_boards` names the boards a look
of this server's found attended.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import act, board, subjects
from avlib.routes import board_repos

# Projects whose board an agent's change is refreshing, and those changed again meanwhile.
_REFRESHING: set[Path] = set()
_AGAIN: set[Path] = set()
_REFRESH = threading.Lock()


def board_changed(project: Path) -> None:
    """An agent's status in `project` changed (acp's on_change): refresh its board at once, on a thread of
    its own, so the agent's messages are read meanwhile. Changes during a refresh make one more, not one
    each. A board whose watcher runs is left to it: the watcher asks for statuses every two seconds."""
    with _REFRESH:
        if project in _REFRESHING:
            _AGAIN.add(project)
            return
        _REFRESHING.add(project)
    threading.Thread(target=_refreshes, args=(project,), daemon=True).start()


def _refreshes(project: Path) -> None:
    while True:
        _refresh_board(project)
        with _REFRESH:
            if project not in _AGAIN:
                _REFRESHING.discard(project)
                return
            _AGAIN.discard(project)


def _refresh_board(project: Path) -> bool:
    """The server's one look at a board: a refresh as `av board` does — bd, the sweep's safe fixes,
    the pages — unless the board's own watcher runs, which asks for statuses every two seconds. What
    the look read is told to the LOOKED listeners. Whether it was refreshed; one that cannot be is
    said in the log."""
    try:
        if board.watch_running(project):
            return False
        if board.refresh(project, seen=lambda data: act.settle(project, data, board_changed)) is None:
            raise OSError("bd gave no answer")
        return True
    except Exception as e:  # whatever it is, the next change or round refreshes it again
        print(f"av: the board of {project} was not refreshed: {e!r}", flush=True)
        return False


# What the server's last look at each board read, kept by `looked`: whether a board is attended is
# said of the last one, and a board it has not refreshed yet is not attended.
_SEEN: dict[Path, dict] = {}


def looked(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """A `LOOKED` listener: keep what the server's look at `project`'s board read."""
    _SEEN[project] = data


def attended_boards() -> list[Path]:
    """The boards among av's pages a look of this server's found attended. What a look read of a
    board no longer registered is dropped: no round looks at it again, so nothing keeps it."""
    registered = board.registered()
    # The keys are walked on a copy: a look on another thread can add a board's first entry meanwhile.
    for project in [project for project in list(_SEEN) if project not in registered]:
        del _SEEN[project]
    return [project for project in registered if project in _SEEN and board.attended(_SEEN[project])]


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
        raise ValueError("only a board page runs a step")
    answer = act.step(project, body.get("verb"), body.get("bead"), body.get("harness"), body.get("folder"), board_changed,
                      body.get("request"))
    return {"done": answer.done, "said": answer.said}


def _plan(row: str, body: dict[str, Any], read: Callable[[Path, Any], dict]) -> dict[str, Any]:
    """What a board's panel shows before a Start or a Cancel, read by act for the posted bead: nothing runs.
    Raises ValueError when the page is no board, and when act refuses the bead or the task's state."""
    project = _board_project(row, body)
    if project is None:
        raise ValueError("only a board page starts or cancels a task")
    return read(project, body.get("bead"))


def _merging(row: str, body: dict[str, Any]) -> Path:
    """The project of the board whose shell asks about a merge. Raises ValueError for any other page."""
    project = _board_project(row, body)
    if project is None:
        raise ValueError("only a board page merges a pull request")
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
        raise ValueError("only a board page replies to a task's agent")
    return act.reply(project, body.get("bead"), body.get("text"), board_changed)


def _changes(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act write the posted bead's changes as a diff page bound to its agent, and answer its address.
    Raises ValueError when the page is no board, and when act refuses the bead or the task's state."""
    project = _board_project(row, body)
    if project is None:
        raise ValueError("only a board page shows a task's changes")
    return act.view_changes(project, body.get("bead"))


def _creating(row: str, body: dict[str, Any]) -> Path:
    """The project of the board whose shell creates a task. Raises ValueError for any other page."""
    project = _board_project(row, body)
    if project is None:
        raise ValueError("only a board page creates a task")
    return project


def _create(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act create a task from what a board panel's New task section posted: the one post besides a Reply that
    carries page text to a call. Only the title, the details and the harness are read; act checks each against
    its rules and hands them to bd as option values. Raises ValueError when the page is no board, and when act
    refuses."""
    return act.create(_creating(row, body), body.get("title"), body.get("details"), body.get("harness"))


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
