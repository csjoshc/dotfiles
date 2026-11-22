"""Taking back a conversation that was handed to a terminal: the listener of a look at the board (`looked`),
put in its list (hooks.py) by act/__init__.py. It does nothing yet. It imports no act module.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path


def looked(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """The server looked at the board. Nothing follows from it here yet."""
