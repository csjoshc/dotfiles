"""Wave v0.14.5 CLI contracts and real Linux process ownership."""

import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runtime
from support_runtime import WaveFixture

BLOCK = "11111111-1111-4111-8111-111111111111"
TAB = "22222222-2222-4222-8222-222222222222"


class ClientTests(unittest.TestCase):
    def test_command_preserves_arguments_and_bounds_execution(self):
        # contract: Python 3 subprocess.run; upstream v0.14.5 wshcmd-root.go -b persistent flag.
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "{}\n", "")) as run:
            client = runtime.WshClient(env={"WAVETERM_CONN": "wsl://Ubuntu-24.04"})
            self.assertEqual(client.command("-b", "block:" + BLOCK, "getmeta"), "{}\n")
            args, kwargs = run.call_args
            self.assertEqual(args[0], ["wsh", "-b", "block:" + BLOCK, "getmeta"])
            self.assertEqual(kwargs["timeout"], 10)
            self.assertIs(kwargs["check"], True)
            self.assertIs(kwargs["stdin"], subprocess.DEVNULL)
            self.assertNotIn("shell", kwargs)

    def test_identity_refuses_invalid_or_non_wsl_targets(self):
        valid = dict(block=BLOCK, tab=TAB, connection="wsl://Ubuntu-24.04", pid=123, start="42", tty="/dev/pts/1")
        identity = runtime.Identity(**valid)
        self.assertEqual(runtime.Identity.decode(identity.encode()), identity)
        for key, value in (("block", "this"), ("connection", "ssh://host"), ("pid", True), ("tty", "/dev/tty0")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                runtime.Identity(**dict(valid, **{key: value}))
        with self.assertRaises(ValueError):
            runtime.Identity.decode(json.dumps(dict(valid, extra="ignored")))


@unittest.skipUnless(sys.platform in ("linux", "darwin"), "real controlling PTY requires Linux or macOS")
class OwnerTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="wave owner ")
        self.addCleanup(self.temporary.cleanup)
        self.wave = WaveFixture(self.temporary.name)
        self.addCleanup(self.wave.close)

    def test_frozen_owner_and_foreground_use_actual_process(self):
        identity = runtime.load_identity(self.wave.client)
        self.assertEqual(identity, self.wave.identity)
        snapshot = runtime.foreground_snapshot(self.wave.client, identity)
        self.assertEqual(snapshot["pid"], self.wave.pid)
        self.assertEqual(snapshot["directory"], self.temporary.name)
        self.assertEqual(snapshot["argv"][1:], ["-c", "import time; time.sleep(300)"])

    def test_reused_pid_or_replaced_registration_is_rejected(self):
        with self.assertRaises(ValueError):
            runtime.validate_identity(self.wave.client, replace(self.wave.identity, start="1"))
        state = self.wave.read()
        state["meta"][runtime.OWNER_KEY]["start"] = "1"
        self.wave.write(state)
        with self.assertRaises(ValueError):
            runtime.load_identity(self.wave.client)

    def test_upstream_connection_tab_and_view_are_independent_proofs(self):
        for key, value in (("tabid", BLOCK), ("view", "web")):
            state = self.wave.read()
            original = state["blocks"][0][key]
            state["blocks"][0][key] = value
            self.wave.write(state)
            with self.assertRaises(ValueError):
                runtime.load_identity(self.wave.client)
            state["blocks"][0][key] = original
            self.wave.write(state)
        self.wave.client.env["WAVETERM_CONN"] = "wsl://other-distro"
        with self.assertRaises(ValueError):
            runtime.load_identity(self.wave.client)


if __name__ == "__main__":
    unittest.main()
