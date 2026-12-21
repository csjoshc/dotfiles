"""The board page's live stream: the views last published per repo, and the events a look, a watched
snapshot or an agent's activity entry turns into.

Every event is published to the subscribers of the board page (`deliver.publish` under its signed
id); the board page hears `task`, `agent`, `permission`, `removed`, `repo` and `activity`, never a
reload. The views last published per repo key are kept here (`_LAST`): a look's shaped data is
diffed against them and each change is one event, so a second look of the same board sends nothing.
A snapshot.txt that moved while the page had no subscriber is recorded (`_STALE`) and collected when
the next connection opens. What is kept of a repo no longer registered is dropped.
It reads the one board's repos from board/joined.py; the stream route (routes/shell.py's _sse) opens
with `open_stream`'s snapshot, and the server wires `looked`, `watched` and `activity`. A snapshot carries
`views.rules()`, as board.json does.
"""

from __future__ import annotations

import os
import queue
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import core, deliver, view_changes, views
from avlib.board import joined, repos
from avlib.board.reviews import REVIEW


def _register_board_events() -> None:
    """Register views' event names with deliver, called at each publishing entry below.

    The board page's event names are deliver's to take (publish) but views' to name, and this
    module reads both. Registration happens here, at the entries that publish (visibility,
    activity, _publish_open), not at import: importing this module alone changes no deliver state,
    and no publish through this module can precede its registration.
    """
    deliver.register_board_events(views.EVENTS)

# What the board page was last told of each repo: {key: {"repo": <a snapshot repo entry>, "tasks":
# {uid: the view published}}}. The diff of a look runs against it, and the new views take its place.
_LAST: dict[str, dict[str, Any]] = {}
# The keys of the repos whose snapshot.txt moved while the board page had no subscriber: a move no
# one hears costs no collect at the time, and each is collected once for the next connection's
# snapshot.
_STALE: set[str] = set()
# Repo keys currently being collected by `_fill`: a concurrent `open_stream` waits on the event
# instead of reading a stale `_LAST` snapshot while the first connection's collect is in flight.
_FILLING: dict[str, threading.Event] = {}
# Queues marked opening by `subscribe()` until their opening snapshot is put: a stale fill's diff
# events go to already-open subscribers only, never ahead of an opening stream's snapshot.
_OPENING: set[queue.Queue] = set()
_LOCK = threading.Lock()
_FILL_WAIT = 20.0
# The epic lanes last published: an epic's first child makes a lane, and the client is told of it
# without a reload.
_EPICS: list[dict[str, Any]] = []
# What the board page was last told of a restart and of the versions serving: a restart event when it
# changes, and in every opening snapshot.
_VISIBLE: dict[str, Any] = {"restart": {"state": "idle", "version": "", "reason": ""}, "serving": []}


def visibility(notice: dict[str, str], serving: list[str]) -> None:
    """The restart notice and the versions serving now, from the server's watch: kept for the next
    opening snapshot, and published to the board page as one `restart` event when it changed."""
    global _VISIBLE
    _register_board_events()
    now = {"restart": notice, "serving": serving}
    if now == _VISIBLE:
        return
    _VISIBLE = now
    signed = _signed()
    if signed:
        deliver.publish(signed, "restart", now)


# Reconnect after repeated invalidations instead of labelling a stale gather as current.
FALLBACK_TRIES = 3


def looked(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """A `LOOKED` listener (act/hooks.py): the server's look at `project`'s board shaped `data`;
    publish the changes to the board page's subscribers. It never calls `changed`: a look listener
    that asks for a refresh on every look loops the refresh."""
    repo = _repo(project)
    if repo is not None:
        deliver.fill_delivery(data)
        _settled(repo[0], repo[1], data)


def watched(project: Path) -> None:
    """watch_loop's notice that `project`'s snapshot.txt moved on disk: a watcher process or a press
    refreshed the board. While the board page has a subscriber, collect that repo once and publish
    the changes. With none the collect would be for no one: the move is recorded, and the snapshot a
    new connection opens with collects the repo (`_STALE`). A collect the tracker does not answer
    publishes nothing and leaves the kept views as they were. One that fails is said in the log, and
    the watch's other repos still publish."""
    repo = _repo(project)
    if repo is None:
        return
    signed = _signed()
    if not signed or not deliver.SUBSCRIBERS.get(signed):
        with _LOCK:
            _STALE.add(repo[0])
        return
    try:
        got = joined.collected(project)
    except Exception as e:  # whatever it is, the next change or the round tries this repo again
        print(f"av: the board of {project} was not collected: {e!r}", flush=True)
        return
    if got is not None:
        deliver.fill_delivery(got[1])
        _settled(repo[0], repo[1], got[1])


def activity(project: str, bead: str, entry: dict[str, Any]) -> None:
    """The one listener `acp.listen` sets (server.py): an agent's activity entry, published whole —
    `id` included, the client's store replaces a streamed row by it — under its task's uid. `bead`
    is the name acp holds the agent under, which for a task's reviewer is `<bead>:review`, a uid no
    card has: its entry goes under the task's too, marked `who: "reviewer"`, and the task's own
    agent's carries no mark. An entry of a repo the board does not hold goes nowhere."""
    _register_board_events()
    key = repos.key_of(Path(project))
    if key is None:
        return
    signed = _signed()
    if not signed:
        return
    if bead.endswith(REVIEW):
        bead, entry = bead.removesuffix(REVIEW), {**entry, "who": "reviewer"}
    deliver.publish(signed, "activity", {"uid": f"{key}/{bead}", "entry": entry})


def subscribe(signed: str) -> queue.Queue:
    """Make a new subscriber visible to publishers only as an opening stream."""
    with _LOCK:
        q = deliver.subscribe(signed)
        _OPENING.add(q)
        return q


def open_stream(q: queue.Queue) -> None:
    """Put on a connection's queue `q` the `snapshot` it opens with (routes/shell.py's _sse): the views
    last published — for a repo they do not cover, or whose snapshot.txt moved while the page had no
    subscriber, a fresh collect kept for the looks after it to diff against. It is built and put under
    _LOCK, so a look's events published under it reach `q` after the snapshot, never before it to be
    undone by it. `q` must come from `subscribe()`, which marks it opening; a full `q` raises
    queue.Full, and a board that changed during every gather raises ConnectionAbortedError."""
    try:
        found = repos.registered()
        _fill(found)
        _enqueue_snapshot(found, q)
    finally:
        with _LOCK:
            _OPENING.discard(q)


def _enqueue_snapshot(found: dict[Path, str], q: queue.Queue) -> None:
    """Read the revision and enqueue under one lock so a newer diff cannot pass the snapshot.
    A fallback gather reads every repo from disk outside the lock. Retry if a look intervenes."""
    def enqueue(snapshot: dict[str, Any]) -> None:
        q.put_nowait(("snapshot", {**snapshot, "revision": views.revision(), **_VISIBLE}))
        _OPENING.discard(q)

    for _ in range(FALLBACK_TRIES):
        with _LOCK:
            if set(found.values()) <= set(_LAST):
                tasks = [view for key in found.values() for view in _LAST[key]["tasks"].values()]
                enqueue({
                    "version": 1,
                    "repos": [_LAST[key]["repo"] for key in found.values()],
                    "tasks": tasks,
                    "epics": views.epics(tasks),
                    "rules": views.rules(),
                })
                return
            revision = views.revision()
        rows = joined.gather()
        for _, _, data in rows:
            if data is not None:
                deliver.fill_delivery(data)
        gathered = {**views.snapshot(rows), "rules": views.rules()}
        with _LOCK:
            if views.revision() == revision:
                enqueue(gathered)
                return
    raise ConnectionAbortedError("board changed during every snapshot gather")


def _fill(found: dict[Path, str]) -> None:
    """Drop what repos no longer registered left in _LAST and _STALE, then collect once — through
    joined's kept snapshot texts — each repo the kept views do not cover: one never told of, or
    one whose snapshot.txt moved while the page had no subscriber (`_STALE`). Concurrent callers
    wait on any in-flight collect (`_FILLING`) before `open_stream` reads `_LAST`, so a second
    stream never reads a stale snapshot while the first is still collecting. A stale refresh's
    diff events also go to subscribers that already hold a snapshot, never to a stream still in
    `open_stream`. A tracker that gives no answer keeps the views as they were, and `open_stream`
    answers for it by `gather`."""
    needed, claimed, waiting = _claim_fills(found, joined.names(found))
    try:
        for (project, key, name, was), (_, ev) in zip(needed, claimed, strict=True):
            _collect_one(project, key, name, was, ev)
    finally:
        _release_fills(claimed)
    for ev in waiting:
        ev.wait(_FILL_WAIT)


def _claim_fills(
    found: dict[Path, str], names: dict[Path, str]
) -> tuple[list[tuple[Path, str, str, dict[str, Any] | None]], list[tuple[str, threading.Event]], list[threading.Event]]:
    """Prune gone repos, record in-flight events for repos this call will collect, and return
    `(needed, claimed, waiting)` under `_LOCK`."""
    claimed: list[tuple[str, threading.Event]] = []
    with _LOCK:
        keys = set(found.values())
        for gone in set(_LAST) - keys:
            _LAST.pop(gone)
        _STALE.intersection_update(keys)
        waiting = [ev for k, ev in _FILLING.items() if k in keys]
        needed = [
            (project, key, names[project], _LAST.get(key))
            for project, key in found.items()
            if (key not in _LAST or key in _STALE) and key not in _FILLING
        ]
        for _, key, _, _ in needed:
            _STALE.discard(key)
            ev = threading.Event()
            _FILLING[key] = ev
            claimed.append((key, ev))
    return needed, claimed, waiting


def _collect_one(project: Path, key: str, name: str, was: dict[str, Any] | None, ev: threading.Event) -> None:
    """Collect one repo outside `_LOCK`, apply its snapshot under `_LOCK`, and signal `ev`."""
    try:
        got = joined.collected(project)
    except Exception as e:  # whatever it is, the next connection tries this repo again
        print(f"av: the board of {project} was not collected: {e!r}", flush=True)
        got = None
    if got is not None:
        deliver.fill_delivery(got[1])
    with _LOCK:
        if got is None:
            _STALE.add(key)
        elif _LAST.get(key) is was:  # else a look or a watch kept newer views while this one collected
            events = _keep(key, name, got[1])
            if was is not None and events:
                _publish_open(events)
        if _FILLING.get(key) is ev:
            _FILLING.pop(key, None)
    ev.set()


def _release_fills(claimed: list[tuple[str, threading.Event]]) -> None:
    """Release any claimed `_FILLING` entries aborted before `_collect_one` finished, re-marking
    them stale and waking any waiting streams."""
    leftover: list[threading.Event] = []
    with _LOCK:
        for key, ev in claimed:
            if _FILLING.get(key) is ev:
                _FILLING.pop(key, None)
                _STALE.add(key)
                leftover.append(ev)
    for ev in leftover:
        ev.set()


def _publish_open(events: list[tuple[str, dict]]) -> None:
    """Deliver diff `events` to subscribers that already hold a snapshot,
    skipping queues still opening whose snapshot will carry the new views itself.
    The caller holds _LOCK."""
    _register_board_events()
    signed = _signed()
    if not signed:
        return
    if not _OPENING:
        for event, payload in events:
            deliver.publish(signed, event, payload)
        return
    with deliver.LOCK:
        subs = [sub for sub in deliver.SUBSCRIBERS.get(signed, []) if sub not in _OPENING]
    for sub in subs:
        for event, payload in events:
            try:
                sub.put_nowait((event, payload))
            except queue.Full:
                deliver.unsubscribe(signed, sub)
                break


def _repo(project: Path) -> tuple[str, str] | None:
    """(key, name) of the repo `project` is, as the board's routes name it, or None when its own
    board is not among av's pages."""
    found = repos.registered()
    real = os.path.realpath(project)
    match = next((p for p in found if os.path.realpath(p) == real), None)
    return (found[match], joined.names(found)[match]) if match is not None else None


def _signed() -> str | None:
    """The signed id of the board page, while it is among av's pages."""
    page_id = repos.hub_page()
    return core.sign(page_id) if page_id else None


def _settled(key: str, name: str, data: dict) -> None:
    """Diff the repo `key`'s shaped `data` against the views the board page was last published of
    it, publish each change, and keep the new views as the last published. A `repo` event goes out
    when the repo's error or findings differ."""
    with _LOCK:
        _publish_open(_keep(key, name, data))


def _keep(key: str, name: str, data: dict) -> list[tuple[str, dict]]:
    """The events between the views last published of `key` and the snapshot of its `data`, which
    takes their place. The caller holds _LOCK, and publishes the events or not: a collect made for
    a connection's snapshot is told by the snapshot itself."""
    global _EPICS
    snap = views.snapshot([(key, name, data)])
    entry = snap["repos"][0]
    new = {v["uid"]: v for v in snap["tasks"]}
    raw = {uid: view["short"] for uid, view in new.items()}
    old = _LAST.get(key)
    # A card's element slug is unique across the repos: views.shorts resolves one two repos'
    # views share on both, over the slugs as they were taken — so the stored views' `short` is
    # put back to its raw first, the resolution they would already carry showing no collision.
    # A copy replaces the stored view: a payload already published must not change under it.
    before = [v for k, repo in _LAST.items() if k != key for v in repo["tasks"].values()]
    told = [v["short"] for v in before]
    others = []
    for k, repo in _LAST.items():
        if k != key:
            for uid, view in repo["tasks"].items():
                raw_view = {**view, "short": repo["raw"][uid]}
                repo["tasks"][uid] = raw_view
                others.append(raw_view)
    views.shorts([*others, *new.values()])
    events = view_changes.changes(old["tasks"] if old else {}, new)
    # A collision this repo made or ended moves another repo's short too: its card is told again.
    events += [("task", {"task": v}) for v, was in zip(others, told, strict=True) if v["short"] != was]
    if old is None or old["repo"]["error"] != entry["error"] or old["repo"]["findings"] != entry["findings"]:
        events.append(("repo", {"repo": entry}))
    _LAST[key] = {"repo": entry, "tasks": new, "raw": raw}
    # An epic's first child makes its lane: the lanes are told of whole, and the client draws them
    # without a reload. Comparing the union keeps a look that changed none of them quiet.
    lanes = views.epics([view for repo in _LAST.values() for view in repo["tasks"].values()])
    if lanes != _EPICS:
        events.append(("epics", {"epics": lanes}))
        _EPICS = lanes
    sequence = views.next_revision()
    for _, payload in events:
        payload["revision"] = sequence
    return events
