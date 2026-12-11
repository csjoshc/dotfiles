"""A /todo plan on the board: the epic whose spec is the plan's DAG (board.plan_of), and the tickets under it.

A plan has one Start, its epic's, which runs the plan's drive: one agent, in the feature worktree and on the
feature branch the DAG's header names, told to drive the plan (`brief`). Both names come from a file any local
process can write, and the agent works there with nobody watching, so `named` reads them again at each press
and refuses a DAG that names no `Feature-Worktree` or `Feature-Branch`, a worktree that is not a folder of its
own directly under the project's `.worktrees` (runs.misplaced: one that is, or is reached through, a symbolic
link is another folder), a branch that is no plain branch name (`other_ref`: git reads `heads/main` or
`origin/main` as another ref), and origin's default branch, in whatever case its letters are written (a file
system that ignores it holds `Main` as main). The DAG is a file of the project's own plan directory, at the
path its epic names, or nothing is started (`_dag`). `branch` is the same rule asked by a clean-up: the one
branch the end of a plan may delete, here and on origin.

A Cancel closes a plan's live tickets with its epic (`cancelling`), and a Reopen opens them again (`reopened`,
a listener hooks.py tells, put in its list by act/__init__.py, as `ended` is). The tickets are closed before the
epic and never after it, so `ended` has nothing to do: bd closes no parent over a live child.

Only the DAG's two header lines are read, in todo.py's format and not with its code: av imports no skill. Of
the act modules it imports press alone.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from avlib import runs, sweep, tracker
from avlib.act import press
from avlib.board import inputs, plans, state

# The header lines of a DAG that say where its drive works, as todo.py writes them: each once, at the start of
# a line of its own.
_KEYS = ("Feature-Worktree", "Feature-Branch")
_LINE = re.compile(rf"({'|'.join(_KEYS)}):[ \t]+(\S.*?)[ \t]*")
# A branch name as todo.py takes one for a plan: words of letters, digits, dots, dashes and underscores,
# joined by slashes. `_is_branch` refuses the few of those git does.
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*")
# The first parts git spells a ref's full name with. Where a name is not given in full git reads a branch that
# starts with one as another ref (`heads/main` as main), so no plan's branch does.
_REF_PARTS = ("refs", "heads", "remotes", "tags")
# What the drive's agent is pointed at: the skill it follows, and the helper its first command runs.
_SKILL = "~/dotfiles/skills/todo/SKILL.md"
_HELPER = "~/dotfiles/skills/todo/scripts/todo.py"


@dataclass(frozen=True)
class Plan:
    """Where a plan's drive works, as its DAG names it now."""

    worktree: Path  # its Feature-Worktree: a folder directly under the project's .worktrees
    branch: str  # its Feature-Branch: a branch name, and not origin's default branch


def _dag(project: Path, issue: dict) -> Path | runs.Refusal | None:
    """The DAG file of the plan `issue` is the epic of; None for a bead that names no plan (board.plans.plan_path);
    or why the plan it names is not taken. A plan is a markdown file of the project's own plan directory, at the
    path its epic names: a path with `..` in it or a symbolic link on it comes to some other file, and one no
    file is at to none. An epic that names a plan is started as one or not at all, so each of those is refused
    and none is read as a task."""
    parts = plans.plan_path(issue)
    if not parts:
        return None
    if ".." in parts:
        return runs.Refusal(f"the plan it names, {issue['spec_id']}, has `..` in its path.")
    root = project.resolve()
    dag = root.joinpath(*parts)
    if any(root.joinpath(*parts[:n]).is_symlink() for n in range(1, len(parts) + 1)):
        return runs.Refusal(f"the plan it names, {dag}, is, or is reached through, a symbolic link.")
    if issue["spec_id"] not in inputs.spec_files(project, [issue]):
        return runs.Refusal(f"the plan it names, {dag}, is {'no markdown file' if dag.exists() else 'not there'}.")
    return dag


def _header(dag: Path) -> dict[str, str] | str:
    """What the DAG's header lines name (`_KEYS`), quotes around a value taken off, or why they cannot be told:
    the file cannot be read, or it names one of them twice. A line inside a code fence is an example."""
    try:
        text = dag.read_text()
    except (OSError, UnicodeDecodeError) as e:
        return f"its DAG {dag} could not be read ({e})"
    found: dict[str, str] = {}
    fenced = False
    for line in text.splitlines():
        if line.startswith("```"):
            fenced = not fenced
        named = None if fenced else _LINE.fullmatch(line)
        if named and named[1] in found:
            return f"its DAG {dag} names {named[1]} more than once"
        if named:
            value = named[2]
            found[named[1]] = value[1:-1] if len(value) > 1 and value[0] == value[-1] and value[0] in "\"'" else value
    return found


def _is_branch(name: str) -> bool:
    """Whether `name` is, whole, a branch name a plan may have (`_BRANCH`), one git takes too."""
    if not _BRANCH.fullmatch(name) or ".." in name:
        return False
    return not any(part.endswith((".", ".lock")) for part in name.split("/"))


def other_ref(project: Path, name: str) -> str:
    """What is wrong with the branch name `name` when git could read it as another ref, to be said after it; ""
    for a plain one. Its first part is one a ref's full name is spelled with (`_REF_PARTS`), or the name of a
    remote of the project's, as in `origin/main`; remotes that cannot be listed leave that unknown. The case of
    a letter does not tell two names apart: a file system may hold refs that way."""
    first = name.split("/")[0]
    if first.lower() in _REF_PARTS:
        return f"is not a plain branch name: its first part, {first}, is one git spells a ref's full name with"
    status, said = press.ask(project, ["git", "remote"])
    if status:
        return f"could not be told from a remote's branch: git did not list the project's remotes ({said})"
    if first.lower() in said.lower().split():
        return f"is not a plain branch name: its first part, {first}, is the name of a remote"
    return ""


def _default(project: Path) -> str:
    """origin's default branch, as origin/HEAD names it, else main: what runs.py cuts a worktree from."""
    status, said = press.ask(project, ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    return said.removeprefix("origin/") if status == 0 and said.startswith("origin/") else "main"


def named(project: Path, issue: dict) -> Plan | runs.Refusal | None:
    """Where the drive of the plan `issue` is the epic of works, read from its DAG now; None for a task that
    names no plan; or why the board starts nothing there and deletes nothing of it: the plan it names is not a
    file of the project's plan directory (`_dag`), or the DAG names no `Feature-Worktree` or `Feature-Branch`, a
    worktree that is not a folder of its own directly under the project's `.worktrees` (runs.misplaced), a
    branch that is no plain branch name (`_is_branch`, `other_ref`), or origin's default branch. As in
    `other_ref`, the case of a letter does not tell that branch from another: where the file system ignores
    it, git reads `Main` as main."""
    dag = _dag(project, issue)
    if not isinstance(dag, Path):
        return dag
    header = _header(dag)
    if isinstance(header, str):
        return runs.Refusal(f"{header}.")
    if missing := [key for key in _KEYS if key not in header]:
        return runs.Refusal(f"its DAG {dag} names no {' and no '.join(missing)}.")
    worktree, branch = Path(header["Feature-Worktree"]), header["Feature-Branch"]
    if why := runs.misplaced(project, worktree):
        return runs.Refusal(f"the Feature-Worktree its DAG names, {worktree}, {why}.")
    if not _is_branch(branch):
        return runs.Refusal(f"the Feature-Branch its DAG names, {branch!r}, is not a branch name.")
    if why := other_ref(project, branch):
        return runs.Refusal(f"the Feature-Branch its DAG names, {branch}, {why}.")
    default = _default(project)
    if branch.casefold() == default.casefold():
        which = "" if branch == default else f", {default}, in another case"
        return runs.Refusal(f"the Feature-Branch its DAG names, {branch}, is origin's default branch{which}.")
    return Plan(worktree, branch)


def branch(project: Path, issue: dict) -> str | None:
    """The branch a clean-up of the task `issue` may delete beside the task's own, here and on origin: for a
    plan's epic, the Feature-Branch its DAG names now, read again from the file. None for any other task, and
    for a plan whose DAG `named` refuses: no branch is vouched for then, and never origin's default branch."""
    plan = named(project, issue)
    return plan.branch if isinstance(plan, Plan) else None


def brief(project: Path, issue: dict, run: runs.Run) -> str | None:
    """What the agent of a plan's epic is told, None for any other task: drive the plan through PR with the todo
    skill, the command to start with, the worktree and branch its run names, how the pull request reaches the
    board, and that the merge is the user's."""
    dag = _dag(project, issue)
    if not isinstance(dag, Path):
        return None
    helper = f"python3 {_HELPER}"
    return "\n".join([
        f"Drive the plan {dag} through PR with the todo skill: read {_SKILL} and follow it.",
        f"Start with: {helper} status {shlex.quote(str(dag))}",
        f"The plan's feature worktree is {run.worktree}, on the branch {run.branch}; both exist.",
        f"Once the pull request is open, record it: {helper} link {shlex.quote(str(dag))} <number>",
        "Never merge the pull request: the user merges it from the av task board.",
        "",
    ])


def live_tickets(project: Path, issue: dict, data: dict) -> list[dict] | None:
    """The live tickets under the task `issue` when it is a plan's epic, in the order its Cancel closes them: a
    ticket before those that wait on it. None for a task of no plan."""
    if not isinstance(_dag(project, issue), Path):
        return None
    under = [i for i in data["issues"] if data["parents"].get(i["id"]) == issue["id"] and i.get("status") in sweep.LIVE]
    return sorted(under, key=lambda i: (data["layers"].get(i["id"], 0), i["id"]))


def cancelling(project: Path, issue: dict, data: dict) -> list[str]:
    """A Cancel is about to close the task `issue`. When it is a plan's epic, each live ticket under it is closed
    with the cancel reason first, one bd call each (`live_tickets`): bd closes no parent over a live child, and
    no task over what blocks it. A close bd refuses is a sentence, and the rest go on."""
    under = live_tickets(project, issue, data)
    if under is None:
        return []
    refused = []
    for child in under:
        status, out = press.ask(project, ["bd", "close", child["id"], "--reason", state.CANCEL_REASON])
        if status:
            refused.append(f"{child['id']} was not cancelled: {out.rstrip('.')}.")
    closed = len(under) - len(refused)
    return [*([f"Live tickets of the plan that were cancelled: {closed}."] if closed else []), *refused]


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """A Cancel or a merge ended the task. Nothing follows from it here: a plan's tickets were closed before its
    epic (`cancelling`), and a merged plan's were closed by the drive as each landed."""
    return []


def reopened(project: Path, issue: dict) -> list[str]:
    """A Reopen opened the task again. When it is a plan's epic, the tickets under it that are closed with the
    cancel reason, as its Cancel closed them, are opened again too, one bd call each. A reopen bd refuses is a
    sentence, and the rest go on."""
    if not isinstance(_dag(project, issue), Path):
        return []
    data = state.shape(tracker.export(project) or "", "[]")
    under = [
        i["id"] for i in data["issues"]
        if data["parents"].get(i["id"]) == issue["id"] and i.get("status") not in sweep.LIVE and i.get("close_reason") == state.CANCEL_REASON
    ]
    refused = []
    for child in sorted(under):
        status, out = press.ask(project, ["bd", "reopen", child])
        if status:
            refused.append(f"{child} was not reopened: {out.rstrip('.')}.")
    opened = len(under) - len(refused)
    return [*([f"Tickets of the plan that were opened again: {opened}."] if opened else []), *refused]
