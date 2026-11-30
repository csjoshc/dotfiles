"""A plan, a task whose children are its work: the listeners of its end (`ended`) and of its reopen
(`reopened`), put in their lists (hooks.py) by act/__init__.py. Neither does anything yet. It imports no act
module.
"""

from __future__ import annotations

from pathlib import Path


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """A Cancel or a merge ended the task. Nothing follows from it here yet: no sentence."""
    return []


def reopened(project: Path, issue: dict) -> list[str]:
    """A Reopen opened the task again. Nothing follows from it here yet: no sentence."""
    return []


# Temporary: owed's clean-up asks the plan's branch; the real one lands with this module's own step.
def branch(project: Path, issue: dict) -> str | None:
    return None
