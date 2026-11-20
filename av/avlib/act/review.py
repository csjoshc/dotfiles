"""A review of a task's pull request by an agent of its own, which acp holds as `<bead>:review`: the listeners
that follow that agent's status (`status`) and the task's end (`ended`), put in their lists (hooks.py) by
act/__init__.py. Neither does anything yet. It imports no act module.
"""

from __future__ import annotations

from pathlib import Path


def status(project: Path, key: str, status: dict | None) -> None:
    """An agent's status changed. Nothing follows from it here yet."""


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """A Cancel or a merge ended the task. Nothing follows from it here yet: no sentence."""
    return []
