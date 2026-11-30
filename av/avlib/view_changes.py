"""`changes(old, new)`: the events between two sets of task views, each a map of uid to view.

`task`, `agent` and `permission` carry `{"task": <the new view>}`; `removed` carries `{"uid": uid}`.
Pure: it compares and names, and imports nothing.
"""

from __future__ import annotations

from typing import Any

# What an agent's status may move while the bead itself did not: a diff among these alone is an
# `agent` event. `request` is one of them — a request going, or changing under one id — but a view
# that gains a request id it did not have is a `permission` event, asked before this.
_AGENT = ("state", "column", "label", "line", "agent", "actions", "primary", "request")


def changes(old: dict[str, dict[str, Any]], new: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """The `(event, payload)` list between `old` and `new`, in the order the new views stand:
    `removed` for a uid that is gone, `task` for a uid that is new or whose bead fields moved,
    `permission` when a view gains a request id it did not have, and `agent` when only the
    agent-driven fields differ. A view that did not change sends nothing."""
    events: list[tuple[str, dict[str, Any]]] = []
    for uid in old:
        if uid not in new:
            events.append(("removed", {"uid": uid}))
    for uid, view in new.items():
        was = old.get(uid)
        if was == view:
            continue
        if was is None:
            events.append(("task", {"task": view}))
            continue
        ask = (view.get("request") or {}).get("id")
        if ask is not None and ask != (was.get("request") or {}).get("id"):
            events.append(("permission", {"task": view}))
            continue
        bead = (set(view) | set(was)) - set(_AGENT)
        events.append(("agent" if all(view.get(f) == was.get(f) for f in bead) else "task", {"task": view}))
    return events
