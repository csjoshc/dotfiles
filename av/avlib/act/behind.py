"""The tasks a merge leaves behind their base: the listener of a task's end (`ended`), put in its list
(hooks.py) by act/__init__.py. It does nothing yet. It imports no act module.
"""

from __future__ import annotations

from pathlib import Path


def ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """A Cancel or a merge ended the task. Nothing follows from it here yet: no sentence."""
    return []
