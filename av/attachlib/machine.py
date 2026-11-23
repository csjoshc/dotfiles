"""Which kind of machine the helper runs on, what a platform's link handler is, and the two names every
handler shares."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# This checkout's helper, by its absolute path: the file every link handler runs.
HELPER = str(Path(__file__).resolve().parents[1] / "av_attach.py")
# The word every handler passes before the link, so its run opens a new window. Without it the helper runs
# the command in place when its output is a terminal, and on Windows wsl.exe gives a handler's run a console.
WINDOW = "--window"


def kind(platform: str = sys.platform, release: str | None = None) -> str:
    """mac, wsl or linux, or "" for a machine av-attach has no tables for. `release` is the kernel's, this
    machine's when none is given: a WSL kernel names Microsoft or WSL there, the rule dt's host identity
    uses (utils/tools/host_platform.py). WSL is a kind of its own because its terminals and its link
    handler are the Windows host's."""
    if platform == "darwin":
        return "mac"
    if platform != "linux":
        return ""
    release = (os.uname().release if release is None else release).casefold()
    return "wsl" if "microsoft" in release or "wsl" in release else "linux"


@dataclass(frozen=True)
class Handler:
    """What makes one platform open an av-attach:// link with the helper."""

    # One `MISSING ...` or `DRIFT ...` line per piece, as dt prints them, and none when the handler is as
    # installed; or the one line `not applicable: <why>` on a machine that cannot have one.
    check: Callable[[], list[str]]
    install: Callable[[], None]  # make it so; the check that follows says whether it took
