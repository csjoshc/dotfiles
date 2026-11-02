"""Save Wave's retained terminal history and request OSC 52 path delivery."""

import base64
import os
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from runtime import foreground_snapshot, load_identity, validate_identity
from terminal_target import open_shell


def _git(client, directory, *args):
    return subprocess.run(["git", "-C", str(directory), *args], env=client.env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=3)


def _handoff_directory(client, cwd):
    result = _git(client, cwd, "rev-parse", "--show-toplevel")
    if result.returncode == 128:
        return Path(client.env.get("HOME") or Path.home()) / ".handoff"
    result.check_returncode()
    root = Path(result.stdout.strip())
    ignored = _git(client, root, "check-ignore", "-q", ".handoff/probe")
    if ignored.returncode not in (0, 1):
        raise ValueError("cannot check the local handoff ignore rule")
    location = _git(client, root, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
    location.check_returncode()
    exclude = Path(location.stdout.strip())
    rules = exclude.read_text().splitlines() if exclude.exists() else []
    if ignored.returncode == 1 or not any(rule in {".handoff/", "/.handoff/"} for rule in rules):
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a") as stream:
            stream.write("\n.handoff/\n")
    return root / ".handoff"


def export_scrollback(client, block=None):
    """Save the explicit block's retained history before copying its raw Linux path."""
    identity = load_identity(client, block)
    cwd = foreground_snapshot(client, identity)["directory"]
    validate_identity(client, identity)
    history = client.command("-b", "block:" + identity.block, "termscrollback")
    validate_identity(client, identity)
    directory = _handoff_directory(client, cwd)
    if directory.is_symlink():
        raise ValueError("handoff directory must not be a symlink")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ-")
    fd, name = tempfile.mkstemp(prefix="scrollback-" + stamp, suffix=".txt", dir=directory)
    path = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(history.encode())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    validate_identity(client, identity)
    tty = open_shell(identity.pid, identity.start, identity.tty)
    try:
        payload = b"\x1b]52;c;" + base64.b64encode(str(path).encode()) + b"\x07"
        remaining = memoryview(payload)
        while remaining:
            remaining = remaining[os.write(tty, remaining):]
    finally:
        os.close(tty)
    return path
