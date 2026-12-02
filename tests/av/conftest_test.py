"""Loading this directory's conftest loads no av code. Every test file here loads it, and test-impact reruns
a file's tests when a file they loaded changes: with the server imported at the top of it, a change to any
module the server reads reran every file here. Its fixtures leave nothing running into the next test."""

import subprocess
import sys
from pathlib import Path

LOADED = "import sys, conftest; print(*sorted(m for m in sys.modules if m.split('.')[0] in ('av', 'avlib')))"


def test_the_conftest_loads_no_av_module():
    done = subprocess.run([sys.executable, "-B", "-c", LOADED], cwd=Path(__file__).parent, capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stdout.split()) == (0, []), done.stderr


def _handlers() -> set:
    """Every handler thread alive in the process: an earlier test's that outlived its listeners too."""
    import threading

    return {t for t in threading.enumerate() if t.name.endswith("(process_request_thread)") and t.is_alive()}


# def test_stopping_the_listeners_ends_the_connections_they_answer(listeners, capsys):
#     """A connection left open when the listeners stop is ended and its handler joined inside stop(). A
#     handler that outlived its test raised later, when the client went (ConnectionResetError), and its
#     traceback landed in whichever test held the worker's stderr then (cli_test.py, diff_cli_test.py)."""
#     import socket
#     import struct
#
#     from avlib import core
#     from browser_support import wait_for
#
#     start, stop = listeners
#     before = _handlers()  # a long poll an earlier test left can outlive its listeners' stop()
#     start()
#     client = socket.create_connection((core.HOST, core.api_port()))
#     wait_for(lambda: _handlers() - before, "the server to take the connection")
#     stop()
#     still = _handlers() - before
#     # The client resets: a handler still reading would raise now, into whoever holds stderr.
#     client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
#     client.close()
#     assert still == set()
#     assert capsys.readouterr().err == ""
