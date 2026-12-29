"""A task's run: the record of it in its bead's metadata, and the one worktree it works in.

The one place either is written. A task the board starts gets a worktree of its own,
`<project>/.worktrees/<bead>`, on a new branch `task/<bead>` cut from what origin's default branch
holds, and the bead keeps where that is (`RUN_KEYS`), so the board can read a run back from the
tracker alone. Both names come from the bead id the tracker holds, never from a title. A /todo plan's
run works where its plan says instead (`make_at`): a worktree directly under the same directory, on a
branch that is not origin's default one. No worktree is made, brought back or torn down through a
symbolic link: a path that is one, or passes through one in that directory, is refused.

The record is written one key at a time with `bd update --set-metadata`, never `--metadata`, which
replaces every key and would wipe what others keep there (/todo's `todo_touched`). The one write made
elsewhere is a New task's harness (`HARNESS`), which `bd create` takes with the bead (act/messages.py):
a new bead has no metadata to lose. Beside the run the record holds marks (`MARKS`), each written with
`mark` and read with `marks`; every key, and every value a mark takes, has its name here. `touch` is
the heartbeat of a running agent: it moves the bead's update time, which the sweep reads to tell a
live claim from a stale one.

A worktree is torn down only when nothing in it would be lost: a change git reports, or any file
under `.agent-local/` (which the user's global gitignore hides from git status), keeps it whole, and
the answer names those files. Nothing here passes git `--force`, touches another worktree or prunes
the repository's worktrees.

A git call starts through `_run` and a bd call through `tracker.run`, which tests replace. A tool that
refuses, is missing or runs out of time is an answer (`Refusal`, or a `Teardown` that says so), never an exception.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from avlib import core, tracker

# lib/ beside av/ holds the run record's names /todo writes too; av imports nothing from skills/.
_LIB = str(Path(__file__).resolve().parents[2] / "lib")
if _LIB not in sys.path:
    sys.path.insert(0, _LIB)
import run_record  # noqa: E402  # link-ok: av and /todo share one copy of the run record's names

TIMEOUT = 15  # seconds bd or git is given for a local call
FETCH_TIMEOUT = 30  # seconds a fetch is given, as act's
SAID_CAP = 500  # characters of a tool's answer that are kept
TOUCHED = "av_touched"  # the heartbeat's metadata key
WORKTREES = ".worktrees"  # the directory of a project its tasks' worktrees live in
BRANCH = "task/"  # what a task's branch name starts with, before its bead id
# A bead id as bd prints one (beads.BEAD_ID in the todo skill): a path and a branch are named from it,
# so a name that is not one, whole, is refused before any call.
_BEAD = re.compile(r"[A-Za-z0-9_]+(-[A-Za-z0-9]+)+(\.\d+)*")

# The record's keys, and the values a mark takes. They are declared together, some ahead of the code
# that writes them, so every writer and reader spells a name one way.

# A run's five fields, each under `av_<field>`. A bead has a run when `av_branch` is set; `av_harness`
# may be set before one, by a New task, to choose the task's harness. The names are lib's one copy,
# re-exported here for the readers that know them by this module.
HARNESS = run_record.HARNESS
RUN_KEYS = run_record.RUN_KEYS
# The hand-off marker: set beside a run while its conversation is held outside the board's agent, until
# it is taken back. A Copy attach command writes `COPIED`, where an older av kept the terminal tab it opened.
TERMINAL = "av_terminal"
COPIED = "copied"
CUT = "cut"
ATTACHED = "attached"
TAKEN = "taken"
DRIVER = run_record.DRIVER  # what drives the task when the board does not
TODO_DRIVE = run_record.TODO_DRIVE
BEHIND = "av_behind"  # the number of the pull request that moved main
# What a task behind its base is told. The number and the base are gh's answer, never a task's words.
UPDATE_TEXT = (
    "Main moved: pull request #{number} merged into {base}. Bring your branch up to date: git fetch origin, "
    "then git merge origin/{base} (no rebase, no force push). Rerun your tests, and push if your branch has a "
    "pull request. If a conflict needs a decision you cannot make, stop and ask the user."
)
# The base is part of a git command the agent is told to run: words of letters, digits, dots, dashes and
# underscores joined by slashes, and nothing a shell or a reader could take for more than a name.
_BASE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*")
CLEANUP = "av_cleanup"  # how the task ended, one of CLEANUPS
CLEANUPS = ("merge", "cancel")
# What a restarted server must still know about a task's agent: when its conversation was handed to a
# terminal, how many turns it was continued in a row, whether the last end asked a question, that a
# Try again send is taken, and why a handover could not continue the conversation. Each is written
# one key at a time, so a key an older av does not know is ignored, not overwritten.
BLOCKER_OVERRIDE = "av_blocker_override"  # identities confirmed to share the worktree, comma-joined (procs.identity)
HANDOFF_AT = "av_handoff_at"
RELEASED = "av_handoff_release"
# How long in seconds a hand-off may go unpasted before the board offers to reclaim it: a command
# pasted within the half hour is a terminal's, and an older one was probably lost with its clipboard.
HANDOFF_AGED = 30 * 60
CONTINUES = "av_continues"
ASKED = "av_asked"
RETRY = "av_retry"
REATTACH_FAILED = "av_reattach_failed"
OPS = (HANDOFF_AT, CONTINUES, ASKED, RETRY, REATTACH_FAILED)
# Continues a task gets in a row before the next quiet end is the user's again. Kept here, beside the
# count it bounds, so the board can read the same cap the agent's continue rule uses.
CONTINUES_CAP = 3
MARKS = (TERMINAL, DRIVER, BEHIND, CLEANUP, BLOCKER_OVERRIDE) + OPS  # the keys `marks` reads


@dataclass(frozen=True)
class Run:
    """A task's run. Each field is kept under `av_<field>` (RUN_KEYS)."""

    worktree: str  # its absolute path
    branch: str
    base: str  # the default branch it was cut from
    harness: str = ""
    session: str = ""  # the ACP session id


Refusal = core.Refusal  # why nothing, or not all, was done


@dataclass(frozen=True)
class Teardown:
    removed: bool  # the worktree is gone
    branch_deleted: bool
    kept: tuple[str, ...]  # the files that kept it, relative to it
    said: str  # what was done, or why not


class _Stop(Exception):
    """Why a step could not go on; the public function catches it and answers it."""


def _run(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
    """Run one git call in `cwd`: its exit status and what it printed, its errors when it refused. The
    one place this module starts git, and what tests replace; bd goes through avlib.tracker. It raises
    what subprocess does."""
    return core.run(argv, timeout, cwd=cwd)


def _call(cwd: Path, argv: list[str], timeout: float = TIMEOUT) -> tuple[int, str]:
    """`_run`, with a tool that cannot be started or runs out of time made a `_Stop`.
    What it printed is kept whole: git status's first column may be a space."""
    try:
        status, printed = tracker.run(cwd, argv) if argv[0] == "bd" else _run(cwd, argv, timeout)
    except subprocess.TimeoutExpired:
        raise _Stop(f"{argv[0]} did not answer within {timeout:g} seconds") from None
    except OSError as e:
        raise _Stop(f"{argv[0]} could not be started: {e.strerror or e}") from None
    return status, printed


def _must(cwd: Path, argv: list[str], timeout: float = TIMEOUT) -> str:
    """`_call`, with a refusal made a `_Stop` too."""
    status, printed = _call(cwd, argv, timeout)
    if status:
        raise _Stop(f"{argv[0]} {argv[1]} refused: {_cut(printed)}")
    return printed


def _cut(printed: str) -> str:
    return printed.strip()[:SAID_CAP] or "it said nothing"


def is_bead(text: object) -> bool:
    """Whether `text` is, whole, a bead id as bd prints one."""
    return isinstance(text, str) and _BEAD.fullmatch(text) is not None


def is_plain_branch(name: str) -> bool:
    """A base branch's name as a merge's message may carry it: the name's characters, and no longer than a
    name is - 255 characters; gh's answer reaches an agent's instructions as words, never a page of them."""
    return bool(_BASE.fullmatch(name)) and len(name) <= 255


# The record, in the bead's metadata.

# Harness names a stored run may still carry from a renamed row, each resolved to the row it is now.
# g-opencode was the launcher row; the plain opencode row resumes the same ACP session ids, so a run
# started under the old name resumes and hands off as opencode. Reads resolve it, and `record` writes
# the resolved name, so the old one is read-only legacy and nothing new is stored under it.
LEGACY_HARNESS = {"g-opencode": "opencode"}


def current_harness(name: str) -> str:
    """A stored harness name as the row it now is: a legacy name resolves to its successor."""
    return LEGACY_HARNESS.get(name, name)


def _update(project: Path, bead: str, flags: list[str]) -> Refusal | None:
    if not isinstance(bead, str) or not _BEAD.fullmatch(bead):
        return Refusal(f"{bead!r} is not a bead id")
    try:
        _must(project, ["bd", "update", bead, *flags])
    except _Stop as e:
        return Refusal(str(e))
    return None


def record(project: Path, bead: str, run: Run) -> Refusal | None:
    """Write `run` into the metadata of `bead`, each field that is set under its own key. Other keys
    are left as they are. None when bd did it."""
    pairs = [(f"av_{name}", current_harness(value) if name == "harness" else value)
             for name, value in vars(run).items() if value]
    return _update(project, bead, [word for key, value in pairs for word in ("--set-metadata", f"{key}={value}")])


def _handoff_keys(keys: list[str]) -> list[str]:
    return [*keys, RELEASED] if TERMINAL in keys or HANDOFF_AT in keys else keys


def forget(project: Path, bead: str, keys: list[str]) -> Refusal | None:
    """Remove `keys` from the metadata of `bead`, and nothing else. Only av's own keys (`av_`) are
    removed: what others keep there is not this module's. None when bd did it."""
    keys = _handoff_keys(keys)
    if not keys:
        return None
    if not all(isinstance(key, str) and key.startswith("av_") for key in keys):
        return Refusal("only av's own keys (av_...) are forgotten")
    return _update(project, bead, [word for key in keys for word in ("--unset-metadata", key)])


def mark(project: Path, bead: str, key: str, value: str) -> Refusal | None:
    """Write `key` as `value` into the metadata of `bead`, and nothing else. Only av's own keys (`av_`)
    are written: what others keep there is not this module's. None when bd did it."""
    if not isinstance(key, str) or not key.startswith("av_"):
        return Refusal("only av's own keys (av_...) are written")
    return _update(project, bead, ["--set-metadata", f"{key}={value}"])


def touch(project: Path, bead: str, at: str) -> Refusal | None:
    """Move the update time of `bead` while its agent runs, as /todo's touch does for a drive. bd moves
    it only when a field changes, so `at` must differ from the last touch. None when bd did it."""
    return _update(project, bead, ["--set-metadata", f"{TOUCHED}={at}"])


def _text(value: object) -> str:
    """A metadata value as the text it was written as: bd types one it can read as a number, true,
    false or null, and JSON writes that back as it was given."""
    if value is None:
        return ""
    return value if isinstance(value, str) else json.dumps(value)


def read(issue: dict) -> Run | None:
    """The run of a bead row of `bd export`, or None when its metadata names no branch."""
    meta = issue.get("metadata")
    if not isinstance(meta, dict):
        return None
    fields = {key.removeprefix("av_"): _text(meta.get(key)) for key in RUN_KEYS}
    fields["harness"] = current_harness(fields["harness"])
    return Run(**fields) if fields["branch"] else None


def marks(issue: dict) -> dict[str, str]:
    """The marks (`MARKS`) that are set on a bead row of `bd export`, each as the text it was written as.
    A key kept with no value is not set, as a run with no branch is no run."""
    meta = issue.get("metadata")
    if not isinstance(meta, dict):
        return {}
    return {key: text for key in MARKS if (text := _text(meta.get(key)))}


def marker(issue: dict) -> str:
    """The hand-off marker (`TERMINAL`) of a bead row of `bd export`, "" when it has none."""
    return marks(issue).get(TERMINAL, "")


def ops(issue: dict) -> dict[str, str]:
    """The keys `OPS` that are set on a bead row of `bd export`, each as the text it was written as."""
    kept = marks(issue)
    return {key: kept[key] for key in OPS if key in kept}


def continues(issue: dict) -> int:
    """The continues an agent was sent in a row, 0 when none was kept."""
    kept = ops(issue).get(CONTINUES, "")
    return int(kept) if kept.isdigit() else 0


def asked(issue: dict) -> bool:
    """Whether the last end kept as a question (`ASKED`) is set."""
    return ASKED in ops(issue)


def retry_armed(issue: dict) -> bool:
    """Whether a Try again send is kept as taken (`RETRY`)."""
    return RETRY in ops(issue)


def reattach_reason(issue: dict) -> str:
    """Why a handover could not continue the conversation (`REATTACH_FAILED`), "" when none was kept."""
    return ops(issue).get(REATTACH_FAILED, "")


def attach_id(run: Run, at: str) -> str:
    return hashlib.sha256(json.dumps([vars(run), at], sort_keys=True).encode()).hexdigest()


def attach_command(project: str, bead: str, run: Run, at: str) -> str:
    """The clipboard carries a reference. Only a completed handoff can resolve it."""
    return shlex.join(["av", "tb", "attach", project, bead, attach_id(run, at)])


def hand_off(project: Path, bead: str, at: str, identity: str = "") -> Refusal | None:
    """Record that the conversation of `bead` was handed to a terminal at `at`."""
    return _update(project, bead, ["--set-metadata", f"{HANDOFF_AT}={at}",
                                   "--set-metadata", f"{RELEASED}={identity}"])


def handoff_age(issue: dict, now: datetime | None = None) -> int | None:
    """How many seconds ago the task's hand-off was recorded, never below 0; None when it kept no time,
    or one an older av wrote that cannot be read. A time with no zone is taken as UTC."""
    at = marks(issue).get(HANDOFF_AT)
    if not at:
        return None
    try:
        made = datetime.fromisoformat(at)
    except ValueError:
        return None
    made = made.replace(tzinfo=UTC) if made.tzinfo is None else made
    return max(0, int(((now or datetime.now(UTC)) - made).total_seconds()))


def count_continue(project: Path, bead: str, count: int) -> Refusal | None:
    """Record that the agent of `bead` was continued `count` times in a row."""
    return mark(project, bead, CONTINUES, str(count))


def set_asked(project: Path, bead: str) -> Refusal | None:
    """Record that the last end of `bead` asked a question."""
    return mark(project, bead, ASKED, "1")


def arm_retry(project: Path, bead: str) -> Refusal | None:
    """Record that a Try again send for `bead` is taken; its text is the kept file's (`act.sent`)."""
    return mark(project, bead, RETRY, "1")


def blocker_overrides(issue: dict) -> tuple[str, ...]:
    """The process identities recorded as confirmed to share `bead`'s worktree (`BLOCKER_OVERRIDE`), each a
    `procs.identity` token, () when none is. A legacy bare-pid entry reads as itself and matches nothing
    (`procs.identity_matches`): it is pruned, never spent."""
    kept = marks(issue).get(BLOCKER_OVERRIDE, "")
    return tuple(word for word in kept.split(",") if word)


def record_blocker_override(project: Path, bead: str, tokens: list[str]) -> Refusal | None:
    """Record `tokens` as confirmed to share `bead`'s worktree, beside the run, overwriting what was kept."""
    return mark(project, bead, BLOCKER_OVERRIDE, ",".join(sorted(set(tokens))))


def fail_reattach(project: Path, bead: str, reason: str) -> Refusal | None:
    """Record why a handover could not continue the conversation of `bead`."""
    return mark(project, bead, REATTACH_FAILED, reason or "the conversation could not be continued")


def clear_ops(project: Path, bead: str, keys: tuple[str, ...] | list[str]) -> Refusal | None:
    """Forget `keys` of `OPS` on `bead`, and nothing else."""
    return forget(project, bead, [key for key in keys if key in OPS])


# The worktree.


def _default(project: Path) -> str:
    """origin's default branch, as origin/HEAD names it, else main."""
    status, said = _call(project, ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"])
    said = said.strip()
    return said.removeprefix("origin/") if status == 0 and said.startswith("origin/") else "main"


def _fetch(project: Path, branch: str) -> None:
    _must(project, ["git", "fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"], FETCH_TIMEOUT)


def _exclude(project: Path) -> None:
    """Make git ignore the worktrees directory in this repository alone, through its own
    `info/exclude`, when nothing ignores it yet: no commit and no shared file changes."""
    status, said = _call(project, ["git", "check-ignore", "--quiet", f"{WORKTREES}/"])
    if status == 0:
        return
    if status != 1:
        raise _Stop(f"git check-ignore refused: {_cut(said)}")
    common = Path(_must(project, ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"]).strip())
    exclude = common / "info" / "exclude"
    try:
        exclude.parent.mkdir(exist_ok=True)
        held = exclude.read_text() if exclude.exists() else ""
        with exclude.open("a") as out:
            out.write(("\n" if held and not held.endswith("\n") else "") + f"{WORKTREES}/\n")
    except OSError as e:
        raise _Stop(f"git's exclude file {exclude} could not be written: {e.strerror or e}") from None


def make(project: Path, bead: str) -> Run | Refusal:
    """Make `bead` its worktree, `<project>/.worktrees/<bead>`, on a new branch `task/<bead>` at what
    origin's default branch holds, fetched first. The primary checkout's branch and files stay as
    they are. The run has no harness or session yet."""
    if not isinstance(bead, str) or not _BEAD.fullmatch(bead):
        return Refusal(f"{bead!r} is not a bead id")
    worktree, branch = project.absolute() / WORKTREES / bead, BRANCH + bead
    if worktree.exists():
        return Refusal(f"{worktree} is there already")
    try:
        default = _default(project)
        _fetch(project, default)
        _exclude(project)
        # --no-track: the task's branch is pushed as its own, never to the default branch.
        _must(project, ["git", "worktree", "add", "--quiet", "--no-track", "-b", branch, str(worktree), f"origin/{default}"])
    except _Stop as e:
        return Refusal(str(e))
    return Run(str(worktree), branch, default)


def make_at(project: Path, worktree: Path, branch: str) -> Run | Refusal:
    """The worktree of a plan, at the path and on the branch the plan names, where `make` takes both
    from a bead id: `worktree`, directly under the project's `.worktrees`, on `branch`. One that is
    there on that branch is used as it is: nothing is made, fetched or moved. Else it is made on a
    new branch at what origin's default branch holds, fetched first, as `make` makes a task's. A
    worktree there on another branch, a folder there that is no worktree of the project's, a path
    `misplaced` refuses, and origin's default branch as `branch` are refused: in any case of its
    letters, since a file system that ignores it holds `Main` as main. The run has no harness or
    session yet."""
    try:
        if why := misplaced(project, worktree):
            raise _Stop(f"{worktree} {why}")
        _own(project, Run(str(worktree), branch, ""))
        run = Run(str(worktree), branch, _default(project))
        if branch.casefold() == run.base.casefold():
            raise _Stop(f"{branch} is origin's default branch: no plan's worktree is on it")
        if worktree.exists():
            on = _on(project, worktree)
            if on is None:
                raise _Stop(f"{worktree} is there already, and is no worktree of {project}")
            if on != branch:
                raise _Stop(f"the worktree at {worktree} is on {on or 'no branch'}, not on {branch}")
            return run
        _fetch(project, run.base)
        _exclude(project)
        # --no-track: the plan's branch is pushed as its own, never to the default branch.
        _must(project, ["git", "worktree", "add", "--quiet", "--no-track", "-b", branch, str(worktree), f"origin/{run.base}"])
    except _Stop as e:
        return Refusal(str(e))
    return run


_LINKED = "is, or is reached through, a symbolic link"  # what a refusal says of a path `_linked` finds


def misplaced(project: Path, worktree: Path) -> str:
    """What is wrong with `worktree` as the place of a plan's worktree, to be said after its path; ""
    when nothing is. A plan names its own path, so it is taken only as it is written: a folder
    directly under the project's worktrees directory, the project by the path it has here or the
    one that resolves to, with no symbolic link at the folder or at that directory (`_linked`)."""
    homes = (project.absolute() / WORKTREES, project.resolve() / WORKTREES)
    if not worktree.is_absolute() or worktree.name in ("", ".", "..") or worktree.parent not in homes:
        return f"is not a folder directly under {homes[0]}"
    return _LINKED if _linked(project, worktree) else ""


def _linked(project: Path, worktree: Path) -> bool:
    """Whether a symbolic link stands at `worktree`, a folder of the project's worktrees directory, or
    at that directory. By one the path names another folder than it reads as, the primary checkout
    or one outside the project, and a start would work there and a teardown remove it. Each name is
    looked at itself and nothing is followed, so a link that leads nowhere is one too."""
    home = project.resolve() / WORKTREES
    return home.is_symlink() or (home / worktree.name).is_symlink()


def _own(project: Path, run: Run) -> Path:
    """The worktree of `run`, once it is found to be one of the project's task worktrees, reached
    through no symbolic link, and its branch a name git cannot read as a flag."""
    worktree = Path(run.worktree)
    if not worktree.is_absolute() or worktree.name in ("", ".", "..") or worktree.parent.resolve() != (project / WORKTREES).resolve():
        raise _Stop(f"{run.worktree} is not a task worktree of {project}")
    if _linked(project, worktree):
        raise _Stop(f"{run.worktree} {_LINKED}")
    if not run.branch or run.branch.startswith("-"):
        raise _Stop(f"{run.branch!r} is not a branch name")
    return worktree


def _on(project: Path, worktree: Path) -> str | None:
    """The branch the project's worktree at `worktree` is on, "" when it is on none, as git lists it;
    None when git lists no worktree of the project's there."""
    for entry in _must(project, ["git", "worktree", "list", "--porcelain"]).split("\n\n"):
        lines = entry.splitlines()
        if lines and lines[0].startswith("worktree ") and Path(lines[0].removeprefix("worktree ")).resolve() == worktree.resolve():
            head = "branch refs/heads/"
            return next((line.removeprefix(head) for line in lines if line.startswith(head)), "")
    return None


def _registered(project: Path, worktree: Path) -> bool:
    """Whether git lists `worktree` as one of the project's, its directory there or not."""
    return _on(project, worktree) is not None


def restore(project: Path, run: Run) -> Run | Refusal:
    """Bring back the worktree of `run`, removed, on its branch at its tip: the local branch when
    there is one, else origin's, fetched."""
    try:
        worktree = _own(project, run)
        if worktree.exists():
            return Refusal(f"{worktree} is there already")
        if _registered(project, worktree):  # its directory was deleted by hand: git still lists it
            _must(project, ["git", "worktree", "remove", str(worktree)])
        status, said = _call(project, ["git", "show-ref", "--verify", "--quiet", f"refs/heads/{run.branch}"])
        if status not in (0, 1):
            raise _Stop(f"git show-ref refused: {_cut(said)}")
        if status == 0:
            _must(project, ["git", "worktree", "add", "--quiet", str(worktree), run.branch])
        else:
            try:
                _fetch(project, run.branch)
            except _Stop as e:
                raise _Stop(f"{e}; {run.branch} is neither a branch here nor one origin gave") from None
            _must(project, ["git", "worktree", "add", "--quiet", "--track", "-b", run.branch, str(worktree), f"origin/{run.branch}"])
    except _Stop as e:
        return Refusal(str(e))
    return run


def owned(project: Path, run: Run) -> Path | Refusal:
    """`_own`'s worktree, or a Refusal saying why it is none of the project's task worktrees."""
    try:
        return _own(project, run)
    except _Stop as e:
        return Refusal(str(e))


def _changes(worktree: Path) -> list[str]:
    """The files git reports a change of in `worktree`: modified, staged or untracked."""
    said = _must(worktree, ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"])
    entries, names = said.split("\0"), []
    while entries:
        entry = entries.pop(0)
        if len(entry) > 3:
            names.append(entry[3:])
            if entry[0] in "RC" and entries:  # a rename or copy: the name it had follows
                entries.pop(0)
    return names


def _local(worktree: Path) -> list[str]:
    """The files under `.agent-local/` in `worktree`, which git status does not show."""
    found = []
    for top, _dirs, files in os.walk(worktree / ".agent-local", onerror=_unreadable):
        found += [str((Path(top) / name).relative_to(worktree)) for name in files]
    return sorted(found)


def _unreadable(e: OSError) -> None:
    if not isinstance(e, FileNotFoundError):
        raise _Stop(f"{e.filename} could not be read: {e.strerror or e}")


def uncommitted(worktree: Path) -> list[str] | Refusal:
    """The files that would keep `worktree` at a teardown, as `teardown` finds them: those git reports a
    change of, then those under `.agent-local/`. A Refusal says why they could not be listed."""
    try:
        return _changes(worktree) + _local(worktree)
    except _Stop as e:
        return Refusal(str(e))


def teardown(project: Path, run: Run, delete_branch: bool, own: str | None = None) -> Teardown:
    """Remove the worktree of `run`, and its local branch only when `delete_branch`, it is the branch
    `own` vouches for, and git finds it merged. `own` defaults to the branch `make` names for the
    worktree: a run record is metadata any local process can write, so one naming another branch keeps
    it. A worktree holding a change git reports or any file under `.agent-local/` is kept whole, its
    branch too, and the answer names those files."""
    removed = False
    try:
        worktree = _own(project, run)
        if worktree.exists():
            kept = tuple(_changes(worktree) + _local(worktree))
            if kept:
                said = f"The worktree at {worktree} was kept, with its branch: it holds files that are not committed: {', '.join(kept)}."
                return Teardown(False, False, kept, said)
        if worktree.exists() or _registered(project, worktree):
            _must(project, ["git", "worktree", "remove", str(worktree)])
        removed = True
        if not delete_branch:
            return Teardown(True, False, (), f"The worktree at {worktree} was removed; its branch {run.branch} was kept.")
        task = BRANCH + worktree.name if own is None else own
        if run.branch != task:
            return Teardown(True, False, (), f"The worktree at {worktree} was removed; its branch {run.branch} was kept: it is not the task's branch, {task}.")
        _must(project, ["git", "branch", "--delete", run.branch])
    except _Stop as e:
        done = f"The worktree at {run.worktree} was removed, but its branch {run.branch} was not deleted: " if removed else "Nothing was removed: "
        return Teardown(removed, False, (), f"{done}{e}.")
    return Teardown(True, True, (), f"The worktree at {worktree} was removed and its branch {run.branch} deleted.")
