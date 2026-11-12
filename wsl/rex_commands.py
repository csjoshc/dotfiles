"""Process facts, worktree leases and file writes for the Rex actions in rex/init.lua.

Rex runs init.lua inside its server, which makes every Rex call itself and has no rex CLI on its PATH.
So each mode here answers one question as JSON on stdout and never talks to Rex.
"""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

import appearance
import procinfo
import program_clone_lease as leases
import scrollback
from herdr_backend import copy_text
from herdr_commands import agent_quit_command

Env = dict[str, str]
SHELLS = frozenset(("sh", "bash", "zsh", "dash", "fish", "ksh"))
USAGE = ("usage: rex_commands.py plan PID | agent PID | wait-exit PID START SECONDS | rollback | "
         "scrollback CWD | appearance")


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


def save_scrollback(cwd: str, history: bytes) -> dict[str, object]:
    name = scrollback.export(cwd, history)
    try:
        copy_text(name)
    except (OSError, ValueError, subprocess.SubprocessError):
        return dict(path=name, copied=False)
    return dict(path=name, copied=True)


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
        case ["scrollback", cwd]:
            os.environ["PATH"] = tool_env(env)["PATH"]
            return save_scrollback(cwd, sys.stdin.buffer.read())
        case ["appearance"]:
            return dict(mode=appearance.toggle_system())
    raise ValueError(USAGE)


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1:], dict(os.environ))))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print("rex: " + (str(error) if isinstance(error, ValueError) else type(error).__name__), file=sys.stderr)
        sys.exit(1)
