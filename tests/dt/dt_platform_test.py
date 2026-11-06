"""dt's process and checkout boundaries, exercised with real native commands."""
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest
from dtcase import ROOT, load_dt

dt = load_dt()


class ManifestConsistency(unittest.TestCase):
    def test_wsl_harness_check_and_apply_match_bootstrap_parts(self):
        registry = json.loads((ROOT / "components.json").read_text(encoding="utf-8"))
        harness = next(c for c in registry["components"] if c["id"] == "wsl-harness")
        config = (ROOT / "wsl/lib/config.sh").read_text(encoding="utf-8")
        command = re.search(r'python3 "\$REPO/harness/apply\.py" "\$\{args\[@\]\}" \\\n(.*?) \|\| return',
                            config, re.DOTALL)
        self.assertIsNotNone(command, "WSL bootstrap harness invocation not found")
        assert command is not None
        parts = shlex.split(command[1].replace("\\\n", ""))
        self.assertTrue(parts)
        self.assertEqual(len(parts), len(set(parts)), "bootstrap repeats a harness part")
        for action, prefix in (("check", ["python3", "-B", "harness/apply.py", "--check", "--profile", "wsl"]),
                               ("apply", ["python3", "harness/apply.py", "--profile", "wsl"])):
            with self.subTest(action=action):
                self.assertEqual(harness[action][:len(prefix)], prefix)
                self.assertCountEqual(harness[action][len(prefix):], parts)


class CheckoutBoundary(unittest.TestCase):
    def test_ledger_naming_linked_worktree_cannot_authorize_apply(self):
        with tempfile.TemporaryDirectory(prefix="dt checkout ") as temporary:
            root = Path(temporary)
            primary, linked = root / "primary", root / "linked"
            state, manifest = root / "applied.json", root / "manifest.json"
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                   "DT_REPO": str(linked), "DT_STATE": str(state), "DT_MANIFEST": str(manifest)}
            subprocess.run(["git", "init", "-q", str(primary)], check=True, env=env)
            subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", "-C", str(primary),
                            "commit", "-qm", "fixture", "--allow-empty"], check=True, env=env)
            subprocess.run(["git", "-C", str(primary), "worktree", "add", "-q", "--detach", str(linked)],
                           check=True, env=env)
            manifest.write_text('{"components": []}', encoding="utf-8")
            state.write_text(json.dumps({"schema": 1, "repo": str(linked), "components": {}}), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/dt.py"), "up"],
                                    env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("linked worktree", result.stderr)


class GuardPlatformReport(unittest.TestCase):
    def test_native_windows_guard_checks_use_the_generic_platform_reason(self):
        for name in ("cc-safety-net", "harness", "wsl-harness"):
            with self.subTest(name=name), mock.patch.object(dt.sys, "platform", "win32"):
                entry = {"id": name, "platforms": ["mac", "linux"]}
                report = dt.observe_entry(entry, ".", False, lambda: [])
                self.assertEqual(report["skip"], "platform windows is not in ['mac', 'linux']")


class ProcessBoundary(unittest.TestCase):
    @pytest.mark.slow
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

            def wait_after_start(proc, timeout=None):
                nonlocal connection
                # Accept before starting the timeout; EOF later proves the descendant exited.
                if timeout is not None and connection is None:
                    connection, _ = listener.accept()
                    self.addCleanup(connection.close)
                return real_wait(proc, timeout)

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


@unittest.skipUnless(sys.platform == "linux", "requires Linux; Windows gate uses real wsl.exe")
class WslReport(unittest.TestCase):
    @pytest.mark.slow
    def test_linked_command_checks_linux_base_and_reports_missing_runtime_link(self):
        with tempfile.TemporaryDirectory(prefix="dt Linux home ") as temporary:
            home = Path(temporary)
            manifest = home / "dt-fixture.json"
            env = {k: v for k, v in os.environ.items() if not k.startswith("DT_")}
            env.update(HOME=str(home), DT_MANIFEST=str(manifest), GIT_CONFIG_GLOBAL=str(home / ".gitconfig"))
            registry = json.loads((ROOT / "components.json").read_text(encoding="utf-8"))
            names = {"windows-host", "wsl-base", "wsl-harness"}
            manifest.write_text(json.dumps({"components": [c for c in registry["components"] if c["id"] in names]}),
                                encoding="utf-8")
            install = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=test; INCOMPLETE=0; '
                       'source "$REPO/lib/common.sh"; source "$REPO/wsl/lib/shell.sh"; wsl_configure_base')
            subprocess.run(["bash", "-c", install, "dt", str(ROOT)], env=env, check=True, capture_output=True)
            dt_link = home / ".local/bin/dt"
            self.assertTrue(dt_link.is_symlink())
            (home / ".config/git/ignore").unlink()
            result = subprocess.run([str(dt_link), "--json"], env={**env, "PYTHONDONTWRITEBYTECODE": "1"},
                                    cwd=home, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            plan = json.loads(result.stdout)
            self.assertEqual(plan["repo"], str(ROOT))
            components = {c["id"]: c for c in plan["components"]}
            self.assertEqual(components["windows-host"]["state"], "skip")
            self.assertIsNotNone(components["wsl-base"]["current_hash"])
            self.assertIn(f"DRIFT    {home}/.config/git/ignore", components["wsl-base"]["check_output"])
            self.assertEqual(components["wsl-harness"]["state"], "unknown")
            self.assertFalse((home / ".local/state/dotfiles/applied.json").exists())


@unittest.skipUnless(os.name == "nt" and shutil.which("pwsh"), "requires native Windows PowerShell")
class WindowsReport(unittest.TestCase):
    def test_entrypoint_runs_native_manifest_checks_without_writing(self):
        with tempfile.TemporaryDirectory(prefix="dt state & $ ") as temporary:
            state = Path(temporary) / "applied.json"
            env = {k: v for k, v in os.environ.items() if not k.startswith("DT_")}
            env.update(DT_STATE=str(state), DT_CHECK_TIMEOUT="8")
            result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/dt.py"), "--json"],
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
