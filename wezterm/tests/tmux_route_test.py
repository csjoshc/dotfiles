"""wezterm-notify inside tmux publishes to the tmux pane and never touches a WezTerm pane."""
import subprocess
import tempfile
import unittest
from pathlib import Path

NOTIFY = Path(__file__).resolve().parents[1] / "notify.sh"

FAKE = """#!/bin/bash
echo "$(basename "$0") $*" >> "$CALLS"
"""


class TmuxRouteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("tmux", "wezterm"):
            (self.root / name).write_text(FAKE)
            (self.root / name).chmod(0o755)
        self.calls = self.root / "calls"
        # WEZTERM_PANE leaks into tmux from the terminal that started the server; it names a
        # WezTerm pane, not this tmux pane, so following it would tint the wrong pane.
        self.env = {"PATH": f"{self.root}:/usr/bin:/bin", "HOME": str(self.root), "CALLS": str(self.calls),
                    "TMUX": "/tmp/tmux-test/default,1,0", "TMUX_PANE": "%3", "WEZTERM_PANE": "5"}

    def notify(self, verb):
        return subprocess.run(["bash", str(NOTIFY), verb], env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=10)

    def test_a_status_lands_on_the_tmux_pane(self):
        result = self.notify("done")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text().splitlines()
        self.assertIn("tmux set-option -p -t %3 @bootstrap_agent done", calls)
        self.assertFalse([c for c in calls if c.startswith("wezterm ")], calls)

    def test_clear_unsets_the_tmux_status(self):
        result = self.notify("clear")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("tmux set-option -pu -t %3 @bootstrap_agent", self.calls.read_text().splitlines())


if __name__ == "__main__":
    unittest.main()
