#!/usr/bin/env python3
"""Press Rex's shortcuts for real and check each result on the Rex server.

Opt-in and by hand, never from a test runner: it takes the keyboard for a couple of minutes. It sends
key presses through System Events (the calling terminal needs Accessibility), into a session it has Rex
create with Cmd+N and give a tab with Cmd+T, and stops at once when Rex is no longer the front app or
the keys are not landing in that session. What it cannot see from the server (pickers, fullscreen,
appearance, the session switch) it lists instead of pressing.

    python3 tests/terminal/rex_uat.py

With `agents` it instead runs real agents through whole workflows, without the keyboard: a session
nobody is looking at, driven with the rex CLI, where Claude Code asks for a permission, its hooks set
the status record, the watcher is handed a notification, the pane is cloned into a leased worktree
and both are closed; then Devin answers one prompt. It spends a few model calls, posts real
notifications through the live watcher, and returns the lease it took. The g- names are a work
pack's launchers, which hand the agent an approved set of variables with no REX_BLOCK in it: Claude
Code through the same workflow, and OMP and opencode each asking one question. `codex` asks to run
one command in the primary checkout, which Codex must already trust.

    python3 tests/terminal/rex_uat.py agents [claude] [devin] [codex] [g-claude] [g-omp] [g-opencode]

With `leases` it checks the worktree paths with a plain program, no agent and no keyboard: a fan-out
whose every cell takes a lease (timed against Rex's 30 s limit), and a clone the pool must refuse.

    python3 tests/terminal/rex_uat.py leases

With `mouse` it takes the pointer as well as the keyboard: double click, drag and triple click each
copy (Copy on selection must be on), Cmd+click on a URL, an OSC 8 link and a path, OSC 52, a click,
the wheel and Shift+drag in a program that asks for mouse reports, Option+click, a click to focus
a pane and a drag of the divider. It finds the pane on screen from a screenshot, so any toolbar
layout works and the terminal needs Screen Recording. The path opens in the app macOS picks for it;
the run ends that app only when the click started it.

    python3 tests/terminal/rex_uat.py mouse
"""
from __future__ import annotations

import http.server
import json
import struct
import subprocess
import sys
import threading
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
        "pageup": 116, "pagedown": 121,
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
    # alt+d is bound nowhere: it shows whether Option reaches programs as Meta.
    for chord, seen in (("shift+enter", "^[[13;2u"), ("alt+backspace", "^[^?"), ("cmd+backspace", "^U"),
                        ("alt+left", "^[b"), ("alt+right", "^[f"), ("alt+d", "^[d")):
        step(f"{chord} sends {seen}", keys(chord), shows(s, first, seen))
    press("ctrl+c")

    # Every typing key passes through init.lua's broadcast functions; this is what that costs.
    line = "x" * 60
    began = time.monotonic()
    typed(": " + line, enter=False)
    step("60 typed characters arrive within 3 s", lambda: None, lambda: line in s.screen(first), 3)
    print(f"      60 characters took {time.monotonic() - began:.2f} s", flush=True)
    press("ctrl+u")
    clipboard = subprocess.run(["pbpaste"], capture_output=True, timeout=10).stdout
    try:
        pasted = "paste" + uuid.uuid4().hex[:6]
        subprocess.run(["pbcopy"], input=pasted.encode(), timeout=10, check=False)
        typed(": ", enter=False)
        step("cmd+v pastes", keys("cmd+v"), lambda: pasted in s.screen(first))
        press("ctrl+u")
    finally:
        subprocess.run(["pbcopy"], input=clipboard, timeout=10, check=False)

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

        def only_here(text: str) -> bool:
            here = s.focused()
            return text in s.screen(here) and not any(text in s.screen(block) for block in s.panes() if block != here)
        # A reload forgets which tab was broadcasting; the next key must end it, not mirror.
        press("cmd+b")
        until(lambda: s.tab()["label"].startswith(BADGE))
        rex("config", "reload", text=True)
        time.sleep(2)
        mark = "uat" + uuid.uuid4().hex[:6]
        step("after a config reload typing stays in its pane", lambda: typed(f": {mark}"), lambda: only_here(mark), 8)
        step("and cmd+b clears the badge the reload left", keys("cmd+b"), lambda: not s.tab()["label"].startswith(BADGE))
        # Typing in another tab must never reach the tab that was broadcasting.
        press("cmd+b")
        until(lambda: s.tab()["label"].startswith(BADGE))
        first_tab, mark = s.tab()["window_id"], "uat" + uuid.uuid4().hex[:6]
        press("cmd+t")
        until(lambda: s.tab()["window_id"] != first_tab)
        time.sleep(1)
        typed(f": {mark}")

        def stayed() -> bool:
            view = s.view()
            other = next(window for window in view["windows"] if window["window_id"] == first_tab)
            leaked = any(mark in s.screen(block["block_id"]) for layer in other["layers"] for block in layer["blocks"])
            return mark in s.screen() and not leaked and not other["label"].startswith(BADGE)
        step("a key typed in another tab ends the broadcast and reaches only that tab", lambda: None, stayed, 8)
        press("cmd+w")
        until(lambda: s.tab()["window_id"] == first_tab)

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
    # The agent jumps have no key in Rex (Cmd+Up/Down walk the tabs); the palette runs these actions.
    step("jump to the next agent focuses the pane that needs you", lambda: act(s, s.focused(), "jump_agent"), lambda: s.focused() == agent)
    press("cmd+]")
    step("previous agent goes back to it", lambda: act(s, s.focused(), "previous_agent"), lambda: s.focused() == agent)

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
    step("cmd+up shows the previous tab", keys("cmd+up"), lambda: s.tab()["window_id"] != newest)
    step("cmd+down shows the next tab", keys("cmd+down"), lambda: s.tab()["window_id"] == newest)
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
    step("shift+pageup scrolls without typing into the pane", keys("shift+pageup", "shift+pagedown"), lambda: "~" not in s.screen()[-40:])

    # Cmd+W down to the last pane: the session must end with it, not linger empty.
    def close_all() -> None:
        for _ in range(40):
            if s.id not in sessions() or not s.view().get("windows"):
                return
            press("cmd+w")
            time.sleep(.6)
    step("cmd+w on the last pane ends the session", close_all, lambda: s.id not in sessions(), 10)


HOLDER_PREFIX = "bootstrap-fanout-"


def send(s: Session, block: str, text: str, enter: bool = True) -> None:
    rex("send", "-s", s.id, "-b", block, text, text=True)
    if enter:
        # An agent's composer takes text and an Enter that arrive together as one paste and does not submit it.
        time.sleep(1)
        rex("send-key", "-s", s.id, "-b", block, "enter", text=True)


def act(s: Session, block: str, name: str, *arguments: str) -> float:
    """Run one of init.lua's actions as the server would for a key; the seconds it took."""
    started = time.monotonic()
    rex("do", name, "-s", s.id, "-b", block, *arguments, text=True)
    return time.monotonic() - started


def records(s: Session, block: str) -> list[dict[str, Any]]:
    return rex("block", "call", "-s", s.id, "-b", block, "program_status")["records"]


def front(s: Session, block: str) -> dict[str, Any]:
    return rex("block", "call", "-s", s.id, "-b", block, "process").get("foreground") or {}


def runs(s: Session, block: str, program: str) -> bool:
    process = front(s, block)
    return program in (process.get("name"), Path(process.get("invoked_path") or process.get("path") or "").name)


def leased() -> dict[str, dict[str, Any]]:
    listed = subprocess.run(["treehouse", "status", "--json"], cwd=REPO, capture_output=True, text=True, timeout=30)
    return {entry["path"]: entry for entry in json.loads(listed.stdout or "[]") if entry.get("status") == "leased"}


def start(s: Session, block: str, command: str, program: str) -> bool:
    """Start an agent and wait for its screen to settle, accepting a trust-this-folder question."""
    send(s, block, command)
    seen = [""]

    def settled() -> bool:
        screen = s.screen(block)
        if "trust" in screen.lower() and "yes" in screen.lower() and "trusted" not in seen:
            seen.append("trusted")
            rex("send-key", "-s", s.id, "-b", block, "enter", text=True)
            return False
        # Codex offers its update before anything else; Esc skips it this once.
        if "Update available" in screen and "esc skip" in screen and "skipped" not in seen:
            seen.append("skipped")
            rex("send-key", "-s", s.id, "-b", block, "esc", text=True)
            return False
        steady, seen[0] = screen == seen[0], screen
        return steady and runs(s, block, program)
    return until(settled, 60)


def passed(name: str, ok: object, detail: str = "") -> bool:
    RESULTS.append((name, bool(ok)))
    print(("ok    " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail and not ok else ""), flush=True)
    return bool(ok)


def tail(s: Session, block: str) -> str:
    try:
        return " / ".join(line.strip() for line in s.screen(block).splitlines()[-6:] if line.strip())[:300]
    except RuntimeError as error:
        return str(error)


def claude_workflow(s: Session, shell: str, scratch: Path, notices: Path, launcher: str = "claude --model haiku") -> None:
    name = launcher.split()[0]
    agent = rex("split", "-s", s.id, "-b", shell, "--split=right", "--focus=false", "--json")["block_ids"][0]
    router = REPO / "bin/agent-notify.sh"
    hook = lambda word: [{"type": "command", "command": f"{router} {word}"}]  # noqa: E731
    # The installed hooks call the primary checkout's router; these call this checkout's, for this session only.
    (scratch / "settings.json").write_text(json.dumps({"hooks": {
        "Notification": [{"matcher": "^(permission_prompt|elicitation_dialog|elicitation_url_dialog|agent_needs_input)$",
                          "hooks": hook("waiting")}],
        "Stop": [{"hooks": hook("done")}], "StopFailure": [{"hooks": hook("error")}]}}))
    command = f"{launcher} --permission-mode default --settings {scratch / 'settings.json'}"
    if not passed(f"{name} starts in a Rex pane", start(s, agent, command, "claude"), tail(s, agent)):
        return
    marker = scratch / "touched"
    send(s, agent, f"Use the Bash tool to run exactly this command and nothing else: touch {marker}")
    own: list[str] = []

    def waiting() -> list[dict[str, Any]]:
        # Claude Code also reports on the root record itself (app claude-code); note what it says.
        own.extend(r["state"] for r in records(s, agent) if not r.get("id") and r["state"] not in own[-1:])
        return [r for r in records(s, agent) if r.get("id") == "agent-hook" and r.get("state") == "blocked"]
    if passed("a permission prompt sets a blocked record through the hook", until(waiting, 90), tail(s, agent)):
        record = waiting()[0]
        passed("the record names the agent", record.get("app") == "claude", json.dumps(record))
        passed("the record says what it waits for", record.get("kind") == "permission" and record.get("msg"), json.dumps(record))
        # Claude Code's own record (app claude-code) comes seconds before its hook's, and the wait is one notice.
        def noticed() -> list[str]:
            return [line for line in notices.read_text().splitlines() if line.startswith(("claude is waiting|", "claude-code is waiting|"))]
        passed("the watcher is handed one notification for it, not one per record", until(noticed, 10) and len(noticed()) == 1,
               notices.read_text()[:300])
        act(s, shell, "jump_agent")
        passed("jump to the next agent focuses the waiting pane", until(lambda: s.focused() == agent, 5))
        rex("send-key", "-s", s.id, "-b", agent, "enter", text=True)
        passed("approving runs the tool", until(marker.exists, 60), tail(s, agent))

    def done() -> bool:
        return any(r.get("id") == "agent-hook" and r.get("state") == "done" for r in records(s, agent))
    passed("the end of the turn sets a done record", until(done, 90), json.dumps(records(s, agent))[:300])
    waiting()
    print("      states claude reported itself: " + (", ".join(own) or "none"), flush=True)

    before, panes = leased(), set(s.panes())
    took = act(s, agent, "clone", "direction=down")
    clone = next(iter(set(s.panes()) - panes), None)
    if passed(f"clone opens a pane ({took:.1f} s)", clone):
        assert clone is not None
        in_lease = until(lambda: "/.treehouse/" in (front(s, clone).get("cwd") or "") and runs(s, clone, "claude"), 30)
        passed("the clone runs the same agent in a treehouse worktree", in_lease,
               f"{front(s, clone).get('name')} in {front(s, clone).get('cwd')}: {tail(s, clone)}")
        new = [entry for path, entry in leased().items() if path not in before]
        passed("the worktree is leased under the clone's holder",
               len(new) == 1 and new[0].get("lease_holder", "").startswith(HOLDER_PREFIX), json.dumps(new)[:300])
        if name != "claude":
            # A clone replays the command line (wsl/program_clone_lease.py), and what a launcher put in
            # the environment is not on it.
            def configured(block: str) -> bool:
                listed = subprocess.run(["ps", "eww", "-o", "command=", "-p", str(front(s, block)["pid"])], capture_output=True, text=True, timeout=10)
                return " CLAUDE_CONFIG_DIR=" in listed.stdout
            if configured(agent):
                print(f"      the clone {'keeps' if configured(clone) else 'starts plain claude, without'} {name}'s environment", flush=True)
        act(s, shell, "previous_agent")
        passed("previous agent focuses a pane with a status", until(lambda: s.focused() in (agent, clone), 5))
        try:
            took = act(s, clone, "close_pane")
            passed(f"closing the clone removes its pane ({took:.1f} s)", until(lambda: clone not in s.panes(), 8))
        except RuntimeError as error:
            passed("closing the clone removes its pane", False, str(error))
    took = act(s, agent, "close_pane")
    passed(f"closing the agent removes its pane ({took:.1f} s)", until(lambda: agent not in s.panes(), 8))
    passed("the agent left on its own exit command, before the 5 s limit", .5 < took < 4.8, f"{took:.1f} s")
    for entry in (entry for path, entry in leased().items() if path not in before):
        clean = not subprocess.run(["git", "-C", entry["path"], "status", "--porcelain"], capture_output=True, text=True, timeout=30).stdout
        if clean and entry.get("lease_holder", "").startswith(HOLDER_PREFIX):
            subprocess.run(["treehouse", "return", entry["path"], "--if-lease-id=" + entry["lease_id"],
                            "--if-lease-holder=" + entry["lease_holder"]], cwd=REPO, capture_output=True, timeout=60, check=False)
        passed("the lease taken for the clone is returned", entry["path"] not in leased(), entry["path"])


def devin_workflow(s: Session, shell: str, notices: Path) -> None:
    agent = rex("split", "-s", s.id, "-b", shell, "--split=right", "--focus=false", "--json")["block_ids"][0]
    if not passed("devin starts in a Rex pane", start(s, agent, "devin", "devin"), tail(s, agent)):
        return
    send(s, agent, "Reply with exactly one word and use no tools: pong")
    states: list[str] = []

    def reported() -> bool:
        states.extend(r["state"] for r in records(s, agent) if r.get("effective_app") == "devin" and r["state"] not in states)
        return bool(states)
    passed("devin reports its own status record", until(reported, 60), tail(s, agent))
    passed("devin answers", until(lambda: s.screen(agent).lower().count("pong") >= 2, 90), tail(s, agent))
    until(lambda: reported() and states[-1] != "working", 20)
    send(s, agent, "Use your question tool to ask me one multiple-choice question: which color, red or blue? Do nothing else.")

    def asking() -> bool:
        reported()
        return any(r["state"] == "blocked" for r in records(s, agent))
    if passed("a question from devin sets a blocked record", until(asking, 90), tail(s, agent)):
        passed("the watcher is handed a notification for it",
               until(lambda: any(line.startswith("devin is waiting|") for line in notices.read_text().splitlines()), 10),
               notices.read_text()[:200])
        act(s, shell, "jump_agent")
        passed("jump to the next agent focuses the asking pane", until(lambda: s.focused() == agent, 5))
        rex("send-key", "-s", s.id, "-b", agent, "enter", text=True)
        passed("answering clears the blocked state", until(lambda: not asking(), 60), json.dumps(records(s, agent))[:300])
        until(lambda: reported() and states[-1] not in ("working", "blocked"), 30)
    print("      states devin reported: " + ", ".join(states), flush=True)
    took = act(s, agent, "close_pane")
    passed(f"closing devin removes its pane ({took:.1f} s)", until(lambda: agent not in s.panes(), 8))
    passed("devin left on its own exit command, before the 5 s limit", .5 < took < 4.8, f"{took:.1f} s")


QUESTION = "Use {} to ask me one multiple-choice question: which color, red or blue? Do nothing else."


def waits_workflow(s: Session, shell: str, notices: Path, command: str, app: str, prompt: str, kind: str, cwd: Path,
                   hook: bool = False, made: Path | None = None) -> None:
    """An agent that reports its own status waits once, for `kind`; Enter answers it. hook says its plugin
    reports through the router too, and made is the file an approved command leaves."""
    name = command.split()[0]
    agent = rex("split", "-s", s.id, "-b", shell, "--split=right", "--focus=false", "-c", str(cwd), "--json")["block_ids"][0]
    if not passed(f"{name} starts in a Rex pane", start(s, agent, command, app), tail(s, agent)):
        return
    # A composer that is drawn is not always reading yet (opencode's drops what arrives early), so
    # the text is sent until it shows.
    for _ in range(5):
        send(s, agent, prompt, enter=False)
        if until(lambda: prompt.split()[-1] in s.screen(agent), 3):
            break
    time.sleep(1)
    rex("send-key", "-s", s.id, "-b", agent, "enter", text=True)
    states: list[str] = []

    def own(state: str) -> list[dict[str, Any]]:
        found = [r for r in records(s, agent) if r.get("id") != "agent-hook" and r.get("effective_app") == app]
        states.extend(r["state"] for r in found if r["state"] not in states[-1:])
        return [r for r in found if r["state"] == state]

    def hooked(state: str) -> list[dict[str, Any]]:
        return [r for r in records(s, agent) if r.get("id") == "agent-hook" and r.get("state") == state]
    if passed(f"{name} waiting sets a blocked record", until(lambda: own("blocked"), 90), tail(s, agent)):
        passed(f"the record says what it waits for ({kind})", own("blocked")[0].get("kind") == kind, json.dumps(own("blocked")[0]))
        if hook:
            passed("its plugin reports through the hook route too, without REX_BLOCK",
                   until(lambda: any(r.get("app") == app for r in hooked("blocked")), 15), json.dumps(records(s, agent))[:300])
        passed("the watcher is handed a notification for it",
               until(lambda: any(line.startswith(f"{app} is waiting|") for line in notices.read_text().splitlines()), 10),
               notices.read_text()[:200])
        act(s, shell, "jump_agent")
        passed("jump to the next agent focuses the waiting pane", until(lambda: s.focused() == agent, 5))
        rex("send-key", "-s", s.id, "-b", agent, "enter", text=True)
        passed("answering clears the blocked state", until(lambda: not own("blocked"), 60), json.dumps(records(s, agent))[:300])
        if made:
            passed("approving runs the command", until(made.exists, 60), tail(s, agent))
        passed("the end of the turn sets a done record", until(lambda: own("done") or hooked("done"), 60),
               json.dumps(records(s, agent))[:300])
    own("")
    print(f"      states {app} reported itself: " + (", ".join(states) or "none"), flush=True)
    took = act(s, agent, "close_pane")
    passed(f"closing {name} removes its pane ({took:.1f} s)", until(lambda: agent not in s.panes(), 8))


def agents(which: list[str]) -> int:
    scratch = Path(subprocess.run(["mktemp", "-d", "/tmp/rex-e2e.XXXXXX"], capture_output=True, text=True, check=True).stdout.strip())
    notices = scratch / "notices"
    notices.touch()
    stub = scratch / "notifier"
    stub.write_text(f'#!/bin/sh\nprintf "%s|%s\\n" "$1" "$2" >> {notices}\n')
    stub.chmod(0o700)
    created = rex("new", "rex-e2e", "-c", str(REPO), "--json")
    s, shell = Session(created["session_id"]), created["initial_windows"][0]["block_ids"][0]
    # Its own watcher, on this session only, records what the live one posts for real.
    watcher = subprocess.Popen([str(REX), "do", str(REPO / "rex/watch.lua"), "-s", s.id, "--for", "900s"],
                               env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "REX_WATCH_NOTIFIER": str(stub),
                                    "REX_WATCH_APPEARANCE": "off"}, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        time.sleep(1.5)
        if "claude" in which:
            claude_workflow(s, shell, scratch, notices)
        if "devin" in which:
            devin_workflow(s, shell, notices)
        if "g-claude" in which:
            claude_workflow(s, shell, scratch, notices, "g-claude")
        project = scratch / "project"
        subprocess.run(["git", "init", "-q", str(project)], capture_output=True, timeout=30, check=True)
        if "g-omp" in which:
            waits_workflow(s, shell, notices, "g-omp", "omp", QUESTION.format("the ask tool"), "question", project)
        if "g-opencode" in which:
            # The installed plugin is the primary checkout's, under the same id; this is this checkout's
            # under another, calling this checkout's router (the launcher drops WEZTERM_NOTIFY_BIN).
            plugin = project / ".opencode/plugins/rex-notify-under-test.js"
            plugin.parent.mkdir(parents=True)
            plugin.write_text(f'process.env.WEZTERM_NOTIFY_BIN = "{REPO}/bin/agent-notify.sh"\n'
                              f'const plugin = (await import("{REPO}/wezterm/opencode/wezterm-notify.js")).default\n'
                              'export default { ...plugin, id: "rex-notify-under-test" }\n')
            waits_workflow(s, shell, notices, "g-opencode", "opencode", QUESTION.format("your question tool"), "question", project,
                           hook=True)
        if "codex" in which:
            # Codex asks before it writes outside its workspace and /tmp, so the command touches a file in
            # the home directory. It runs in the primary checkout, which Codex must already trust: a
            # trust question is never answered here, because Codex saves the answer.
            primary = Path(subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=REPO,
                                          capture_output=True, text=True, timeout=30, check=True).stdout.strip()).parent
            made = Path.home() / f".rex-uat-{uuid.uuid4().hex[:8]}"
            try:
                waits_workflow(s, shell, notices, "codex", "codex", f"Run exactly this shell command and nothing else: touch {made}",
                               "permission", primary, made=made)
            finally:
                made.unlink(missing_ok=True)
    finally:
        watcher.terminate()
        subprocess.run([str(REX), "kill", s.id], capture_output=True, timeout=15, check=False)
        subprocess.run(["rm", "-rf", str(scratch)], check=False)
    failed = [name for name, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed or not RESULTS else 0


def clipboard(text: str | None = None) -> str:
    if text is None:
        return subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=10).stdout
    subprocess.run(["pbcopy"], input=text, text=True, timeout=10, check=False)
    return text


def front_app() -> str:
    return osa('tell application "System Events" to get bundle identifier of first process whose frontmost is true')


def first_cell(s: Session, pane: str, scratch: Path) -> tuple[float, float, float, float]:
    """Where the middle of the pane's first cell is on screen, and a cell's width and height, in points.

    Found, not assumed: a magenta bar drawn at the start of row 0 is looked for in a screenshot of the
    window, so tabs above or beside the panes, a sidebar of any width and any font all work.
    """
    cells = 20
    (scratch / "bar").write_text("printf '\\033[H\\033[2J\\033[38;2;255;0;255m%s\\033[0m\\n' '" + "\u2588" * cells + "'\n")
    typed(f"sh {scratch}/bar; cat")
    until(lambda: "\u2588" in s.screen(pane), 5)
    time.sleep(.5)
    left, top, width, height = (float(n) for n in osa(
        f'tell application "System Events" to tell (first process whose bundle identifier is "{BUNDLE}") '
        "to get {position, size} of front window").replace(" ", "").split(","))
    guard()
    subprocess.run(["screencapture", "-x", f"-R{left},{top},{width},{height}", str(scratch / "window.png")], timeout=20, check=True)
    subprocess.run(["sips", "-s", "format", "bmp", str(scratch / "window.png"), "--out", str(scratch / "window.bmp")],
                   capture_output=True, timeout=20, check=True)
    data = (scratch / "window.bmp").read_bytes()
    start, (wide, tall), bits = struct.unpack_from("<I", data, 10)[0], struct.unpack_from("<ii", data, 18), struct.unpack_from("<H", data, 28)[0]
    stride = (bits * wide + 31) // 32 * 4

    def magenta(x: int, y: int) -> bool:
        if not (0 <= x < wide and 0 <= y < abs(tall)):
            return False
        # Rows run bottom-up unless the height is negative; a pixel is blue, green, red.
        at = start + (abs(tall) - 1 - y if tall > 0 else y) * stride + x * bits // 8
        return data[at + 2] > 170 and data[at] > 170 and data[at + 1] < 110
    found = next(((x, y) for y in range(0, abs(tall), 4) for x in range(0, wide, 4) if magenta(x, y)), None)
    if not found:
        raise Abort("the calibration bar is not in the screenshot (does this terminal have Screen Recording?)")
    x, y = found
    x0, x1, y0, y1 = x, x, y, y
    while magenta(x0 - 1, y):
        x0 -= 1
    while magenta(x1 + 1, y):
        x1 += 1
    while magenta(x, y0 - 1):
        y0 -= 1
    while magenta(x, y1 + 1):
        y1 += 1
    scale = wide / width
    press("ctrl+c")
    size = rex("block", "call", "-s", s.id, "-b", pane, "size")
    cell_w, cell_h = (x1 - x0 + 1) / scale / cells, size["cell_height_px"] / scale
    return left + x0 / scale + cell_w / 2, top + (y0 + y1 + 1) / 2 / scale, cell_w, cell_h


def mouse() -> int:
    scratch = Path(subprocess.run(["mktemp", "-d", "/tmp/rex-mouse.XXXXXX"], capture_output=True, text=True, check=True).stdout.strip())
    tool = scratch / "mouse"
    subprocess.run(["swiftc", "-O", str(Path(__file__).parent / "fixtures/rex_mouse.swift"), "-o", str(tool)],
                   capture_output=True, timeout=180, check=True)
    before, kept = sessions(), clipboard()
    osa(f'tell application id "{BUNDLE}" to activate')
    time.sleep(1)
    s = None
    try:
        press("cmd+n")
        if not until(lambda: sessions() - before, 6):
            raise Abort("Cmd+N created no session")
        press("cmd+t")
        s = Session((sessions() - before).pop())
        CURRENT.append(s)
        pane = s.focused()
        # A local page, so the test sees the browser ask for it and never has to script the browser.
        hits: list[str] = []

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                hits.append(self.path)
                self.send_response(200)
                self.end_headers()
                # The page closes its own tab: a key sent to close it would land on whatever app is in front.
                self.wfile.write(b"<title>rex mouse test</title><script>window.close()</script>")

            def log_message(self, *_: object) -> None:
                pass
        server = http.server.HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        url, first = f"{base}/rexmouse", f"alpha {base}/rexmouse bravo"
        note = scratch / "note.txt"
        note.write_text("rex mouse test\n")
        second = f"{note} charlie"
        # Files, so the escape sequences are not typed: the screen under test, a program that asks
        # for mouse reports, and one that sets the clipboard itself (OSC 52).
        (scratch / "screen").write_text(f"printf '%s\\n' '{first}' '{second}'\nprintf '\\033]8;;{base}/osc8\\033\\\\linked\\033]8;;\\033\\\\\\n'\n")
        (scratch / "reports").write_text("printf '\\033[?1000h\\033[?1006h'; echo delta echo; cat -v; printf '\\033[?1000l\\033[?1006l'\n")
        (scratch / "osc52").write_text("printf '\\033]52;c;%s\\a' \"$(printf from-osc52 | base64)\"\n")
        origin_x, origin_y, cell_w, cell_h = first_cell(s, pane, scratch)
        typed(f"clear; sh {scratch}/screen; cat")
        until(lambda: "linked" in s.screen(pane) and "screen" not in s.screen(pane).splitlines()[0], 5)

        def at(col: float, row: float) -> list[str]:
            return [str(origin_x + col * cell_w), str(origin_y + row * cell_h)]

        def pointer(*arguments: str) -> None:
            guard()
            subprocess.run([str(tool), *arguments], timeout=15, check=True)
            time.sleep(.5)

        def click(col: float, row: float, count: int = 1, *modifiers: str) -> None:
            pointer("click", *at(col, row), str(count), *modifiers)

        def copies(expected: str) -> bool:
            return until(lambda: clipboard().strip() == expected, 2)

        # Copy on selection (Settings > Terminal > Selection) is what double and triple click do in WezTerm.
        clipboard("sentinel")
        click(2, 0, 2)
        passed("double click copies the word", copies("alpha"), clipboard()[:60])
        clipboard("sentinel")
        pointer("drag", *at(first.index("bravo") - .4, 0), *at(len(first) - .6, 0))
        passed("a drag copies the text under it", copies("bravo"), clipboard()[:60])
        clipboard("sentinel")
        click(4, 1, 3)
        passed("triple click copies the line", copies(second), clipboard()[:60])
        clipboard("sentinel")
        click(first.index("http") + 12, 0)
        print(f"      a plain click on a URL {'copies it' if copies(url) else 'copies nothing'}", flush=True)
        click(45, 6)

        def opens(path: str, col: float, row: int) -> bool:
            click(col, row, 1, "cmd")
            arrived = until(lambda: path in hits, 8)
            osa(f'tell application id "{BUNDLE}" to activate')
            time.sleep(1)
            return arrived
        passed("cmd+click on a URL opens it in the browser", opens("/rexmouse", first.index("http") + 12, 0))
        passed("cmd+click on an OSC 8 link opens its target", opens("/osc8", 2, 2))

        def processes() -> dict[str, str]:
            listed = osa('tell application "System Events" to get {bundle identifier, unix id} of every process').split(", ")
            return dict(zip(listed[:len(listed) // 2], listed[len(listed) // 2:], strict=False))
        running = processes()
        click(8, 1, 1, "cmd")
        went = until(lambda: front_app() != BUNDLE, 4)
        opener = front_app() if went else ""
        passed("cmd+click on a file path opens the file", went, "nothing left Rex")
        if went:
            print(f"      the file opened in {opener}", flush=True)
            # Only an app this click started is ended, and by its pid: a key or a quit sent to an app
            # that was already running could close the user's own windows.
            if opener not in running and processes().get(opener, "").isdigit():
                subprocess.run(["kill", processes()[opener]], check=False)
            else:
                print(f"      {opener} was already running; the window showing {note.name} is left open", flush=True)
        osa(f'tell application id "{BUNDLE}" to activate')
        time.sleep(1)
        press("ctrl+c")

        typed(f"clear; sh {scratch}/osc52")
        passed("a program sets the clipboard with OSC 52", copies("from-osc52"), clipboard()[:60])

        typed(f"clear; sh {scratch}/reports")
        until(lambda: "delta echo" in s.screen(pane), 5)
        click(12, 2)
        passed("a click reaches a program that asks for mouse reports", until(lambda: "[<0;13;3M" in s.screen(pane), 3), s.screen(pane)[-80:])
        pointer("scroll", *at(12, 2), "3")
        passed("the wheel reaches it too", until(lambda: "[<64;13;3M" in s.screen(pane), 3), s.screen(pane)[-80:])
        clipboard("sentinel")
        pointer("drag", *at(-.4, 0), *at(4.4, 0), "shift")
        passed("shift+drag selects past the mouse reports, and copies", copies("delta"), clipboard()[:60])
        press("ctrl+c")

        press("ctrl+cmd+k")
        time.sleep(.5)
        typed("abcdefgh", enter=False)
        until(lambda: "abcdefgh" in s.screen(pane), 3)
        lines = s.screen(pane).splitlines()
        row = next(index for index, text in enumerate(lines) if "abcdefgh" in text)
        click(lines[row].index("abcdefgh") + 4, row, 1, "alt")
        typed("X", enter=False)
        moved = until(lambda: "abcdXefgh" in s.screen(pane), 2)
        print(f"      option+click {'moves the cursor to the click' if moved else 'does not move the cursor'}", flush=True)
        press("ctrl+u")

        press("cmd+d")
        until(lambda: len(s.panes()) == 2)
        other = s.focused()
        step("a click focuses the pane under it", lambda: click(10, 3), lambda: s.focused() == pane and other != pane)

        def columns() -> int:
            return int(rex("block", "call", "-s", s.id, "-b", pane, "size")["columns"])
        wide, edge, beside = columns(), origin_x + (columns() - .5) * cell_w, at(0, 8)[1]
        # The divider is right of the left pane's last column by its padding and by what is left of a
        # width that is no whole number of cells, so it is looked for across two cells' worth of points.
        for nudge in range(2, int(2 * cell_w) + 14, 3):
            pointer("drag", str(edge + nudge), beside, str(edge + nudge - 120), beside)
            if columns() < wide:
                break
        passed("dragging the divider resizes the panes", columns() < wide, f"{wide} -> {columns()} columns")
    except Abort as stop:
        print(f"STOP  {stop}", flush=True)
    finally:
        clipboard(kept)
        if s:
            subprocess.run([str(REX), "kill", s.id], capture_output=True, timeout=15, check=False)
        subprocess.run(["rm", "-rf", str(scratch)], check=False)
    failed = [name for name, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed or not RESULTS else 0


def leases() -> int:
    scratch = Path(subprocess.run(["mktemp", "-d", "/tmp/rex-e2e.XXXXXX"], capture_output=True, text=True, check=True).stdout.strip())
    created = rex("new", "rex-e2e", "-c", str(REPO), "--json")
    s = Session(created["session_id"])
    before = leased()
    try:
        # A session's first pane is sized by the client that made it; a later tab's takes a size from anyone.
        shell = rex("window", "new", "-s", s.id, "Grid", "-c", str(REPO), "--json")["block_ids"][0]
        time.sleep(1.5)
        # 160x48 cells is a 2x2 grid: three new cells, three leases.
        rex("block", "call", "-s", s.id, "-b", shell, "resize", '{"columns":160,"rows":48}', text=True)
        time.sleep(1)
        send(s, shell, "sleep 600")
        until(lambda: runs(s, shell, "sleep"), 10)
        took = act(s, shell, "fan_out")
        cells = [block for block in s.panes() if block != shell]
        passed(f"fan-out of a program makes a 2x2 grid ({took:.1f} s of Rex's 30)", len(cells) == 3 and took < 30, str(len(cells)))
        homes = {front(s, block).get("cwd") for block in cells} if until(lambda: all(runs(s, b, "sleep") for b in cells), 20) else set()
        passed("each cell runs the program in a worktree of its own", len(homes) == 3 and all("/.treehouse/" in str(h) for h in homes), str(homes))
        new = [entry for path, entry in leased().items() if path not in before]
        passed("each cell holds a lease under a clone holder",
               len(new) == 3 and all(entry.get("lease_holder", "").startswith(HOLDER_PREFIX) for entry in new), str(len(new)))
        for block in cells:
            act(s, block, "close_pane")
        # A commit no branch holds: the pool cannot name a base, so the clone must not start the program.
        repo = scratch / "detached"
        for command in (["git", "init", "-q", str(repo)], ["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "one"],
                        ["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "two"],
                        ["git", "-C", str(repo), "checkout", "-q", "--detach", "HEAD~1"]):
            subprocess.run(command, capture_output=True, timeout=30, check=True)
        rex("send-key", "-s", s.id, "-b", shell, "ctrl+c", text=True)
        send(s, shell, f"cd {repo} && sleep 600")
        until(lambda: runs(s, shell, "sleep") and front(s, shell).get("cwd", "").endswith("detached"), 10)
        panes = set(s.panes())
        act(s, shell, "clone", "direction=right")
        refused = next(iter(set(s.panes()) - panes), None)
        said = refused and until(lambda: "clone: no worktree, opened a shell" in s.screen(refused), 10)
        passed("a clone the pool refuses opens a shell that says why", said, tail(s, refused) if refused else "no pane")
        passed("and never the program again", refused and not runs(s, refused, "sleep"))
    finally:
        subprocess.run([str(REX), "kill", s.id], capture_output=True, timeout=15, check=False)
        time.sleep(1)
        for path, entry in leased().items():
            clean = not subprocess.run(["git", "-C", path, "status", "--porcelain"], capture_output=True, text=True, timeout=30).stdout
            if path not in before and clean and entry.get("lease_holder", "").startswith(HOLDER_PREFIX):
                subprocess.run(["treehouse", "return", path, "--if-lease-id=" + entry["lease_id"],
                                "--if-lease-holder=" + entry["lease_holder"]], cwd=REPO, capture_output=True, timeout=60, check=False)
        subprocess.run(["rm", "-rf", str(scratch)], check=False)
    passed("every lease the run took is returned", set(leased()) <= set(before))
    failed = [name for name, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} passed, {len(failed)} failed")
    return 1 if failed or not RESULTS else 0


def main() -> int:
    if sys.argv[1:2] == ["leases"]:
        return leases()
    if sys.argv[1:2] == ["mouse"]:
        return mouse()
    if sys.argv[1:2] == ["agents"]:
        return agents(sys.argv[2:] or ["claude", "devin"])
    before = sessions()
    osa(f'tell application id "{BUNDLE}" to activate')
    time.sleep(1)
    session = None
    try:
        press("cmd+n")
        if not until(lambda: sessions() - before, 6):
            raise Abort("Cmd+N created no session")
        press("cmd+t")
        session = Session((sessions() - before).pop())
        CURRENT.append(session)
        RESULTS.append(("cmd+n creates a session, cmd+t its first tab", True))
        print("ok    cmd+n creates a session, cmd+t its first tab", flush=True)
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
