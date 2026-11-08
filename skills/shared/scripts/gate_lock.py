"""Hold a host-wide gate, then exec a command with the lock fd inherited.

Usage: gate_lock.py [--report] <lock file> <gate name> <holder label> <command...>
The kernel drops an fcntl lock when the last process holding its fd exits, so a killed holder leaves
no stale lock and no queue state to repair. A waiter prints `waiting for the <gate name> (held by
<label>)` once; with --report it also prints `waited <n>s for the <gate name>` when its turn comes.
Callers: tests/container/run.sh (one container run per host) and longrun.sh --serial (one job of a
class per host). A holder's children keep the fd: the container can outlive a killed run, so run.sh
removes leftover containers once it holds the gate.
"""

import fcntl
import os
import signal
import stat
import sys
import time


def main() -> None:
    # A `&` job of a non-interactive shell (tests/run.sh runs suites so) starts with SIGINT ignored, and
    # bash cannot trap a signal ignored at entry: reset it so Ctrl-C still removes the container.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    args = sys.argv[1:]
    report = args[:1] == ["--report"]
    if report:
        args = args[1:]
    if len(args) < 4:
        sys.exit("usage: gate_lock.py [--report] <lock file> <gate name> <holder label> <command...>")
    path, gate, label, *command = args
    # The path is in shared /tmp and gets truncated below: refuse a link another user planted there.
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        st = os.fstat(fd)
        private = stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
    except OSError:
        private = False
    if not private:
        sys.exit(f"{gate}: {path} is not a private lock file; remove it and rerun")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        holder = ""
        for _ in range(20):  # the holder writes its label just after it locks
            holder = os.pread(fd, 4096, 0).decode(errors="replace").strip()
            if holder:
                break
            time.sleep(0.05)
        print(f"waiting for the {gate} (held by {holder or 'an unknown run'})", file=sys.stderr, flush=True)
        started = time.monotonic()
        fcntl.flock(fd, fcntl.LOCK_EX)
        if report:
            print(f"waited {round(time.monotonic() - started)}s for the {gate}", file=sys.stderr, flush=True)
    os.ftruncate(fd, 0)
    os.pwrite(fd, label.encode(), 0)
    os.set_inheritable(fd, True)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
