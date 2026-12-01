"""The board's state model: bd's answers shaped into the board's data (`shape`), the one state a task
is in (`task_state`), what its chip says (`label`), the actions that state offers (`actions`), and the
order and views tasks are listed in (`layers`, `ordered`, `tabs`). It follows from a bead and
that data alone: nothing here starts a process or reads a file. `label` and `actions` end by asking the
rules of `LABELS` and `OFFERS`, which the rule modules plans.py and reviews.py hold. Of the board's
modules it imports only paths, plans and reviews; the run record is read through avlib.runs, its owner.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from avlib import acp, runs, sweep
from avlib.board import plans, reviews

_META = ("description", "notes", "design", "acceptance_criteria")
_LIVE = sweep.LIVE
# The run record's keys and its hand-off marker stay the board's names for them, bound to the ones
# `avlib.runs` declares so its callers and tests keep one spelling. A bead has a run when its branch
# is set; a harness may be set before one, to choose the task's harness.
RUN_KEYS = runs.RUN_KEYS
TERMINAL = runs.TERMINAL
DEFAULT_HARNESS = "codex"
# The header's New task button: its verb, and the word it holds where a task's button holds its bead. A New task
# names no task, but the shell takes a press only with a bead (capture.js bridgeMessage), and finds the button
# to tell what came of it by the two together.
NEW_TASK = "new_task"
NEW_BEAD = "new"
# The close reason the board's Cancel writes. It alone tells Cancelled from Done: every other close,
# a landing, a merge, one made by hand, is Done.
CANCEL_REASON = "Cancelled from the board"
_CHECK = re.compile(r"^\s*[-*] \[([ xX])\]", re.M)


def run_record(i: dict) -> dict | None:
    """The run record in a bead's metadata, read as `avlib.runs` reads it: its keys that are set, each
    held as the text it was written as, and its marks. None when it has no branch: then the task was
    never started from the board."""
    run = runs.read(i)
    if run is None:
        return None
    fields = {key: text for key in RUN_KEYS if (text := getattr(run, key.removeprefix("av_")))}
    return fields | runs.marks(i)


def handed(i: dict) -> bool:
    """Whether the task's conversation was handed to a terminal (`TERMINAL`) and not taken back."""
    return bool(runs.marker(i))


def harness(i: dict) -> str:
    """The harness that runs this task: the one its metadata names, else the default."""
    meta = i.get("metadata")
    named = meta.get(runs.HARNESS) if isinstance(meta, dict) else None
    return named if isinstance(named, str) and named else DEFAULT_HARNESS


def shape(exported: str, ready: str) -> dict:
    """The board's data out of the two bd answers: issues, the ready set, open blockers, parents, and
    each started task's run record. `agents` (bead -> its live agent, or None) and `trust` (harness ->
    its trust offer, empty when none is needed) start empty: `collect` fills them from acp. The lookups
    every task's rules ask are built here once: `by_id`, `children` (parent -> its children, in issue
    order), and `prerequisites` and `dependents` (bead -> the other end of its blocks edges, closed
    ones included), so that shaping a board's views stays linear in its issues."""
    issues = [
        i
        for i in (json.loads(line) for line in exported.splitlines() if line.strip())
        if i.get("_type", "issue") == "issue"
    ]
    known = {i["id"] for i in issues}
    live = {i["id"] for i in issues if i.get("status") in _LIVE}
    blocked: dict[str, list[str]] = {}
    parents: dict[str, str] = {}
    edges: list[tuple[str, str, str]] = []  # (before, after, kind): a blocker or a parent comes before
    prerequisites: dict[str, list[str]] = {}
    dependents: dict[str, list[str]] = {}
    for i in issues:
        for d in i.get("dependencies") or []:
            other, kind = d.get("depends_on_id", ""), d.get("type")
            if kind not in ("blocks", "parent-child") or other not in known:
                continue
            edges.append((other, i["id"], kind))
            if kind == "parent-child":
                parents[i["id"]] = other
                continue
            prerequisites.setdefault(i["id"], []).append(other)
            dependents.setdefault(other, []).append(i["id"])
            if other in live:
                blocked.setdefault(i["id"], []).append(other)
    children: dict[str, list[str]] = {}
    for child, parent in parents.items():
        children.setdefault(parent, []).append(child)
    return {
        "issues": issues,
        "by_id": {i["id"]: i for i in issues},
        "children": children,
        "prerequisites": prerequisites,
        "dependents": dependents,
        "ready": {r["id"] for r in json.loads(ready)},
        "runs": {i["id"]: run for i in issues if (run := run_record(i))},
        "agents": {},
        "trust": {},
        "blocked": blocked,
        "parents": parents,
        "edges": edges,
        "layers": layers(known, edges),
        "specs": {},
        "landed": {},
        "pulls": {},
        "reviews": {},
        "prunable": None,
        "archive": {"path": "", "held": ""},
        "findings": [],
        "prefix": _shared_prefix(known),
    }


def _shared_prefix(ids: set[str]) -> str:
    """The project prefix every bead id starts with ("dotfiles-"), or nothing when they differ. The
    board shows ids without it; bd takes the short form too."""
    heads = {_id_prefix(i) for i in ids}
    return heads.pop() if len(heads) == 1 else ""


def _id_prefix(bead: str) -> str:
    """An id's project prefix with its dash ("web-app-" of "web-app-a3f2"), or "" for none. bd
    prefixes may hold a hyphen, the rest of an id never does, so it ends at the last '-'."""
    head, dash, _ = bead.rpartition("-")
    return head + dash


def layers(ids: set[str], edges: list[tuple[str, str, str]]) -> dict[str, int]:
    """How many steps come before each issue: 0 can start now, the rest follow their longest chain."""
    before: dict[str, list[str]] = {}
    for src, dst, _ in edges:
        before.setdefault(dst, []).append(src)
    depth: dict[str, int] = {}

    def walk(node: str, path: frozenset[str]) -> int:
        if node not in depth:
            # A cycle bd let through: the edge back counts as no step, so the walk ends.
            depth[node] = max((walk(b, path | {node}) + 1 for b in before.get(node, []) if b not in path), default=0)
        return depth[node]

    for node in sorted(ids):
        walk(node, frozenset())
    return depth


# A task's states and the word each one's chip starts with, in the order a task lives through them,
# which is the order the hub's columns list them.
_STATES = {
    "ready": "Ready",
    "starting": "Starting",
    "waiting": "Waiting",
    "held": "Held",
    "working": "Working",
    "needs_you": "Needs you",
    "failed": "Failed",
    "stopped": "Stopped",
    "in_review": "In review",
    "done": "Done",
    "cancelled": "Cancelled",
}
# A live agent's status (the agent host's word) -> the state of a task it runs. An agent idle between
# turns waits for an answer, as one waiting on a permission does.
_AGENT_STATES = {"starting": "starting", "working": "working", "waiting": "needs_you", "idle": "needs_you", "failed": "failed"}


def task_state(i: dict, data: dict) -> str:
    """The state of one task, out of the bead and the board's shaped `data` alone: its run record
    (`data["runs"]`), its pull request (`data["pulls"]`) and its live agent (`data["agents"]`). The
    first rule that holds decides: closed; a pull open or a draft; started from the board, where the
    agent's status speaks, a drive's run on a live bead is Working, and no agent is Stopped (a run's
    state wins over what it waits on); held by someone else; waiting on a live blocker or deferred;
    else ready. Starts no process."""
    bead, status = i["id"], i.get("status", "open")
    if status not in _LIVE:
        return "cancelled" if i.get("close_reason") == CANCEL_REASON or plans.plan_cancelled(i) else "done"
    pull = data["pulls"].get(bead)
    if pull and pull["state"] in ("open", "draft"):
        return "in_review"
    if bead in data["runs"]:
        # A drive's run counts only while its bead is in progress: its own agent holds it, whatever the
        # server's table says. On a bead it let go, the record is ignored and the status decides.
        if data["runs"][bead].get(runs.DRIVER) == runs.TODO_DRIVE:
            if status == "in_progress":
                return "working"
        else:
            agent = data["agents"].get(bead)
            return _AGENT_STATES[agent["status"]] if agent else "stopped"
    if status == "in_progress":
        return "held"
    if bead in data["blocked"] or status == "deferred":
        return "waiting"
    return "ready"


def state_word(state: str) -> str:
    """The word of a state, as `_STATES` has it ("ready" is "Ready")."""
    return _STATES[state]


# The rules of `label` and `actions`, one per rule module, in the order they are asked: a label rule
# is handed `(i, data, name)` and its words are said when it answers any; an offer rule is handed
# `(i, data, name, so_far)` and what the last rule answers is the answer. One that empties the offer
# has the last word at once: `actions` asks no rule after it, so a task a rule leaves with nothing -
# a plan's child, which the drive moves - stays at that whatever a later rule would add.
LABELS: tuple[Callable[[dict, dict, str], str], ...] = (plans.label, reviews.label)
OFFERS: tuple[Callable[[dict, dict, str, tuple[str, ...]], tuple[str, ...]], ...] = (plans.offers, reviews.offers)


def label(i: dict, data: dict, name: str) -> str:
    """What a task's chip says: its state's word, with what it waits on, who holds it, what its agent
    is doing, why the agent failed, or that a merge left a Stopped task behind main (the run's mark
    `runs.BEHIND`). The built-in rules speak first; when none did, each rule of
    `LABELS` is asked in order and the first words one answers are said."""
    for rule in (_builtin_label, *LABELS):
        if said := rule(i, data, name):
            return said
    return _STATES[name]


def waiting_on(i: dict, needs: list[str]) -> str:
    """What a task waiting on `needs` says: its first live blocker, plus " +N" for the others.
    Drops the task's own prefix when they share one and the short id is not all digits (so
    "north-2" is not read "2" as a count); another repo's blocker stays whole."""
    if not needs:
        return ""
    own = _id_prefix(i["id"])
    first = needs[0]
    short = first.removeprefix(own) if _id_prefix(first) == own else first
    shown = first if short.isdigit() else short
    return f"Waiting on {shown}" + (f" +{len(needs) - 1}" if len(needs) > 1 else "")


def _builtin_label(i: dict, data: dict, name: str) -> str:
    """The built-in label rules, or "" when none speaks: `label` asks `LABELS` then."""
    agent = data["agents"].get(i["id"]) or {}
    if name == "waiting":
        if needs := data["blocked"].get(i["id"]):
            return waiting_on(i, needs)
        until = (i.get("defer_until") or "")[:10]
        return f"Waiting, deferred until {until}" if until else "Waiting, deferred"
    if name == "held":
        return f"Held by {i.get('assignee') or 'someone'}"
    if name == "stopped" and handed(i):
        return "Handed to a terminal"
    if name == "stopped" and (data["runs"].get(i["id"]) or {}).get(runs.BEHIND):
        return "Stopped, behind main"
    if name == "working" and agent.get("detail"):
        return f"Working: {agent['detail']}"
    if name == "failed" and agent.get("cause"):
        return f"Failed: {agent['cause']}"
    if name == "in_review" and request_of(agent):
        return "In review, its agent asks a permission"
    if name == "in_review" and agent.get("status") == "failed":
        return "In review, its agent failed" + (f": {agent['cause']}" if agent.get("cause") else "")
    return ""


def substate(i: dict, data: dict, name: str) -> str:
    """The finer state a Stopped task is in (`"handed"` or `"behind"`), or `""` for plain Stopped
    and every other state, so views distinguish them without parsing `label`."""
    if name == "stopped" and handed(i):
        return "handed"
    if name == "stopped" and (data["runs"].get(i["id"]) or {}).get(runs.BEHIND):
        return "behind"
    return ""


# What each action's button reads, and the sentence beside it saying what a press will change.
ACTIONS = {
    "start": (
        "Start",
        "Creates a worktree and branch for the task and starts the agent you pick in the panel (Codex unless the "
        "task says otherwise) on it in the background, with the task's title, details and ticket. No terminal is needed.",
    ),
    "trust_start": (
        "Trust and start",
        "Lets the agent trust the task's worktree for this start, which it asks before working in a folder it "
        "does not know, then does what Start does: a worktree and branch, and the agent on it in the background.",
    ),
    "reply": ("Reply", "Sends your text to the task's agent as a message; it starts a turn at once."),
    "diff": (
        "View changes",
        "Opens the diff of the task's branch against its base as a page; comments on it go to the task's agent.",
    ),
    "allow": ("Allow", "Answers the agent's permission request: it may run the command or touch the file it named."),
    "deny": ("Deny", "Answers the agent's permission request: it may not run that command or touch that file."),
    "terminal": (
        "Copy attach command",
        "Copies the command that continues this conversation in the agent's own TUI, in its worktree: paste it in "
        "any terminal. The board lets go of the conversation first, so only that terminal writes it, and the task "
        "shows Handed to a terminal until Resume takes it back.",
    ),
    "stop": ("Stop", "Interrupts the agent's turn and ends it. The worktree, branch and any PR stay. The task shows Stopped."),
    "resume": (
        "Resume",
        "Continues the agent's own conversation, with its history, in the same worktree. Only when that "
        "conversation is gone does a fresh agent start, briefed from the task's notes and diff. A Reply also "
        "resumes it, with your text as the agent's next message.",
    ),
    "try_again": ("Try again", "Retries the failed start or turn; the message that failed is kept."),
    "merge": (
        "Merge",
        "After a confirm panel and your passkey (Touch ID, Windows Hello or phone), merges the PR, stops the "
        "agent, removes the worktree, deletes the branch locally and on GitHub, and updates main. Files in the "
        "worktree that are not committed are kept and named, never deleted.",
    ),
    "cancel": (
        "Cancel",
        "After a confirm panel, stops the agent, closes any PR, removes the worktree and keeps the branch on GitHub and "
        "on this machine. A worktree with uncommitted files is kept, and the files named. A plan's epic closes its live "
        "tickets first. Reopen brings the task back, and a plan's epic the tickets its Cancel closed.",
    ),
    "reopen": ("Reopen", "Puts the cancelled task back to Stopped (its branch exists) or Ready (it never started)."),
    "release": ("Release", "Gives the claim back: the task returns to Ready. Its holder is not told."),
} | plans.ACTIONS | reviews.ACTIONS
# One plain dict, built when the module loads: a rule module holds the entries of the actions it adds.
# What Resume says on a task handed to a terminal, in place of its own sentence.
TAKE_BACK = ("Takes the conversation back from the terminal: quit it in the terminal first, so only the board's agent "
             "writes it. It continues here with its history.")
# What each state offers, primary first, where the state alone decides it (`actions` has the rest).
_OFFERS = {
    "starting": ("cancel",),
    "waiting": ("cancel",),
    "held": ("release",),
    "working": ("reply", "diff", "terminal", "stop", "cancel"),
    "failed": ("try_again", "diff", "cancel"),
    "stopped": ("resume", "reply", "diff", "terminal", "cancel"),
    "done": (),
    "cancelled": ("reopen",),
}
# The filled buttons of each state: what moves the task on. Starting, Waiting and Done have none,
# and a Reply is filled only where it is what the agent waits for.
PRIMARY = {
    "ready": ("start", "trust_start"),
    "held": ("release",),
    "working": ("reply",),
    "needs_you": ("allow", "deny", "reply"),
    "failed": ("try_again",),
    "stopped": ("resume",),
    "in_review": ("allow", "deny", "merge"),
    "cancelled": ("reopen",),
}


def actions(i: dict, data: dict) -> tuple[str, ...]:
    """The actions a task in its state allows, primary first, out of the bead and `data` alone, then
    each rule of `OFFERS` in order until one empties the offer. Ready offers Trust and start in Start's place when the task's
    harness needs the folder trusted. Needs you offers Allow and Deny when the agent asks a
    permission, else Reply. In review offers no Merge for a draft, which GitHub does not merge, and
    Copy attach command while an agent runs, else Resume, beside it when the task was handed to a terminal.
    Its agent's own needs are offered there too, each in Reply's place, since the agent would not read one: Allow
    and Deny when it asks a permission, Try again when it failed."""
    name, bead = task_state(i, data), i["id"]
    agent = data["agents"].get(bead)
    so_far: tuple[str, ...]
    if name == "ready":
        start = "trust_start" if data["trust"].get(harness(i)) else "start"
        so_far = (start, "cancel")
    elif name == "needs_you":
        request = request_of(agent)
        answer = tuple(a for a in ("allow", "deny") if request[a]) if request else ("reply",)
        so_far = (*answer, "diff", "terminal", "stop", "cancel")
    elif name == "in_review":
        merge = () if data["pulls"][bead]["state"] == "draft" else ("merge",)
        if request := request_of(agent):
            so_far = (*(a for a in ("allow", "deny") if request[a]), *merge, "diff", "terminal", "cancel")
        elif agent and agent.get("status") == "failed":
            so_far = (*merge, "diff", "try_again", "cancel")
        else:
            so_far = (*merge, "diff", "reply", *(("terminal",) if agent else ("resume", "terminal") if handed(i) else ("resume",)), "cancel")
    else:
        so_far = _OFFERS[name]
    for rule in OFFERS:
        so_far = rule(i, data, name, so_far)
        if not so_far:
            break  # an emptied offer is the last word: no later rule adds to it
    return so_far


def release_refusal(i: dict) -> str:
    """"" when Release can give this task's claim back, else why not, in the one wording the board's
    disabled button and the server's refusal share. Release sets the status back whoever is named on
    the task, so it is for a task in progress alone (on a closed one it would open it again), and a
    claim with a lease is bd's reaper's to take, once its worker is gone."""
    if i.get("status") != "in_progress":
        return "It is not in progress: there is nothing to release"
    if i.get("lease_expires_at"):
        return "It is claimed with a lease: bd reclaim takes it once the lease is dead"
    return ""


def no_terminal(i: dict, data: dict) -> str:
    """"" when Copy attach command can hand this task's conversation to a terminal, else why not: the task's
    harness has no command that continues a conversation in one. The board shows the button disabled with it,
    and the server refuses a press with it."""
    name = (data["runs"].get(i["id"]) or {}).get(runs.HARNESS) or harness(i)
    row = acp.HARNESSES.get(name)
    return "" if row and row.resume else f"{name} has no command that continues this conversation in a terminal"


def request_of(agent: dict | None) -> dict | None:
    """The permission request a live agent waits on (acp.card), or None."""
    request = agent.get("request") if agent else None
    return request if isinstance(request, dict) else None


def _key(data: dict) -> Callable[[dict], tuple[int, int, str]]:
    return lambda i: (data["layers"].get(i["id"], 0), i.get("priority") or 5, i["id"])


def ordered(data: dict, ids: set[str]) -> list[tuple[dict, int]]:
    """The issues named, as (issue, indent), in dependency order, a child under its parent when both are named."""
    kids: dict[str | None, list[dict]] = {}
    for i in sorted((i for i in data["issues"] if i["id"] in ids), key=_key(data)):
        parent = data["parents"].get(i["id"])
        kids.setdefault(parent if parent in ids else None, []).append(i)
    out: list[tuple[dict, int]] = []

    def emit(parent: str | None, indent: int) -> None:
        for i in kids.get(parent, []):
            out.append((i, indent))
            emit(i["id"], indent + 1)

    emit(None, 0)
    return out


DONE_SHOWN = 50  # the Done view lists this many, the last closed first


def tabs(data: dict) -> list[tuple[str, str, set[str]]]:
    """The views of the board as (id, title, issue ids). `all` holds what is live and what touches it;
    `attention` is there when the sweep found something, and holds the tasks it found it on; each parent that is still live gets a view of its own with everything under it, done or not; `done`
    is the last of what was closed, so a finished task leaves the other views and is still found.
    With nothing live, `all` holds everything; once that is more than `done` lists, `done` stands in its place."""
    by_id = {i["id"]: i for i in data["issues"]}
    live = {i for i, x in by_id.items() if x.get("status") in _LIVE}
    touching = {n for a, b, _ in data["edges"] if a in live or b in live for n in (a, b)}
    done = ("done", "Done", {i["id"] for i in _closed(data)[:DONE_SHOWN]})
    attention = [("attention", "Needs attention", {f["bead"] for f in data["findings"] if f["bead"]})] if data["findings"] else []
    if not live and len(by_id) > DONE_SHOWN:
        # One list of every task the tracker ever closed grows without end: the board opens on the last closed.
        return [done, *attention]
    out = [("all", "All tasks", (live | touching) or set(by_id)), *attention]
    under: dict[str, set[str]] = {}
    for child in data["parents"]:
        top, seen = child, {child}
        while (up := data["parents"].get(top)) and up not in seen:
            top = up
            seen.add(up)
        under.setdefault(top, {top}).add(child)
    for top in sorted(under, key=lambda t: _key(data)(by_id[t])):
        if top in live:
            out.append((top, by_id[top].get("title") or top, under[top]))
    if live and len(live) < len(by_id):
        out.append(done)
    return out


def _closed(data: dict) -> list[dict]:
    """What is closed, the last closed first."""
    shut = [i for i in data["issues"] if i.get("status") not in _LIVE]
    return sorted(shut, key=lambda i: i.get("closed_at") or i.get("updated_at") or "", reverse=True)


def progress(i: dict, data: dict) -> tuple[int, int] | None:
    """(done, of): closed children for a parent, else the ticked boxes of the issue's own checklists."""
    by_id = data["by_id"]
    kids = [by_id[c] for c in data["children"].get(i["id"], [])]
    if kids:
        return sum(k.get("status") not in _LIVE for k in kids), len(kids)
    boxes = [m for k in _META for m in _CHECK.findall(i.get(k) or "")]
    return (sum(b != " " for b in boxes), len(boxes)) if boxes else None
