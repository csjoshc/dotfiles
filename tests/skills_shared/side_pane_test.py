import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills/shared/scripts/side-pane.sh"

# A fake wezterm CLI: logs each subcommand, and get-text prints a prompt then enough lines that a
# reader closing early (grep -q) makes the writer fail, as the real CLI panics on EPIPE.
FAKE_WEZTERM = """#!/bin/bash
echo "$*" >> "$CALLS"
case $3 in
  list-clients) echo '[{"focused_pane_id": 7}]' ;;
  split-pane) echo 42 ;;
  get-text) echo '$ '; for i in $(seq 5000); do echo "line $i" || exit 101; done ;;
esac
"""


class SidePaneWezTermTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "wezterm").write_text(FAKE_WEZTERM)
        (self.root / "wezterm").chmod(0o755)
        self.calls = self.root / "calls"
        self.env = {"PATH": f"{self.root}:/usr/bin:/bin", "SHELL": "/bin/sh", "WEZTERM_PANE": "3",
                    "CALLS": str(self.calls), "HOME": str(self.root)}

    def launch(self, mode):
        start = time.monotonic()
        result = subprocess.run(["bash", str(SCRIPT), mode, "echo hi"], cwd=self.root, env=self.env,
                                capture_output=True, text=True, timeout=10)
        return result, time.monotonic() - start

    def test_focus_returns_before_the_staged_pane_is_typed_into(self):
        # red-first: exempt preservation; only the shared fake changed
        result, _ = self.launch("stage")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text().split()
        self.assertLess(calls.index("activate-pane"), calls.index("get-text"), calls)
        self.assertLess(calls.index("activate-pane"), calls.index("send-text"), calls)

    def test_a_drawn_prompt_ends_the_wait_at_once(self):
        # One poll means the wait ended on the prompt; a clock bound here flaked under load.
        result, _ = self.launch("stage")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls.read_text().split().count("get-text"), 1)

    @pytest.mark.slow
    def test_a_drawn_prompt_returns_before_the_give_up(self):
        _, elapsed = self.launch("stage")
        self.assertLess(elapsed, 3.0)

    def test_a_wezterm_exe_alone_does_not_count_as_a_cli(self):
        # red-first: exempt preservation; pins the WSL fallback in docs/windows/verification-results.md,
        # so adding wezterm.exe to the branch turns this into a failed split.
        (self.root / "wezterm").unlink()
        (self.root / "wezterm.exe").write_text(FAKE_WEZTERM)
        (self.root / "wezterm.exe").chmod(0o755)
        # A WSL shell reports Linux; on a Mac host the clipboard fallback would run the real pbcopy.
        (self.root / "uname").write_text("#!/bin/sh\necho Linux\n")
        (self.root / "uname").chmod(0o755)
        result, _ = self.launch("stage")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("no supported terminal", result.stderr)
        self.assertIn("echo hi", result.stderr)
        self.assertFalse(self.calls.exists())

    def test_close_never_starts_a_mux_server(self):
        self.launch("close")
        self.assertEqual(self.calls.read_text(), "cli --no-auto-start kill-pane --pane-id echo hi\n")


FAKE_TMUX = """#!/bin/bash
echo "$*" >> "$CALLS"
case $1 in
  split-window) echo 42 ;;
  capture-pane) echo '$ ' ;;
esac
"""


class SidePaneTmuxTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "tmux").write_text(FAKE_TMUX)
        (self.root / "tmux").chmod(0o755)
        self.calls = self.root / "calls"
        self.env = {"PATH": f"{self.root}:/usr/bin:/bin", "SHELL": "/bin/sh",
                    "TMUX": "/tmp/fake,1,0", "CALLS": str(self.calls), "HOME": str(self.root)}

    def stage(self, *cmds):
        return subprocess.run(["bash", str(SCRIPT), "stage", *cmds], cwd=self.root, env=self.env,
                              capture_output=True, text=True, timeout=10)

    def test_multiple_commands_stage_as_one_joined_line_in_one_pane(self):
        # The whole point: a sequence shares one pane and one shell, so the cd holds.
        result = self.stage("cd /tmp", "echo hi")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text()
        self.assertEqual(calls.count("split-window"), 1)
        self.assertIn("send-keys -t 42 -l cd /tmp && echo hi", calls)

    def test_a_command_with_operators_stays_one_step(self):
        result = self.stage("echo a || echo b", "echo c")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("send-keys -t 42 -l { echo a || echo b; } && echo c",
                      self.calls.read_text())

    def stage_merge(self, state):
        gh = self.root / "gh"
        gh.write_text(f'#!/bin/bash\necho "$*" >> "$CALLS"\necho {state}\n')
        gh.chmod(0o755)
        self.env["SIDE_PANE_MERGEABLE_WAIT"] = "0"
        return self.stage("gh pr merge 12 --squash --body-file b")

    def test_a_mergeable_pr_is_staged(self):
        result = self.stage_merge("MERGEABLE")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.calls.read_text()
        self.assertIn("pr view 12 --json mergeable", calls)
        self.assertIn("send-keys -t 42 -l gh pr merge 12", calls)

    def test_a_conflicting_pr_is_never_staged(self):
        result = self.stage_merge("CONFLICTING")
        self.assertEqual(result.returncode, 3)
        self.assertIn("merge conflicts", result.stderr)
        self.assertNotIn("split-window", self.calls.read_text())

    def test_an_unproven_pr_is_never_staged(self):
        result = self.stage_merge("UNKNOWN")
        self.assertEqual(result.returncode, 3)
        self.assertIn("could not prove", result.stderr)
        self.assertNotIn("split-window", self.calls.read_text())

    def test_close_still_takes_one_pane_id(self):
        result = subprocess.run(["bash", str(SCRIPT), "close", "%1", "%2"], cwd=self.root,
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
