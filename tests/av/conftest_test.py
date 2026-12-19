"""Loading this directory's conftest loads no av code. Every test file here loads it, and test-impact reruns
a file's tests when a file they loaded changes: with the server imported at the top of it, a change to any
module the server reads reran every file here. Its fixtures leave nothing running into the next test."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

LOADED = "import sys, conftest; print(*sorted(m for m in sys.modules if m.split('.')[0] in ('av', 'avlib')))"


def test_the_conftest_loads_no_av_module():
    done = subprocess.run([sys.executable, "-B", "-c", LOADED], cwd=Path(__file__).parent, capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stdout.split()) == (0, []), done.stderr


def _handlers() -> set:
    """Every handler thread alive in the process: an earlier test's that outlived its listeners too."""
    import threading

    return {t for t in threading.enumerate() if t.name.endswith("(process_request_thread)") and t.is_alive()}


def _conftest():
    """This directory's conftest, loaded by path under a name of its own.

    The repo's root conftest.py has the same module name and wins `import conftest` whenever a
    full collection loads both, so importing by name handed these tests the root module in a
    --strict run while they passed alone.
    """
    import importlib.util

    path = Path(__file__).parent / "conftest.py"
    spec = importlib.util.spec_from_file_location("av_conftest_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_each_run_gets_three_consecutive_ports_from_the_os():
    conftest = _conftest()

    with pytest.MonkeyPatch.context() as patch:
        with conftest._hold_ports(patch) as held:
            ports = [kept.getsockname()[1] for kept in held]
            assert os.environ["AV_PORT"] == str(ports[0])
    assert ports == list(range(ports[0], ports[0] + 3))


def test_two_servers_run_at_once_each_on_the_ports_the_os_gave():
    """Two servers in one process: the second gets another triple, and both listen."""
    import socket

    from avlib import core

    conftest = _conftest()
    with pytest.MonkeyPatch.context() as one, conftest._hold_ports(one) as first:
        ports = [[kept.getsockname()[1] for kept in first]]
        with conftest._listen(first, one) as (start_first, _stop_first):
            start_first()
            with pytest.MonkeyPatch.context() as two, conftest._hold_ports(two) as second:
                ports.append([kept.getsockname()[1] for kept in second])
                with conftest._listen(second, two) as (start_second, _stop_second):
                    start_second()
                    assert set(ports[0]).isdisjoint(ports[1])
                    for port in (*ports[0], *ports[1]):
                        socket.create_connection((core.HOST, port), timeout=5).close()


@pytest.mark.slow
def test_stopping_the_listeners_ends_the_connections_they_answer(listeners, capsys):
    """A connection left open when the listeners stop is ended and its handler joined inside stop(). A
    handler that outlived its test raised later, when the client went (ConnectionResetError), and its
    traceback landed in whichever test held the worker's stderr then (cli_test.py, diff_cli_test.py)."""
    import socket
    import struct

    from avlib import core
    from browser_support import wait_for

    start, stop = listeners
    before = _handlers()  # a long poll an earlier test left can outlive its listeners' stop()
    start()
    client = socket.create_connection((core.HOST, core.api_port()))
    wait_for(lambda: _handlers() - before, "the server to take the connection")
    stop()
    still = _handlers() - before
    # The client resets: a handler still reading would raise now, into whoever holds stderr.
    client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    client.close()
    assert still == set()
    assert capsys.readouterr().err == ""


def test_loading_actions_does_not_load_merge_evidence():
    probe = "import sys, avlib.act.landing; print(*sorted({'impact', 'push_gate', 'managed_merge'} & sys.modules.keys()))"
    done = subprocess.run([sys.executable, "-B", "-c", probe], cwd=Path(__file__).resolve().parents[2] / "av",  # boundary reason: a fresh interpreter's import set is the thing tested
                          capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stdout.split()) == (0, []), done.stderr
