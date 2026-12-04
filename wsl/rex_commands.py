"""Process facts, worktree leases and file writes for the Rex actions in rex/init.lua.

Rex runs init.lua inside its server, which makes every Rex call itself and has no rex CLI on its PATH.
So each mode here answers one question as JSON on stdout and never talks to Rex.
The POPUPS are the exception: init.lua starts them in a floating pane, where the rex CLI is on
PATH, because an action cannot wait for a choice; they show an fzf list and act on the answer.
"""
from __future__ import annotations

import json
import os
import runpy
import shlex
import shutil
import string
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
import agent_transcript
import appearance
import procinfo
import program_clone_lease as leases
import scrollback
from herdr_backend import copy_text, read_text
from herdr_commands import ROOT, agent_quit_command, choose, label, project_directories, search_bases, worktree_of

Env = dict[str, str]
SHELLS = frozenset(("sh", "bash", "zsh", "dash", "fish", "ksh"))
USAGE = ("usage: rex_commands.py plan PID | agent PID | wait-exit PID START SECONDS | rollback | "
         "scrollback CWD [PID] | appearance | read-clipboard | review CWD | "
         "shortcuts SESSION BLOCK CLIENT | pick-pane SESSION BLOCK jump|swap | "
         "open-path SESSION BLOCK | quick-select SESSION BLOCK copy|url | workspace SESSION BLOCK CLIENT")
POPUPS = frozenset(("shortcuts", "pick-pane", "open-path", "quick-select", "workspace"))
TERMINAL = "com.superlogical.terminal"
# The newest lines of a pane that open-path reads: the screen and a few screens of history.
RECENT_LINES = 300
# The order and symbols of the WezTerm list (wezterm/lib/shortcuts.lua, MOD_SHOWN and KEY_SHOWN).
MODS = (("ctrl", "⌃"), ("alt", "⌥"), ("shift", "⇧"), ("cmd", "⌘"))
KEYS = {"left": "←", "right": "→", "up": "↑", "down": "↓", "enter": "⏎", "backspace": "⌫"}
# Rex defaults the user relies on that init.lua leaves unbound, so `rex keymap` does not report them.
DEFAULTS = (
    ("cmd+d", "Split Right"), ("shift+cmd+d", "Split Down"),
    ("cmd+]", "Focus Next Pane"), ("cmd+[", "Focus Previous Pane"), ("alt+cmd+←↑↓→", "Focus Pane in a Direction"),
    ("shift+cmd+enter", "Zoom Pane"), ("cmd+t", "New Tab"), ("cmd+1-9", "Go to Tab"), ("cmd+f", "Find"),
    ("cmd+k", "Change Session"), ("shift+cmd+p", "Command Palette"),
)


def tool_env(env: Env) -> Env:
    """The Rex server starts with /usr/bin:/bin; git and treehouse are where the lease sweep also looks."""
    return dict(env, PATH=os.pathsep.join([env.get("PATH", ""), *(d for d in leases.TOOL_DIRS if os.path.isdir(d))]))


def then_shell(script: str) -> list[str]:
    """argv that runs script in a new pane and keeps a shell open after it (platform.run_then_shell)."""
    return ["zsh", "-ic", script + "; exec zsh"]


def reason(error: Exception) -> str:
    if isinstance(error, subprocess.CalledProcessError):
        lines = (error.stderr or "").strip().splitlines()
        return lines[-1] if lines else f"{Path(str(error.cmd[0])).name} failed"
    if isinstance(error, FileNotFoundError):
        return f"{error.filename or 'a required tool'} is not installed"
    return str(error) if isinstance(error, ValueError) else type(error).__name__


def plan(pid: int, env: Env) -> dict[str, object]:
    """What a split that clones the program running as pid should start, and where.

    A shell, or a process that cannot be read, gets a plain split. A program gets its own leased
    worktree; when the pool cannot serve one the split opens a shell that says why, never a second
    copy of the program in the same checkout. Outside a repository the program starts where it is.
    """
    try:
        leases.process(pid)
        argv, cwd = procinfo.argv(pid), procinfo.cwd(pid)
    except (OSError, ValueError):
        return {}
    if not argv or Path(argv[0]).name.lstrip("-") in SHELLS:
        return dict(cwd=cwd)
    try:
        receipt = leases.allocate(argv, env, cwd)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        notice = "clone: no worktree, opened a shell: " + reason(error)
        return dict(cwd=cwd, command=then_shell("print -r -- " + shlex.quote(notice)), notice=notice)
    command = then_shell(shlex.join(receipt.pop("argv")))
    if "lease" in receipt:
        return dict(cwd=receipt["lease"], command=command, receipt=receipt)
    return dict(cwd=receipt["cwd"], command=command)


def agent(pid: int) -> dict[str, object]:
    """The exit command of the agent running as pid (None for anything else) and its start token."""
    argv = procinfo.argv(pid)
    return dict(exit=agent_quit_command(argv) if argv else None, start=leases.process(pid).start)


def wait_exit(pid: int, start: str, seconds: float) -> bool:
    """Whether the process that started as pid at start is gone within seconds; also the action's sleep."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            if leases.process(pid).start != start:
                return True
        except OSError:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(.05)


def save_scrollback(cwd: str, history: bytes, pid: int | None = None) -> dict[str, object]:
    """pid is the pane's full-screen program, whose history is the one page it shows: when that is an
    agent session, what was said in it goes ahead of the page."""
    chat = agent_transcript.claude(pid) if pid is not None else None
    if chat is not None:
        history = chat.encode() + b"\n[screen]\n" + history
    name = scrollback.export(cwd, history)
    try:
        copy_text(name)
    except (OSError, ValueError, subprocess.SubprocessError):
        return dict(path=name, copied=False)
    return dict(path=name, copied=True)


def rex(arguments: list[str], env: Env, text: bool = False) -> Any:
    """What the rex CLI prints, as JSON unless text; only a program in a Rex pane has it on PATH."""
    result = subprocess.run(["rex", *arguments], env=env, check=True, capture_output=True, text=True, timeout=10)
    if text:
        return result.stdout
    return json.loads(result.stdout) if result.stdout.strip() else None


def shown(key: str) -> str:
    *mods, name = key.split("+")
    return "".join(symbol for mod, symbol in MODS if mod in mods) + KEYS.get(name, name.upper())


def shortcut_rows(keymap: dict[str, Any], titles: dict[str, str]) -> list[str]:
    """A row per key init.lua binds outside key modes, in file order, then the defaults it leaves alone.

    keymap is `rex keymap --json`, so the list cannot drift from the bindings; it also names the
    config's and the terminal's actions. titles holds the Mac app's actions, which only a client
    reports. An action with no title in either is shown by name.
    """
    titles = {**titles, **{action["name"]: action["title"] for action in keymap.get("actions", []) if action.get("title")}}

    def line(binding: dict[str, Any]) -> int:
        number = str(binding.get("source", "")).rpartition(":")[2]
        return int(number) if number.isdigit() else 0

    def described(binding: dict[str, Any]) -> str:
        values = " ".join(str(value).encode("unicode_escape").decode() for value in (binding.get("args") or {}).values())
        title = titles.get(binding["action"], binding["action"])
        return f"{title}: {values}" if values else title

    bound = sorted((binding for binding in keymap["bindings"] if not binding.get("mode")), key=line)
    rows = [(" ".join(map(shown, binding["keys"])), described(binding)) for binding in bound]
    taken = {key for binding in bound for key in binding["keys"]}
    rows += [(shown(key), title + " (Rex default)") for key, title in DEFAULTS if key not in taken]
    width = max(len(keys) for keys, _ in rows)
    return [f"{keys:<{width}}  {text}" for keys, text in rows]


def focus(session: str, block: str, env: Env) -> None:
    """Put focus where it belongs before a popup exits.

    When a floating pane closes, Rex focuses a pane of its own choosing, not the one that had focus
    before; focus set while the floating pane is still open stays.
    """
    try:
        rex(["focus", "-s", session, block], env)
    except subprocess.SubprocessError:
        pass  # the pane closed while the list was open


def shortcuts(session: str, origin: str, client: str, env: Env) -> dict[str, object]:
    """The Cmd+/ list; choosing a row only closes it, as in the other terminals."""
    try:
        offered = rex(["-C", client, "actions", "--json"], env)["actions"]
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        # An action run from the CLI has no app behind it; the list is still complete, with names.
        offered = []
    rows = shortcut_rows(rex(["keymap", "--json"], env), {action["name"]: action["title"] for action in offered if action.get("title")})
    choose(dict.fromkeys(rows), "Shortcuts> ", env=env)
    focus(session, origin, env)
    return dict(rows=len(rows))


def tab_panes(session: str, block: str, env: Env) -> list[dict[str, Any]]:
    """The terminal panes of the tab that holds block, without the floating pane this runs in."""
    for window in rex(["session", "inspect", session, "--json"], env)["windows"]:
        blocks = [found for layer in window["layers"] for found in layer["blocks"]]
        if any(found["block_id"] == block for found in blocks):
            return [found for found in blocks if found.get("creator_name") == TERMINAL and found["block_id"] != env.get("REX_BLOCK")]
    return []


def short(path: str, home: str | None) -> str:
    """path with the home directory written ~."""
    return "~" + path[len(home):] if home and (path == home or path.startswith(home + "/")) else path


def pane_text(session: str, pane: dict[str, Any], env: Env) -> str:
    try:
        process = rex(["block", "call", "-s", session, "-b", pane["block_id"], "process"], env) or {}
    except subprocess.SubprocessError:
        process = {}
    running = process.get("foreground") or {}
    cwd = short(running.get("cwd", ""), process.get("home"))
    return label("  ".join(part for part in (pane.get("label"), running.get("name"), cwd) if part))


def pick_pane(session: str, origin: str, swap: bool, env: Env) -> dict[str, object]:
    """Jump to the pane whose letter is pressed, or swap it with origin (herdr_commands.pick_pane)."""
    panes = tab_panes(session, origin, env)
    alphabet = string.ascii_lowercase.replace("q", "")
    if len(panes) > len(alphabet):
        raise ValueError("pane chooser supports at most 25 panes per tab")
    # One rex call per pane, 50 ms each; together they cost one.
    with ThreadPoolExecutor() as pool:
        texts = list(pool.map(lambda pane: pane_text(session, pane, env), panes))
    choices = {f"{letter}: {text}": pane["block_id"] for letter, text, pane in zip(alphabet, texts, panes, strict=False)}
    target = choose(choices, "Swap with pane> " if swap else "Jump to pane> ", letters=True, env=env)
    # A pane that closed while the list was open is not worth a message.
    live = {pane["block_id"] for pane in tab_panes(session, target, env)} if target else set()
    if target not in live:
        target = None
    elif swap and target != origin and origin in live:
        rex(["swap", "-s", session, origin, target], env)
    focus(session, target if target and not swap else origin, env)
    return dict(chosen=target)


def screen_paths(lines: list[str], bases: list[str]) -> dict[str, str]:
    """The files that lines name, newest line first: the text as printed -> path[:line[:col]] for the editor.

    What counts as a path and how one resolves are the Herdr quick-select's (quick-select.py, open-file.py).
    A name is tried in each base in turn; a file named more than once is listed where it last appeared.
    """
    candidates = runpy.run_path(str(ROOT / "quick-select.py"))["candidates"]
    resolve = runpy.run_path(str(ROOT / "open-file.py"))["resolve_target"]
    found: dict[str, str] = {}
    for line in reversed(lines):
        for token in candidates(line, files=True):
            for base in bases:
                try:
                    path, location = resolve(token, base)
                except (OSError, ValueError, subprocess.SubprocessError):
                    continue
                if path.is_file():
                    found.setdefault(str(path) + location, token)
                    break
    return {token: target for target, token in found.items()}


def open_path(session: str, origin: str, env: Env) -> dict[str, object]:
    """Open a file the origin pane shows in fresh, in a split to its right (herdr_commands.edit by keyboard).

    The same lookup order, editor argument and starting directory as the click: the worktree root,
    else the pane's cwd.
    """
    editor = shutil.which("fresh", path=env.get("PATH"))
    if not editor:
        raise FileNotFoundError(2, "not on PATH", "fresh")
    process = rex(["block", "call", "-s", session, "-b", origin, "process"], env)
    cwd = (process.get("foreground") or {}).get("cwd") or process["home"]
    root = worktree_of(cwd)
    history = rex(["capture", "-s", session, "-b", origin, "--trim", "--unwrap"], env, text=True)
    target = choose(screen_paths(history.splitlines()[-RECENT_LINES:], search_bases(root, cwd)), "Open file> ", env=env)
    if target is None:
        focus(session, origin, env)
        return dict(opened=None)
    # The split takes focus, and focus set while this pane is still open stays when it closes (focus).
    rex(["split", "-s", session, "-b", origin, "--split=right", "-c", root or cwd, "--json", "--", editor, target], env)
    return dict(opened=target)


def quick_select(session: str, origin: str, kind: str, env: Env) -> dict[str, object]:
    """Pick a path, hash or URL the origin pane shows: copy it, or for a URL open it (Herdr's quick-select)."""
    history = rex(["capture", "-s", session, "-b", origin, "--trim", "--unwrap"], env, text=True)
    tokens = runpy.run_path(str(ROOT / "quick-select.py"))["candidates"]("\n".join(history.splitlines()[-RECENT_LINES:]))
    if kind == "url":
        tokens = [token for token in tokens if token.startswith(("http://", "https://"))]
    # Newest first, as the eye reads up from the prompt.
    chosen = choose({token: token for token in reversed(tokens)}, "Open URL> " if kind == "url" else "Copy> ", env=env)
    if chosen and kind == "url":
        runpy.run_path(str(ROOT / "open-url.py"))["open_url"](chosen)
    elif chosen:
        copy_text(chosen)
    focus(session, origin, env)
    return dict(chosen=chosen)


def workspace_rows(sessions: list[dict[str, Any]], projects: list[str]) -> dict[str, dict[str, Any] | str]:
    """The workspace list: every session, then each directory zoxide knows that still exists."""
    rows: dict[str, dict[str, Any] | str] = {
        f"Workspace: {label(item.get('label') or '')} ({item['session_id'][-6:]})": item for item in sessions}
    return {**rows, **{f"Project: {path}": path for path in projects}}


def project_session(directory: str, sessions: list[dict[str, Any]], env: Env) -> dict[str, Any]:
    """The one session of a project directory, created when it has none.

    A Rex session has a label and nothing else to remember its project by, so a project's session
    is labelled with the directory, home written ~. That is exact where a base name is not, and it
    survives a cd and a closed pane where a pane's cwd would not; renaming the session lets go of it.
    """
    wanted = short(directory, env.get("HOME"))
    for item in sessions:
        if item.get("label") == wanted:
            return item
    return dict(session_id=rex(["new", wanted, "-c", directory, "--json"], env)["session_id"], label=wanted)


def workspace(session: str, origin: str, client: str, env: Env) -> dict[str, object]:
    """Show a session, or the session of a project directory (herdr_commands.workspace)."""
    sessions = rex(["ls", "--json"], env)["sessions"]
    chosen = choose(workspace_rows(sessions, project_directories(env)), "Workspace> ", env=env)
    shown = None
    if chosen is not None:
        found = project_session(chosen, sessions, env) if isinstance(chosen, str) else chosen
        shown = found["session_id"]
        try:
            rex([*(["-C", client] if client else []), "do", "session.select", "session_id=" + shown], env)
        except subprocess.SubprocessError as error:
            # The app takes actions from the CLI only with Remote Control on. Held before focus leaves this pane.
            input(f"rex: the app did not switch ({reason(error)}); session {found.get('label') or shown} exists: press Cmd+K "
                  "to go to it, or turn on Settings > Server > Client Info > Remote Control. Enter closes this pane ")
    focus(session, origin, env)
    return dict(session=shown)


def review(cwd: str, env: Env) -> dict[str, object]:
    """What a diff review of the worktree holding cwd runs; empty outside a worktree.

    reviewr is a Herdr plugin whose UI also runs as a plain program (its README, "Without herdr"):
    everything but Send and the last-turn scope works, since those two need Herdr's socket.
    """
    root = worktree_of(cwd)
    if root is None:
        return {}
    binary = shutil.which("herdr-reviewr", path=tool_env(env)["PATH"])
    if binary is None:
        pin = runpy.run_path(str(ROOT.parent / "herdr/reviewr_plugin.py"))
        raise ValueError(f"reviewr is not installed; install it with: {pin['INSTALL']} (BOM.md, WezTerm section)")
    return dict(cwd=root, command=[binary, root])


def single(mode: str) -> dict[str, object]:
    """The one-word modes: this host's shared appearance state, or its clipboard."""
    if mode == "appearance":
        return dict(mode=appearance.toggle_system())
    return dict(text=read_text())


def run(arguments: list[str], env: Env) -> object:
    match arguments:
        case ["plan", pid]:
            return plan(int(pid), tool_env(env))
        case ["agent", pid]:
            return agent(int(pid))
        case ["wait-exit", pid, start, seconds]:
            return dict(exited=wait_exit(int(pid), start, float(seconds)))
        case ["rollback"]:
            return dict(returned=leases.rollback(json.load(sys.stdin), tool_env(env)))
        case ["scrollback", cwd, *pid] if len(pid) < 2:
            os.environ["PATH"] = tool_env(env)["PATH"]
            return save_scrollback(cwd, sys.stdin.buffer.read(), int(pid[0]) if pid else None)
        case ["appearance" | "read-clipboard"]:
            return single(arguments[0])
        case ["review", cwd]:
            return review(cwd, env)
        case ["shortcuts", session, block, client]:
            return shortcuts(session, block, client, env)
        case ["pick-pane", session, block, "jump" | "swap" as mode]:
            return pick_pane(session, block, mode == "swap", env)
        case ["open-path", session, block]:
            return open_path(session, block, env)
        case ["quick-select", session, block, "copy" | "url" as kind]:
            return quick_select(session, block, kind, env)
        case ["workspace", session, block, client]:
            return workspace(session, block, client, env)
    raise ValueError(USAGE)


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1:], dict(os.environ))))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        if POPUPS.intersection(sys.argv[1:2]):
            # Rex closes a pane with its program, except one that failed within about 0.2 s; hold
            # it either way so the reason can be read.
            input(f"rex: {reason(error)}\nEnter closes this pane ")
            sys.exit(1)
        print("rex: " + (str(error) if isinstance(error, ValueError) else type(error).__name__), file=sys.stderr)
        sys.exit(1)
