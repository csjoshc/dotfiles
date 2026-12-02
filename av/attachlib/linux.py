"""Linux's part of av-attach: what makes a desktop open an av-attach:// link with the helper. Linux has no
launcher of its own: WezTerm and $TERMINAL are the shared ones (launchers.py).

The handler is a desktop entry in the user's applications folder and its place as the default for the
scheme, which xdg-mime keeps. A machine with no xdg-mime has no desktop that opens a link (the headless Pi):
there the check says the handler is not applicable, and an install does nothing.
"""

from __future__ import annotations

import os
import re
import shutil
import stat
import tempfile
from pathlib import Path

from attachlib import launchers, machine
from attachlib.launchers import Launcher
from attachlib.machine import Handler

ENTRY = "av-attach.desktop"
SCHEME = "x-scheme-handler/av-attach"  # the type a desktop gives an av-attach:// link
FIX = "run dt up av-client"
# The characters that put an argument of an Exec line in quotes (Desktop Entry Specification, "The Exec key").
RESERVED = frozenset(" \t\n\"'\\><~|&;$*?#()`")


def _entry() -> Path:
    configured = os.environ.get("XDG_DATA_HOME", "")
    data = (Path(configured) if configured and Path(configured).is_absolute()
            else Path.home() / ".local" / "share")
    return data / "applications" / ENTRY


def _word(word: str) -> str:
    """One word of an Exec line as the entry format writes it: in double quotes when it holds a reserved
    character, where " ` $ and \\ each get a backslash. Then the rule of every string value in the format: a
    backslash is doubled and a newline is \\n. A percent sign is doubled, since one alone starts a field code."""
    if RESERVED.intersection(word):
        word = '"' + re.sub(r'(["`$\\])', r"\\\1", word) + '"'
    return word.replace("\\", "\\\\").replace("\n", "\\n").replace("%", "%%")


def _command() -> str:
    """The command line the entry runs: the helper, the word that opens a new window, and %u, where what
    reads the entry puts the link as one argument. A field code is never quoted.

    With no desktop environment, xdg-open (xdg-utils 1.1.3) cuts this line at its spaces and reads no quotes:
    a helper under a path with a space starts only where a desktop's own launcher reads the entry."""
    return f"{_word(machine.HELPER)} {machine.WINDOW} %u"


def _runs(entry: Path) -> str | None:
    """The command line `entry` runs, as written there: "" when it has none, None when no regular file is
    at that path to read. The path is opened as itself: a link there is not followed, so no other file is
    read under the entry's name. O_NONBLOCK: a pipe at the path would otherwise wait for a writer."""
    try:
        held = os.open(entry, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(held).st_mode):
            return None
        with open(held, encoding="utf-8", errors="replace", closefd=False) as text:
            lines = text.read().split("\n")
    except OSError:
        return None
    finally:
        os.close(held)
    section = ""
    for line in lines:
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
        elif section == "Desktop Entry" and line.startswith("Exec="):
            return line.removeprefix("Exec=")
    return ""


def _mkdir_private(folder: Path) -> None:
    """Create missing parents with owner-only modes, without changing folders already present."""
    missing = []
    current = folder
    while not current.exists():
        missing.append(current)
        current = current.parent
    for current in reversed(missing):
        try:
            current.mkdir(mode=0o700)
        except FileExistsError:
            if not current.is_dir():
                raise


def _shared(folder: Path) -> list[str]:
    """A line for each way the entry's folder lets another user put their own file at the entry's name,
    whatever the entry's mode: the folder is theirs, or its group or everyone can write in it. No mode is
    changed here or by an install: a folder that was there may be shared on purpose, so the line names the
    command and the user runs it. The folders above this one are not looked at."""
    try:
        held = folder.stat()
    except OSError:
        return []  # no folder, so no entry, which the check says itself
    lines = []
    if held.st_uid != os.getuid():
        lines.append(f"DRIFT av-attach link handler folder {folder} is not owned by you, so its owner can "
                     f"replace the entry: chown $USER {folder}")
    if held.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        lines.append(f"DRIFT av-attach link handler folder {folder} is mode {stat.S_IMODE(held.st_mode):o}, "
                     f"which lets other users write there and replace the entry: chmod go-w {folder}")
    return lines


def _check() -> list[str]:
    """A line for each piece that is not as an install leaves it: the entry and what it runs, who else can
    write in its folder, then the default as xdg-mime tells it."""
    xdg_mime = shutil.which("xdg-mime")
    if xdg_mime is None:
        return ["not applicable: no xdg-mime on this machine"]
    lines = []
    entry = _entry()
    runs = _runs(entry)
    if runs is None and os.path.lexists(entry):
        # An install replaces a link with a file of the entry's own, so the fix is the same.
        lines.append(f"DRIFT av-attach link handler {entry} is a link, or no regular file that can be read: {FIX}")
    elif runs is None:
        lines.append(f"MISSING av-attach link handler {entry}: {FIX}")
    elif runs != _command():
        lines.append(f"DRIFT av-attach link handler {entry} runs {runs or 'nothing'}, not {_command()}: {FIX}")
    lines += _shared(entry.parent)
    status, said = launchers._run([xdg_mime, "query", "default", SCHEME], launchers.TIMEOUT)
    default = said.strip()
    if status:
        # Another install would not mend an xdg-mime that cannot say, so the line gives its reason.
        why = default[:300] or f"xdg-mime exited with status {status}"
        lines.append(f"MISSING default handler for av-attach links: {why}")
    elif not default:
        lines.append(f"MISSING default handler for av-attach links: {FIX}")
    elif default != ENTRY:
        lines.append(f"DRIFT av-attach links open with {default}, not {ENTRY}: {FIX}")
    return lines


def _install() -> None:
    """Write the entry and make it the default. Whether xdg-mime took it is the following check's to say."""
    xdg_mime = shutil.which("xdg-mime")
    if xdg_mime is None:
        return
    entry = _entry()
    # Each folder made on the way to the entry is its owner's alone, whatever the umask, which only takes
    # bits from a mode. mkdir(parents=True) gives the folders above the last one the umask's own mode, so
    # each is made by itself, from the top. One that is there keeps its mode.
    _mkdir_private(entry.parent)
    # NoDisplay: it opens links, and is no application for a menu to list.
    keys = ("Type=Application", "Name=av-attach", f"Exec={_command()}", f"MimeType={SCHEME};", "NoDisplay=true")
    # A new file beside the entry, renamed over it. The entry's path is never opened to write: a link there
    # would take the text to the file it names, and the rename replaces the link itself.
    made, part = tempfile.mkstemp(dir=entry.parent, prefix=f".{ENTRY}.")
    try:
        with open(made, "w", encoding="utf-8") as text:
            text.write("\n".join(("[Desktop Entry]", *keys, "")))
        os.replace(part, entry)
    finally:
        Path(part).unlink(missing_ok=True)  # still there when the write or the rename failed
    launchers._run([xdg_mime, "default", ENTRY, SCHEME], launchers.TIMEOUT)


LAUNCHERS: tuple[Launcher, ...] = ()
HANDLER: Handler | None = Handler(check=_check, install=_install)
