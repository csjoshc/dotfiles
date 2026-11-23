"""The clean-up a merge or a Cancel still owes a task whose worktree it kept: the listeners of the task's end
(`ended`), of its reopen (`reopened`) and of a look at the board (`looked`), put in their lists (hooks.py) by
act/__init__.py. None does anything yet. It imports no act module.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """A Cancel or a merge ended the task. Nothing follows from it here yet: no sentence."""
    return []


def reopened(project: Path, issue: dict) -> list[str]:
    """A Reopen opened the task again. Nothing follows from it here yet: no sentence."""
    return []


def looked(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """The server looked at the board. Nothing follows from it here yet."""
