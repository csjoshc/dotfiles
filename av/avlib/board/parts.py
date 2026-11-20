"""The pieces every board page draws: a state's icon and a task's chip (`_icon`, `_chip`), a time
(`_ago`), a bead id (`_code`), and the copy and merge buttons (`_copy`, `_merge_button`). The side
panel and the pages both draw them, so they sit below both. Of the board's modules it imports only
state.
"""

from __future__ import annotations

from html import escape

from avlib import sweep
from avlib.board.state import _LIVE, _STATES, _request, handed, task_state

# One 16px mark per state, drawn with the text colour.
_RING = '<circle cx="8" cy="8" r="6.2"/>'
_ICONS = {
    "ready": _RING + '<circle cx="8" cy="8" r="1.4" fill="currentColor"/>',
    "starting": '<circle cx="8" cy="8" r="6.2" stroke-dasharray="2.4 2.5"/>',
    "waiting": _RING + '<path d="M6.6 6v4M9.4 6v4"/>',
    "held": '<rect x="3.5" y="7.2" width="9" height="6.3" rx="1.3"/><path d="M5.5 7.2V5.4a2.5 2.5 0 0 1 5 0v1.8"/>',
    "working": '<path d="M5 3.4v9.2a.6.6 0 0 0 .9.5l7.3-4.6a.6.6 0 0 0 0-1L5.9 2.9a.6.6 0 0 0-.9.5z"/>',
    "needs_you": _RING + '<path d="M8 4.8v3.8M8 11h.01"/>',
    "failed": _RING + '<path d="M6 6l4 4m0-4-4 4"/>',
    "stopped": _RING + '<rect x="5.9" y="5.9" width="4.2" height="4.2" rx=".6"/>',
    "in_review": '<circle cx="4.5" cy="3.8" r="1.6"/><circle cx="4.5" cy="12.2" r="1.6"/><circle cx="11.5" cy="12.2" r="1.6"/>'
    '<path d="M4.5 5.4v5.2M11.5 10.6V6.6a2 2 0 0 0-2-2H7.4"/>',
    "done": _RING + '<path d="m5.4 8.2 1.8 1.8 3.5-3.7"/>',
    "cancelled": _RING + '<path d="m3.7 12.3 8.6-8.6"/>',
    "more": '<path d="M3.5 8h.01M8 8h.01M12.5 8h.01" stroke-width="2.2"/>',
    "keys": '<rect x="1.75" y="3.75" width="12.5" height="8.5" rx="1.5"/><path d="M4.6 6.7h.01M7 6.7h.01M9.4 6.7h.01M11.8 6.7h.01M5.5 9.5h5"/>',
    "back": '<path d="M12.5 8h-9M7 4.5 3.5 8 7 11.5"/>',
    "stale": '<path d="M8 2.6 14 13H2z"/><path d="M8 6.8v2.8M8 11.3h.01"/>',
    "copy": '<rect x="5.5" y="5.5" width="8" height="8" rx="1.5"/><path d="M3.5 10.5h-.3A1.2 1.2 0 0 1 2 9.3V3.2A1.2 1.2 0 0 1 3.2 2h6.1a1.2 1.2 0 0 1 1.2 1.2v.3"/>',
    "out": '<path d="M6 4.5h5.5V10M11.5 4.5l-7 7"/>',
}


def _icon(name: str, cls: str = "") -> str:
    return (
        f'<svg class="orch-icon {cls}" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" '
        f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{_ICONS[name]}</svg>'
    )


def _mark(name: str) -> str:
    """A state's mark alone, its word in the title: the hub's column heads."""
    return f'<span class="orch-mark" data-state="{name}" title="{_STATES[name]}">{_icon(name)}</span>'


def _chip(i: dict, data: dict) -> str:
    """A task's state as its graph node, its table row, its side panel and its finding show it: the
    mark and the words of `_label`."""
    name = task_state(i, data)
    said = escape(_label(i, data, name))
    return f'<span class="orch-mark orch-badge" data-state="{name}" title="{said}">{_icon(name)}<span class="orch-chip-text">{said}</span></span>'


def _label(i: dict, data: dict, name: str) -> str:
    """What a task's chip says: its state's word, with what it waits on, who holds it, what its agent
    is doing, or why the agent failed."""
    agent = data["agents"].get(i["id"]) or {}
    if name == "waiting":
        if needs := data["blocked"].get(i["id"]):
            return "Waiting on " + ", ".join(n.removeprefix(data["prefix"]) for n in needs)
        until = (i.get("defer_until") or "")[:10]
        return f"Waiting, deferred until {until}" if until else "Waiting, deferred"
    if name == "held":
        return f"Held by {i.get('assignee') or 'someone'}"
    if name == "stopped" and handed(i):
        return "Handed to a terminal"
    if name == "working" and agent.get("detail"):
        return f"Working: {agent['detail']}"
    if name == "failed" and agent.get("cause"):
        return f"Failed: {agent['cause']}"
    if name == "in_review" and _request(agent):
        return "In review, its agent asks a permission"
    if name == "in_review" and agent.get("status") == "failed":
        return "In review, its agent failed" + (f": {agent['cause']}" if agent.get("cause") else "")
    return _STATES[name]


def _ago(stamp: str | None, running: bool = False) -> str:
    """A time the script words as "3h ago". `running` marks the last move of a task someone holds: the
    script flags one that has not moved for `sweep.STALE`."""
    if not stamp:
        return ""
    # The mark the script shows on a held task that has gone quiet; its words are for a reader that sees no icon.
    stale = f'<span class="orch-stale" hidden>{_icon("stale")}<span class="orch-sr">No update in {sweep.STALE.days} days or more. </span></span>' if running else ""
    return f'{stale}<time class="ago" datetime="{escape(stamp)}"{" data-running" if running else ""}>{escape(stamp[:10])}</time>'


def _code(bead: str, prefix: str = "") -> str:
    """A bead id as the board shows it: without the project prefix, the whole id in its title."""
    return f'<code translate="no" title="{escape(bead)}">{escape(bead.removeprefix(prefix))}</code>'


def _merge_button(bead: str, why: str = "") -> str:
    """The button that opens the merge of the pull request a bead tracks. It merges nothing: av's
    bridge reports the press, and the shell's panel, outside this page, shows the pull as the server
    read it, with the Confirm that merges. The button holds the bead and no address or number: the
    server finds the pull by the tracker's own ref (act/landing.py), so nothing this page says names one.
    `why` is the reason no merge can run here (passkey.available): the button is disabled and says it."""
    label = f"Merge the pull request of {bead}: {why or 'the panel asks you to confirm'}"
    off = f' disabled title="{escape(why)}"' if why else ""
    return (
        f'<button class="orch-copy orch-primary" type="button" data-av-ask="merge" data-bead="{escape(bead)}"{off} '
        f'aria-label="{escape(label)}">Merge</button>'
    )


def _pull_chip(i: dict, data: dict) -> str:
    """The mark a graph node and a table row carry for the pull request a task tracks, so the task
    with something to merge is found without opening each one: filled when the pull can be merged
    now, plain while it is a draft. A merged or closed pull is the task's history and gets none."""
    pull = data["pulls"].get(i["id"])
    if not pull or pull["state"] not in ("open", "draft") or i.get("status") not in _LIVE:
        return ""
    ready = _mergeable(i, data)
    says = "ready to merge" if ready else "a draft"
    return (
        f'<span class="orch-pull{" orch-pull-ready" if ready else ""}" title="PR #{pull["number"]}, {says}">'
        f'PR #{pull["number"]}{" · merge" if ready else " · draft"}</span>'
    )


def _mergeable(i: dict, data: dict) -> bool:
    """Whether the board offers to merge this task's pull request: the task is live and the pull is
    open and not a draft (pulls.py tells those apart)."""
    pull = data["pulls"].get(i["id"])
    return bool(pull) and pull["state"] == "open" and i.get("status") in _LIVE


def _copy(text: str, label: str, shown: str) -> str:
    """A button that copies `text`: an id or a command to run by hand."""
    return f'<button class="orch-copy" type="button" data-copy="{escape(text)}" aria-label="{escape(label)}">{shown}</button>'
