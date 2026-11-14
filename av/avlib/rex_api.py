"""What av reads from Rex: the block (Rex's name for a pane) a command runs in.
The server uses it to find the agent session in that pane."""

from __future__ import annotations

import os


def block() -> str | None:
    return os.environ.get("REX_BLOCK")
