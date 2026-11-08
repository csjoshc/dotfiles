"""Shared frontend contracts against private Linux tmux servers and real PTYs."""
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class TmuxFrontendTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="wezterm tmux ")
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.socket = str(self.root / "socket")
        self.env = dict(os.environ, HOME=str(self.root), TERM="xterm-256color", TMUX="",
                        WT_SESSION="", BOOTSTRAP_TMUX_FRONTEND="wezterm")
        self.tmux("-f", str(ROOT / "wezterm/tmux/tmux.conf"), "new-session", "-d",
                  "-s", "test", "-x", "160", "-y", "50", "sleep 120")
        self.addCleanup(lambda: self.tmux("kill-server", check=False))
        self.pane = self.tmux("display-message", "-p", "#{pane_id}").stdout.strip()

    def tmux(self, *args, check=True):
        return subprocess.run(["tmux", "-S", self.socket, *args], env=self.env,
                              capture_output=True, text=True, check=check, timeout=10)

    def test_shared_config_preserves_meta_without_an_overlay_unbind_list(self):
        self.tmux("source-file", str(ROOT / "wsl/tmux.conf"))
        keys = self.tmux("list-keys", "-T", "root").stdout
        self.assertNotIn("M-e", keys)
        self.assertNotIn("M-w", keys)

    def test_windows_terminal_environment_does_not_enable_legacy_root_alt_macros(self):
        # A remote/detached tmux client must not inherit Windows Terminal's old root keys.
        self.tmux("set-environment", "-gu", "BOOTSTRAP_TMUX_FRONTEND")
        self.tmux("set-environment", "-g", "WT_SESSION", "test")
        self.tmux("source-file", str(ROOT / "wsl/tmux.conf"))
        keys = self.tmux("list-keys", "-T", "root").stdout
        for key in ("M-w", "M-W", "M-e", "M-E", "M-G", "M-S", "M-A", "M-j", "M-J"):
            self.assertNotIn(key, keys)
        self.assertIn("run-shell", self.tmux("list-keys", "-T", "prefix", "e").stdout)

    def test_shared_menu_dispatches_prefix_bindings(self):
        menu = self.tmux("list-keys", "-T", "prefix", "P").stdout
        self.assertNotIn("User", menu)
        self.assertNotIn(" M-", menu)
        clone = self.tmux("list-keys", "-T", "prefix", "e").stdout
        self.assertIn("User43", clone)

    def test_automatic_window_names_normalize_claude_without_overwriting_manual_names(self):
        self.tmux("set-option", "-p", "@bootstrap_agent_name", "claude")
        self.tmux("set-window-option", "automatic-rename", "on")
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            name = self.tmux("display-message", "-p", "#{window_name}").stdout.strip()
            if name == "claude":
                break
            time.sleep(.05)
        self.assertEqual(name, "claude")
        self.tmux("rename-window", "my task")
        self.tmux("set-option", "-p", "@bootstrap_agent_name", "codex")
        self.assertEqual(self.tmux("display-message", "-p", "#{window_name}").stdout.strip(), "my task")

    def test_wsl_hook_projects_tint_and_clear_to_the_tmux_pane(self):
        identity = self.tmux("display-message", "-p", "#{socket_path},#{pid},0").stdout.strip()
        env = dict(self.env, TMUX=identity, TMUX_PANE=self.pane, WEZTERM_PANE="98765")
        for state in ("waiting", "clear"):
            result = subprocess.run(["bash", str(ROOT / "wsl/notify.sh"), state], env=env,
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            if state == "waiting":
                self.assertIn("bg=#4a3524", self.tmux("show-options", "-pv", "window-style").stdout)
            else:
                self.assertEqual(self.tmux("show-options", "-pv", "window-style").stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
