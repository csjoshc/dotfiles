"""Which terminal opens a window on this machine, and how each one is asked to.

A launcher is one terminal: where its binary is here, and the call that opens a window running a command,
given as the words of its command line. ORDER is the order they are tried in on each kind of machine
(machine.kind): the dotfiles choice first, the OS default last, and ahead of both the terminal a setting
names (`terminal` in ~/.config/av/attach.json) when that one is installed. A platform's own launchers are
in its module (mac.py, wsl.py, linux.py); the two here are not one platform's.

A link handler is started by the browser with next to no environment, so `found` looks on PATH and then
where the dotfiles install puts the binary.

Every process the helper and the installer start goes through `_run`, which tests replace.
"""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

TIMEOUT = 10.0  # seconds a call that answers is given
# The timeout of a terminal that is itself the window it opens: it is not waited for and never stopped.
STAYS = None
GRACE = 0.5  # seconds such a terminal is watched: one that cannot open a window has exited by then
# Where the Mac's cask puts the WezTerm CLI, which is on no PATH a link handler gets.
APP_WEZTERM = Path("/Applications/WezTerm.app/Contents/MacOS/wezterm")

# For each kind of machine, the launcher names in the order they are tried: the dotfiles choice first, the
# OS default last. A name the kind has no launcher for is skipped.
ORDER: dict[str, tuple[str, ...]] = {
    "linux": ("wezterm", "linux"),
    "mac": ("rex", "wezterm", "terminal-app"),
    "wsl": ("wezterm", "windows-terminal"),
}


@dataclass(frozen=True)
class Launcher:
    """One terminal: where it is on this machine, and how a window of it is opened."""

    name: str  # what the `terminal` setting and attach.log call it
    found: Callable[[], str | None]  # the terminal's binary on this machine, None when it has none
    # Open a window that runs the command, given as the words of its command line: "" or why none opened.
    open: Callable[[str, list[str]], str]


def _run(argv: list[str], timeout: float | None) -> tuple[int, str]:
    """Start one program: its exit status and what it printed, its errors when it failed. The one place the
    helper and the installer start a process, and what tests replace. It raises nothing: a program that
    could not be started is status 127, and one that did not answer within `timeout` seconds is stopped
    and is 124, each with the reason.

    With STAYS for a timeout the program is a terminal that is the window it opens. It gets a session of
    its own, so it outlives the helper; it is watched for GRACE and then left running, which is status 0.
    """
    name = Path(argv[0]).name
    try:
        if timeout is STAYS:
            with tempfile.TemporaryFile() as errors:
                child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
                                         start_new_session=True)
                try:
                    status = child.wait(GRACE)
                except subprocess.TimeoutExpired:
                    return 0, ""
                errors.seek(0)
                return status, errors.read().decode(errors="replace")
        done = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, f"{name} did not answer within {timeout:g} seconds"
    except OSError as e:
        return 127, f"{name} could not be started: {e.strerror or e}"
    return done.returncode, done.stdout if done.returncode == 0 else done.stderr or done.stdout


def _opened(status: int, said: str, name: str) -> str:
    """Why no window opened, or "" for one that did."""
    return "" if status == 0 else f"{name} opened no window: {said.strip()[:300] or f'it exited with status {status}'}"


def _wezterm() -> str | None:
    """The WezTerm CLI: on PATH, else the Mac app's."""
    return shutil.which("wezterm") or shutil.which(str(APP_WEZTERM))


def _wezterm_open(binary: str, command: list[str]) -> str:
    """A new window of the WezTerm that runs; with none, a WezTerm started on the command. --no-auto-start:
    with no GUI the first call would start a server that has no window, and run the command there unseen."""
    status, said = _run([binary, "cli", "--no-auto-start", "spawn", "--new-window", "--", *command], TIMEOUT)
    if status:
        status, said = _run([binary, "start", "--", *command], STAYS)
    return _opened(status, said, "WezTerm")


def _terminal() -> str | None:
    """$TERMINAL when it names a program here, else x-terminal-emulator, the desktop's own on Debian and Ubuntu."""
    named = os.environ.get("TERMINAL")
    return (shutil.which(named) if named else None) or shutil.which("x-terminal-emulator")


def _terminal_open(binary: str, command: list[str]) -> str:
    status, said = _run([binary, "-e", *command], STAYS)
    return _opened(status, said, Path(binary).name)


# The launchers that are not one platform's: both on Linux and on the Mac, where `linux` is tried only as
# the setting's choice. WSL has neither: its WezTerm is the Windows one, which wsl.py asks.
_SHARED = (Launcher("wezterm", _wezterm, _wezterm_open), Launcher("linux", _terminal, _terminal_open))


def table(kind: str) -> dict[str, Launcher]:
    """The launchers a machine of this kind has, by name: the shared ones, then those of the platform's
    module, which win a name. The module is loaded by name when it is asked for: the platform modules
    import this one, and a Mac never loads wsl.py."""
    if kind not in ORDER:
        return {}
    shared = () if kind == "wsl" else _SHARED
    own: tuple[Launcher, ...] = importlib.import_module(f".{kind}", __package__).LAUNCHERS
    return {row.name: row for row in (*shared, *own)}


def pick(kind: str, override: str) -> tuple[Launcher | None, str]:
    """The launcher a window opens with on a machine of this kind: the one `override` names when it is
    installed, else the first of ORDER that is, else None. The string is "" unless an override was passed
    over, and then the one line that names it."""
    rows = table(kind)
    wanted = rows.get(override)
    if wanted is not None and wanted.found():
        return wanted, ""
    skipped = f"the terminal setting names {override}, which is not installed here" if override else ""
    for name in ORDER.get(kind, ()):
        row = rows.get(name)
        if row is not None and row.found():
            return row, skipped
    return None, skipped
