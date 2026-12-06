"""Hold a host-wide gate, then exec a command with the lock fd inherited.

Usage: gate_lock.py [--report] [--slots N] <lock file> <gate name> <holder label> <command...>
The kernel drops an fcntl lock when the last process holding its fd exits, so a killed holder leaves
no stale lock and no queue state to repair. A waiter prints `waiting for the <gate name> (held by
<labels>)` once; with --report it also prints `waited <n>s for the <gate name>` when its turn comes.
A single slot uses blocking flock, which serves queued waiters in arrival order on the tested kernels.
Wider gates poll <lock file>.1 .. .N twice a second and do not preserve order.
Longrun gives each user a separate gate by including the UID in the lock path.
Callers: tests/container/run.sh (one container run per host) and longrun.sh --serial (N jobs of a
class per host). A holder's children keep the fd: the container can outlive a killed run, so run.sh
removes leftover containers once it holds the gate.
"""

import fcntl
import os
import signal
import stat
import sys
import time


def open_private(path: str, gate: str) -> int:
    """The path is in shared /tmp and gets truncated: refuse a link another user planted there."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        st = os.fstat(fd)
        private = stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
    except OSError:
        private = False
    if not private:
        sys.exit(f"{gate}: {path} is not a private lock file; remove it and rerun")
    return fd


def try_lock(fds: list[int]) -> int | None:
    for fd in fds:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            continue
        return fd
    return None


def holders(fds: list[int]) -> str:
    labels = [os.pread(fd, 4096, 0).decode(errors="replace").strip() for fd in fds]
    return "; ".join(label for label in labels if label) or "an unknown run"


def main() -> None:
    # A `&` job of a non-interactive shell (tests/run.sh runs suites so) starts with SIGINT ignored, and
    # bash cannot trap a signal ignored at entry: reset it so Ctrl-C still removes the container.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    args, report, slots = sys.argv[1:], False, 0
    while args[:1] in (["--report"], ["--slots"]):
        if args[0] == "--report":
            report, args = True, args[1:]
        else:
            slots, args = int(args[1]), args[2:]
    if len(args) < 4 or slots < 0:
        sys.exit("usage: gate_lock.py [--report] [--slots N] <lock file> <gate name> <holder label> <command...>")
    path, gate, label, *command = args
    paths = [f"{path}.{n}" for n in range(1, slots + 1)] if slots else [path]
    fds = [open_private(p, gate) for p in paths]
    fd = try_lock(fds)
    if fd is None:
        for _ in range(20):  # the holders write their labels just after they lock
            if holders(fds) != "an unknown run":
                break
            time.sleep(0.05)
        print(f"waiting for the {gate} (held by {holders(fds)})", file=sys.stderr, flush=True)
        started = time.monotonic()
        if len(fds) == 1:
            fcntl.flock(fds[0], fcntl.LOCK_EX)
            fd = fds[0]
        else:
            while (fd := try_lock(fds)) is None:
                time.sleep(0.5)
        if report:
            print(f"waited {round(time.monotonic() - started)}s for the {gate}", file=sys.stderr, flush=True)
    for other in fds:
        if other != fd:
            os.close(other)
    os.ftruncate(fd, 0)
    os.pwrite(fd, label.encode(), 0)
    os.set_inheritable(fd, True)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
