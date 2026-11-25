"""The Mac's part of av-attach: the Rex and Terminal.app launchers, and the link handler, an applet.

Rex: the command runs in a tab of a new session, and the app is asked to show that session. No rex call finds
the session the app shows: an app is attached to several and the server keeps no record of the one in front, and
`rex new` asks no app to display what it made (Rex's guide, `rex skill show`). Showing a session is the app's own
`session.select`, which it refuses unless its Remote Control setting is on. With the setting off the launcher is
not found, so the next terminal of ORDER opens the command: a tab nobody sees is not opened.

Terminal.app: AppleScript's `do script`, which types one line into the shell of a new window. That shell is
interactive, and a control character typed into it is a key (a tab is completion's): a command that holds one is
not typed. Nor is one that holds any other character outside printable ASCII (below U+0020 or above U+007E):
bash without a UTF-8 locale reads a byte above 0x7F as ESC and a key. Such a command is refused, never
stripped, escaped or encoded: what is typed is the command's own words, in printable ASCII, or nothing.

The handler: `~/Applications/av-attach.app`, an applet whose `open location` handler runs the helper with the
link, on the tooling Python (lib/python_runtime.py). It is built on this machine by `install` and never committed.

Every process starts through `launchers._run`, which tests replace.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import unicodedata
from pathlib import Path
from typing import Any

from attachlib import launchers, machine
from attachlib.launchers import Launcher
from attachlib.machine import Handler

# Where the Rex app keeps its CLI, which is on PATH only inside a Rex pane.
APP_REX = (Path.home() / "Library" / "Application Support" / "com.superlogical.rex" / "RexServer" / "Versions"
           / "Current" / "Rex Server.app" / "Contents" / "MacOS" / "rex")
REX_ID = "com.superlogical.rex"  # the Rex app's bundle id, and the domain of its settings
REMOTE_CONTROL = "rex.client.remoteControl"  # the setting that lets the CLI ask the app for an action
SESSION = "av-attach"  # the label of the session each tab opens in
# Seconds Terminal is given. The first time, macOS asks whether av-attach may control Terminal, and `do script`
# waits for the answer.
CONSENT = 120.0
OSASCRIPT = "/usr/bin/osascript"
# What osascript runs for Terminal. The line to type is the script's argument and no part of its text, so
# nothing of a command is read as AppleScript.
DO_SCRIPT = (
    "on run {typed}",
    '\ttell application "Terminal"',
    "\t\tdo script typed",
    "\t\tactivate",
    "\tend tell",
    "end run",
)

APP = Path.home() / "Applications" / "av-attach.app"  # the applet
SCHEME = "av-attach"
BUNDLE = "local.dotfiles.av-attach"  # the applet's bundle id
FIX = "run dt up av-client"
OSACOMPILE = "/usr/bin/osacompile"
OSADECOMPILE = "/usr/bin/osadecompile"
PLISTBUDDY = "/usr/libexec/PlistBuddy"
LSREGISTER = "/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister"
# JavaScript for osascript: the path of the program that opens an av-attach link on this Mac, "" with none.
OPENER = ('ObjC.import("AppKit"); var app = $.NSWorkspace.sharedWorkspace.URLForApplicationToOpenURL('
          f'$.NSURL.URLWithString("{SCHEME}://open")); app.isNil() ? "" : app.path.js')


def _rex() -> str | None:
    """The rex CLI, on PATH or the app's, when the app takes an action from it: None with no Rex, and with
    Remote Control off (`dt setup --rex` turns it on)."""
    binary = shutil.which("rex") or shutil.which(str(APP_REX))
    if binary is None:
        return None
    status, said = launchers._run(["/usr/bin/defaults", "read", REX_ID, REMOTE_CONTROL], launchers.TIMEOUT)
    return binary if status == 0 and said.strip() == "1" else None


def _session(said: str) -> str:
    """The id of the session `rex new --json` says it made, "" when that cannot be read."""
    try:
        made = json.loads(said)
    except ValueError:
        return ""
    session = made.get("session_id") if isinstance(made, dict) else None
    return session if isinstance(session, str) else ""


def _unseen(why: str) -> str:
    """What is said of a tab that was opened and is not shown."""
    return f"Rex opened a tab it does not show ({why}): press Cmd+K in Rex and go to the session {SESSION}"


def _rex_open(binary: str, command: list[str]) -> str:
    """A tab in a new session, then that session in front of the user. --autostart=false: a server started by
    this call would have no app, and would run the command unseen."""
    rex = [binary, "--autostart=false"]
    status, said = launchers._run([*rex, "new", SESSION, "--json", "--", *command], launchers.TIMEOUT)
    if status:
        return launchers._opened(status, said, "Rex")
    session = _session(said)
    if not session:
        return _unseen(f"rex answered what av-attach cannot read: {said.strip()[:100]}")
    # In front before it is asked: the link was opened in a browser, and an app in the background may not
    # perform an action (Rex's guide).
    status, said = launchers._run(["/usr/bin/open", "-b", REX_ID], launchers.TIMEOUT)
    if status == 0:
        status, said = launchers._run([*rex, "do", "session.select", f"session_id={session}"], launchers.TIMEOUT)
    return _unseen(said.strip()[:300] or f"status {status}") if status else ""


def _terminal_app() -> str | None:
    """osascript, which every Mac has, as it has Terminal.app."""
    return shutil.which(OSASCRIPT)


def _typed(command: list[str]) -> str:
    """The line Terminal types for `command`: every word in single quotes, where sh, bash and zsh read
    nothing, and a quote inside a word as shlex writes one. shlex.join leaves a word bare when sh reads
    nothing in it, and the shell that is typed into is the user's: zsh makes the path of sh of a bare `=sh`."""
    return " ".join("'" + word.replace("'", "'\"'\"'") + "'" for word in command)


def _terminal_app_open(binary: str, command: list[str]) -> str:
    """A new Terminal window, in front. `do script` types one line, so the command's words are joined into a
    line that a shell splits back into them. It types into an interactive shell, where a control character
    is a key (a tab is completion's) and nothing shows what the line editor makes of one: the words that ran
    might not be the command's. So a command with a control character or a line break in any word is not
    typed, and the answer holds nothing of the word. The three categories are the ones avlib.attach refuses
    in a link's folder, named again here: attachlib loads no avlib.

    A byte above 0x7F is a key too, in bash without a UTF-8 locale, where readline reads it as ESC and a
    key: typed there, the line for a folder whose name was three accented capitals and then `; touch hit #`
    ran `touch hit` after an `n` (tests/av/attach_typed_ascii_test.py). A link's folder may hold such a
    letter. So a command with any other character outside printable ASCII is not typed either, and gets a
    sentence of its own: every byte of a line that is typed is between 0x20 and 0x7E."""
    if any(unicodedata.category(char) in ("Cc", "Zl", "Zp") for word in command for char in word):
        return ("Terminal opened no window, because a word of the command holds a control character, which "
                "Terminal would type as a key")
    if any(not " " <= char <= "~" for word in command for char in word):
        return ("Terminal opened no window, because a word of the command holds a character outside printable "
                "ASCII, which a shell without a UTF-8 locale would read as a key")
    script = [word for line in DO_SCRIPT for word in ("-e", line)]
    status, said = launchers._run([binary, *script, "--", _typed(command)], CONSENT)
    return launchers._opened(status, said, "Terminal")


def _tooling() -> Any:
    """lib/python_runtime.py, which names the tooling Python. Imported when the handler is checked or installed,
    not when this module is loaded: the helper loads this module for its launchers at every link and never asks
    for the name."""
    lib = str(Path(__file__).resolve().parents[2] / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import python_runtime

    return python_runtime


def _words() -> list[str]:
    """What the applet runs before the link: the tooling Python by its path, the helper and the window word.
    The interpreter is named so that sh looks nothing up: on the PATH `do shell script` gives it, python3 is
    Apple's 3.9, and the helper started there by its shebang ends at an import and says nothing."""
    return [_tooling().tooling_python("darwin"), machine.HELPER, machine.WINDOW]


def _script(words: list[str], between: str = " ") -> list[str]:
    """The applet's script, line by line: a link the system opens is handed to the helper as one argument.
    `quoted form of` makes one word of the link, whatever it holds, for the sh that `do shell script` starts,
    and one of each of `words`, which it holds as strings. Between two of them sh reads `between`: a blank in
    every script an install writes, and the unquoted window word in the one it wrote before, which `_runs`
    rebuilds. The helper says itself why it opened nothing, so its exit status is not an error of the
    applet's, which would be a dialog."""
    strings = ('"' + word.replace("\\", "\\\\").replace('"', '\\"') + '"' for word in words)
    line = f' & "{between}" & '.join(f"quoted form of {operand}" for operand in (*strings, "link"))
    return [
        "on open location link",
        "\ttry",
        f"\t\tdo shell script {line}",
        "\tend try",
        "end open location",
    ]


def _runs(script: str) -> list[str]:
    """The words an applet's script runs before the link, in order, when the script is line for line the one
    `_script` writes for them: the strings its `do shell script` line quotes. The helper alone for the script
    an install wrote before it named the interpreter, whose window word stood unquoted before the link. None
    for any other script, whatever it quotes: one that runs something else as well, or hands sh the link
    unquoted, is not read as an install's."""
    line = re.search(r"do shell script (.*)", script)
    strings = re.findall(r'(quoted form of )?"((?:[^"\\]|\\.)*)"', line.group(1)) if line else []
    words = [re.sub(r"\\(.)", r"\1", text) for quoted, text in strings if quoted]
    written = script.splitlines()
    if written == _script(words):
        return words
    return words[:1] if written == _script(words[:1], f" {machine.WINDOW} ") else []


def _short(path: Path) -> str:
    """`path` as dt prints it: with ~ for the home folder."""
    home = str(Path.home())
    return "~" + str(path)[len(home):] if str(path).startswith(home + "/") else str(path)


def check() -> list[str]:
    """MISSING with no applet, no program for the scheme or no executable file at the tooling Python's path;
    DRIFT for an applet whose script is not line for line the one an install writes and for a scheme another
    program opens, each naming it; nothing when links reach this checkout's helper on the tooling Python."""
    if not APP.exists():
        return [f"MISSING {SCHEME} link handler {_short(APP)}: {FIX}"]
    lines = []
    words = _words()
    status, said = launchers._run([OSADECOMPILE, str(APP)], launchers.TIMEOUT)
    runs = _runs(said) if status == 0 else []
    if runs != words:
        # One word before the link is a program sh starts by its shebang: the helper, in the script an install
        # wrote before it named the interpreter.
        what = f"{runs[0]} by its shebang" if len(runs) == 1 else (" ".join(runs) or "a script that names no helper")
        lines.append(f"DRIFT {_short(APP)} runs {what}: {FIX}")
    if shutil.which(words[0]) is None:  # no executable file at that path; nothing is started to find out
        lines.append(f"MISSING {_short(Path(words[0]))}, the Python {APP.name} starts the helper with: "
                     f"{_tooling().remedy('darwin')}")
    status, said = launchers._run([OSASCRIPT, "-l", "JavaScript", "-e", OPENER], launchers.TIMEOUT)
    opener = said.strip() if status == 0 else ""
    if not opener:
        lines.append(f"MISSING {SCHEME} links open with no program: {FIX}")
    elif Path(opener).resolve() != APP.resolve():
        lines.append(f"DRIFT {SCHEME} links open with {opener}: {FIX}")
    return lines


def install() -> None:
    """Build the applet, give it the scheme and a bundle id, and register it. A step that fails is said and
    ends it; the check that follows says what is missing. The applet is built whether or not the interpreter
    is there: its script names a path."""
    # A fresh applet: osacompile keeps the Info.plist of one that is there, and adding a key it has fails.
    shutil.rmtree(APP, ignore_errors=True)
    APP.parent.mkdir(parents=True, exist_ok=True)
    plist = [
        f"Add :CFBundleIdentifier string {BUNDLE}",
        "Add :CFBundleURLTypes array",
        "Add :CFBundleURLTypes:0 dict",
        "Add :CFBundleURLTypes:0:CFBundleURLSchemes array",
        f"Add :CFBundleURLTypes:0:CFBundleURLSchemes:0 string {SCHEME}",
    ]
    steps = (
        [OSACOMPILE, "-o", str(APP), *(word for line in _script(_words()) for word in ("-e", line))],
        [PLISTBUDDY, *(word for change in plist for word in ("-c", change)), str(APP / "Contents" / "Info.plist")],
        [LSREGISTER, "-f", str(APP)],
    )
    for argv in steps:
        status, said = launchers._run(argv, launchers.TIMEOUT)
        if status:
            why = said.strip()[:300] or f"it exited with status {status}"
            print(f"{SCHEME} link handler: {Path(argv[0]).name} failed: {why}", file=sys.stderr)
            return


LAUNCHERS: tuple[Launcher, ...] = (
    Launcher("rex", _rex, _rex_open),
    Launcher("terminal-app", _terminal_app, _terminal_app_open),
)
HANDLER: Handler | None = Handler(check, install)
