"""Delivery: a subject's thread, the session bound to it, and the pages that watch it.

What the listeners in routes/ do once a request is let in: open a page for a subject (show), file
requests on its thread and post them to the bound session (submit_requests, try_flush), take the agent's
phases back (respond), and tell the open pages (publish). Nothing here reads a socket.
"""

from __future__ import annotations

import os
import queue
import secrets
import sys
import threading
import urllib.parse
from collections.abc import Iterable, Mapping, Set
from pathlib import Path
from typing import Any

from avlib import content, core, harness, kinds, proxy, registry, render, subjects, threads
from avlib.acp import supervisor
from avlib.board import paths, repos

SUBSCRIBERS: dict[str, list[queue.Queue]] = {}
LOCK = threading.Lock()
FLUSH = threading.Lock()
FILING = threading.Lock()


# Events one open page may have waiting. A page whose connection takes nothing (a laptop asleep) would
# otherwise gather every event, each `doc` one a whole rendered document, for as long as the server runs.
BACKLOG = 64


# The events a page is sent. Its client (client/shell.js) listens for each by name, and
# tests/av/contract_test.py holds the two lists equal. The board page's client listens for
# views.EVENTS instead: routes/board_stream registers those names here at its publishing
# entries (register_board_events, called by board_stream before it publishes), and publish
# takes them too, and no other name.
EVENTS = ("thread", "doc", "reload", "thoughts", "theme")

# The board page's event names, registered by routes/board_stream at its publishing
# entries: empty until then, so a deliver with no board publishing takes the shell's
# names only, and board_stream's own publishes always register first.
_BOARD_EVENTS: tuple[str, ...] = ()


def register_board_events(events: Iterable[str]) -> None:
    """routes/board_stream registers views.EVENTS here at its publishing entries, so publish
    takes the board page's names without deliver reading views. Importing board_stream
    alone registers nothing."""
    global _BOARD_EVENTS
    _BOARD_EVENTS = tuple(events)


def publish(signed: str, event: str, data: dict[str, Any], *,
            exclude: Set[queue.Queue] = frozenset()) -> None:
    if event not in EVENTS and event not in _BOARD_EVENTS:
        raise ValueError(f"no page listens for {event}")
    with LOCK:
        subs = [q for q in SUBSCRIBERS.get(signed, []) if q not in exclude]
    for q in subs:
        try:
            q.put_nowait((event, data))
        except queue.Full:
            # Dropped: its stream ends at its next write, and the page connects again to a whole snapshot.
            unsubscribe(signed, q)


def publish_all(event: str, data: dict[str, Any]) -> None:
    """Tell every open page, for a choice that is one for all of them (the theme): each page's queue
    gets it through publish, which refuses an event no page listens for."""
    with LOCK:
        signed = list(SUBSCRIBERS)
    for page in signed:
        publish(page, event, data)


def subscribe(signed: str) -> queue.Queue:
    """The queue of one open page: what publish() puts there is what that page is sent."""
    q: queue.Queue = queue.Queue(BACKLOG)
    with LOCK:
        SUBSCRIBERS.setdefault(signed, []).append(q)
    return q


def unsubscribe(signed: str, q: queue.Queue) -> None:
    with LOCK:
        subs = SUBSCRIBERS.get(signed)
        if subs and q in subs:
            subs.remove(q)
            if not subs:
                del SUBSCRIBERS[signed]


def thread_key(row: str) -> str:
    """The key a page's thread and its binding are kept under, given the page's row. A file's is the
    row itself. An app's row holds its address as it was opened, and the key holds the one spelling
    of it (subjects.one), so every spelling of an app reaches one thread."""
    return subjects.spell(subjects.one(subjects.read(row)))


def page_threads() -> dict[str, str]:
    """Every page av has opened, by its signed id, with the key of the thread it shows: one read of
    the page registry."""
    return {core.sign(pid): thread_key(row) for pid, row in registry.load_pages().items()}


def kept_subjects(
    threads_of_pages: Mapping[str, str] | None = None, held: Mapping[str, Any] | None = None
) -> set[str]:
    """Every subject av keeps a thread under: one a page shows, or one a session is bound to.
    `threads_of_pages` is what `page_threads` answered and `held` what `registry.load` did, for a
    caller that has read them already."""
    shown = page_threads() if threads_of_pages is None else threads_of_pages
    return set(shown.values()) | set((registry.load() if held is None else held)["files"])


def publish_thread(subject: str) -> None:
    """Push the thread snapshot to every open page of this thread."""
    for signed, key in page_threads().items():
        if key == subject:
            publish(signed, "thread", thread_snapshot(subject))


def reach(subject: str, data: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]] | None:
    """The session a file is bound to and its registry row, if a request can get to it. `data` is a
    registry read the caller already has."""
    data = registry.load() if data is None else data
    sid = data["files"].get(subject)
    row = data["sessions"].get(sid) if sid else None
    return (sid, row) if sid and row and harness.reachable(sid, row) else None


def _pull_harness(session_id: str | None, name: str | None) -> bool:
    """Whether a harness takes requests at its turn boundaries (a pull harness's hook) rather than by a
    post. A session this server holds over ACP takes a post as a prompt, whatever its harness."""
    return name in harness.PULL and not (session_id and supervisor.holds(session_id))


def _pulls(target: tuple[str, dict[str, Any]] | None) -> bool:
    """Whether the session `reach` found pulls: a reachable one is what a flush can deliver to."""
    if not target:
        return False
    return _pull_harness(target[0], target[1].get("harness"))


def thread_snapshot(subject: str) -> dict[str, Any]:
    data = registry.load()
    target = reach(subject, data)
    # The harness still says how it takes requests when its session is gone: the panel must not call
    # a pull harness's waiting entry sent just because a hook once took it, or its process died since.
    is_pull = _pull_harness(data["files"].get(subject), registry.harness_of(subject, data))
    snap = threads.Thread(subject).snapshot(bool(target))
    # Who answers there, and which session it is: the page names both, and keeps the harness once
    # the session's row is gone (registry.harness_of).
    snap["harness"] = registry.harness_of(subject, data)
    snap["boundSession"] = data["files"].get(subject)
    snap["agentPulls"] = _pulls(target)
    # The harness-level flag, apart from whether it is reachable now: the banner is about how the
    # harness takes requests, not whether its process is up.
    snap["harnessPulls"] = is_pull
    # The word the panel shows, decided here where the harness is known: a pull harness's request is
    # held to its next turn, never sent (threads.label).
    for request in snap["requests"].values():
        request["state"] = threads.label(request["status"], is_pull)
    return snap


def _label(subject: str) -> str:
    """Which of the two frozen headers a thread's message starts with: `doc` for a markdown file,
    `page` for an HTML file or an app."""
    read = subjects.read(subject)
    return "page" if isinstance(read, subjects.App) else render.kind_of(Path(read.path))


def try_flush(subject: str) -> bool:
    """Deliver every held request to the bound session. Returns whether the session can be
    reached; a pull harness's requests stay held until its next hook takes them, unless this server holds
    its session over ACP. The caller tells the open pages (publish_thread), once, with whatever else it
    changed."""
    target = reach(subject)
    # One flush at a time: a second one that read the journal between this one's post and its
    # `delivered` line would post the same requests again.
    with FLUSH:
        th = threads.Thread(subject)
        held = th.held()
        if not target or not held or _pulls(target):
            return bool(target)
        try:
            harness.post(*target, threads.outgoing(th, _label(subject)))
        except OSError:
            return False
        th.mark_delivered([r.id for r in held])
    return True


def canonical(subject: str) -> str:
    """One thread per file means one spelling: /tmp is /private/tmp on macOS."""
    return os.path.realpath(subject)


def row_of(named: Mapping[str, Any]) -> str:
    """The row of a page for what a call to the API names: a file by `path`, or an app by `url` and
    the `project` directory it is opened from. An app is admitted here, before any row is written or
    looked for: its address is the origin proxy.upstream_origin built from what it checked, never
    the URL as it was typed. ValueError for an app av may not forward to, or one with no project."""
    if "url" not in named:
        if not isinstance(named.get("path"), str):
            raise core.Refused("path must be the path of a file")
        return canonical(named["path"])
    url, project = named["url"], named.get("project")
    origin = proxy.upstream_origin(url, core.ports()) if isinstance(url, str) else None
    if origin is None:
        raise core.Refused(
            f"{url} is not an app av can show: one is http:// on localhost, 127.x.x.x or [::1], and no port of av's own"
        )
    if not isinstance(project, str) or not os.path.isabs(project):
        raise core.Refused("an app is opened from a project: `project` must be the whole path of its directory")
    return subjects.spell(subjects.App(canonical(project), origin))


def route_of(url: str) -> str:
    """Where in an app a URL points: its path, query and fragment. They are no part of the subject;
    the page's frame opens at them."""
    parts = urllib.parse.urlsplit(url)
    query = f"?{parts.query}" if parts.query else ""
    fragment = f"#{parts.fragment}" if parts.fragment else ""
    return f"{parts.path or '/'}{query}{fragment}"


def thread_of(named: Mapping[str, Any]) -> str:
    """The key of the thread a call to the API names. A file's thread is there for the asking. An
    app's is there once a page was opened for it from that project: any other is refused with the
    projects that have a thread for the app's origin, and none of those is tried in its place."""
    key = thread_key(row_of(named))
    app = subjects.read(key)
    if not isinstance(app, subjects.App):
        return key
    opened = {thread_key(row) for row in registry.load_pages().values()}
    if key in opened:
        return key
    url = subjects.shown(app)
    others = (subjects.read(other) for other in opened)
    projects = sorted(other.project for other in others if isinstance(other, subjects.App) and other.origin == url)
    if not projects:
        raise core.Refused(f"no thread for {url} in any project: av page {url} opens one")
    lines = [f"no thread for {url} in {app.project}. Run this from a project that has one:", *projects]
    raise core.Refused("\n  ".join(lines))


def submit_requests(subject: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """File several requests and deliver them as one message, so comments drafted together
    reach the agent in one turn. Every item is checked before any is written: by the kinds registry,
    and its replyTo against the thread, which the registry does not read.

    An item may carry the `id` its sender made for it. One the thread has was sent before (a double
    press, a reload while the answer was on its way): it is not filed or sent again, and its entry in
    the answer is the request as it stands, so a repeat reads as a success."""
    return send_filed(subject, file_requests(subject, items))


def file_requests(subject: str, items: list[dict[str, Any]]) -> list[threads.Request]:
    """Append to the journal while a caller can still protect a related write."""
    kinds.check(items)
    # One filing at a time: a second one that read the journal before this one wrote would not find the
    # ids there, and would file them again. Let go before the flush, which takes FLUSH: never both.
    with FILING:
        th = threads.Thread(subject)
        for item in items:
            reply_to = item.get("replyTo")
            # Checked before the batch is written, so an item cannot answer an earlier item of its own batch.
            if reply_to is not None and (not isinstance(reply_to, str) or reply_to not in th.requests):
                raise core.Refused("replyTo must name a request of this thread")
        return [th.add_request(i["kind"], i["text"], i.get("args"), i.get("replyTo"), i.get("id")) for i in items]


def send_filed(subject: str, filed: list[threads.Request]) -> dict[str, Any]:
    """Reach the session and its pages after dropping the filing locks."""
    connected = try_flush(subject)
    publish_thread(subject)
    requests = [{"id": r.id, "kind": r.kind, "status": r.status} for r in filed]
    return {"requests": requests, "agentConnected": connected}


def submit_request(
    subject: str, kind: str, text: str, args: dict[str, Any] | None = None, reply_to: str | None = None
) -> dict[str, Any]:
    result = submit_requests(subject, [{"kind": kind, "text": text, "args": args, "replyTo": reply_to}])
    return {"request": result["requests"][0], "agentConnected": result["agentConnected"]}


def respond(subject: str, phase: str, ids: list[str], text: str | None) -> None:
    # What the API hands over is whatever a body held: checked before the journal is written.
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or not isinstance(text, str | None):
        raise core.Refused("a response names its requests as a list of ids, and its text is text")
    th = threads.Thread(subject)
    unknown = [i for i in ids if i not in th.requests]
    if unknown:
        raise core.Refused(f"unknown request ids: {', '.join(unknown)}")
    th.phase(ids, phase, text)
    publish_thread(subject)


def pending(subject: str) -> list[dict[str, Any]]:
    """Each unfinished request, with `args`: what a comment points at, which its `text` does not say.
    An agent that asks after a restart has no delivered message to read that in."""
    th = threads.Thread(subject)
    return [{"id": r.id, "kind": r.kind, "status": r.status, "text": r.text, "args": r.args} for r in th.unfinished()]


def held_count(subject: str) -> int:
    """How many of a subject thread's requests are held on it, waiting for its session to take them."""
    return len(threads.Thread(subject).held())


def fill_delivery(data: dict[str, Any]) -> None:
    """The held count on each handed task's delivery in a collect's `data`, in place: `collect`
    names the harness and the thread, and the count is read here, where the journals are read. One
    subject whose journal cannot be read keeps no held (its chip hides); the rest still fill."""
    for sent in data.get("delivery", {}).values():
        if "subject" not in sent:
            continue
        try:
            sent["held"] = held_count(sent["subject"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
            # Stderr, not stdout: `av task --json` fills delivery before printing its one JSON
            # object there, and the server log takes the same stream.
            print(f"av: the held count for {sent['subject']} was not read: {err!r}", file=sys.stderr, flush=True)


def thread_rows() -> list[dict[str, Any]]:
    """Every thread, for `av threads`: its subject as shown, the session it's bound to,
    request counts by status and when it last spoke."""
    data = registry.load()
    page_count: dict[str, int] = {}
    for row in registry.load_pages().values():
        key = thread_key(row)
        page_count[key] = page_count.get(key, 0) + 1
    rows = []
    for subject in sorted(set(page_count) | set(data["files"])):
        th = threads.Thread(subject)
        counts: dict[str, int] = {}
        last: str | None = None
        for r in th.requests.values():
            counts[r.status] = counts.get(r.status, 0) + 1
            last = max(last, r.at) if last else r.at
        sid = data["files"].get(subject)
        sess = data["sessions"].get(sid) if sid else None
        reachable = False
        if sid and sess:
            try:
                reachable = harness.reachable(sid, sess)
            except (KeyError, OSError):
                pass  # a row missing what reach() reads is as good as dead
        rows.append(
            {
                "subject": subjects.names(subject)[0],
                "key": subject,
                "agent": sess.get("harness") if sess else None,
                "reachable": reachable,
                "pane": sess.get("rex_block") if sess else None,
                "pages": page_count.get(subject, 0),
                "requests": counts,
                "last": last,
            }
        )
    return rows


def handle_hook(event: str, identity: registry.SessionIdentity) -> list[str]:
    """Note the session, then hand it the held requests of its files. Returns what the hook
    puts in the agent's context: a line per flushed file, or for a pull harness the
    requests themselves, which count as delivered once returned."""
    if event == "SessionEnd":
        registry.drop_session(identity.session_id)
        return []
    registry.note_session(identity)
    pull = identity.harness in harness.PULL
    if event not in ("SessionStart", "UserPromptSubmit") and not (pull and event == "Stop"):
        return []
    notices = []
    for subject in registry.held_files_for(identity.session_id, identity.rex_block):
        th = threads.Thread(subject)
        held = th.held()
        if not held:
            continue
        # The registry decides which session a note is bound to, as it does for a page opening one.
        registry.bind(subject, identity.session_id)
        if pull:
            notices.append(threads.outgoing(th, _label(subject)))
            th.mark_delivered([r.id for r in held])
            publish_thread(subject)
        elif try_flush(subject):
            publish_thread(subject)
            notices.append(f"av: delivered {len(held)} held request(s) for {subjects.names(subject)[0]}")
    return notices


def pane_session(rex_block: str, agent: str | None) -> tuple[str | None, list[str]]:
    """registry.resolve_pane, except a pane with one reachable session needs no --agent:
    a session that died without its SessionEnd leaves its row behind."""
    if agent is None:
        live = [sid for sid in registry.sessions_in(rex_block) if harness.reachable(sid, registry.session(sid) or {})]
        if len(live) == 1:
            agent = live[0]
    return registry.resolve_pane(rex_block, agent)


def _opened_page(path: Path) -> str | None:
    """The page a file was last opened under, if one is still registered and not revoked.

    A file is one page: reopening it answers the id it already has, so the client's state kept
    under that id (the panel's width, its fold, the drafts waiting in it) is there again. The
    registry's rows are the list, in the order they were written, so a later row is a later opening;
    a revoked one is skipped, never handed back."""
    real = os.path.realpath(path)
    for page_id, row in reversed(list(registry.load_pages().items())):
        read = subjects.read(row)
        if isinstance(read, subjects.File) and os.path.realpath(read.path) == real and not core.revoked(page_id):
            return page_id
    return None


def _kept_page(row: str) -> str | None:
    """The page a subject already has, when it is one: the hub and each board keep their one page,
    and a file keeps the page it was last opened under, so its address is the same at every opening
    and what its client kept of the panel survives a reopen. An app gets a page per opening."""
    read = subjects.read(row)
    if not isinstance(read, subjects.File):
        return None
    path = Path(read.path)
    if paths.is_hub(path):
        kept = repos.hub_page()
    else:
        project = paths.project_of(path)
        kept = repos.registered().get(project) if project else None
    if kept is None and not paths.is_hub(path) and not paths.is_page(path):
        kept = _opened_page(path)
    # A revoked id is never handed back: the next opening mints a fresh one and rebinds it.
    return None if kept and core.revoked(kept) else kept


def show(
    row: str,
    identity: registry.SessionIdentity | None,
    route: str = "/",
    agent: str | None = None,
) -> dict[str, Any]:
    """Register a page, bind its thread to a session, return the signed URL. `row` is what the page
    shows, as it is stored: a file's path, or an app with its address as it was opened. `route` is
    where in an app the page's frame opens. `agent` names the session a pane resolves to, as
    `--agent` does. A board, the hub and a file are registered once: an opening answers their page,
    so the client's state under that page id survives a reopen. An app gets a page per opening."""
    subject = thread_key(row)
    sid: str | None = None
    if identity and identity.session_id:
        # As before, opening a page notes no cwd and no socket for the session.
        registry.note_session(
            registry.SessionIdentity(
                identity.session_id,
                harness.check(identity.harness),
                identity.rex_block,
                None,
                identity.pid,
                config_dir=identity.config_dir,
            )
        )
        sid = identity.session_id
    elif identity and identity.harness and identity.pid and not agent:
        # omp: the spawn names its harness process, which the hook reported.
        sid = registry.session_of(harness.check(identity.harness), identity.pid)
    if sid is None and identity and identity.rex_block:
        sid, candidates = pane_session(identity.rex_block, agent)
        if sid is None and agent is None and len(candidates) > 1:
            raise core.Refused(
                "several agents answer this pane; name one with --agent", error="ambiguous", candidates=candidates
            )
    if sid:
        # The registry decides which session answers, as it does for a harness hook.
        sid = registry.bind(subject, sid)
    page_id = _kept_page(row)
    if page_id is None:
        page_id = secrets.token_hex(12)
        registry.save_page(page_id, row)
    journal = threads.journal_path(subject)
    journal.parent.mkdir(parents=True, exist_ok=True)
    journal.touch(exist_ok=True)
    signed = core.sign(page_id)
    url = f"http://{content.shell_host(page_id, row)}/p/{signed}/"
    if route != "/":
        # The shell's own URL says where its frame opens: a page's row holds its subject and no more.
        url += f"?route={urllib.parse.quote(route, safe='')}"
    # A new binding may unhold requests this thread already had.
    if sid and try_flush(subject):
        publish_thread(subject)
    return {"url": url, "id": signed, "agent": sid}


def show_bound(path: str | Path, subject: str) -> tuple[str, str | None]:
    """Open `path` as a page bound to the same session as `subject` (when one is bound): `(url, session)`.
    Binds directly rather than passing `session_id` to `show`, which would overwrite the session's stored
    row (its cwd, an omp inbox's socket)."""
    session = registry.bound(subject)
    if session:
        registry.bind(thread_key(str(path)), session)
    return show(str(path), None)["url"], session
