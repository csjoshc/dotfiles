"""Agent status projects only onto a verified native Wave block."""

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import attention
import runtime
from support_attention import WaveOperationsFixture


@unittest.skipUnless(sys.platform in ("linux", "darwin"), "real owner PTY requires Linux or macOS")
class AttentionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="wave attention ")
        self.addCleanup(self.temporary.cleanup)
        self.wave = WaveOperationsFixture(self.temporary.name)
        self.addCleanup(self.wave.close)

    def test_waiting_projects_targeted_amber_badge_without_desktop_toast(self):
        attention.notify(self.wave.client, "waiting")
        self.assertEqual(self.wave.read()["badges"], [[
            "-b", "block:" + self.wave.identity.block, "badge", "circle-question",
            "--color", "#f9e2af", "--priority", "30",
        ]])

    def test_error_done_and_reset_states_follow_existing_attention_priority(self):
        for state in ("error", "done", "ready", "processing", "idle", "clear"):
            attention.notify(self.wave.client, state)
        prefix = ["-b", "block:" + self.wave.identity.block, "badge"]
        self.assertEqual(self.wave.read()["badges"], [
            [*prefix, "triangle-exclamation", "--color", "#f38ba8", "--priority", "20"],
            [*prefix, "circle-check", "--color", "#a6e3a1", "--priority", "10"],
            [*prefix, "circle-check", "--color", "#a6e3a1", "--priority", "10"],
            [*prefix, "--clear"], [*prefix, "--clear"], [*prefix, "--clear"],
        ])

    def test_invalid_state_and_stale_owner_never_publish(self):
        with self.assertRaises(ValueError):
            attention.notify(self.wave.client, "attention")
        self.wave.client.env["BOOTSTRAP_WAVE_TARGET"] = replace(self.wave.identity, start="1").encode()
        with self.assertRaises(ValueError):
            attention.notify(self.wave.client, "waiting")
        self.assertNotIn("badges", self.wave.read())

    def test_explicit_target_validates_current_owner_and_refuses_changed_registration(self):
        self.wave.client.env["BOOTSTRAP_WAVE_TARGET"] = "stale-hook-token"
        attention.notify(self.wave.client, "done", self.wave.identity.block)
        state = self.wave.read()
        state["meta"][runtime.OWNER_KEY]["start"] = "1"
        self.wave.write(state)
        with self.assertRaises(ValueError):
            attention.notify(self.wave.client, "waiting", self.wave.identity.block)
        self.assertEqual(len(self.wave.read()["badges"]), 1)


if __name__ == "__main__":
    unittest.main()
