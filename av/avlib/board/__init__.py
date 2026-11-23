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
after checking the task's state offers it now (the act package). A press on Start, Trust and start, Cancel or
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

`av board` and `av board --all` open the one board: the page whose subject is the file the hub
writes, kept at one address, filtered to a repo's key or whole. A per-repo board's own page redirects
to it, and its POSTs keep answering where they are. `--all` writes the hub: one row for each repo
whose board is among av's pages, with its counts and a link to that board, and the server's board
sweep writes it again on its rounds, since its counts are of what the sweep leaves. Its link and each
page's back to it are shell addresses: a click is the shell's to follow in the same tab, a framed
page having no way to move the page around it, and a modified click opens a tab. The hub has no
button that runs a step or opens a merge.
"""

from __future__ import annotations

from avlib.board.inputs import archive_path, collect, export, landed, spec_files, tracked_pulls
from avlib.board.live import IDLE, POLL, attended, ensure_watcher, refresh, watch, watch_running
from avlib.board.panel import ONLY_ALWAYS
from avlib.board.paths import (
    hub_path,
    is_hub,
    is_page,
    lock_path,
    month_page_name,
    page_path,
    project_of,
    snapshot_path,
    spec_page_name,
    task_kept,
    task_subject,
)
from avlib.board.plans import plan_of
from avlib.board.repos import hub_page, registered, write_hub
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
    label,
    layers,
    months,
    no_terminal,
    ordered,
    progress,
    shape,
    state_word,
    tabs,
    task_state,
)
from avlib.board.view import hub, page, spec_page

# Re-exported: what the modules of this package define that other code reads as `board.<name>`.
__all__ = [
    "ACTIONS",
    "CANCEL_REASON",
    "DEFAULT_HARNESS",
    "DONE_SHOWN",
    "IDLE",
    "NEW_BEAD",
    "NEW_TASK",
    "ONLY_ALWAYS",
    "POLL",
    "RUN_KEYS",
    "TAKE_BACK",
    "TERMINAL",
    "actions",
    "archive_path",
    "attended",
    "collect",
    "ensure_watcher",
    "export",
    "handed",
    "harness",
    "homes",
    "hub",
    "hub_page",
    "hub_path",
    "is_hub",
    "is_page",
    "label",
    "landed",
    "layers",
    "lock_path",
    "month_page_name",
    "months",
    "no_terminal",
    "ordered",
    "page",
    "page_path",
    "plan_of",
    "progress",
    "project_of",
    "refresh",
    "registered",
    "shape",
    "snapshot_path",
    "spec_files",
    "spec_page",
    "spec_page_name",
    "state_word",
    "tabs",
    "task_kept",
    "task_state",
    "task_subject",
    "tracked_pulls",
    "watch",
    "watch_running",
    "write_hub",
]
