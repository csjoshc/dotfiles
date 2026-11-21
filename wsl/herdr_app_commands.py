"""Process facts, worktree leases and file writes for the Herdr app mod in herdr-app/mods/dotfiles.

The mod hears a key as a command and starts this once per press, naming the focused terminal and pane.
Each mode drives the window through `herdr-app do` and the terminals through `hc`, the two CLIs the
app documents, and prints one JSON object; its `notice` is shown as a toast.
The lease, agent-exit, scrollback and review rules are the ones Rex uses (rex_commands.py).
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

import appearance
import program_clone_lease as leases
import rex_commands as shared

Env = dict[str, str]
Node = dict[str, Any]
USAGE = ("usage: herdr_app_commands.py clone right|down TERMINAL | fan-out TERMINAL PANE | close TERMINAL PANE | "
         "to-tab TERMINAL | to-space TERMINAL | scrollback TERMINAL | review TERMINAL | "
         "resize left|right|up|down PANE | appearance")
# The app's binary when herdr-app is not on PATH, as the Homebrew cask installs it.
APP = "/Applications/Herdr.app/Contents/MacOS/Herdr"
# The document the app keeps its spaces, tabs and splits in (herdr-core doc.get and doc.set).
DOCUMENT = "herdr-app"
# Smallest pane worth reading, in cells; the same numbers as wezterm/lib/panes.lua.
FAN_MIN_COLS, FAN_MIN_ROWS, FAN_MAX_ROWS, FAN_MAX_PANES = 75, 22, 2, 8
# The newest lines a scrollback export asks for; hc read returns what the terminal still holds.
HISTORY = 100_000
# What one resize press moves a divider by, as a share of its row or column, and the least a pane keeps.
RESIZE_STEP = {"row": .04, "column": .07}
RESIZE_FLOOR = .08
REVIEW = "herdr-reviewr"


class ToolError(ValueError):
    """herdr-app or hc refused; the text is its own reason."""


class Tools:
    """The window (`herdr-app do`), the terminals (`hc`) and the core's API (`hc connect`): one process a call."""

    def __init__(self, env: Env) -> None:
        self.env = shared.tool_env(env)

    def _run(self, name: str, arguments: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[bytes]:
        binary = shutil.which(name, path=self.env["PATH"]) or (APP if name == "herdr-app" and os.path.exists(APP) else None)
        if binary is None:
            raise ToolError(f"{name} is not installed")
        return subprocess.run([binary, *arguments], env=self.env, capture_output=True, timeout=20,
                              input=stdin.encode() if stdin is not None else None,
                              stdin=subprocess.DEVNULL if stdin is None else None)

    def app(self, command: str, **arguments: object) -> dict[str, Any]:
        """What an app command made; the app prints {"error": ...} and exits 1 when it refuses."""
        done = self._run("herdr-app", ["do", command, json.dumps(arguments)])
        try:
            answer = json.loads(done.stdout)
        except ValueError:
            answer = {"error": done.stderr.decode(errors="replace").strip() or f"{command} printed no JSON"}
        if done.returncode or "error" in answer:
            raise ToolError(f"{command}: {answer.get('error', 'failed')}")
        return answer

    def spaces(self) -> list[dict[str, Any]]:
        done = self._run("herdr-app", ["ls"])
        if done.returncode:
            raise ToolError("herdr-app ls: " + done.stderr.decode(errors="replace").strip())
        return json.loads(done.stdout)["spaces"]

    def hc(self, *arguments: str) -> Any:
        done = self._run("hc", [*arguments, "--json"])
        if done.returncode:
            raise ToolError(_core_reason(done.stderr.decode(errors="replace"), arguments[0]))
        return json.loads(done.stdout) if done.stdout.strip() else None

    def read(self, terminal: str, lines: int) -> bytes:
        done = self._run("hc", ["read", terminal, "--lines", str(lines)])
        if done.returncode:
            raise ToolError(_core_reason(done.stderr.decode(errors="replace"), "read"))
        return done.stdout

    def rpc(self, method: str, **params: object) -> dict[str, Any]:
        """One request to the core's API, which the hc CLI has no command for (doc.get, doc.set)."""
        request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
        done = self._run("hc", ["connect"], request + "\n")
        try:
            answer = json.loads(done.stdout.splitlines()[0])
        except (ValueError, IndexError):
            raise ToolError(f"{method}: the core gave no answer") from None
        if "error" in answer:
            raise ToolError(f"{method}: {answer['error'].get('message', 'failed')}")
        return answer["result"]


def _core_reason(stderr: str, command: str) -> str:
    """hc reports {"error": {kind, message, hint}} on stderr."""
    try:
        return f"hc {command}: {json.loads(stderr)['error']['message']}"
    except (ValueError, KeyError, TypeError):
        lines = stderr.strip().splitlines()
        return f"hc {command}: {lines[-1] if lines else 'failed'}"


def wait_for(check: Callable[[], bool], seconds: float = 3.0) -> bool:
    """Park, keep and adoption are acknowledged before the machine applies them, so the next step waits."""
    deadline = time.monotonic() + seconds
    while not check():
        if time.monotonic() >= deadline:
            return False
        time.sleep(.05)
    return True


def placed(tools: Tools, terminal: str) -> dict[str, str] | None:
    """The space, tab and pane that show terminal, or None when it has no pane."""
    for space in tools.spaces():
        for tab in space["tabs"]:
            for shown in tab["terminals"]:
                if shown["terminal"] == terminal and shown.get("pane"):
                    return dict(space=space["id"], tab=tab["id"], pane=shown["pane"])
    return None


def split(tools: Tools, plan: dict[str, Any], direction: str, pane: str | None = None) -> dict[str, Any]:
    """Open what plan says beside the focused pane, or beside pane; a refused open returns its lease."""
    arguments: dict[str, object] = dict(place=direction)
    if plan.get("cwd"):
        arguments["folder"] = plan["cwd"]
    if plan.get("command"):
        arguments["argv"] = plan["command"]
    try:
        if pane:
            # terminal.open takes a folder and argv but splits the focused pane; pane.split takes neither.
            tools.app("pane.focus", pane=pane)
        return tools.app("terminal.open", **arguments)
    except ToolError:
        if plan.get("receipt"):
            leases.rollback(plan["receipt"], tools.env)
        raise


def clone(tools: Tools, terminal: str, direction: str) -> dict[str, object]:
    """A fresh copy of the terminal's program beside it, in its own leased worktree (rex_commands.plan)."""
    here = placed(tools, terminal)
    if here is None:
        raise ToolError("the terminal has no pane")
    plan = shared.plan(tools.hc("get", terminal)["foreground"]["pid"], tools.env)
    split(tools, plan, direction, here["pane"])
    if plan.get("receipt"):
        leases.sweep_later(tools.env, plan["cwd"])
    return dict(notice=plan["notice"]) if plan.get("notice") else {}


def grid(columns: int, rows: int) -> tuple[int, int]:
    """Columns and rows of the fan-out a terminal of this size holds (wezterm/lib/panes.lua)."""
    across = max(1, columns // FAN_MIN_COLS)
    down = max(1, min(FAN_MAX_ROWS, rows // FAN_MIN_ROWS))
    while across * down > FAN_MAX_PANES and across > 1:
        across -= 1
    return across, down


def fan_out(tools: Tools, terminal: str, pane: str) -> dict[str, object]:
    """Fill the pane's place with a grid of clones, one lease per program cell."""
    info = tools.hc("get", terminal)
    across, down = grid(info["cols"], info["rows"])
    if across * down <= 1:
        return {}
    pid, cells, leased = info["foreground"]["pid"], [pane], []

    def spread(first: str, count: int, direction: str) -> list[str]:
        # A split halves its pane, so the widest goes next: 2, 4 and 8 come out even, the rest are levelled below.
        parts = [(first, 1.0)]
        while len(parts) < count:
            index = max(range(len(parts)), key=lambda at: parts[at][1])
            source, share = parts[index]
            plan = shared.plan(pid, tools.env)
            made = split(tools, plan, direction, source)["pane"]
            if plan.get("receipt"):
                leased.append(plan["cwd"])
            cells.append(made)
            parts[index:index + 1] = [(source, share / 2), (made, share / 2)]
        return [part for part, _ in parts]

    failure = None
    try:
        for column in spread(pane, across, "right"):
            spread(column, down, "down")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        # A failure stops the grid and keeps what already launched: a started program may hold work.
        failure = shared.reason(error)
    # After the grid's own leases, so the sweep never contends with them for the pool.
    if leased:
        leases.sweep_later(tools.env, leased[0])
    try:
        edit_tab(tools, pane, lambda root: level(root, set(cells)))
        tools.app("pane.focus", pane=pane)
    except ToolError:
        pass  # the grid stands; uneven cells or a moved focus are not worth a failure
    return dict(notice=f"fan-out stopped; created panes retained: {failure}") if failure else {}


def weight(node: Node) -> float:
    return float((node.get("size") or {}).get("weight", 1.0))


def panes_of(node: Node) -> list[str]:
    if node.get("type") == "block":
        return [node["id"]]
    return [pane for child in node.get("children", []) for pane in panes_of(child)]


def level(node: Node, group: set[str]) -> bool:
    """Give the children that hold only panes of group equal shares of what they hold together."""
    changed = False
    for child in node.get("children", []):
        changed = level(child, group) or changed
    members = [child for child in node.get("children", []) if set(panes_of(child)) <= group]
    if len(members) > 1:
        share = sum(weight(member) for member in members) / len(members)
        for member in members:
            changed = changed or weight(member) != share
            member["size"] = {"weight": share}
    return changed


def path_to(node: Node, pane: str) -> list[Node]:
    """The nodes from node down to pane's block, or nothing when it is not under node."""
    if node.get("type") == "block":
        return [node] if node["id"] == pane else []
    for child in node.get("children", []):
        below = path_to(child, pane)
        if below:
            return [node, *below]
    return []


def move_divider(root: Node, pane: str, direction: str) -> bool:
    """Move the pane's nearest divider one step, as tmux resize-pane does: its far edge, else its near one."""
    axis = "row" if direction in ("left", "right") else "column"
    sign = 1 if direction in ("right", "down") else -1
    path = path_to(root, pane)
    for holder, inside in reversed(list(zip(path, path[1:], strict=False))):
        children = holder.get("children", [])
        if holder.get("type") != axis or len(children) < 2:
            continue
        at = next(index for index, child in enumerate(children) if child is inside)
        first, second = (children[at], children[at + 1]) if at + 1 < len(children) else (children[at - 1], children[at])
        total = sum(weight(child) for child in children)
        step = sign * RESIZE_STEP[axis] * total
        grown, shrunk = weight(first) + step, weight(second) - step
        if min(grown, shrunk) < RESIZE_FLOOR * total:
            return False
        # Every child gets a written share: one without a size would be read against the two that have one.
        for child in children:
            child["size"] = {"weight": weight(child)}
        first["size"], second["size"] = {"weight": grown}, {"weight": shrunk}
        return True
    return False


def tab_root(value: Node, pane: str) -> Node | None:
    for space in value.get("spaces", []):
        for tab in space.get("tabs", []):
            if path_to(tab["root"], pane):
                return tab["root"]
    return None


def edit_tab(tools: Tools, pane: str, change: Callable[[Node], bool]) -> bool:
    """Apply change to the split tree of pane's tab in the app's document; the app has no resize command.

    The write names the version it read, so the core refuses it when the app wrote in between; one more try then.
    """
    refused: ToolError | None = None
    for _ in range(2):
        read = tools.rpc("doc.get", name=DOCUMENT)
        value = read.get("value") or {}
        root = tab_root(value, pane)
        if root is None:
            raise ToolError("the pane is in no tab")
        if not change(root):
            return False
        try:
            tools.rpc("doc.set", name=DOCUMENT, value=value, version=read["version"])
            return True
        except ToolError as error:
            refused = error
    raise refused or ToolError("the layout did not change")


def resize(tools: Tools, pane: str, direction: str) -> dict[str, object]:
    edit_tab(tools, pane, lambda root: move_divider(root, pane, direction))
    return {}


def close(tools: Tools, terminal: str, pane: str) -> dict[str, object]:
    """Close the pane at once; Claude, Codex and Devin get their exit command and up to 5 s first."""
    try:
        pid = tools.hc("get", terminal)["foreground"]["pid"]
        found = shared.agent(pid)
    except (OSError, ValueError, KeyError, TypeError):
        found = {}  # a pane whose process cannot be read still closes
    if found.get("exit"):
        try:
            # Ctrl+C clears typed input or interrupts a turn.
            tools.hc("keys", terminal, "ctrl+c")
            # A second Ctrl+C on an idle Codex composer quits it; the exit text would then land in the shell.
            if not shared.wait_exit(pid, found["start"], .3) and tools.hc("get", terminal)["foreground"]["pid"] == pid:
                tools.hc("keys", terminal, *found["exit"])
                # Enter goes separately, or the command arrives as one paste and is not submitted.
                shared.wait_exit(pid, found["start"], .2)
                tools.hc("keys", terminal, "enter")
                shared.wait_exit(pid, found["start"], 5)
        except (ToolError, KeyError, TypeError):
            pass  # a pane whose command was the agent closes with it, and a key to it then fails
    try:
        tools.app("pane.close", pane=pane)
    except ToolError:
        if placed(tools, terminal):
            raise
    return {}


def reshow(terminal: str) -> str:
    """What a move that stopped halfway says: a parked terminal runs on with no pane, and no list shows it."""
    return ("the terminal still runs with no pane; show it again with: herdr-app do terminal.keep "
            f"'{json.dumps({'terminal': terminal})}'")


def park(tools: Tools, terminal: str) -> None:
    tools.app("terminal.park", terminal=terminal)
    if not wait_for(lambda: placed(tools, terminal) is None):
        # The app took the park and may still apply it after this gives up.
        raise ToolError("the pane did not leave its tab in time; if it goes, " + reshow(terminal))


def to_tab(tools: Tools, terminal: str) -> dict[str, object]:
    """Break the pane out into a tab of its own; its program keeps running."""
    park(tools, terminal)
    try:
        made = tools.app("terminal.keep", terminal=terminal, place="tab")
    except ToolError as error:
        raise ToolError(f"{error}; {reshow(terminal)}") from None
    if made.get("tab"):
        # keep names the tab after the terminal's address; an empty name gives it its number back.
        tools.app("tab.rename", id=made["tab"], name="")
    return {}


def to_space(tools: Tools, terminal: str) -> dict[str, object]:
    """Move the pane into a new space: a terminal labelled with a space the app does not know starts one."""
    park(tools, terminal)
    space, tab = "sp" + secrets.token_hex(16), "tb" + secrets.token_hex(16)
    try:
        tools.hc("label", terminal, f"herdr.space={space}", f"herdr.tab={tab}")
    except ToolError as error:
        raise ToolError(f"{error}; {reshow(terminal)}") from None
    if not wait_for(lambda: placed(tools, terminal) is not None):
        raise ToolError("the new space did not appear; " + reshow(terminal))
    tools.app("space.select", id=space)
    return {}


def save_scrollback(tools: Tools, terminal: str) -> dict[str, object]:
    """hc read scrolls a full-screen program for its history, so no agent transcript is read here."""
    cwd = tools.hc("get", terminal)["foreground"]["cwd"]
    saved = shared.save_scrollback(cwd, tools.read(terminal, HISTORY))
    return dict(notice=f"scrollback saved, path {'copied' if saved['copied'] else 'not copied'}: {saved['path']}")


def review(tools: Tools, terminal: str) -> dict[str, object]:
    """Toggle reviewr beside the pane, on the worktree of the pane's cwd; the same program Rex runs."""
    here = placed(tools, terminal)
    if here is None:
        raise ToolError("the terminal has no pane")
    names = {listed["address"]: listed.get("agent") for listed in tools.hc("ls")["terminals"]}
    beside = [shown for space in tools.spaces() for tab in space["tabs"] if tab["id"] == here["tab"] for shown in tab["terminals"]]
    open_reviews = [shown["pane"] for shown in beside if names.get(shown["terminal"]) == REVIEW]
    for pane in open_reviews:
        tools.app("pane.close", pane=pane)
    if open_reviews:
        return {}
    plan = shared.review(tools.hc("get", terminal)["foreground"]["cwd"], tools.env)
    if not plan:
        return dict(notice="review: the pane is not in a git worktree")
    split(tools, plan, "right", here["pane"])
    return {}


def run(arguments: list[str], tools: Tools) -> dict[str, object]:
    match arguments:
        case ["clone", "right" | "down" as direction, terminal]:
            return clone(tools, terminal, direction)
        case ["fan-out", terminal, pane]:
            return fan_out(tools, terminal, pane)
        case ["close", terminal, pane]:
            return close(tools, terminal, pane)
        case ["to-tab", terminal]:
            return to_tab(tools, terminal)
        case ["to-space", terminal]:
            return to_space(tools, terminal)
        case ["scrollback", terminal]:
            return save_scrollback(tools, terminal)
        case ["review", terminal]:
            return review(tools, terminal)
        case ["resize", "left" | "right" | "up" | "down" as direction, pane]:
            return resize(tools, pane, direction)
        case ["appearance"]:
            return dict(mode=appearance.toggle_system())
    raise ValueError(USAGE)


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1:], Tools(dict(os.environ)))))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print("herdr-app: " + shared.reason(error), file=sys.stderr)
        sys.exit(1)
