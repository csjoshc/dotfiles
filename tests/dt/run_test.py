"""dt.run: the child's whole process group is the unit, and a straggler never holds dt hostage."""
import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

import pytest
from dtcase import ROOT, load_dt


class RunTests(unittest.TestCase):
    """dt.run: the child's whole process group is the unit, and a straggler never holds dt hostage."""

    def test_native_platform_runner_needs_no_site_packages(self):
        # boundary reason: prove the native runner works with Python site packages disabled
        result = subprocess.run(
            [sys.executable, "-S", "-B", str(ROOT / "windows/tests/test_dt_windows_report.py"), "GuardPlatformReport", "-v"],  # link-ok: the platform report test moved with the Windows suite
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("Ran 1 test", result.stderr)

    def test_run_sets_repo_env_to_the_childs_checkout(self):
        # dt_process is the one env a probe inherits: REPO must name the checkout dt is auditing
        # (the run cwd), not whatever the caller's shell exported.
        with tempfile.TemporaryDirectory() as root, unittest.mock.patch.dict(os.environ, {"REPO": "/nonexistent"}):
            result = load_dt().run([sys.executable, "-c", "import os; print(os.environ['REPO'])"],
                                   root, None)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["output"].strip(), root)

    def run_with_detached_child(self, *, timeout=None):
        with tempfile.TemporaryDirectory() as root:
            pidfile = Path(root) / "child.pid"
            code = (
                "import pathlib, subprocess, sys, time; "
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], start_new_session=True); "
                "pathlib.Path(sys.argv[1]).write_text(str(child.pid)); "
                "time.sleep(30) if sys.argv[2] == 'wait' else None"
            )
            try:
                start = time.monotonic()
                result = load_dt().run([sys.executable, "-c", code, str(pidfile), "wait" if timeout else "exit"],
                                       root, timeout)
                return result, time.monotonic() - start
            finally:
                if pidfile.exists():
                    with contextlib.suppress(ProcessLookupError):
                        os.kill(int(pidfile.read_text()), signal.SIGTERM)

    @pytest.mark.timing
    def test_detached_descendant_holding_stdout_does_not_block_run(self):
        result, elapsed = self.run_with_detached_child()
        self.assertTrue(result["ok"], result)
        self.assertLess(elapsed, 4, "run waited for a detached descendant to close the pipe")

    @pytest.mark.slow
    @pytest.mark.timing
    def test_timeout_with_detached_descendant_returns_and_reports_timeout(self):
        result, elapsed = self.run_with_detached_child(timeout=1)
        self.assertTrue(result["timed_out"], result)
        self.assertLess(elapsed, 5)

    @pytest.mark.slow
    def test_interrupt_kills_the_child_group(self):
        self.assert_interrupt_kills("dt.run(['sh', '-c', 'echo $$ > \"$1\"; sleep 30', 'sh', sys.argv[2]], '.', None)",
                                    "the apply outlived an interrupted dt", pids=1)

    @pytest.mark.slow
    def test_interrupt_during_observe_kills_every_running_check(self):
        # Two checks in the pool, each a 30 s child; Ctrl-C must reach both, not just the one dt waits on.
        check = "['sh', '-c', 'echo $$ >> \"$1\"; sleep 30', 'sh', sys.argv[2]]"
        body = ("entry = lambda cid: {'id': cid, 'title': cid, 'platforms': [dt.host_platform.current_host()['runtime']], 'owns': [], "
                f"'installed': None, 'check': {check} + [cid], 'apply': None, "
                "'activate': {'kind': 'none', 'safe': True}, 'risk': 'safe'}; "
                "dt.observe([entry('a'), entry('b')], '.', False)")
        self.assert_interrupt_kills(body, "a check outlived an interrupted dt", pids=2)

    def assert_interrupt_kills(self, body, message, pids):
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "pid"
            # A background-launched suite inherits SIGINT ignored; restore it so the signal means Ctrl-C.
            driver = ("import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler); "
                      f"sys.path.insert(0, sys.argv[1]); import dt; {body}")
            proc = subprocess.Popen([sys.executable, "-c", driver, str(ROOT / "utils" / "tools"), str(pidfile)],
                                    stderr=subprocess.DEVNULL)
            found: list[int] = []
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and len(found) < pids:
                    found = [int(p) for p in pidfile.read_text().split()] if pidfile.exists() else []
                    time.sleep(0.05)
                self.assertEqual(len(found), pids, "the children did not all start")
                proc.send_signal(signal.SIGINT)
                proc.wait(timeout=10)
                alive = set(found)
                for _ in range(40):
                    for pid in list(alive):
                        try:
                            os.kill(pid, 0)
                        except ProcessLookupError:
                            alive.discard(pid)
                    if not alive:
                        break
                    time.sleep(0.05)
                self.assertFalse(alive, message)
            finally:
                proc.kill()
                proc.wait(timeout=10)
                for pid in found:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except OSError:
                        pass
