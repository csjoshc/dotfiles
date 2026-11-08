"""Verify a WSL shell's controlling PTY so the WezTerm bridge never writes to a reused tty."""
import os
import re
import stat
from pathlib import Path


def shell_identity(pid):
    """Validate a Linux shell/process owner and its actual controlling PTY."""
    if pid <= 0:
        raise ValueError('invalid shell PID')
    process = Path('/proc') / str(pid)
    if process.stat().st_uid != os.geteuid():
        raise ValueError('terminal owner belongs to another user')
    raw = (process / 'stat').read_text()
    fields = raw[raw.rindex(')') + 2:].split()
    tty = os.readlink(process / 'fd/0')
    match = re.fullmatch(r'/dev/pts/(\d+)', tty)
    device = (process / 'fd/0').stat()
    controlling = int(fields[4])  # proc stat field 7, after the command name.
    if not match or not stat.S_ISCHR(device.st_mode) or controlling <= 0 or (
            os.major(controlling), os.minor(controlling)) != (
            os.major(device.st_rdev), os.minor(device.st_rdev)):
        raise ValueError('shell stdin is not its controlling terminal')
    # Start time (field 22) distinguishes a live shell from a reused PID.
    return fields[19], tty


def open_shell(pid, start, tty):
    """Hold the verified slave open so its PTY number cannot be reused during a write."""
    if shell_identity(pid) != (start, tty):
        raise ValueError('terminal identity is stale or mismatched')
    fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY | os.O_NOFOLLOW)
    try:
        target = os.fstat(fd)
        owner = (Path('/proc') / str(pid) / 'fd/0').stat()
        # Recheck after opening: holding this slave prevents its PTY number from
        # being reused while the caller writes, even if the owner then exits.
        if (not stat.S_ISCHR(target.st_mode) or target.st_uid != os.geteuid() or
                target.st_rdev != owner.st_rdev or shell_identity(pid) != (start, tty)):
            raise ValueError('native terminal changed while opening')
        return fd
    except BaseException:
        os.close(fd)
        raise
