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
from pathlib import Path

from attachlib import launchers, machine

# The Windows drive as WSL mounts it. PATH holds the Windows folders unless wsl.conf turns appendWindowsPath
# off, so a program PATH does not give is looked for here, where Windows or its installer puts it.
DRIVE = Path("/mnt/c")
REG = "Windows/System32/reg.exe"
# WezTerm: the folder its own installer uses, then the newest nightly unpacked under a user's Programs, where
# wezterm/tests/run.ps1 looks. windows/install-wezterm.ps1 installs through winget and names no folder.
WEZTERM = ("Program Files/WezTerm/wezterm.exe", "Users/*/AppData/Local/Programs/WezTerm-nightly-*/*/wezterm.exe")
WINDOWS_TERMINAL = "Users/*/AppData/Local/Microsoft/WindowsApps/wt.exe"  # its alias, in each user's folder
KEY = r"HKCU\Software\Classes\av-attach"  # the current user's, so writing it asks for no elevation
COMMAND = KEY + r"\shell\open\command"
# What a Windows Terminal tab runs under wsl.exe: Python that takes a command's words, each written as x and
# its bytes in hex, and becomes that command. The words do not go as they are: `;` in any word parts
# wt.exe's own commands, and a link's folder may hold one. Neither this program nor such a word has a blank,
# a double quote, a `;`, a `%` or a backslash, so no layer between here and the tab has one to read
# (WINDOWS_FOOTGUNS.md: a value that passes more than one layer goes as a flat, unquoted, no-space token).
BECOME = "__import__('os').execvp((w:=[bytes.fromhex(a[1:])for(a)in(__import__('sys').argv[1:])])[0],w)"


def _distro() -> str:
    """The WSL distribution, by the rule of wezterm/lib/wsl.lua, whose WSL domain is named after it."""
    return os.environ.get("WEZTERM_WSL_DISTRO") or "Ubuntu-24.04"


def _windows(name: str, *places: str) -> str | None:
    """A Windows program as WSL starts it: `name` on PATH, else the last match of the first of `places`
    that has one. A place is a glob under DRIVE."""
    found = shutil.which(name)
    if found:
        return found
    for place in places:
        matches = sorted(str(match) for match in DRIVE.glob(place))
        if matches and shutil.which(matches[-1]):
            return matches[-1]
    return None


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


def _install() -> None:
    # No /d: the value is empty, and its name alone is what makes the key a link's.
    _reg("add", KEY, "/v", "URL Protocol", "/t", "REG_SZ", "/f")
    _reg("add", COMMAND, "/ve", "/t", "REG_SZ", "/d", _command(), "/f")


def _check() -> list[str]:
    status, said = _reg("query", COMMAND, "/ve")
    if status:
        return [f"MISSING av-attach link handler {KEY}: run dt up av-client"]
    # reg.exe prints the one value as `    (Default)    REG_SZ    <command>`, the name in Windows' language.
    values = (line.split("    ", 3) for line in said.splitlines())
    registered = next((fields[3].strip() for fields in values if len(fields) == 4 and not fields[0]), "")
    if registered != _command():
        return [f"DRIFT av-attach links open with {registered}: run dt up av-client"]
    return []


LAUNCHERS: tuple[launchers.Launcher, ...] = (
    launchers.Launcher("wezterm", lambda: _windows("wezterm.exe", *WEZTERM), _wezterm_open),
    launchers.Launcher("windows-terminal", lambda: _windows("wt.exe", WINDOWS_TERMINAL), _terminal_open),
)
HANDLER: machine.Handler | None = machine.Handler(_check, _install)
