"""Continuing an agent whose turn ended with the task not done: the listener of an agent's status (`status`),
put in its list (hooks.py) by act/__init__.py. It does nothing yet. It imports no act module.
"""

from __future__ import annotations

from pathlib import Path


def status(project: Path, key: str, status: dict | None) -> None:
    """An agent's status changed. Nothing follows from it here yet."""
