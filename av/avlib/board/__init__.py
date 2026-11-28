"""`av board`: a repo's beads issues, the state each task is in and the actions it allows.

The package holds the board's model, not its page: the one board's client draws it from the JSON
`views.py` makes of what this package shapes. `collect` reads the tracker with `bd` and shapes it
(`shape`); `layers` puts every issue after what blocks it and after its parent. A refresh writes to
the tracker the fixes that follow from facts (`sweep.apply`): it closes a task whose pull merged or
whose ticket landed, and releases a claim gone quiet. It then writes `snapshot.txt` when the tracker
moved: the server watches that file, and an open board collects the repo again when it moves
(`refresh`, `watch`).

Each task shows one state, worked out on every read and never stored (`task_state`): Ready, Starting,
Waiting, Held, Working, Needs you, Failed, Stopped, In review, Done or Cancelled. It follows from the
bead, the run record a start from the board leaves in its metadata (`RUN_KEYS`), its pull request (the
one its ref names, else the one of its run's branch) and its live agent. A task offers only the
actions that state allows (`actions`, `ACTIONS`). A press is posted to the av server, which runs the
action from its verb and the bead, after checking the task's state offers it now (the act package).
A started task's brief is its av subject (`task_subject`), so a request on it reaches its agent.

`av board` and `av board --all` open the one board: the page whose subject is the hub's file, kept
at one address, filtered to a repo's key or whole. A repo's board file registers the repo with av
(`registered`), and its page redirects to the one board. Both files hold one line (`repos.RECORD`).
"""

from __future__ import annotations

from avlib.board.inputs import archive_path, collect, export, history, landed, spec_files, tracked_pulls
from avlib.board.live import IDLE, POLL, attended, ensure_watcher, refresh, watch, watch_running
from avlib.board.panel import ONLY_ALWAYS
from avlib.board.paths import (
    hub_path,
    is_hub,
    is_page,
    lock_path,
    page_path,
    project_of,
    snapshot_path,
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
    request_of,
    run_record,
    runs,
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
    "history",
    "hub_page",
    "hub_path",
    "is_hub",
    "is_page",
    "label",
    "landed",
    "layers",
    "lock_path",
    "no_terminal",
    "ONLY_ALWAYS",
    "hub",
    "page",
    "spec_page",
    "homes",
    "months",
    "runs",
    "request_of",
    "PRIMARY",
    "ordered",
    "page_path",
    "plan_of",
    "progress",
    "project_of",
    "refresh",
    "registered",
    "run_record",
    "shape",
    "snapshot_path",
    "spec_files",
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
