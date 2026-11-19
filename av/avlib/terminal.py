"""Open in terminal's frontend: the terminal tab a task's conversation is handed to.

Rex on a Mac is the one adapter; Mac WezTerm, iTerm2 and Herdr have none (PARITY.md, named gaps), and
neither have Windows or Linux yet. The av server is a detached process whose PATH is whichever session
started it, and the rex CLI is on PATH only inside a Rex pane, so it is looked for on PATH and then
where the Rex app keeps it. No call starts a Rex server (`--autostart=false`).

Every tab opens in one Rex session, `SESSION`, made with the first tab when there is none: from outside
Rex, with more than one session, `rex run` refuses to guess one. A tab is "<window id> <block id>", one
opaque string. A Rex block closes when its program exits, so a live block is a live TUI (`alive`).
`focus` focuses the tab inside its session; bringing Rex to that session is the app's `session.select`,
which needs Remote Control (PARITY.md, Rex gaps), off by default, so av leaves that to Cmd+K.

Every process starts through `_run`, which tests replace. A rex that is missing, refuses, times out or
answers what cannot be read is an answer (`Refusal`), never an exception.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

TIMEOUT = 10  # seconds a rex call is given: rex's own default for one request
SESSION = "av"  # the Rex session every tab opens in
NEEDS = "Open in terminal needs Rex on this Mac"
# Where the Rex app keeps its CLI when it is not on PATH.
APP_REX = (Path.home() / "Library" / "Application Support" / "com.superlogical.rex" / "RexServer" / "Versions"
           / "Current" / "Rex Server.app" / "Contents" / "MacOS" / "rex")


@dataclass(frozen=True)
class Refusal:
    said: str  # why nothing was done


def _binary() -> str | None:
    """The rex CLI on this Mac: on PATH, else the app's. None off a Mac or with no Rex."""
    if sys.platform != "darwin":
        return None
    found = shutil.which("rex")
    if found:
        return found
    return str(APP_REX) if APP_REX.is_file() and APP_REX.stat().st_mode & 0o111 else None


def available() -> str:
    """"" when Open in terminal can open a tab here, else why not."""
    return "" if _binary() else NEEDS


def _run(argv: list[str], timeout: float) -> tuple[int, str]:
    """Run one rex call: its exit status and what it printed, its errors when it refused. The one place
    this module starts a process, and what tests replace. It raises what subprocess does."""
    out = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
    return out.returncode, out.stdout if out.returncode == 0 else out.stderr or out.stdout


def _rex(*args: str) -> str | Refusal:
    """What one rex call printed, or why it gave no answer."""
    binary = _binary()
    if binary is None:
        return Refusal(NEEDS)
    try:
        status, said = _run([binary, "--autostart=false", *args], TIMEOUT)
    except subprocess.TimeoutExpired:
        return Refusal(f"rex did not answer within {TIMEOUT:g} seconds")
    except OSError as e:
        return Refusal(f"rex could not be started: {e.strerror or e}")
    if status:
        return Refusal(f"rex refused: {said.strip()[:300] or 'it said nothing'}")
    return said


def _read(said: str | Refusal) -> dict | Refusal:
    if isinstance(said, Refusal):
        return said
    try:
        got = json.loads(said)
    except ValueError:
        got = None
    return got if isinstance(got, dict) else Refusal(f"rex answered what av cannot read: {said.strip()[:100]}")


def _tab(placed: object) -> str | Refusal:
    """A tab out of what rex says it made: {window_id, block_ids}."""
    window = placed.get("window_id") if isinstance(placed, dict) else None
    blocks = placed.get("block_ids") if isinstance(placed, dict) else None
    if not isinstance(window, str) or not isinstance(blocks, list) or not blocks or not isinstance(blocks[0], str):
        return Refusal(f"rex answered what av cannot read: {json.dumps(placed)[:100]}")
    return f"{window} {blocks[0]}"


def open(cwd: Path, argv: list[str], label: str) -> str | Refusal:
    """Run `argv` in `cwd` in a new tab labelled `label`, in `SESSION`, made with it when there is none:
    the tab, or why there is none."""
    listed = _read(_rex("ls", "--json"))
    if isinstance(listed, Refusal):
        return listed
    sessions = listed.get("sessions")
    sessions = sessions if isinstance(sessions, list) else []
    if any(isinstance(s, dict) and s.get("label") == SESSION for s in sessions):
        return _tab(_read(_rex("run", "-s", SESSION, "-c", str(cwd), "--label", label, "--json", "--", *argv)))
    made = _read(_rex("new", SESSION, "-c", str(cwd), "--window", label, "--json", "--", *argv))
    if isinstance(made, Refusal):
        return made
    windows = made.get("initial_windows")
    return _tab(windows[0] if isinstance(windows, list) and windows else None)


def _block(tab: str) -> str:
    return tab.split()[-1] if tab.split() else ""


def focus(tab: str) -> Refusal | None:
    """Focus the tab inside its Rex session."""
    said = _rex("focus", _block(tab))
    return said if isinstance(said, Refusal) else None


def close(tab: str) -> Refusal | None:
    """Close the tab, ending the program it runs."""
    said = _rex("block", "close", _block(tab))
    return said if isinstance(said, Refusal) else None


def alive(tabs: set[str]) -> set[str] | Refusal:
    """The tabs of `tabs` whose block is still there, from one listing of every session's blocks."""
    said = _rex("block", "ls", "-A", "-q", "--short=false")
    if isinstance(said, Refusal):
        return said
    blocks = set(said.split())
    return {tab for tab in tabs if _block(tab) in blocks}
