"""What the acp test files share that is not a fixture: waiting for something, a task's start and its status."""

import time
from collections.abc import Callable
from typing import Any

from avlib import acp

SOON = 5.0


def until(what: str, held: Callable[[], object], within: float = SOON) -> None:
    end = time.monotonic() + within
    while time.monotonic() < end:
        if held():
            return
        time.sleep(0.005)
    raise AssertionError(f"not within {within:g} s: {what}")


def start(task: dict[str, Any], brief: str = "Fix the bug.", harness: str = "devin", trust: bool = False,
          on_change: Callable[[str], None] | None = None, on_alive: Callable[[str], None] | None = None) -> str | acp.Refusal:
    spec = acp.AgentSpec(task["project"], task["bead"], task["worktree"], harness, acp.Callbacks(on_change, on_alive))
    return acp.start(spec, brief, trust)


def status(task: dict[str, Any]) -> dict[str, Any] | None:
    return acp.statuses(task["project"]).get(task["bead"])
