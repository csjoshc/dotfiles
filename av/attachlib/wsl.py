"""WSL's part of av-attach: the Windows host's terminals, opened from inside WSL, and the registry key that
makes Windows open an av-attach:// link with the helper.

The helper runs inside WSL; Windows only starts it. A Windows program is started from here through WSL's
interop, which writes the words it is given as one Windows command line.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path, PureWindowsPath

from attachlib import launchers, machine

# The Windows drive as WSL mounts it, C:. PATH holds the Windows folders unless wsl.conf turns
# appendWindowsPath off, so a program PATH does not give is looked for here, where Windows or its installer
# puts it: a place every user has, under the drive, or one of the caller's own, under their profile.
DRIVE = Path("/mnt/c")
REG = "Windows/System32/reg.exe"
# WezTerm: the folder its own installer uses, then the newest nightly unpacked under the caller's Programs,
# where wezterm/tests/run.ps1 looks. windows/install-wezterm.ps1 installs through winget and names no folder.
WEZTERM = "Program Files/WezTerm/wezterm.exe"
WEZTERM_NIGHTLY = "AppData/Local/Programs/WezTerm-nightly-*/*/wezterm.exe"
WINDOWS_TERMINAL = "AppData/Local/Microsoft/WindowsApps/wt.exe"  # its alias, which each user has their own of
KEY = r"HKCU\Software\Classes\av-attach"  # the current user's, so writing it asks for no elevation
COMMAND = KEY + r"\shell\open\command"
# What Windows sets at logon for the user who asks: USERPROFILE there is that user's profile folder.
ENVIRONMENT = r"HKCU\Volatile Environment"
# What a Windows Terminal tab runs under wsl.exe: Python that takes a command's words, each written as x and
# its bytes in hex, and becomes that command. The words do not go as they are: `;` in any word parts
# wt.exe's own commands, and a link's folder may hold one. Neither this program nor such a word has a blank,
# a double quote, a `;`, a `%` or a backslash, so no layer between here and the tab has one to read
# (WINDOWS_FOOTGUNS.md: a value that passes more than one layer goes as a flat, unquoted, no-space token).
BECOME = "__import__('os').execvp((w:=[bytes.fromhex(a[1:])for(a)in(__import__('sys').argv[1:])])[0],w)"


def _distro() -> str:
    """The WSL distribution this runs in, as WSL names it to every process of it. WezTerm's WSL domain is
    named after it (wezterm/lib/wsl.lua, which reads its own variable on the Windows side: that one never
    reaches a process in WSL)."""
    return os.environ.get("WSL_DISTRO_NAME") or "Ubuntu-24.04"


def _newest(under: Path, place: str) -> str | None:
    """The last match of the glob `place` under a folder, when it is a program."""
    matches = sorted(str(match) for match in under.glob(place))
    return matches[-1] if matches and shutil.which(matches[-1]) else None


def _windows(name: str, system: str = "", own: str = "") -> str | None:
    """A Windows program as WSL starts it: `name` on PATH, else at `system`, a place under DRIVE that every
    user has, else at `own`, a place under the caller's Windows profile. Each place is a glob, and its last
    match is taken. No other user's profile is looked in: what is found starts as the caller, and another
    user can put a file in their own profile. With no profile to name, `own` finds nothing."""
    found = shutil.which(name) or (_newest(DRIVE, system) if system else None)
    if found or not own:
        return found
    profile = _profile()
    return _newest(profile, own) if profile else None


def _wezterm_open(binary: str, command: list[str]) -> str:
    """A WezTerm window on the command, in the WSL domain the dotfiles config defines, so a local command
    and ssh alike run inside WSL. `start`, since no CLI reaches the Windows GUI's socket
    (docs/windows/verification-results.md). It may be the window itself, so it is not waited for."""
    status, said = launchers._run([binary, "start", "--domain", f"WSL:{_distro()}", "--", *command], launchers.STAYS)
    return launchers._opened(status, said, "WezTerm")


def _terminal_open(binary: str, command: list[str]) -> str:
    """A Windows Terminal tab of wsl.exe, which starts BECOME on the command's words with no shell (-e).
    The x keeps an empty word a word."""
    held = ["x" + os.fsencode(word).hex() for word in command]
    tab = ["wsl.exe", "-d", _distro(), "-e", sys.executable, "-c", BECOME, *held]
    status, said = launchers._run([binary, "new-tab", *tab], launchers.STAYS)
    return launchers._opened(status, said, "Windows Terminal")


def _command() -> str:
    """The command line Windows runs for a link, which it writes in place of %1: wsl.exe starts the helper
    in the distro with no shell (-e). The link is last and after -e, so whatever Windows makes of it is
    words of the helper and never an option of wsl.exe. A word with a blank in it is quoted; for a distro
    that means wsl.exe finds none of that name and starts nothing (WINDOWS_FOOTGUNS.md)."""
    return subprocess.list2cmdline(["wsl.exe", "-d", _distro(), "-e", machine.HELPER, machine.WINDOW]) + ' "%1"'


def _reg(*words: str) -> tuple[int, str]:
    """reg.exe with these words: its status and what it printed."""
    return launchers._run([_windows("reg.exe", REG) or "reg.exe", *words], launchers.TIMEOUT)


def _value(said: str) -> str:
    """The one value in what `reg.exe query` printed, "" when it printed none. reg.exe prints a value as
    `    <name>    REG_SZ    <value>`, the name of a key's default value in Windows' language."""
    values = (line.split("    ", 3) for line in said.splitlines())
    return next((fields[3].strip() for fields in values if len(fields) == 4 and not fields[0]), "")


def _profile() -> Path | None:
    """The caller's Windows profile folder as WSL names it: what Windows keeps as USERPROFILE for the user
    reg.exe runs as, who is the caller. None when reg.exe does not answer or the value is no folder on
    DRIVE: no profile is guessed from the folders that are there."""
    status, said = _reg("query", ENVIRONMENT, "/v", "USERPROFILE")
    profile = PureWindowsPath("" if status else _value(said))
    if profile.anchor.casefold() != "c:\\" or len(profile.parts) < 2:
        return None
    return DRIVE.joinpath(*profile.parts[1:])


def _refused() -> str | None:
    """Why no handler is registered for this checkout's helper, None when one can be. The registered command
    is a template: Windows writes the link wherever it says %1, and a percent sign starts the other places
    it fills in. list2cmdline quotes a word for a Windows command line and leaves percent signs as they are,
    so a percent in the distro or helper path can redirect where Windows substitutes the link."""
    if "%" not in machine.HELPER and "%" not in _distro():
        return None
    if "%" in _distro():
        return (f"DRIFT av-attach link handler cannot be registered for WSL distribution {_distro()}, whose "
                "name holds a percent sign, which Windows reads in the command as a place to fill in: "
                "rename the distribution")
    return (f"DRIFT av-attach link handler cannot be registered for {machine.HELPER}, whose path holds a percent "
            "sign, which Windows reads in the command as a place to fill in, as it fills %1 with the link: "
            "move the checkout to a path with no percent sign")


def _install() -> None:
    if _refused():
        return  # nothing is written, and the check that follows says why
    # No /d: the value is empty, and its name alone is what makes the key a link's.
    _reg("add", KEY, "/v", "URL Protocol", "/t", "REG_SZ", "/f")
    _reg("add", COMMAND, "/ve", "/t", "REG_SZ", "/d", _command(), "/f")


def _check() -> list[str]:
    refused = _refused()
    if refused:  # whatever is registered: an earlier install wrote the command for such a path too
        return [refused]
    status, said = _reg("query", COMMAND, "/ve")
    if status:
        return [f"MISSING av-attach link handler {KEY}: run dt up av-client"]
    registered = _value(said)
    status, said = _reg("query", KEY, "/v", "URL Protocol")
    if status or _value(said):
        return [f"DRIFT av-attach link handler {KEY} is missing its empty URL Protocol value: run dt up av-client"]
    if registered != _command():
        return [f"DRIFT av-attach links open with {registered}: run dt up av-client"]
    return []


LAUNCHERS: tuple[launchers.Launcher, ...] = (
    launchers.Launcher("wezterm", lambda: _windows("wezterm.exe", WEZTERM, WEZTERM_NIGHTLY), _wezterm_open),
    launchers.Launcher("windows-terminal", lambda: _windows("wt.exe", own=WINDOWS_TERMINAL), _terminal_open),
)
HANDLER: machine.Handler | None = machine.Handler(_check, _install)
