"""Process and PTY facts for the shell that owns a Wave block, on Linux (/proc) and macOS (ps)."""

import os
import re
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

if sys.platform != "darwin":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wsl"))
    from terminal_target import open_shell as _linux_open_shell  # noqa: E402
    from terminal_target import shell_identity as _linux_identity  # noqa: E402

TTY_PATTERN = r"/dev/(?:pts/\d+|ttys\d+)"


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    pgrp: int
    foreground: int  # the controlling terminal's foreground process group
    tty: str
    start: str
    directory: str
    argv: list


def _ps(pid, *fields):
    env = dict(os.environ, LC_ALL="C")
    out = subprocess.run(["/bin/ps", "-ww", "-o", ",".join(f + "=" for f in fields), "-p", str(pid)],
                         env=env, capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
    if out.returncode != 0 or not out.stdout.strip():
        raise ValueError("Wave process is gone")
    return out.stdout.rstrip("\n")


def _darwin_argv(pid):
    """argv with real boundaries from KERN_PROCARGS2 (ps would flatten it to one string)."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2, pid
    size = ctypes.c_size_t(0)
    if libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) != 0:
        raise ValueError("Wave process argv is unavailable")
    buffer = ctypes.create_string_buffer(size.value)
    if libc.sysctl(mib, 3, buffer, ctypes.byref(size), None, 0) != 0:
        raise ValueError("Wave process argv is unavailable")
    raw = buffer.raw[:size.value]
    argc = int.from_bytes(raw[:4], sys.byteorder)
    rest = raw[4:].split(b"\0")
    # rest = exec path, padding NULs, then argc arguments.
    values = [os.fsdecode(item) for item in rest[1:] if item]
    return values[:argc]


def _darwin_start(pid):
    # lstart has fixed English fields under LC_ALL=C; whole seconds plus tty and pid is enough.
    stamp = _ps(pid, "lstart").strip()
    return str(int(time.mktime(time.strptime(stamp, "%a %b %d %H:%M:%S %Y"))))


def _darwin_identity(pid):
    if type(pid) is not int or pid <= 0:
        raise ValueError("invalid shell PID")
    uid, tty = _ps(pid, "uid", "tty").split()
    if int(uid) != os.geteuid():
        raise ValueError("terminal owner belongs to another user")
    path = "/dev/" + tty
    if not re.fullmatch(r"/dev/ttys\d+", path) or not stat.S_ISCHR(os.stat(path).st_mode):
        raise ValueError("shell has no controlling terminal")
    return _darwin_start(pid), path


def shell_identity(pid):
    """Return (start, tty) for a live shell owned by this user; a reused PID changes start."""
    return _darwin_identity(pid) if sys.platform == "darwin" else _linux_identity(pid)


def open_shell(pid, start, tty):
    """Hold the verified slave open so its PTY number cannot be reused during a write."""
    if sys.platform != "darwin":
        return _linux_open_shell(pid, start, tty)
    if shell_identity(pid) != (start, tty):
        raise ValueError("terminal identity is stale or mismatched")
    fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY | os.O_NOFOLLOW)
    try:
        target = os.fstat(fd)
        if not stat.S_ISCHR(target.st_mode) or target.st_uid != os.geteuid() or shell_identity(pid) != (start, tty):
            raise ValueError("native terminal changed while opening")
        return fd
    except BaseException:
        os.close(fd)
        raise


def inspect(pid):
    """Read one process; raises OSError/ValueError for another user's or a vanished process."""
    if sys.platform == "darwin":
        ppid, pgrp, tpgid, uid, tname = _ps(pid, "ppid", "pgid", "tpgid", "uid", "tty").split()
        if int(uid) != os.geteuid():
            raise ValueError("Wave process belongs to another user")
        lsof = subprocess.run(["/usr/sbin/lsof", "-a", "-p", str(pid), "-d", "cwd", "-Fn"],
                              capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL)
        names = [line[1:] for line in lsof.stdout.splitlines() if line.startswith("n")]
        if len(names) != 1:
            raise ValueError("Wave process cwd is unavailable")
        argv = _darwin_argv(pid)
        return Proc(pid, int(ppid), int(pgrp), int(tpgid), "/dev/" + tname, _darwin_start(pid), names[0], argv)
    root = Path("/proc") / str(pid)
    if root.stat().st_uid != os.geteuid():
        raise ValueError("Wave process belongs to another user")
    fields = (root / "stat").read_text()
    fields = fields[fields.rindex(")") + 2:].split()
    argv = [os.fsdecode(arg) for arg in (root / "cmdline").read_bytes().split(b"\0") if arg]
    controlling = int(fields[4])
    return Proc(pid, int(fields[1]), int(fields[2]), int(fields[5]), str(controlling), fields[19],
                os.readlink(root / "cwd"), argv)
