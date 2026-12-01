"""Which of this user's processes work in a folder, read from the system without starting a process (`users`)."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


class Process(tuple[str, int]):
    """A process as a listing of a worktree's processes names it, (name, pid), which also says who leads it:
    `leaders` is (its process group, its session), None when the system would not say, the process having
    ended since it was listed. A listing of plain (name, pid) pairs, as a test gives one, says of no process
    who leads it."""

    leaders: tuple[int, int] | None

    def __new__(cls, name: str, pid: int, leaders: tuple[int, int] | None) -> Process:
        made = super().__new__(cls, (name, pid))
        made.leaders = leaders
        return made


def process(name: str, pid: int) -> Process:
    """The process `pid` for a listing, with who leads it as the system says now."""
    try:
        return Process(name, pid, (os.getpgid(pid), os.getsid(pid)))
    except OSError:  # it ended since it was listed
        return Process(name, pid, None)


# The listing `one_listing` holds for the calls on its thread; unset outside one.
_HELD = threading.local()


@contextmanager
def one_listing() -> Iterator[None]:
    """Within it, `users` on this thread filters one listing of the system's processes, read at the first ask:
    a look at the board asks after many worktrees at one moment, and a scan reads every process."""
    _HELD.listed = None
    _HELD.active = True
    try:
        yield
    finally:
        _HELD.active = False
        _HELD.listed = None


def users(worktree: Path) -> list[tuple[str, int]] | str:
    """The processes whose working directory is `worktree` or a directory in it, as (name, pid), this server
    left out; or why they could not be listed. Each says who leads it too (`Process`). Only this user's
    processes can be read, which needs no root: an agent av or the user started is one of them. What tests
    replace."""
    root = worktree.resolve()
    if getattr(_HELD, "active", False):
        if _HELD.listed is None:
            _HELD.listed = _listing()
        listed = _HELD.listed
    else:
        listed = _listing()
    if isinstance(listed, str):
        return listed
    return [process(name, pid) for pid, name, cwd in listed if Path(cwd) == root or root in Path(cwd).parents]


def _listing() -> list[tuple[int, str, str]] | str:
    """(pid, name, working directory) of each process this user may read, this server left out; or why they
    could not be listed. Linux reads /proc, a Mac asks libproc what lsof's `-d cwd` reads."""
    if sys.platform.startswith("linux"):
        found: list[tuple[int, str, str]] = []
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit() or int(proc.name) == os.getpid():
                continue
            try:
                found.append((int(proc.name), (proc / "comm").read_text().strip(), os.readlink(proc / "cwd")))
            except OSError:  # gone, or another user's
                continue
        return found
    if sys.platform != "darwin":
        return f"av cannot see which processes work in it on {sys.platform}"
    try:
        listed = _mac_processes()
    except OSError as e:  # no libproc to load, or it listed nothing
        return f"av could not list the processes that work in it: {e}"
    return [row for row in listed if row[0] != os.getpid()]


# libproc (<sys/proc_info.h>): PROC_PIDVNODEPATHINFO answers a struct proc_vnodepathinfo, whose first member is the
# working directory: a struct vnode_info (152 bytes) then its path (MAXPATHLEN bytes); the root directory follows.
_VNODEPATHINFO, _VNODE_INFO, _MAXPATHLEN = 9, 152, 1024


def _mac_processes() -> list[tuple[int, str, str]]:
    """(pid, name, working directory) of each process libproc lets this user read: the others answer nothing.
    Raises OSError when libproc lists none at all: this process is always there, so that call failed."""
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    lib.proc_name.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    count = lib.proc_listallpids(None, 0)
    pids = (ctypes.c_int * (max(count, 0) + 64))()  # room for processes started since
    if count <= 0 or not 0 < (count := lib.proc_listallpids(pids, ctypes.sizeof(pids))) < len(pids):
        raise OSError("libproc did not return a complete process list")
    info = ctypes.create_string_buffer(2 * (_VNODE_INFO + _MAXPATHLEN))
    name = ctypes.create_string_buffer(256)
    found = []
    for pid in pids[:count]:
        if pid <= 0 or lib.proc_pidinfo(pid, _VNODEPATHINFO, 0, info, len(info)) != len(info):
            continue
        cwd = info.raw[_VNODE_INFO:_VNODE_INFO + _MAXPATHLEN].split(b"\0", 1)[0].decode(errors="replace")
        lib.proc_name(pid, name, len(name))
        found.append((pid, name.value.decode(errors="replace") or "?", cwd))
    return found
