"""Linux's part of av-attach: what makes a desktop open an av-attach:// link with the helper. Linux has no
launcher of its own: WezTerm and $TERMINAL are the shared ones (launchers.py).

The handler is a desktop entry in the user's applications folder and its place as the default for the
scheme, which xdg-mime keeps. A machine with no xdg-mime has no desktop that opens a link (the headless Pi):
there the check says the handler is not applicable, and an install does nothing.
"""

from __future__ import annotations

import re
import shutil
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
    return Path.home() / ".local" / "share" / "applications" / ENTRY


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
    """The command line `entry` runs, as written there: "" when it has none, None when there is no entry."""
    try:
        lines = entry.read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return None
    return next((line.removeprefix("Exec=") for line in lines if line.startswith("Exec=")), "")


def _check() -> list[str]:
    """A line for each piece that is not as an install leaves it: the entry and what it runs, then the default
    as xdg-mime tells it."""
    xdg_mime = shutil.which("xdg-mime")
    if xdg_mime is None:
        return ["not applicable: no xdg-mime on this machine"]
    lines = []
    entry = _entry()
    runs = _runs(entry)
    if runs is None:
        lines.append(f"MISSING av-attach link handler {entry}: {FIX}")
    elif runs != _command():
        lines.append(f"DRIFT av-attach link handler {entry} runs {runs or 'nothing'}, not {_command()}: {FIX}")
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
    entry.parent.mkdir(parents=True, exist_ok=True)
    # NoDisplay: it opens links, and is no application for a menu to list.
    keys = ("Type=Application", "Name=av-attach", f"Exec={_command()}", f"MimeType={SCHEME};", "NoDisplay=true")
    entry.write_text("\n".join(("[Desktop Entry]", *keys, "")), encoding="utf-8")
    launchers._run([xdg_mime, "default", ENTRY, SCHEME], launchers.TIMEOUT)


LAUNCHERS: tuple[Launcher, ...] = ()
HANDLER: Handler | None = Handler(check=_check, install=_install)
