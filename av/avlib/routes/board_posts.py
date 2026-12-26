"""What a board page's shell posts.

Each POST takes the page's stored row and the post's body and answers a JSON object; `POSTS`, which
the shell handler's table of POSTs holds, names them by route: a step (`_step`), what the panel shows before a Start or
a Cancel (`_plan`) and before a New task (`_create_plan`), the pull request before a merge with its
passkey step (`_pull`), the merge (`_merge`), the registration of a passkey (`_register`), a Reply
(`_reply`), View changes (`_changes`), New task (`_create`) and a task write (`_task`, the drawer's
edit, dependency and bulk forms over avlib.tasks). Only the one board's page accepts them; a post on a
repo's own board page is refused, not answered for that repo. Each post names its repo by the key the one board shows,
and act checks the bead, the task's state and any passkey requirements.

A step and a Reply hand act `refresher.changed`, the board's refresh after an agent's
change (act/refresher.py).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import core, tasks
from avlib.act import refresher
from avlib.act.cancelling import cancel_plan
from avlib.act.landing import confirm_handoff, create_plan, merge, merge_plan, prepare_handoff, register_passkey, step
from avlib.act.lifecycle import start_plan
from avlib.act.messages import create, reply, view_changes
from avlib.act.press import enrolled, named, task
from avlib.routes import board_repos


def _board_project(row: str, body: dict[str, Any]) -> Path | None:
    """The project a post acts on: the registered repo its body names, or None for a page that is not the
    one board and for a post that names none."""
    return board_repos.project(body) if board_repos.is_board(row) else None


def _step(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act run the step a board's shell posted, in that board's project, and answer what came of it:
    a task's action or a fix. Raises ValueError when the page is no board, and when act refuses the verb,
    the bead or the task's state. The verb, the bead, for a Start the harness and the folder shown, and for
    an Allow or a Deny the request the card showed, are read: nothing else a post holds reaches act. For an
    override_blocker the pid the refusal named and its confirm are read, as act checks both. A
    Cancel is posted by the panel's Confirm alone."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page runs a step")
    if body.get("verb") in ("start", "trust_start"):
        enrolled()
    answer = step(project, body.get("verb"), body.get("bead"), body.get("harness"), body.get("folder"), refresher.changed,
                      body.get("request"), body.get("pid"), body.get("confirm"))
    return {"done": answer.done, "said": answer.said}


def _hand_off_prepare(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Ready a Copy attach command for the panel's clipboard, without landing the hand-off: the
    command and its token, which the confirm names once the write has reached the clipboard."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page prepares a hand-off")
    return prepare_handoff(project, body.get("bead"))


def _hand_off_confirm(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Land a prepared hand-off whose command reached the clipboard: record it and let the agent go."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page confirms a hand-off")
    return confirm_handoff(project, body.get("bead"), body.get("token"))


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
    """What a board's panel shows before a merge, read by act for the posted bead (landing.merge_plan): only
    the bead is read from the post. Raises ValueError when the page is no board, and when act refuses."""
    return merge_plan(_merging(row, body), body.get("bead"))


def _merge(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act merge the pull request a board's panel showed, for its Confirm, and answer what came of
    it. Only the bead, the number and the passkey challenge are read from the post; act reads everything
    else again, and waits for the passkey window's answer. Raises ValueError when the page is no board,
    and when act refuses the bead or the number."""
    answer = merge(_merging(row, body), body.get("bead"), body.get("number"), body.get("ticket"))
    return {"done": answer.done, "said": answer.said}


def _register(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act register the passkey the window made for the posted registration challenge
    (landing.register_passkey): what a board panel's Register a passkey waits on. Raises ValueError when the
    page is no board."""
    _merging(row, body)
    answer = register_passkey(body.get("ticket"))
    return {"done": answer.done, "said": answer.said}


def _reply(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act file the text of a board panel's Reply section on the posted bead's task, for its agent: the one
    post that carries page text to an agent besides a request. Only the bead and the text are read; act checks
    the bead and the task's state, and the kinds registry the text. Raises ValueError when the page is no board,
    and when act refuses."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page replies to a task's agent")
    return reply(project, body.get("bead"), body.get("text"), refresher.changed)


def _changes(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have act write the posted bead's changes as a diff page bound to its agent, and answer its address.
    Raises ValueError when the page is no board, and when act refuses the bead or the task's state."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page shows a task's changes")
    return view_changes(project, body.get("bead"))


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
    return create(_creating(row, body), body.get("title"), body.get("details"), body.get("harness"), body.get("parent"))


def _create_plan(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """What a board's panel shows before a New task: the harnesses and the caps, read by act. Nothing runs."""
    _creating(row, body)
    return create_plan()


def _task(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """Have the write service change a board task's fields or dependencies, or run a bulk request,
    and answer its own object (`{ok, verb, bead, said}`, or `{ok, items}` for a bulk one). Only the
    bead, the verb, the fields of an edit, the other bead of a dependency and a bulk request's items
    are read; the service checks each against its rules and bd answers the rest. The board is
    refreshed after a call, as a press's is, so the open page shows what changed. Raises ValueError
    when the page is no board, and the service's refusal for what av can check before a call."""
    project = _board_project(row, body)
    if project is None:
        raise core.Refused("only a board page writes a task")
    verb = body.get("verb")
    if verb in ("edit", "dep_add", "dep_remove"):
        # A bead the tracker does not hold is refused before bd is asked to write it.
        bead = named(body.get("bead"))
        task(project, bead)
    if verb == "edit":
        answer = tasks.edit(project, bead, **{name: body[name] for name in tasks.FIELDS if name in body})
    elif verb in ("dep_add", "dep_remove"):
        answer = tasks.dep(project, bead, body.get("other"), verb == "dep_add")
    elif verb == "bulk":
        items = body.get("items")
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise core.Refused("a bulk request is a list of items, each an object naming a verb")
        answer = tasks.apply(project, items)
    else:
        raise core.Refused("a task write is edit, dep_add, dep_remove or bulk")
    refresher.refresh(project, seen=True)
    # One write's refusal is the route's: the same sentence, as a refusal rather than a done answer.
    # A bulk request keeps its per-item answers, since the ones that ran did.
    if verb != "bulk" and not answer["ok"]:
        raise core.Refused(answer["said"])
    return answer


# What the one board's shell posts, by route: each reads the page's row and the post's body and answers a
# JSON object. The shell listener's table of POSTs holds these, beside the posts of any page.
POSTS: dict[str, Callable[[str, dict[str, Any]], dict[str, Any]]] = {
    "/act": _step,
    "/hand-off-prepare": _hand_off_prepare,
    "/hand-off-confirm": _hand_off_confirm,
    "/task": _task,
    "/cancel-plan": lambda row, body: _plan(row, body, cancel_plan),
    "/create": _create,
    "/create-plan": _create_plan,
    "/diff": _changes,
    "/merge": _merge,
    "/pull": _pull,
    "/register": _register,
    "/reply": _reply,
    "/start-plan": lambda row, body: _plan(row, body, start_plan),
}
