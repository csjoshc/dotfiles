"""The board page's events: the views the server last published per repo, and what turns a look,
a watched snapshot or an agent's activity entry into the events `views.EVENTS` names.

Every event is published to the subscribers of the board page (`deliver.publish` under its signed
id); the board page hears `task`, `agent`, `permission`, `removed`, `repo` and `activity`, never a
reload. The views last published per repo key are kept here (`_LAST`): a look's shaped data is
diffed against them and each change is one event, so a second look of the same board sends nothing.
It reads `board_repos.gather()` and the names it shares with the other board routes; nothing in
`board_posts` calls it.
"""

from __future__ import annotations

import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import board, core, deliver, view_changes, views
from avlib.routes import board_repos

# What the board page was last told of each repo: {key: {"repo": <a snapshot repo entry>, "tasks":
# {uid: the view published}}}. The diff of a look runs against it, and the new views take its place.
_LAST: dict[str, dict[str, Any]] = {}
_LOCK = threading.Lock()


def looked(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """A `LOOKED` listener (act/hooks.py): the server's look at `project`'s board shaped `data`;
    publish the changes to the board page's subscribers. It never calls `changed`: a look listener
    that asks for a refresh on every look loops the refresh."""
    repo = _repo(project)
    if repo is not None:
        _settled(repo[0], repo[1], data)


def watched(project: Path) -> None:
    """watch_loop's notice that `project`'s snapshot.txt moved on disk: a watcher process or a press
    refreshed the board. Collect that repo once and publish the changes — while the board page has
    a subscriber. With none the collect would be for no one: the snapshot a new connection opens
    with carries all of it. A collect that fails is said in the log, and the watch's other repos
    still publish."""
    signed = _signed()
    if not signed or not deliver.SUBSCRIBERS.get(signed):
        return
    repo = _repo(project)
    if repo is None:
        return
    try:
        got = board.collect(project)
        _settled(repo[0], repo[1], got[1] if got else None)
    except Exception as e:  # whatever it is, the next change or the round tries this repo again
        print(f"av: the board of {project} was not collected: {e!r}", flush=True)


def activity(project: str, bead: str, entry: dict[str, Any]) -> None:
    """The one listener `acp.listen` sets (server.py): an agent's activity entry, published whole —
    `id` included, the client's store replaces a streamed row by it — under its task's uid. An
    entry of a repo the board does not hold goes nowhere."""
    repo = _repo(Path(project))
    if repo is None:
        return
    signed = _signed()
    if signed:
        deliver.publish(signed, "activity", {"uid": f"{repo[0]}/{bead}", "entry": entry})


def snapshot() -> dict[str, Any]:
    """The `snapshot` a connection to the board page's stream opens with: the views last published,
    when the server has them for every registered repo, else collected (routes/shell.py's _sse)."""
    found = board.registered()
    with _LOCK:
        if _LAST and set(found.values()) <= set(_LAST):
            tasks = [view for key in found.values() for view in _LAST[key]["tasks"].values()]
            return {
                "version": 1,
                "repos": [_LAST[key]["repo"] for key in found.values()],
                "tasks": tasks,
                "epics": views.epics(tasks),
            }
    return views.snapshot(board_repos.gather())


def _repo(project: Path) -> tuple[str, str] | None:
    """(key, name) of the repo `project` is, as the board's routes name it, or None when its own
    board is not among av's pages."""
    found = board.registered()
    real = os.path.realpath(project)
    match = next((p for p in found if os.path.realpath(p) == real), None)
    return (found[match], board_repos._names(found)[match]) if match is not None else None


def _signed() -> str | None:
    """The signed id of the board page, while it is among av's pages."""
    page_id = board.hub_page()
    return core.sign(page_id) if page_id else None


def _settled(key: str, name: str, data: dict | None) -> None:
    """Diff the repo `key`'s shaped `data` (None when its tracker gave no answer) against the views
    the board page was last published of it, publish each change, and keep the new views as the
    last published. A `repo` event goes out when the repo's error or findings differ."""
    snap = views.snapshot([(key, name, data)])
    entry = snap["repos"][0]
    new = {v["uid"]: v for v in snap["tasks"]}
    raw = {uid: view["short"] for uid, view in new.items()}
    with _LOCK:
        old = _LAST.get(key)
        # A card's element slug is unique across the repos: views.shorts resolves one two repos'
        # views share on both, over the slugs as they were taken — so the stored views' `short` is
        # put back to its raw first, the resolution they would already carry showing no collision.
        others = [v for k, repo in _LAST.items() if k != key for v in repo["tasks"].values()]
        for k, repo in _LAST.items():
            if k != key:
                for uid, view in repo["tasks"].items():
                    view["short"] = repo["raw"][uid]
        views.shorts([*others, *new.values()])
        events = view_changes.changes(old["tasks"] if old else {}, new)
        if old is None or old["repo"]["error"] != entry["error"] or old["repo"]["findings"] != entry["findings"]:
            events.append(("repo", {"repo": entry}))
        _LAST[key] = {"repo": entry, "tasks": new, "raw": raw}
        signed = _signed()
        if signed:
            for event, payload in events:
                deliver.publish(signed, event, payload)
