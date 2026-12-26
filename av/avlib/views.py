"""The board's shaped data (`board.collect`) as the JSON views the board client reads.

Every value a view holds is JSON-safe, and every state, label and action still comes from
`board.task_state`, `board.label` and `board.actions`: this module serialises what the board computes
and holds no copy of a state, label or action rule. The client's own rules (`rules`: the columns, the
Done window, the reply cap) are stated here once and sent with every snapshot. The event names the
server's publisher and the client's listener share are `EVENTS`; `snapshot` is the answer to the
`snapshot` event, `task`, `agent` and `permission` carry `{"task": <a task's view>}`, `removed` is
`{"uid": uid}`, `repo` is `{"repo": <a snapshot repo entry>}`, `epics` is `{"epics": [<lane>]}`,
`activity` is `{"uid": uid, "entry": {at, kind, text}}` with `tool: {id, kind, status}` in the entry of
a tool call and `who: "reviewer"` in an entry of the task's reviewer, and `restart` is
`{"restart": <notice>, "serving": [<version>]}`.
"""

from __future__ import annotations

from typing import Any

from avlib import kinds, runs, sweep
from avlib.board import state

EVENTS = ("snapshot", "task", "agent", "permission", "removed", "repo", "activity", "epics", "restart")

# The sequence the board's published views are kept under: the stream takes the next one for each
# change it publishes, and `board.json` stamps itself with the last, so a client drops older news.
# The stream's lock is what orders the writes.
_REVISION = 0


def revision() -> int:
    """The sequence of the views last published."""
    return _REVISION


def next_revision() -> int:
    """Take the next sequence for the change the stream is publishing."""
    global _REVISION
    _REVISION += 1
    return _REVISION

# The column each state lists under. A task handed to a terminal is the one exception: its state is
# stopped but its column is working, because its conversation still runs.
COLUMNS = {
    "ready": "todo",
    "starting": "working",
    "waiting": "todo",
    "held": "todo",
    "working": "working",
    "needs_you": "needs_you",
    "failed": "needs_you",
    "stopped": "needs_you",
    "in_review": "in_review",
    "done": "done",
    "cancelled": "done",
}

# How many days the Done column keeps a closed task; it folds older ones away (the List still
# shows them). The client reads it in `rules`; the payload itself trims closed history only at
# the sweep's prune horizon (`snapshot`), past which a bead is slated for deletion anyway.
DONE_DAYS = state.DONE_DAYS


def rules() -> dict[str, Any]:
    """The board's rules its client draws by, sent with every snapshot so the client restates none: the
    columns in order (COLUMNS), the Done window in days, and the most characters a reply holds."""
    return {"columns": list(dict.fromkeys(COLUMNS.values())), "done_days": DONE_DAYS, "text_cap": kinds.TEXT_CAP}


# What a permission card says the agent wants, by the kind of tool call it asks for.
_WANTS = {
    "execute": "run a command",
    "edit": "change a file",
    "delete": "delete a file",
    "move": "move a file",
    "fetch": "open a web page",
}
# The line of a card whose agent offers no Allow or Deny the board can send (an always-allow only,
# which the board never sends): Reply waits for its next turn, or the terminal answers it.
NO_ANSWER = (
    "This agent offers no Allow or Deny the board can send; Reply waits for its next turn, "
    "or answer it in its terminal (Copy attach command)."
)

# How a reply reaches a session handed to a terminal, by its harness (`avlib.harness`): the word the
# drawer's hand-off chip shows beside how many of the task's requests are held on that channel.
_CHANNELS = {
    "claude": "the claude inbox socket",
    "codex": "the codex queue",
    "freebuff": "freebuff's next turn",
    "omp": "the omp inbox socket",
    "opencode": "the opencode service",
}

# The verb of the fix beside a finding, by the bd call its command makes: one safe call on one bead,
# which the av server runs on a press (act/landing.py). An export and a prune are of the whole tracker, and a
# prune deletes for good: neither is run by one press. `bd update` is the release of a task in progress
# that carries no lease, the only update the sweep hands over.
_FIXES = {"close": "close", "reclaim": "reclaim", "update": "release"}

_LINE = 60  # the activity line's most characters, the last an ellipsis when it is cut
# What the activity line says while a tool call of each ACP kind runs, before its target (the call's
# title). `execute` is missing on purpose: an execute call's title is the raw command, which the line
# never shows. A kind not here falls back to the detail alone, as a status with no kind does.
_DOING = {
    "delete": "Deleting",
    "edit": "Editing",
    "fetch": "Opening",
    "move": "Moving",
    "read": "Reading",
    "search": "Searching",
    "think": "Thinking",
    "switch_mode": "Switching mode",
}


def _cut(text: str) -> str:
    """`text` on one line, at most _LINE characters, ending in an ellipsis when cut."""
    text = " ".join(str(text).split())
    return text if len(text) <= _LINE else text[: _LINE - 1] + "…"


def line(agent: dict | None) -> str:
    """The short activity line of a working agent: its tool call's kind and target, or the plan step
    or other detail it carries, never the raw command of an execute call. "" for anything else."""
    if not agent or agent.get("status") != "working":
        return ""
    if agent.get("kind") == "execute":
        return "Running a command"
    detail = agent.get("detail")
    text = " ".join(str(detail).split()) if isinstance(detail, str) else ""
    verb = _DOING.get(str(agent.get("kind") or ""))
    return _cut(f"{verb} {text}".rstrip() if verb else text)


def _handoff(i: dict) -> dict | None:
    """The hand-off a task carries for the drawer: when it was recorded, how many seconds ago (None
    when no time was kept), and whether it is aged, meaning old enough to reclaim and not yet seen
    taken up by a terminal. None for a task not handed off."""
    marks = runs.marks(i)
    if not marks.get(runs.TERMINAL):
        return None
    age = runs.handoff_age(i)
    unpasted = marks[runs.TERMINAL] in (runs.COPIED, runs.CUT)
    return {"at": marks.get(runs.HANDOFF_AT, ""), "age": age,
            "aged": unpasted and (age is None or age >= runs.HANDOFF_AGED),
            # The command itself, so a handed card shows it inline and it can be copied again
            # without another hand-off (and never a second release).
            "command": state.handoff_command(i)}


def task_view(i: dict, data: dict, repo_key: str) -> dict:
    """One task's view: every field the client needs of a bead, JSON-safe."""
    bead = i["id"]
    name = state.task_state(i, data)
    column = "working" if name == "stopped" and state.handed(i) else COLUMNS[name]
    hand = _handoff(i)
    if hand and (sent := data.get("delivery", {}).get(bead)):
        via = sent.get("harness", "")
        hand = hand | {"channel": _CHANNELS.get(via, via)}
        if "held" in sent:  # filled by the board routes/CLI, where the thread journals are read
            hand = hand | {"held": sent["held"]}
    # Reclaim is drawn by the drawer's hand-off chip, once the hand-off is aged, never as a bar button.
    offered = tuple(verb for verb in state.actions(i, data) if verb != "take_back")
    # `answer` names no board action: the card's hover button opens the permission request.
    request = _card(data["agents"].get(bead)) if name in ("needs_you", "in_review") else None
    primary = "answer" if request else next((verb for verb in state.PRIMARY.get(name, ()) if verb in offered), "")
    return {
        "uid": f"{repo_key}/{bead}",
        "repo": repo_key,
        "id": bead,
        "short": bead.removeprefix(data["prefix"]).replace(".", "-"),
        "title": i.get("title") or "",
        "state": name,
        "substate": state.substate(i, data, name),
        "column": column,
        # A claim with no run record: the holder is no agent of this board.
        "label": "Claimed outside the board" if name == "held" else state.label(i, data, name),
        "line": _task_line(i, data, name, data["agents"].get(bead)),
        "agent": _agent(i, data, bead),
        "handoff": hand,
        "harness": state.harness(i),
        "actions": [_action(i, data, name, verb, primary) for verb in offered],
        "primary": primary,
        "request": request,
        "denied": _denied(data["agents"].get(bead)),
        "epic": _epic(bead, data),
        "is_epic": bead in data["children"],
        "priority": i.get("priority"),
        "labels": list(i.get("labels") or []),
        "ready": bead in data["ready"],
        # Only live blockers count here: the tasks still standing between this one and ready.
        "blocked": len(data["blocked"].get(bead, [])),
        "blocked_by": f"{repo_key}/{data['blocked'][bead][0]}" if data["blocked"].get(bead) else "",
        # The blocks edges run prerequisite -> dependent, closed ones included.
        "needs": [f"{repo_key}/{a}" for a in data["prerequisites"].get(bead, [])],
        "layer": data["layers"].get(bead, 0),
        "dependents": [f"{repo_key}/{b}" for b in data["dependents"].get(bead, [])],
        "pr": _pull(data["pulls"].get(bead)),
        "summary": _summary(i),
        "ticket": bool(i.get("spec_id") and i["spec_id"] in data["specs"]),
        "created": i.get("created_at"),
        "updated": i.get("updated_at"),
        "closed": i.get("closed_at"),
        "close_reason": i.get("close_reason"),
    }


def _action(i: dict, data: dict, name: str, verb: str, primary: str) -> dict:
    """One offered action: its words from the board's table, and why a press would be refused."""
    label, tip = state.ACTIONS[verb]
    if verb == "resume" and state.handed(i):
        tip = state.TAKE_BACK
    disabled = ""
    if verb in ("terminal", "open"):
        disabled = state.no_terminal(i, data)
    elif verb == "merge":
        disabled = data.get("merge") or ""
    elif verb == "release":
        disabled = state.release_refusal(i)
    return {
        "verb": verb,
        "label": label,
        "primary": verb in state.PRIMARY.get(name, ()) or verb == primary,
        "disabled": disabled,
        "tip": tip,
    }


def _task_line(i: dict, data: dict, name: str, agent: dict | None) -> str:
    """The card's short line: the agent's activity, its failure's cause, what a waiting task waits
    on, or why an exhausted task stopped; "" when there is none."""
    if agent and agent.get("status") == "failed":
        return " ".join(str(agent.get("cause") or "").split())
    if text := line(agent):
        return text
    if name == "needs_you" and (count := state.exhausted(i, agent)):
        message = agent.get("message") if agent and isinstance(agent.get("message"), str) else ""
        return f"Continues exhausted ({count})" + (f": {message}" if message else "")
    if name == "waiting" and (needs := data["blocked"].get(i["id"])):
        return state.waiting_on(i, needs)
    return ""


def _pull(pull: dict | None) -> dict | None:
    """The pull request the task tracks as the card shows it, or None."""
    return {"number": pull["number"], "url": pull["url"], "state": pull["state"]} if pull else None


def _summary(i: dict) -> str:
    """The description's first lines as plain text, at most 280 characters."""
    out: list[str] = []
    total = 0
    for row in (i.get("description") or "").strip().splitlines():
        added = len(row) + bool(out)
        if total + added > 280:
            return ("\n".join(out) or row)[:280]
        out.append(row)
        total += added
    return "\n".join(out)


def _denied(agent: dict | None) -> dict | None:
    """The request this turn denied unshown, as the drawer draws it; None when the agent denied none."""
    denied = agent.get("denied") if agent else None
    if not isinstance(denied, dict):
        return None
    return {
        "title": str(denied.get("title") or ""),
        "reason": str(denied.get("reason") or ""),
        "at": denied.get("at"),
    }


def _card(agent: dict | None) -> dict | None:
    """The permission card a waiting agent asks, as the client draws it; None for any other task."""
    card = state.request_of(agent)
    if card is None:
        return None
    wants = (
        f"The agent wants to {_WANTS[card['kind']]}"
        if card["kind"] in _WANTS
        else f"The agent asks: {card['title']}"
    )
    return {
        "id": card["id"],
        "asked_at": card.get("asked_at"),
        "wants": wants,
        "shown": card["shown"],
        "allow": card["allow"],
        "deny": card["deny"],
        "note": "" if card["allow"] or card["deny"] else NO_ANSWER,
    }


def _key_of(title: str) -> str:
    """The join key of an epic's title: trimmed and case-insensitive, so two repos' "the same epic"
    name one lane."""
    return " ".join(str(title or "").split()).lower()


def _epic(bead: str, data: dict) -> str | None:
    """The epic key of the task's top live parent, or None: the bead at the head of its parent chain,
    when that bead is still live."""
    top, seen = None, {bead}
    while (up := data["parents"].get(bead)) and up not in seen:
        seen.add(up)
        top = bead = up
    top_issue = data["by_id"][top] if top is not None else None
    if top_issue is None or top_issue.get("status") not in sweep.LIVE:
        return None
    return _key_of(top_issue.get("title") or "")


def epics(views: list[dict]) -> list[dict]:
    """One entry per epic across the repos, joined by title: `uids` and `repos` run in the order the
    epic's own beads were met, one per repo, and `done` counts the Done and Cancelled of `total`
    children named on the tasks."""
    lanes: dict[str, dict] = {}
    order: list[str] = []
    for v in views:
        if not v["is_epic"]:
            continue
        key = _key_of(v["title"])
        if key not in lanes:
            lanes[key] = {
                "key": key,
                "title": " ".join(str(v["title"]).split()),
                "repos": [],
                "uids": [],
                "done": 0,
                "total": 0,
            }
            order.append(key)
        lanes[key]["repos"].append(v["repo"])
        lanes[key]["uids"].append(v["uid"])
    counts: dict[str, list[int]] = {}
    for v in views:
        if v["epic"]:
            slot = counts.setdefault(v["epic"], [0, 0])
            slot[1] += 1
            if v["state"] in ("done", "cancelled"):
                slot[0] += 1
    for key in order:
        lanes[key]["done"], lanes[key]["total"] = counts.get(key, [0, 0])
    return [lanes[key] for key in order]


def shorts(views: list[dict]) -> None:
    """Set each view's `short` so it names one card on the board: the bead id without the repo's
    prefix, dots as hyphens. A short two repos' beads share keeps its full id on both."""
    groups: dict[str, list[dict]] = {}
    for v in views:
        groups.setdefault(v["short"], []).append(v)
    for group in groups.values():
        if len(group) < 2:
            continue
        for v in group:
            v["short"] = v["id"].replace(".", "-")
        # Two repos can carry the same bead id: the uid is the last thing still unique.
        for v in group:
            if sum(w["short"] == v["short"] for w in group) > 1:
                v["short"] = v["uid"]


def _verb(f: dict) -> str:
    """The fix verb of a finding's command (`_FIXES`), else ""."""
    words = (f.get("command") or "").split(" ", 2)
    return _FIXES.get(words[1], "") if len(words) > 1 else ""


def snapshot(repos: list[tuple[str, str, dict | None]]) -> dict:
    """The board as one snapshot: `repos` is (key, name, data) per repo, data None when its tracker
    could not be read — the repo then says its error and holds no findings, and the rest still stand."""
    out: dict = {"version": 1, "repos": [], "tasks": [], "epics": []}
    views: list[dict] = []
    for key, name, data in repos:
        if data is None:
            out["repos"].append({"key": key, "name": name, "error": "Its tracker could not be read", "findings": []})
            continue
        findings = [
            {
                "uid": f"{key}/{f['bead']}" if f["bead"] else "",
                "rule": f["rule"],
                "what": f["what"],
                "command": f["command"],
                "verb": _verb(f),
            }
            for f in data["findings"]
        ]
        out["repos"].append({"key": key, "name": name, "error": "", "findings": findings})
        # Past the prune horizon a closed bead is only payload weight: the snapshot drops it (its
        # prune finding above stands, built from the untrimmed data), so the stream's diffs remove
        # it like any other gone task.
        data = state.trim_closed(data, days=sweep.OLD.days)
        views.extend(task_view(i, data, key) for i in data["issues"])
    shorts(views)
    out["tasks"] = views
    out["epics"] = epics(views)
    return out


def _agent(i: dict, data: dict, bead: str) -> dict | None:
    """The task's agent as the run record names it, or None with no session to point at."""
    run = data["runs"].get(bead)
    if not run or not run.get("av_session"):
        return None
    harness = run.get("av_harness") or state.harness(i)
    return {"harness": harness, "session": run["av_session"], "label": f"{harness} · {run['av_session'][:4]}"}
