"""The records the /todo rule tests build by hand, for one small repository and one small drive.

The repository is the one test_todo_git.py builds for real: a primary `repo` on main and two linked
worktrees, `feature` and `other`, each on a branch of its own name, all at one commit.
test_todo_drive.py gives these records to the pure rules. test_todo_git.py puts the real repository into
each state and requires the observer to return the same record, so a record Git can never produce fails there.
Imported by the tests beside it, which put this directory on sys.path first.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import todo

DAG = "repo/.agent-local/plan/example/task-sequence.md"
TICKETS = "repo/.agent-local/tickets"
# Stands in for the repository's one commit; the record check passes the real one.
TIP = "a" * 40

ON_FEATURE = {"branch": "refs/heads/feature"}
# None is a value the observer did not read: nothing inside a path that is not a registered directory,
# and not whether it is a directory either when Git does not list it.
NOT_ENTERED = {"branch": None, "tip": None, "dirty": None}
UNREGISTERED = {"registered": False, "is_dir": None, **NOT_ENTERED}
# state: the directory the DAG names as Feature-Worktree, what `git worktree list` adds to the feature
# worktree's path and HEAD, and the FeatureSeen fields that differ from the healthy record.
FEATURE_STATES: dict[str, tuple[str, dict[str, str], dict[str, Any]]] = {
    "healthy": ("feature", ON_FEATURE, {}),
    "primary-as-feature": ("repo", ON_FEATURE, UNREGISTERED),
    "another-branch": ("feature", {"branch": "refs/heads/elsewhere"}, {"branch": "elsewhere"}),
    "detached": ("feature", {"detached": ""}, {"branch": ""}),
    "dirty": ("feature", ON_FEATURE, {"dirty": True}),
    "default-branch": ("feature", ON_FEATURE, {"default": "feature"}),
    "never-added": ("absent", ON_FEATURE, UNREGISTERED),
    "directory-gone": ("feature", {**ON_FEATURE, "prunable": "gitdir file points to non-existent location"},
                       {"is_dir": False, **NOT_ENTERED}),
}


@dataclass(frozen=True)
class FeatureState:
    """One state of the feature worktree: the DAG header that names it, and what the observer returns."""
    header: dict[str, str]
    worktrees: list[dict[str, str]]
    seen: Any  # todo.FeatureSeen


def feature_state(name: str, root: Path, tip: str = TIP) -> FeatureState:
    """The records of one FEATURE_STATES entry, for the repository under root whose one commit is tip."""
    directory, listed, differs = FEATURE_STATES[name]
    header = {"Feature-Worktree": f"{root}/{directory}", "Feature-Branch": "feature",
              "Baseline-Log": f"{(root / DAG).parent}/base.log"}
    worktrees = [{"worktree": f"{root}/repo", "HEAD": tip, "branch": "refs/heads/main"},
                 {"worktree": f"{root}/feature", "HEAD": tip, **listed},
                 {"worktree": f"{root}/other", "HEAD": tip, "branch": "refs/heads/other"}]
    healthy = {"default": "main", "registered": True, "is_dir": True, "branch": "feature", "tip": tip, "dirty": False}
    return FeatureState(header, worktrees, todo.FeatureSeen(**{**healthy, **differs}))


def drive_files(root: Path, state: str = "healthy") -> Path:
    """Write the example drive into the primary under root and return its DAG, whose header names the
    feature worktree of `state`. The DAG lists ticket A by path and B by id; C is on disk for no drive."""
    dag = root / DAG
    tickets = root / TICKETS
    dag.parent.mkdir(parents=True)
    tickets.mkdir(parents=True)
    header = feature_state(state, root).header
    dag.write_text(
        "".join(f"{key}: {item}\n" for key, item in header.items())
        + "| Ticket | Path |\n|---|---|\n| A | .agent-local/tickets/a.md |\n| B | - |\n"
    )
    for ticket_id in ("A", "B", "C"):
        (tickets / f"{ticket_id.lower()}.md").write_text(
            f"---\nid: {ticket_id}\ntitle: {ticket_id}\nStage: NEW\nDepends-On: []\n"
            "Files:\n  - action: MODIFY\n    path: source.py\n---\n## Scope\nTest\n"
        )
    return dag
