"""The native Windows dt report and the platform boundaries that only Windows exercises."""
import importlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "utils/tools"))
import dt  # noqa: E402


class HostIdentity(unittest.TestCase):
    def test_host_and_runtime_are_separate(self):
        cases = [
            ("darwin", "", "mac", "mac"),
            ("win32", "", "windows-wsl", "windows"),
            ("linux", "6.6.36.3-microsoft-standard-WSL2", "windows-wsl", "wsl"),
            ("linux", "5.15.90.1-Microsoft", "windows-wsl", "wsl"),
            ("linux", "6.8.0-49-generic", "linux", "linux"),
            ("freebsd14", "", "unsupported", "freebsd14"),
        ]
        for runtime, release, host, expected_runtime in cases:
            with self.subTest(runtime=runtime, release=release):
                self.assertEqual(dt.host_platform.classify_host(runtime, release),
                                 {"host": host, "runtime": expected_runtime})

    def test_live_detection_reads_the_linux_kernel(self):
        # red-first: exempt fixes the Windows mock; host detection behavior is unchanged
        with mock.patch.object(dt.host_platform.sys, "platform", "linux"), mock.patch.object(
            dt.host_platform.os, "uname", return_value=SimpleNamespace(release="6.6.0-microsoft-standard-WSL2"), create=True
        ):
            self.assertEqual(dt.host_platform.current_host(), {"host": "windows-wsl", "runtime": "wsl"})

    def test_windows_detection_does_not_require_uname(self):
        with mock.patch.object(dt.host_platform.sys, "platform", "win32"), mock.patch.object(
            dt.host_platform.os, "uname", side_effect=AssertionError("uname unavailable on Windows"), create=True
        ):
            self.assertEqual(dt.host_platform.current_host(), {"host": "windows-wsl", "runtime": "windows"})

    def test_plan_reports_host_without_changing_component_selection(self):
        missing: dict[str, object] = {"status": "missing", "detail": "no ledger on this machine", "repo": None, "components": {}}
        identity = {"host": "windows-wsl", "runtime": "wsl"}
        with mock.patch.object(dt, "repo_root", return_value="/fixture"), mock.patch.object(
            dt, "load_manifest", return_value=[]
        ), mock.patch.object(dt, "read_ledger", return_value=missing), mock.patch.object(
            dt, "observe", return_value={}
        ), mock.patch.object(dt.host_platform, "current_host", return_value=identity):
            result = dt.build_plan(fast=True)
        self.assertEqual(result["host"], identity)
        self.assertEqual(result["components"], [])

class GuardPlatformReport(unittest.TestCase):
    def test_native_windows_guard_checks_use_the_generic_platform_reason(self):
        for name in ("cc-safety-net", "harness", "wsl-harness", "linux-harness"):
            with self.subTest(name=name), mock.patch.object(dt.sys, "platform", "win32"):
                entry = {"id": name, "platforms": ["mac", "linux"]}
                report = dt.observe_entry(entry, ".", False, lambda: [])
                self.assertEqual(report["skip"], "platform windows is not in ['mac', 'linux']")

class RemoteAlias(unittest.TestCase):
    def test_dt_remote_installs_pi_400_even_with_a_ready_tunnel(self):
        with mock.patch.object(sys, "path", [str(ROOT / "utils/tools"), *sys.path]):
            remote = importlib.import_module("dt_remote")
        profile = remote.Profile("pi-400", "pi", 28030)
        tailnet = {"Peer": {"pi": {"DNSName": "pi400.example.ts.net.", "sshHostKeys": ["ssh-ed25519 AAAA"]}}}
        for runtime, include in (
            ("mac", "Include ~/.ssh/dt-remote/ssh_config"),
            ("linux", "Include ~/.ssh/dt-remote/ssh_config"),
            ("windows", "Include dt-remote/ssh_config"),
            ("wsl", "Include ~/.ssh/dt-remote/ssh_config"),
        ):
            with self.subTest(runtime=runtime), tempfile.TemporaryDirectory() as temp:
                home = Path(temp)
                state = home / ".ssh" / "dt-remote"
                state.mkdir(parents=True)
                (state / "ssh_config").write_text("Host pi-av\n", encoding="utf-8")
                config = state.parent / "config"
                user_config = "Host elsewhere\n    User user\n"
                config.write_text(user_config, encoding="utf-8")

                with mock.patch.object(remote.Profile, "read", return_value=profile), mock.patch.object(
                    remote.Path, "home", return_value=home
                ), mock.patch.object(remote.tailscale, "status", return_value=tailnet) as status, mock.patch.object(
                    remote, "reset_windows_acl"
                ), mock.patch.object(
                    remote, "running", return_value=True
                ), mock.patch.object(remote, "ready", return_value=True), mock.patch.object(
                    remote.subprocess, "check_output", return_value="C:/Repo/dt_remote.py\n"
                ), mock.patch.object(remote.subprocess, "call", return_value=0) as delegate:
                    self.assertEqual(remote.main([], runtime), 0)

                self.assertEqual(config.read_text(encoding="utf-8"), include + "\n" + user_config)
                self.assertTrue((state / "ssh_config").read_text(encoding="utf-8").startswith("Host pi-400\n"))
                self.assertEqual((state / "known_hosts").read_text(encoding="utf-8"), "pi400.example.ts.net ssh-ed25519 AAAA\n")
                status.assert_called_once_with()
                if runtime == "wsl":
                    delegate.assert_called_once_with(["python.exe", "-B", "C:/Repo/dt_remote.py"])
                else:
                    delegate.assert_not_called()


class ProcessBoundary(unittest.TestCase):
    def test_timeout_terminates_child_and_descendant(self):
        with tempfile.TemporaryDirectory(prefix="dt tree ") as temporary, socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(10)
            descendant = ("import socket,sys; "
                          "s=socket.create_connection(('127.0.0.1',int(sys.argv[1]))); s.settimeout(30); s.recv(1)")
            # The parent exits well before the descendant's own 30 s recv timeout, so a kill that
            # does nothing leaves the connection open and the assertion below fails.
            parent = ("import subprocess,sys,time;subprocess.Popen([sys.executable,'-c',sys.argv[1],sys.argv[2]]);"
                      "time.sleep(5)")
            real_wait = subprocess.Popen.wait
            connection = None
#
            def wait_after_start(proc, timeout=None):
                nonlocal connection
                # Accept before starting the timeout; EOF later proves the descendant exited.
                if timeout is not None and connection is None:
                    connection, _ = listener.accept()
                    self.addCleanup(connection.close)
                return real_wait(proc, timeout)
#
            with mock.patch.object(subprocess.Popen, "wait", wait_after_start):
                result = dt.run([sys.executable, "-c", parent, descendant, str(listener.getsockname()[1])],
                                temporary, 0.2)
            self.assertIsNotNone(connection, "the descendant did not connect before the timeout")
            self.assertFalse(result["ok"])
            self.assertTrue(result["timed_out"])
            assert connection is not None
            connection.settimeout(5)
            try:
                self.assertEqual(connection.recv(1), b"", "the descendant survived the timeout")
            except ConnectionResetError:
                pass  # Windows taskkill resets the socket instead of sending EOF.


@unittest.skipUnless(os.name == "nt", "requires native Windows")
@unittest.skipIf(os.environ.get("TESTS_FAST") == "1", "native Windows report checks run in the Windows suite")
class WindowsReport(unittest.TestCase):
    def test_entrypoint_runs_native_manifest_checks_without_writing(self):
        with tempfile.TemporaryDirectory(prefix="dt state & $ ") as temporary:
            state = Path(temporary) / "applied.json"
            env = {k: v for k, v in os.environ.items() if not k.startswith("DT_")}
            env.update(DT_STATE=str(state), DT_CHECK_TIMEOUT="8")
            result = subprocess.run([sys.executable, "-B", str(ROOT / "utils/tools/dt.py"), "--json"],
                                    cwd=temporary, env=env, capture_output=True, text=True, timeout=26)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            components = {c["id"]: c for c in json.loads(result.stdout)["components"]}
            self.assertIn(components["windows-host"]["state"], ("ok", "drift"))
            self.assertIn("bootstrap.ps1", components["windows-host"]["hint"])
            self.assertIsNone(components["windows-host"]["apply"])
            self.assertEqual(components["windows-wezterm"]["state"], "unknown")
            self.assertEqual(components["windows-wezterm"]["risk"], "ask")
            self.assertIn("wezterm-gui", components["windows-wezterm"]["check_output"])
            self.assertIn("platform windows is not in", components["cc-safety-net"]["reason"])
            self.assertFalse(state.exists())


if __name__ == "__main__":
    unittest.main()
