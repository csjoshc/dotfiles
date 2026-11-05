"""dt.run: the child's whole process group is the unit, and a straggler never holds dt hostage."""
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import pytest
from dtcase import ROOT, load_dt


class RunTests(unittest.TestCase):
    """dt.run: the child's whole process group is the unit, and a straggler never holds dt hostage."""

    def test_native_platform_runner_needs_no_site_packages(self):
        result = subprocess.run(
            [sys.executable, "-S", "-B", str(ROOT / "tests/dt/dt_platform_test.py"), "GuardPlatformReport", "-v"],
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test_native_windows_guard_checks_explain_the_wsl_boundary", result.stderr)

    def test_detached_descendant_holding_stdout_does_not_block_run(self):
        dt = load_dt()
        code = ("import subprocess, sys; "
                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], start_new_session=True)")
        start = time.monotonic()
        result = dt.run([sys.executable, "-c", code], ".", None)
        self.assertTrue(result["ok"], result)
        self.assertLess(time.monotonic() - start, 4, "run waited for a detached descendant to close the pipe")

    @pytest.mark.slow
    def test_timeout_with_detached_descendant_returns_and_reports_timeout(self):
        dt = load_dt()
        code = ("import subprocess, sys, time; "
                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], start_new_session=True); "
                "time.sleep(30)")
        start = time.monotonic()
        result = dt.run([sys.executable, "-c", code], ".", 1)
        self.assertTrue(result["timed_out"], result)
        self.assertLess(time.monotonic() - start, 5)

    def test_interrupt_kills_the_child_group(self):
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "pid"
            # A background-launched suite inherits SIGINT ignored; restore it so the signal means Ctrl-C.
            driver = ("import signal, sys; signal.signal(signal.SIGINT, signal.default_int_handler); "
                      "sys.path.insert(0, sys.argv[1]); import dt; "
                      "dt.run(['sh', '-c', 'echo $$ > \"$1\"; sleep 30', 'sh', sys.argv[2]], '.', None)")
            proc = subprocess.Popen([sys.executable, "-c", driver, str(ROOT / "tools"), str(pidfile)],
                                    stderr=subprocess.DEVNULL)
            pid = None
            try:
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline and not (pidfile.exists() and pidfile.read_text().strip()):
                    time.sleep(0.05)
                pid = int(pidfile.read_text())
                proc.send_signal(signal.SIGINT)
                proc.wait(timeout=10)
                gone = False
                for _ in range(40):
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        gone = True
                        break
                    time.sleep(0.05)
                self.assertTrue(gone, "the apply outlived an interrupted dt")
            finally:
                proc.kill()
                if pid:
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except OSError:
                        pass
