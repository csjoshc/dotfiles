"""`av board`: a repo's beads issues as one live page.

Rendered like a diff page (diff.py): a generated HTML file under .agent-local/av/board/ whose
directory the server's mtime watcher already reloads on change, so "live" is a detached `av board
--watch` that rewrites it when `bd export` output changes. A graph node, a table row and the
side panel of a task are each named by bead id: the shell's `c`-pick lands that id in the request's
attributes, so a comment on any of them is a comment on that bead. The page reads and never writes.
A refresh writes to the tracker the fixes that follow from facts (`sweep.apply`): it closes a task
whose pull merged or whose ticket landed, and releases a claim gone quiet.

Each task shows one state, worked out on every read and never stored (`task_state`): Ready, Starting,
Waiting, Held, Working, Needs you, Failed, Stopped, In review, Done or Cancelled. It follows from the
bead, the run record a start from the board leaves in its metadata (`RUN_KEYS`), its pull request (the
one its ref names, else the one of its run's branch) and its live agent. The side panel offers only the
actions that state allows (`actions`), each beside the sentence that says what it will change
(`ACTIONS`). A press is reported to the av server, which runs the action from its verb and the bead,
after checking the task's state offers it now (act.py). A press on Start, Trust and start, Cancel or
Merge runs nothing by itself: av's panel opens beside the page, where Start picks the agent's harness,
Cancel lists what it will stop, close, remove and keep, and Merge shows the pull, each acting on its own
button there. A press on the fix beside a finding in Needs attention runs that fix's one bd call. Any
other change to a bead is the agent's or `bd`'s job, not the board's. A started task's brief is its av
subject (`task_subject`), so a request on it reaches its agent.

Order is the point of the page: `layers` puts every issue after what blocks it and after its
parent, the graph draws that left to right, and the table lists the tasks in the same order with
children under their parent. A live parent gets a view of its own: one thread of work, its graph
and its tasks.

The page holds what its views list, so it does not grow with what the tracker keeps. Its Done view is
the last closed; once more is closed than it lists, every closed task is also on a page for the month
it closed in (`months`), written beside the board like a ticket's page. A month page changes only
when a task of its month does, and offers no action.

`av board --all` writes the hub: one row for each repo whose board is among av's pages, with its
counts and a link to that board. The server's board sweep writes it again on its rounds, since its
counts are of what the sweep leaves. Its link and each page's back to it are shell addresses: a click
is the shell's to follow in the same tab, a framed page having no way to move the page around it, and
a modified click opens a tab. The hub has no button that runs a step or opens a merge.
"""

from __future__ import annotations

import fcntl
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from avlib import content, registry, subjects, sweep
from avlib.board import inputs, view
from avlib.board.inputs import archive_path, collect, landed, spec_files, tracked_pulls
from avlib.board.panel import ONLY_ALWAYS
from avlib.board.paths import (
    _DIR,
    hub_path,
    is_hub,
    is_page,
    lock_path,
    month_page_name,
    page_path,
    project_of,
    snapshot_path,
    spec_page_name,
    task_subject,
)
from avlib.board.state import (
    ACTIONS,
    CANCEL_REASON,
    DEFAULT_HARNESS,
    DONE_SHOWN,
    NEW_BEAD,
    NEW_TASK,
    RUN_KEYS,
    TAKE_BACK,
    TERMINAL,
    actions,
    handed,
    harness,
    homes,
    layers,
    months,
    no_terminal,
    ordered,
    progress,
    runs,
    shape,
    task_state,
)
from avlib.board.view import hub, page, spec_page

# Re-exported: what the modules of this package define that other code reads as `board.<name>`.
__all__ = [
    "ACTIONS",
    "CANCEL_REASON",
    "DEFAULT_HARNESS",
    "DONE_SHOWN",
    "NEW_BEAD",
    "NEW_TASK",
    "ONLY_ALWAYS",
    "RUN_KEYS",
    "TAKE_BACK",
    "TERMINAL",
    "actions",
    "archive_path",
    "collect",
    "handed",
    "harness",
    "homes",
    "hub",
    "hub_path",
    "is_hub",
    "is_page",
    "landed",
    "layers",
    "lock_path",
    "month_page_name",
    "months",
    "no_terminal",
    "ordered",
    "page",
    "page_path",
    "progress",
    "project_of",
    "runs",
    "shape",
    "snapshot_path",
    "spec_files",
    "spec_page",
    "spec_page_name",
    "task_state",
    "task_subject",
    "tracked_pulls",
]

POLL = 2.0  # seconds between bd reads in the watcher
IDLE = 30 * 60.0  # seconds without a change or an `av board` before the watcher ends


def _write(path: Path, text: str) -> None:
    """Swapped in whole: the server never reads half a page."""
    if not path.exists() or path.read_text() != text:
        part = path.with_name(path.name + ".part")
        part.write_text(text)
        part.replace(path)


def _fixed(project: Path, path: Path, now: datetime | None) -> tuple[str, dict] | None:
    """`collect`, with the sweep's safe fixes applied first: the tracker as they left it. It is read
    again after the fixes, which is what tells a release that happened from one bd only accepted, and
    once more after the notes on what was released. A fix bd refuses stays a finding and is tried on
    the next refresh."""

    def run(argv: list[str]) -> bool:
        return inputs._fix(project, argv)

    got = collect(project, path, now)
    applied = sweep.apply(got[1]["findings"], run) if got is not None else []
    if not applied:
        return got
    got = collect(project, path, now)
    if got is not None and sweep.note_released(applied, got[1], run):
        got = collect(project, path, now)
    return got


def refresh(project: Path, path: Path | None = None, now: datetime | None = None) -> Path | None:
    """Apply the sweep's safe fixes, then regenerate the page when the snapshot moved; the dir
    watcher reloads the open page. `now` is `collect`'s."""
    path = path or page_path(project)
    # Before the snapshot is compared: the page and the snapshot are of the tracker as the fixes left it.
    got = _fixed(project, path, now)
    if got is None:
        return None
    text, data = got
    if path.exists() and text == (snapshot_path(path).read_text() if snapshot_path(path).exists() else ""):
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    wanted, home = set(), homes(data)
    # The hub's address for the pages' links back to it, when it is among av's pages; "" when not.
    hub = _hub_url()
    for spec, source in data["specs"].items():
        beads = sorted(i["id"] for i in data["issues"] if i.get("spec_id") == spec)
        wanted.add(spec_page_name(spec))
        _write(path.with_name(spec_page_name(spec)), spec_page(spec, source, beads, home, hub))
    for month in months(data):
        wanted.add(month_page_name(month))
        _write(path.with_name(month_page_name(month)), view.page(data, project.name, month, hub))
    # A ticket no task names any more, and a month nothing closed in any more, lose their pages.
    for old in (*path.parent.glob("spec-*.html"), *path.parent.glob("done-*.html")):
        if old.name not in wanted:
            old.unlink()
    _write(path, view.page(data, project.name, hub=hub))
    # Last: a snapshot says the page is current, so a write that failed above is done again.
    snapshot_path(path).write_text(text)
    return path


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _locked(held: IO[str]) -> bool:
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def watch(project: Path, poll: float = POLL, idle: float = IDLE) -> None:
    """The detached refresh loop `av board` leaves behind, one per board: it holds the lock for its
    life. It ends with the page file, or once the data and `av board` have both been quiet for `idle`:
    the registry keeps a page's row for weeks after its tab closed and only the server knows who is
    subscribed, so nothing a second process can read says whether the board is still open."""
    path, lock = page_path(project), lock_path(project)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as held:
        if not _locked(held):
            return
        lock.touch()
        while path.exists() and time.time() - max(_mtime(lock), _mtime(snapshot_path(path))) < idle:
            try:
                refresh(project, path)
            # One bd answer that does not parse, or a file gone mid-read: the next poll reads again.
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
                print(f"av board: refresh failed: {err!r}", file=sys.stderr, flush=True)
            time.sleep(poll)


def watch_running(top: Path) -> bool:
    """Whether a watcher holds the board's lock; a pid file would read a reused pid as one."""
    try:
        with lock_path(top).open("a") as held:
            return not _locked(held)
    except OSError:
        return False


def ensure_watcher(top: Path) -> None:
    lock_path(top).parent.mkdir(parents=True, exist_ok=True)
    # `av board` was run: a watcher that is there counts its idle time from now.
    lock_path(top).touch()
    if watch_running(top):
        return
    import runtime  # av/runtime.py, beside av.py, which put av/ on the path

    with (top.joinpath(*_DIR) / "watch.log").open("a") as log:
        # On the server's interpreter (runtime.interpreter), so the pages it writes say what the server can
        # do: a Merge it cannot check a passkey for is disabled (passkey.available).
        subprocess.Popen(
            [runtime.interpreter(), str(Path(__file__).resolve().parents[2] / "av.py"), "board", "--watch", str(top)],
            cwd=top,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )


def hub_page() -> str | None:
    """The page id the hub was last opened under, when its file is still there: like a board, it is
    one page, kept at one address by `_kept_page`, so a link back to it keeps its one target."""
    found = None
    for page_id, row in registry.load_pages().items():
        subject = subjects.read(row)
        if isinstance(subject, subjects.File) and is_hub(Path(subject.path)):
            found = page_id  # a later row is a later opening
    return found


def _hub_url() -> str:
    """The hub page's address, when the hub is among av's pages: the link the boards' pages carry
    back to it. "" when it is not."""
    page_id = hub_page()
    return content.page_url(page_id, str(hub_path())) if page_id else ""


def write_hub() -> Path:
    """`av board --all` without the opening: write the hub page over every board among av's pages,
    each linked by the page that board already has, and answer its path."""
    repos = []
    for project, page_id in registered().items():
        got = collect(project)
        url = content.page_url(page_id, str(page_path(project)))
        repos.append({"project": project, "url": url, "data": got[1] if got else None})
    path = hub_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(hub(repos, datetime.now(UTC)))
    return path


def registered() -> dict[Path, str]:
    """project -> the page id its board was last opened under, for each board page among av's pages
    whose file is still there. The page registry is the list: no second one is kept."""
    found: dict[Path, str] = {}
    for page_id, row in registry.load_pages().items():
        subject = subjects.read(row)
        if isinstance(subject, subjects.File) and is_page(path := Path(subject.path)) and path.is_file():
            found[path.parents[len(_DIR)]] = page_id  # a later row is a later opening
    return found
