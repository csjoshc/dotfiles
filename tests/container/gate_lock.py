"""Hold the host-wide container gate, then exec a command with the lock fd inherited.

Usage: gate_lock.py <lock file> <holder label> <command...>
The kernel drops an fcntl lock when the last process holding its fd exits, so a killed run leaves
no stale lock. Its container can outlive it: killing the run kills the docker CLI, not the
container, so run.sh removes leftover containers once it holds the lock.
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
    path, label, *command = sys.argv[1:]
    # The path is in shared /tmp and gets truncated below: refuse a link another user planted there.
    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        st = os.fstat(fd)
        private = stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and st.st_nlink == 1
    except OSError:
        private = False
    if not private:
        sys.exit(f"container gate: {path} is not a private lock file; remove it and rerun")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        holder = ""
        for _ in range(20):  # the holder writes its label just after it locks
            holder = os.pread(fd, 4096, 0).decode(errors="replace").strip()
            if holder:
                break
            time.sleep(0.05)
        print(f"waiting for the container gate (held by {holder or 'an unknown run'})", file=sys.stderr, flush=True)
        fcntl.flock(fd, fcntl.LOCK_EX)
    os.ftruncate(fd, 0)
    os.pwrite(fd, label.encode(), 0)
    os.set_inheritable(fd, True)
    os.execvp(command[0], command)


if __name__ == "__main__":
    main()
