"""Launch receipts are distinct from native desktop process acceptance."""

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import launch
from support_runtime import WaveFixture


@unittest.skipUnless(sys.platform in ("linux", "darwin"), "real PTY ownership requires Linux or macOS")
class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="wave launch ü ")
        self.addCleanup(self.temporary.cleanup)
        self.wave = WaveFixture(self.temporary.name)
        self.addCleanup(self.wave.close)

    def test_shell_uses_actual_cwd_and_explicit_source_tab(self):
        self.wave.client.env["WAVETERM_TABID"] = "44444444-4444-4444-8444-444444444444"
        receipt = launch.shell(self.wave.client, self.wave.identity)
        self.assertEqual(receipt["block"], "33333333-3333-4333-8333-333333333333")
        self.assertEqual(receipt["directory"], self.temporary.name)
        self.assertEqual(receipt["tab"], self.wave.identity.tab)
        self.assertIs(receipt["process_verified"], False)
        self.assertEqual(self.wave.read()["calls"][-1], ["term", "--", self.temporary.name])
        self.assertEqual(self.wave.read()["term_tab"], self.wave.identity.tab)

    def test_uncertain_receipt_is_never_retried(self):
        for result in ("", "terminal block created: block:" + self.wave.identity.block):
            state = self.wave.read()
            state["term_response"] = result
            state["calls"] = []
            self.wave.write(state)
            with self.assertRaisesRegex(ValueError, "uncertain.*inspect Wave"):
                launch.shell(self.wave.client, self.wave.identity)
            self.assertEqual(sum(args[0] == "term" for args in self.wave.read()["calls"]), 1)

    def test_failed_rpc_is_not_retried_or_reported_as_success(self):
        state = self.wave.read()
        state["term_exit"] = 1
        self.wave.write(state)
        with self.assertRaisesRegex(ValueError, "uncertain"):
            launch.shell(self.wave.client, self.wave.identity)
        self.assertEqual(sum(args[0] == "term" for args in self.wave.read()["calls"]), 1)

    def test_stale_owner_never_launches(self):
        with self.assertRaises(ValueError):
            launch.shell(self.wave.client, replace(self.wave.identity, start="1"))
        self.assertFalse(any(args[0] == "term" for args in self.wave.read().get("calls", [])))

    def test_unsafe_clone_and_fanout_refuse_before_any_rpc_or_allocation(self):
        for operation in (launch.clone, launch.fan_out):
            with self.assertRaisesRegex(ValueError, "wsh run.*identity"):
                operation(self.wave.client, self.wave.identity)
        self.assertEqual(self.wave.read().get("calls", []), [])


if __name__ == "__main__":
    unittest.main()
