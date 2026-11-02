"""Owned WSL blocks through the supported Wave v0.14.5 CLI."""

import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from uuid import UUID

import procinfo
from procinfo import TTY_PATTERN, shell_identity

OWNER_KEY = "dotfiles:owner"
SUPPORTED_VERSION = "0.14.5"


def connection_name(value):
    """Wave leaves a local block's connection empty; normalize it to one name."""
    return "local" if value in (None, "", "local") else value


def block_id(value):
    if not isinstance(value, str) or str(UUID(value)) != value:
        raise ValueError("expected a full lowercase Wave block UUID")
    return value


@dataclass(frozen=True)
class Identity:
    block: str
    tab: str
    connection: str
    pid: int
    start: str
    tty: str

    def __post_init__(self):
        block_id(self.block)
        block_id(self.tab)
        if (not isinstance(self.connection, str)
                or not re.fullmatch(r"local|wsl://[^/\x00-\x1f]+", self.connection)
                or type(self.pid) is not int or self.pid <= 0
                or not isinstance(self.start, str) or not re.fullmatch(r"[1-9]\d*", self.start)
                or not isinstance(self.tty, str) or not re.fullmatch(TTY_PATTERN, self.tty)):
            raise ValueError("invalid Wave WSL owner identity")

    def encode(self):
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def decode(cls, text):
        try:
            return cls(**json.loads(text))
        except (TypeError, KeyError, ValueError) as error:
            raise ValueError("invalid Wave owner token") from error


class WshClient:
    def __init__(self, executable="wsh", env=None):
        self.executable = executable
        self.env = dict(os.environ if env is None else env)

    def command(self, *args, env=None):
        # v0.14.5 cmd/wsh/cmd documents each operation; never retry a command.
        return subprocess.run(
            [self.executable, *args], env=self.env if env is None else env,
            stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True, timeout=10,
        ).stdout

    def metadata(self, block):
        value = json.loads(self.command("-b", "block:" + block_id(block), "getmeta"))
        if not isinstance(value, dict):
            raise ValueError("Wave block metadata is not an object")
        return value


def native_block(client, block, tab, connection):
    """Check upstream identity independently of our shell registration metadata."""
    if connection_name(client.env.get("WAVETERM_CONN")) != connection:
        raise ValueError("Wave operation must run in the source connection")
    version = client.env.get("WAVETERM_VERSION", "").removeprefix("v")
    if version != SUPPORTED_VERSION:
        raise ValueError("Wave adapter requires verified release " + SUPPORTED_VERSION)
    blocks = json.loads(client.command("blocks", "list", "--json", "--tab", tab, "--view", "term"))
    if not isinstance(blocks, list):
        raise ValueError("Wave block enumeration is unavailable")
    matches = [entry for entry in blocks if isinstance(entry, dict) and entry.get("blockid") == block]
    if len(matches) != 1:
        raise ValueError("Wave source block is absent or ambiguous")
    entry = matches[0]
    meta = entry.get("meta", {})
    if (entry.get("tabid") != tab or entry.get("view") != "term"
            or not isinstance(meta, dict) or connection_name(meta.get("connection")) != connection):
        raise ValueError("Wave block tab, terminal view, or connection changed")


def validate_identity(client, identity):
    if shell_identity(identity.pid) != (identity.start, identity.tty):
        raise ValueError("Wave shell owner is stale")
    native_block(client, identity.block, identity.tab, identity.connection)
    meta = client.metadata(identity.block)
    if (meta.get(OWNER_KEY) != asdict(identity) or meta.get("view") != "term"
            or connection_name(meta.get("connection")) != identity.connection):
        raise ValueError("Wave block owner generation changed")
    if shell_identity(identity.pid) != (identity.start, identity.tty):
        raise ValueError("Wave shell changed during validation")


def load_identity(client, block=None):
    token = client.env.get("BOOTSTRAP_WAVE_TARGET")
    if block is None and token:
        identity = Identity.decode(token)
    else:
        block = block_id(block if block is not None else client.env.get("WAVETERM_BLOCKID", ""))
        identity = Identity.decode(json.dumps(client.metadata(block).get(OWNER_KEY)))
        if identity.block != block:
            raise ValueError("Wave registration names another block")
    validate_identity(client, identity)
    return identity


def register(client, pid):
    if client.env.get("TMUX"):
        raise ValueError("register the native Wave shell outside tmux")
    start, tty = shell_identity(pid)
    identity = Identity(client.env.get("WAVETERM_BLOCKID", ""), client.env.get("WAVETERM_TABID", ""),
                        connection_name(client.env.get("WAVETERM_CONN")), pid, start, tty)
    ancestor = os.getpid()
    for _ in range(64):
        if ancestor == pid:
            break
        ancestor = procinfo.inspect(ancestor).ppid
        if ancestor <= 1:
            raise ValueError("Wave owner must be the invoking shell")
    else:
        raise ValueError("Wave shell ancestry is too deep")
    native_block(client, identity.block, identity.tab, identity.connection)
    if shell_identity(pid) != (start, tty):
        raise ValueError("Wave shell changed before registration")
    client.command("-b", "block:" + identity.block, "setmeta", OWNER_KEY + "=" + identity.encode())
    validate_identity(client, identity)
    return identity


def foreground_snapshot(client, identity):
    """Read argv from the actual foreground process, never the displayed title."""
    validate_identity(client, identity)
    shell = procinfo.inspect(identity.pid)
    pid = shell.foreground
    fg = procinfo.inspect(pid) if pid > 0 else None
    if (fg is None or fg.tty != shell.tty or shell_identity(pid)[1] != identity.tty
            or fg.pgrp != pid):
        raise ValueError("Wave foreground process does not own the source PTY")
    if not fg.argv:
        raise ValueError("Wave foreground argv is unavailable")
    result = dict(pid=pid, start=fg.start, tty=identity.tty, argv=fg.argv, directory=fg.directory)
    if procinfo.inspect(pid).start != result["start"] or procinfo.inspect(identity.pid).foreground != pid:
        raise ValueError("Wave foreground changed during inspection")
    validate_identity(client, identity)
    return result


def main():
    if len(sys.argv) != 3 or sys.argv[1] != "register":
        raise ValueError("usage: runtime.py register SHELL_PID")
    print(register(WshClient(), int(sys.argv[2])).encode())


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        detail = str(error) if isinstance(error, ValueError) else type(error).__name__
        print("wave: " + detail, file=sys.stderr)
        raise SystemExit(1) from None
