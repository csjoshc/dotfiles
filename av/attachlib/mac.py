"""The Mac's part of av-attach: the Rex and Terminal.app launchers, and the link handler, an applet.

Rex: the command runs in a tab of a new session, and the app is asked to show that session. No rex call finds
the session the app shows: an app is attached to several and the server keeps no record of the one in front, and
`rex new` asks no app to display what it made (Rex's guide, `rex skill show`). Showing a session is the app's own
`session.select`, which it refuses unless its Remote Control setting is on. With the setting off the launcher is
not found, so the next terminal of ORDER opens the command: a tab nobody sees is not opened.

Terminal.app: AppleScript's `do script`, which types one line into the shell of a new window.

The handler: `~/Applications/av-attach.app`, an applet whose `open location` handler runs the helper with the
link. It is built on this machine by `install` and never committed.

Every process starts through `launchers._run`, which tests replace.
"""

from __future__ import annotations

import json
import re
import shlex
import shutil
import sys
from pathlib import Path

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


def _terminal_app_open(binary: str, command: list[str]) -> str:
    """A new Terminal window, in front. `do script` types one line, so the command's words are joined into a
    line that a shell splits back into them."""
    script = [word for line in DO_SCRIPT for word in ("-e", line)]
    status, said = launchers._run([binary, *script, "--", shlex.join(command)], CONSENT)
    return launchers._opened(status, said, "Terminal")


def _script(helper: str) -> list[str]:
    """The applet's script, line by line: a link the system opens is handed to the helper as one argument.
    `quoted form of` makes one word of the link, whatever it holds, for the sh that `do shell script` starts,
    and one of the helper's path. The helper says itself why it opened nothing, so its exit status is not an
    error of the applet's, which would be a dialog."""
    literal = '"' + helper.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return [
        "on open location link",
        "\ttry",
        f'\t\tdo shell script quoted form of {literal} & " {machine.WINDOW} " & quoted form of link',
        "\tend try",
        "end open location",
    ]


def _runs(script: str) -> str:
    """The path of the program an applet's script runs, "" for a script that is not `_script`'s."""
    found = re.search(r'do shell script quoted form of "((?:[^"\\]|\\.)*)"', script)
    return re.sub(r"\\(.)", r"\1", found.group(1)) if found else ""


def _short(path: Path) -> str:
    """`path` as dt prints it: with ~ for the home folder."""
    home = str(Path.home())
    return "~" + str(path)[len(home):] if str(path).startswith(home + "/") else str(path)


def check() -> list[str]:
    """MISSING with no applet or no program for the scheme, DRIFT for an applet that runs another path and
    for a scheme another program opens, each naming it; nothing when links reach this checkout's helper."""
    if not APP.exists():
        return [f"MISSING {SCHEME} link handler {_short(APP)}: {FIX}"]
    lines = []
    status, said = launchers._run([OSADECOMPILE, str(APP)], launchers.TIMEOUT)
    runs = _runs(said) if status == 0 else ""
    if runs != machine.HELPER:
        lines.append(f"DRIFT {_short(APP)} runs {runs or 'a script that names no helper'}: {FIX}")
    status, said = launchers._run([OSASCRIPT, "-l", "JavaScript", "-e", OPENER], launchers.TIMEOUT)
    opener = said.strip() if status == 0 else ""
    if not opener:
        lines.append(f"MISSING {SCHEME} links open with no program: {FIX}")
    elif Path(opener).resolve() != APP.resolve():
        lines.append(f"DRIFT {SCHEME} links open with {opener}: {FIX}")
    return lines


def install() -> None:
    """Build the applet, give it the scheme and a bundle id, and register it. A step that fails is said and
    ends it; the check that follows says what is missing."""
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
        [OSACOMPILE, "-o", str(APP), *(word for line in _script(machine.HELPER) for word in ("-e", line))],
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
