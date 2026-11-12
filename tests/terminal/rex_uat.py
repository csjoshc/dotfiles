#!/usr/bin/env python3
"""Press Rex's shortcuts for real and check each result on the Rex server.

Opt-in and by hand, never from a test runner: it takes the keyboard for a couple of minutes. It sends
key presses through System Events (the calling terminal needs Accessibility), into a session it has Rex
create with Cmd+Shift+N, and stops at once when Rex is no longer the front app or the keys are not
landing in that session. What it cannot see from the server (pickers, fullscreen, appearance, the
session switch) it lists instead of pressing.

    python3 tests/terminal/rex_uat.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

REX = Path.home() / "Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
BUNDLE = "com.superlogical.rex"
REPO = Path(__file__).resolve().parents[2]
BADGE = "● BROADCAST · "
MODIFIERS = {"cmd": "command down", "shift": "shift down", "alt": "option down", "ctrl": "control down"}
# macOS virtual key codes on a US-ANSI keyboard.
KEYS = {"a": 0, "s": 1, "d": 2, "g": 5, "c": 8, "v": 9, "b": 11, "w": 13, "e": 14, "t": 17, "]": 30, "o": 31, "u": 32,
        "[": 33, "enter": 36, "l": 37, "j": 38, "k": 40, "/": 44, "n": 45, "backspace": 51, "esc": 53,
        "left": 123, "right": 124, "down": 125, "up": 126}
SKIPPED = ("Cmd+K session picker, Cmd+P Go to Anything, the palette and its entries (their lists are not on the server)",
           "Cmd+Shift+Up/Down previous and next session (it would move the keys into another session)",
           "Cmd+Enter fullscreen, Cmd+Shift+T light and dark (both change more than this session)",
           "Cmd+E on an agent pane and fan-out of an agent (they lease worktrees), Cmd+W on an agent")


class Abort(Exception):
    """The keys can no longer be trusted to land in the scratch session."""


def osa(*lines: str, argv: tuple[str, ...] = ()) -> str:
    script = [part for line in lines for part in ("-e", line)]
    return subprocess.run(["osascript", *script, *argv], capture_output=True, text=True, timeout=15).stdout.strip()


def guard() -> None:
    front = osa('tell application "System Events" to get bundle identifier of first process whose frontmost is true')
    if front != BUNDLE:
        raise Abort(f"Rex is not the front app ({front or 'unknown'}); stopped pressing keys")


def press(chord: str) -> None:
    guard()
    *modifiers, key = chord.split("+")
    using = f" using {{{', '.join(MODIFIERS[m] for m in modifiers)}}}" if modifiers else ""
    osa(f'tell application "System Events" to key code {KEYS[key]}{using}')
    time.sleep(.2)


def typed(text: str, enter: bool = True) -> None:
    guard()
    osa("on run argv", 'tell application "System Events" to keystroke (item 1 of argv)', "end run", argv=(text,))
    time.sleep(.2)
    if enter:
        press("enter")


def rex(*arguments: str, text: bool = False) -> Any:
    result = subprocess.run([str(REX), *arguments], capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f"rex {arguments[0]} failed")
    return result.stdout if text else json.loads(result.stdout or "null")


def sessions() -> set[str]:
    listed = rex("ls", "--json")
    return {item["session_id"] for item in (listed if isinstance(listed, list) else listed.get("sessions", []))}


class Session:
    def __init__(self, session: str) -> None:
        self.id = session

    def view(self) -> dict[str, Any]:
        return rex("session", "inspect", self.id, "--json")

    def tab(self) -> dict[str, Any]:
        view = self.view()
        return next(window for window in view["windows"] if window["window_id"] == view["active_window_id"])

    def tabs(self) -> list[str]:
        return [window["window_id"] for window in self.view()["windows"]]

    def panes(self, floating: bool = False) -> list[str]:
        return [block["block_id"] for layer in self.tab()["layers"] if (layer.get("kind") != "tiled") == floating
                for block in layer["blocks"]]

    def order(self) -> list[str]:
        def leaves(node: dict[str, Any]) -> list[str]:
            if "block_id" in node:
                return [node["block_id"]]
            return leaves(node["split"]["before"]) + leaves(node["split"]["after"])
        return [leaf for layer in self.tab()["layers"] if layer.get("kind") == "tiled" for leaf in leaves(layer["layout"])]

    def focused(self) -> str:
        return self.tab()["focused_block_id"]

    def screen(self, block: str | None = None) -> str:
        return rex("capture", "-s", self.id, "-b", block or self.focused(), "--trim", text=True)

    def program(self, block: str) -> str:
        return (rex("block", "call", "-s", self.id, "-b", block, "process").get("foreground") or {}).get("name", "")

    def running(self, name: str) -> list[str]:
        return [block for block in self.panes() if self.program(block) == name]


def until(check: Callable[[], object], seconds: float = 5) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        try:
            if check():
                return True
        except (RuntimeError, KeyError, StopIteration, ValueError):
            pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(.2)


RESULTS: list[tuple[str, bool]] = []
SHOTS = Path("/tmp/rex-uat-shots")
CURRENT: list[Session] = []


def shot(name: str) -> None:
    """A picture of Rex's front window, for what the server cannot report; needs Screen Recording, else it is skipped."""
    bounds = osa(f'tell application "System Events" to tell (first process whose bundle identifier is "{BUNDLE}") '
                 "to get {position, size} of front window").replace(" ", "")
    if bounds.count(",") == 3:
        SHOTS.mkdir(mode=0o700, exist_ok=True)
        subprocess.run(["screencapture", "-x", "-R", bounds, str(SHOTS / f"{name}.png")], capture_output=True, timeout=15, check=False)


def landing(s: Session) -> None:
    """Stop unless what is typed still arrives in the scratch session."""
    mark = "uat-" + uuid.uuid4().hex[:8]
    typed(": " + mark, enter=False)
    arrived = until(lambda: any(mark in s.screen(block) for block in s.panes() + s.panes(floating=True)), 3)
    if arrived:
        press("ctrl+u")
        return
    for _ in range(len(mark) + 2):
        press("backspace")
    raise Abort("the keys are no longer landing in the scratch session")


def step(name: str, do: Callable[[], object], check: Callable[[], object], seconds: float = 5) -> bool:
    try:
        do()
        passed = until(check, seconds)
    except Abort:
        raise
    except (RuntimeError, KeyError, StopIteration, ValueError, subprocess.SubprocessError) as error:
        passed, name = False, f"{name} ({error})"
    RESULTS.append((name, passed))
    print(("ok    " if passed else "FAIL  ") + name, flush=True)
    if not passed and CURRENT:
        shot("fail-" + str(len(RESULTS)))
        landing(CURRENT[0])
    return passed


def keys(*chords: str) -> Callable[[], None]:
    def pressed() -> None:
        for chord in chords:
            press(chord)
    return pressed


def shows(s: Session, block: str, text: str) -> Callable[[], bool]:
    return lambda: text in s.screen(block)


def scenario(s: Session) -> None:
    first = s.focused()
    # What the editing chords send, shown by cat -v with the tty's own line editing off.
    typed("stty -icanon -echo; cat -v; stty sane")
    for chord, seen in (("shift+enter", "^[[13;2u"), ("alt+backspace", "^[^?"), ("cmd+backspace", "^U"),
                        ("alt+left", "^[b"), ("alt+right", "^[f")):
        step(f"{chord} sends {seen}", keys(chord), shows(s, first, seen))
    press("ctrl+c")

    count = len(s.panes())
    step("cmd+d splits right", keys("cmd+d"), lambda: len(s.panes()) == count + 1)
    step("shift+cmd+d splits down", keys("shift+cmd+d"), lambda: len(s.panes()) == count + 2)
    here = s.focused()
    step("cmd+[ focuses the previous pane", keys("cmd+["), lambda: s.focused() != here)
    step("cmd+] focuses the next pane", keys("cmd+]"), lambda: s.focused() == here)
    step("alt+cmd+left focuses the pane to the left", keys("alt+cmd+left"), lambda: s.focused() == first)
    step("alt+cmd+right focuses a pane to the right", keys("alt+cmd+right"), lambda: s.focused() != first)
    layout = json.dumps(s.tab()["layers"])
    step("ctrl+cmd+left resizes the pane", keys("ctrl+cmd+left"), lambda: json.dumps(s.tab()["layers"]) != layout)
    whole = json.dumps(s.tab())
    step("shift+cmd+enter zooms the pane", keys("shift+cmd+enter"), lambda: json.dumps(s.tab()) != whole)
    press("shift+cmd+enter")
    count = len(s.panes())
    step("cmd+e clones a shell as a plain split right", keys("cmd+e"), lambda: len(s.panes()) == count + 1, 8)
    step("shift+cmd+e clones a shell as a plain split down", keys("shift+cmd+e"), lambda: len(s.panes()) == count + 2, 8)

    mark = "uat" + uuid.uuid4().hex[:6]
    if step("cmd+b turns broadcast on (tab badge)", keys("cmd+b"), lambda: s.tab()["label"].startswith(BADGE)):
        time.sleep(1)
        shot("broadcast-on")
        step("typing reaches every pane of the tab", lambda: typed(f"echo {mark}"),
             lambda: all(s.screen(block).count(mark) >= 2 for block in s.panes()), 8)
        step("cmd+b turns broadcast off", keys("cmd+b"), lambda: not s.tab()["label"].startswith(BADGE))

    press("alt+cmd+left")
    if s.focused() == s.panes()[0]:
        press("cmd+]")
    if step("cmd+j opens the pane list", keys("cmd+j"), lambda: len(s.panes(floating=True)) == 1, 8):
        step("a letter jumps to that pane and the list closes", keys("a"),
             lambda: not s.panes(floating=True) and s.focused() == s.panes()[0])
    order = s.order()
    if step("shift+cmd+j opens the swap list", keys("shift+cmd+j"), lambda: len(s.panes(floating=True)) == 1, 8):
        step("a letter swaps the two panes", keys("b"), lambda: not s.panes(floating=True) and s.order() != order)
    here = s.focused()
    if step("cmd+/ opens the shortcut list", keys("cmd+/"), lambda: len(s.panes(floating=True)) == 1, 8):
        step("esc closes it and focus returns", keys("esc"), lambda: not s.panes(floating=True) and s.focused() == here)

    typed("seq 300")
    until(lambda: "300" in s.screen())
    step("ctrl+cmd+k clears the scrollback", keys("ctrl+cmd+k"), lambda: len(s.screen().splitlines()) < 20)

    clipboard = subprocess.run(["pbpaste"], capture_output=True, timeout=10).stdout
    try:
        def saved() -> bool:
            path = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=10).stdout
            return "/.agent-local/handoff/scrollback-" in path and Path(path).is_file()
        if step("shift+cmd+s saves the scrollback and copies its path", keys("shift+cmd+s"), saved, 8):
            Path(subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=10).stdout).unlink()
    finally:
        subprocess.run(["pbcopy"], input=clipboard, timeout=10, check=False)

    typed("echo /etc/hosts")
    if step("shift+cmd+o lists the paths on screen", keys("shift+cmd+o"), lambda: len(s.panes(floating=True)) == 1, 8):
        step("enter opens the path in fresh beside the pane", keys("enter"), lambda: s.running("fresh"), 8)
        count = len(s.panes())
        if s.running("fresh") and until(lambda: s.focused() in s.running("fresh"), 2):
            step("cmd+w closes the pane", keys("cmd+w"), lambda: len(s.panes()) == count - 1, 8)

    typed(f"cd {REPO}")
    if step("shift+cmd+v opens reviewr on the worktree", keys("shift+cmd+v"), lambda: s.running("herdr-reviewr"), 8):
        step("shift+cmd+v again closes it", keys("shift+cmd+v"), lambda: not s.running("herdr-reviewr"), 8)

    # A `done` record: the watcher notifies only for blocked and error.
    agent = s.focused()
    typed("printf '\\e]7501;state=done\\e\\\\'; sleep 40")
    until(lambda: rex("block", "call", "-s", s.id, "-b", agent, "program_status")["records"])
    press("cmd+]")
    step("cmd+down jumps to the pane that needs you", keys("cmd+down"), lambda: s.focused() == agent)
    press("cmd+]")
    step("cmd+up goes to the previous agent", keys("cmd+up"), lambda: s.focused() == agent)

    tabs = s.tabs()
    step("cmd+t opens a tab", keys("cmd+t"), lambda: len(s.tabs()) == len(tabs) + 1)
    size = rex("block", "call", "-s", s.id, "-b", s.focused(), "size")
    if max(1, size["columns"] // 75) * max(1, min(2, size["rows"] // 22)) > 1:
        step("shift+cmd+g fans a shell out into a grid", keys("shift+cmd+g"), lambda: len(s.panes()) > 1, 10)
    else:
        print(f"skip  shift+cmd+g: a {size['columns']}x{size['rows']} pane has room for one", flush=True)
        press("cmd+d")
        until(lambda: len(s.panes()) > 1)
    newest = s.tab()["window_id"]
    step("cmd+left shows the previous tab", keys("cmd+left"), lambda: s.tab()["window_id"] != newest)
    step("cmd+right shows the next tab", keys("cmd+right"), lambda: s.tab()["window_id"] == newest)
    tabs = s.tabs()
    step("shift+cmd+left moves the tab left", keys("shift+cmd+left"), lambda: s.tabs() != tabs)
    step("shift+cmd+right moves it back", keys("shift+cmd+right"), lambda: s.tabs() == tabs)
    if len(s.panes()) > 1:
        step("shift+cmd+b breaks the pane out into a tab", keys("shift+cmd+b"), lambda: len(s.tabs()) == len(tabs) + 1)
        # The app selects the new tab a moment after the server has it; a rename pressed in between
        # names the tab the pane came from (seen 2026-11-11).
        until(lambda: s.tab()["window_id"] not in tabs)
        time.sleep(1)
    def rename() -> None:
        press("shift+cmd+l")
        typed("uat-tab")
    step("shift+cmd+l renames the tab", rename, lambda: s.tab()["label"] == "uat-tab")
    tabs = s.tabs()
    step("shift+cmd+w closes the tab", keys("shift+cmd+w"), lambda: len(s.tabs()) == len(tabs) - 1)


def main() -> int:
    before = sessions()
    osa(f'tell application id "{BUNDLE}" to activate')
    time.sleep(1)
    session = None
    try:
        press("shift+cmd+n")
        if not until(lambda: sessions() - before, 6):
            raise Abort("Cmd+Shift+N created no session")
        session = Session((sessions() - before).pop())
        CURRENT.append(session)
        RESULTS.append(("shift+cmd+n creates a session", True))
        print("ok    shift+cmd+n creates a session", flush=True)
        mark = ": uat-" + uuid.uuid4().hex[:8]
        typed(mark, enter=False)
        if not until(lambda: mark in session.screen(), 4):
            for _ in mark:
                press("backspace")
            raise Abort("the keys are not landing in the new session")
        press("ctrl+u")
        shot("start")
        scenario(session)
    except Abort as stop:
        print(f"STOP  {stop}", flush=True)
    finally:
        if session:
            subprocess.run([str(REX), "kill", session.id], capture_output=True, timeout=15, check=False)
    failed = [name for name, passed in RESULTS if not passed]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    for line in SKIPPED:
        print("not pressed: " + line)
    return 1 if failed or not RESULTS else 0


if __name__ == "__main__":
    sys.exit(main())
