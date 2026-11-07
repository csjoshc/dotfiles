"""Publish a native shell's terminal identity without guessing a service's tty."""
import os
import re
import stat
import sys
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


def publish(pid):
    session = os.environ.get('WT_SESSION', '')
    if (os.environ.get('TMUX') or os.environ.get('HERDR_ENV') == '1'
            or not re.fullmatch(r'[A-Za-z0-9{}_\-]{1,128}', session)):
        raise ValueError('expected a native Windows Terminal shell')
    start, tty = shell_identity(pid)
    return f'v1:{pid}:{start}:{tty.rsplit("/", 1)[1]}:{session}'


def open_target(token):
    if not re.fullmatch(r'v1:[1-9]\d{0,9}:[1-9]\d{0,19}:\d{1,10}:[A-Za-z0-9{}_\-]{1,128}', token):
        raise ValueError('invalid native terminal identity')
    _, pid, _, pts, _ = token.split(':')
    if publish(int(pid)) != token:
        raise ValueError('native terminal identity is stale or mismatched')
    return open_shell(int(pid), token.split(':')[2], '/dev/pts/' + pts)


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


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('usage: python3 terminal_target.py SHELL_PID')
        print(publish(int(sys.argv[1])))
    except (OSError, ValueError, IndexError) as error:
        print(f'terminal-target: {error}', file=sys.stderr)
        sys.exit(1)
