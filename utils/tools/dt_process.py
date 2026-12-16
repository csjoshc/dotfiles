"""Native command execution for dt; Windows and POSIX keep their own tree termination."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import tempfile
import threading
from typing import Any

# Commands still running, from every thread; terminate_all kills them when dt is interrupted while
# its checks overlap, since a KeyboardInterrupt reaches only the main thread's wait. The stop flag
# stays set: dt exits after an interrupt, and a check starting in that window must not outlive it.
_live: set[subprocess.Popen[bytes]] = set()
_live_lock = threading.Lock()
_stopping = False


def terminate_all() -> None:
    """Kill every running command tree; a command started after this call is killed as it starts."""
    global _stopping
    with _live_lock:
        _stopping = True
        procs = list(_live)
    for proc in procs:
        _kill_tree(proc)


def _kill_tree(proc: subprocess.Popen[bytes]) -> str | None:
    if sys.platform == "win32":
        # taskkill /T reaches descendants; Popen.kill() only terminates their parent.
        taskkill = os.path.join(os.environ.get("SystemRoot", "C:\\Windows"), "System32", "taskkill.exe")
        try:
            result = subprocess.run([taskkill, "/PID", str(proc.pid), "/T", "/F"],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=5, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            detail = str(exc)
        else:
            if result.returncode == 0:
                return None
            detail = f"exit {result.returncode}"
        proc.kill()
        return f"WARN     taskkill could not confirm descendant cleanup ({detail})"
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:  # gone, or only an unreaped zombie remains
        pass
    return None


def run(argv: list[str], cwd: str, timeout: float | None) -> dict[str, Any]:
    """Run exact argv and attempt to terminate the command tree on timeout or interrupt.

    A temporary file avoids waiting for a daemon that inherits an output pipe.
    Separate process groups leave dt responsible for forwarding interruption cleanup.
    DT_PARENT=1 tells a bootstrap run as an apply step not to call dt up --record, a second ledger writer.
    REPO is the cwd checkout, so an REPO exported by the caller's shell cannot redirect a probe
    that audits the tree dt was pointed at (the old check.sh forced it likewise).
    """
    cleanup_warning = None
    creationflags = 0
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
        # Windows resolves a relative executable against the caller, even with cwd set.
        if os.path.dirname(argv[0]):
            argv = [os.path.join(cwd, argv[0]), *argv[1:]]
    with tempfile.TemporaryFile() as sink:
        try:
            proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=sink,
                                    stderr=subprocess.STDOUT, start_new_session=sys.platform != "win32",
                                    creationflags=creationflags, env={**os.environ, "DT_PARENT": "1", "REPO": cwd})
        except OSError as exc:
            return {"ok": False, "timed_out": False, "output": f"could not run {argv[0]}: {exc}"}
        with _live_lock:
            _live.add(proc)
            if _stopping:
                _kill_tree(proc)
        try:
            proc.wait(timeout=timeout)
            timed_out = False
        except subprocess.TimeoutExpired:
            cleanup_warning = _kill_tree(proc)
            proc.wait()
            timed_out = True
        except BaseException as exc:
            cleanup_warning = _kill_tree(proc)
            proc.wait()
            if cleanup_warning:
                exc.add_note(cleanup_warning)
            raise
        finally:
            with _live_lock:
                _live.discard(proc)
        sink.seek(0)
        output = sink.read().decode(errors="replace")
        if cleanup_warning:
            output = f"{cleanup_warning}\n{output}"
        return {"ok": proc.returncode == 0 and not timed_out, "timed_out": timed_out,
                "output": output}
