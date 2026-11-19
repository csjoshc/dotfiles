"""The Mac's part of av-attach: its launchers and its link handler. It has neither yet."""

from __future__ import annotations

from attachlib.launchers import Launcher
from attachlib.machine import Handler

LAUNCHERS: tuple[Launcher, ...] = ()
HANDLER: Handler | None = None
