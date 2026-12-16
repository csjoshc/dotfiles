"""Which of this user's processes work in a folder, read from the system without starting a process (`users`).
Each process also says what it is (`kind`, from its argv): an agent TUI, a shell, an editor, or other, which
is what tells the session's second writer from a shell or an editor merely working in the worktree."""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

# The binaries whose process writes an agent session, a shell, and an editor: argv[0]'s name decides, so a
# shell that would run a TUI next is the shell. A node running an agent adapter is its script (`classify`).
AGENTS = frozenset({"claude", "codex", "codex-acp", "opencode", "omp", "freebuff"})
SHELLS = frozenset({"zsh", "bash", "fish", "sh", "dash", "tcsh", "csh", "ksh"})
EDITORS = frozenset({"vim", "nvim", "vi", "nano", "emacs", "code", "codium", "hx", "helix", "kak", "micro"})


def _binary(word: str) -> str:
    """A word as a binary name: its last path part, a login shell's dash off, case folded."""
    return Path(word).name.lstrip("-").casefold().removesuffix(".exe")


def classify(name: str, argv: Iterable[str] = ()) -> str:
    """What a process is, from its argv: "agent", "shell", "editor" or "other". With no argv read, the
    name alone says. Only argv[0]'s binary counts, never a word later in the line, save a node's script.
    A shell or an editor -- the classes that never block -- is trusted only when the comm name and
    argv[0] agree on that class, and a comm name claiming either never agrees with any other argv
    class: argv[0] alone is spoofable (exec -a, a renamed copy, a title rewrite), so any conflict
    classifies "other" and blocks."""
    words = tuple(word for word in argv if word) or (name,)
    head = _binary(words[0]) if words else _binary(name)
    if head in AGENTS:
        kind = "agent"
    elif head in SHELLS:
        kind = "shell"
    elif head in EDITORS:
        kind = "editor"
    elif head == "node" and len(words) > 1 and _binary(words[1]).removesuffix(".js") in AGENTS:
        kind = "agent"
    else:
        kind = "other"
    named = _binary(name)
    named_kind = ("agent" if named in AGENTS else "shell" if named in SHELLS
                  else "editor" if named in EDITORS else "other")
    if (kind in ("shell", "editor") or named_kind in ("shell", "editor")) and named_kind != kind:
        return "other"
    return kind


class Process(tuple[str, int]):
    """A process as a listing of a worktree's processes names it, (name, pid), which also says who leads it:
    `leaders` is (its process group, its session), None when the system would not say, the process having
    ended since it was listed. A listing of plain (name, pid) pairs, as a test gives one, says of no process
    who leads it. It carries its argv and what `classify` reads from it (`argv`, `kind`) too."""

    leaders: tuple[int, int] | None
    argv: tuple[str, ...]
    kind: str

    def __new__(cls, name: str, pid: int, leaders: tuple[int, int] | None, argv: Iterable[str] = ()) -> Process:
        made = super().__new__(cls, (name, pid))
        made.leaders = leaders
        made.argv = tuple(argv)
        made.kind = classify(name, made.argv)
        return made


def process(name: str, pid: int, argv: Iterable[str] = ()) -> Process:
    """The process `pid` for a listing, with who leads it as the system says now."""
    try:
        return Process(name, pid, (os.getpgid(pid), os.getsid(pid)), argv)
    except OSError:  # it ended since it was listed
        return Process(name, pid, None, argv)


def kind(user: tuple[str, int]) -> str:
    """What a row of `users` is (`classify`'s word): a Process says it, a plain (name, pid) pair is read by name."""
    return getattr(user, "kind", None) or classify(user[0], getattr(user, "argv", ()))


def blockers(users: Iterable[tuple[str, int]]) -> list[tuple[str, int]]:
    """The users that stop another writer starting in their worktree: an agent, and any process nobody
    classifies, which on a platform that reads no argv may yet be one. A shell or an editor writes no
    session, so it never blocks; it still keeps a worktree from being removed, which asks `users` itself."""
    return [user for user in users if kind(user) not in ("shell", "editor")]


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
    left out; or why they could not be listed. Each says who leads it, its argv and its kind too (`Process`).
    Only this user's processes can be read, which needs no root: an agent av or the user started is one of
    them. What tests replace."""
    root = worktree.resolve()
    if getattr(_HELD, "active", False):
        if _HELD.listed is None:
            _HELD.listed = _listing()
        listed = _HELD.listed
    else:
        listed = _listing()
    if isinstance(listed, str):
        return listed
    found: list[tuple[str, int]] = []
    for pid, name, cwd, *rest in listed:
        if Path(cwd) == root or root in Path(cwd).parents:
            found.append(process(name, pid, rest[0] if rest else ()))
    return found


def _listing() -> list[tuple[int, str, str, tuple[str, ...]]] | str:
    """(pid, name, working directory, argv) of each process this user may read, this server left out; or why
    they could not be listed. Linux reads /proc (its cmdline is the argv), a Mac asks libproc what lsof's
    `-d cwd` reads, which gives the executable path only: no argument words, so a node adapter reads other."""
    if sys.platform.startswith("linux"):
        found: list[tuple[int, str, str, tuple[str, ...]]] = []
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit() or int(proc.name) == os.getpid():
                continue
            try:
                found.append((int(proc.name), (proc / "comm").read_text().strip(), os.readlink(proc / "cwd"),
                              _cmdline(proc / "cmdline")))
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


def _cmdline(path: Path) -> tuple[str, ...]:
    """A /proc cmdline as argv: its words split on the nulls between them. () when it cannot be read."""
    try:
        return tuple(word.decode(errors="replace") for word in path.read_bytes().split(b"\0") if word)
    except OSError:  # gone since it was listed
        return ()


# libproc (<sys/proc_info.h>): PROC_PIDVNODEPATHINFO answers a struct proc_vnodepathinfo, whose first member is the
# working directory: a struct vnode_info (152 bytes) then its path (MAXPATHLEN bytes); the root directory follows.
_VNODEPATHINFO, _VNODE_INFO, _MAXPATHLEN = 9, 152, 1024


def _mac_processes() -> list[tuple[int, str, str, tuple[str, ...]]]:
    """(pid, name, working directory, argv) of each process libproc lets this user read: the others answer nothing.
    Raises OSError when libproc lists none at all: this process is always there, so that call failed."""
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    lib.proc_name.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    pidpath = getattr(lib, "proc_pidpath", None)  # a libproc without it names no argv; the name still does
    if pidpath is not None:
        pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
        pidpath.restype = ctypes.c_int
    count = lib.proc_listallpids(None, 0)
    pids = (ctypes.c_int * (max(count, 0) + 64))()  # room for processes started since
    if count <= 0 or not 0 < (count := lib.proc_listallpids(pids, ctypes.sizeof(pids))) < len(pids):
        raise OSError("libproc did not return a complete process list")
    info = ctypes.create_string_buffer(2 * (_VNODE_INFO + _MAXPATHLEN))
    name = ctypes.create_string_buffer(256)
    path = ctypes.create_string_buffer(_MAXPATHLEN * 4)
    found: list[tuple[int, str, str, tuple[str, ...]]] = []
    for pid in pids[:count]:
        if pid <= 0 or lib.proc_pidinfo(pid, _VNODEPATHINFO, 0, info, len(info)) != len(info):
            continue
        cwd = info.raw[_VNODE_INFO:_VNODE_INFO + _MAXPATHLEN].split(b"\0", 1)[0].decode(errors="replace")
        lib.proc_name(pid, name, len(name))
        # The executable path is all libproc gives for argv's first word: enough to name the binary.
        argv = (path.value.decode(errors="replace"),) if pidpath is not None and pidpath(pid, path, len(path)) > 0 else ()
        found.append((pid, name.value.decode(errors="replace") or "?", cwd, argv))
    return found
