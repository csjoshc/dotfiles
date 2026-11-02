"""Retained scrollback saves privately before requesting raw-path clipboard delivery."""

import base64
import os
import select
import stat
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import export as wave_export
from runtime import OWNER_KEY
from support_attention import WaveOperationsFixture


@unittest.skipUnless(sys.platform in ("linux", "darwin"), "real owner PTY requires Linux or macOS")
class ExportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="wave export ")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "repo space π"
        self.nested = self.root / "nested"
        self.nested.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(self.root)], check=True)
        self.wave = WaveOperationsFixture(self.nested)
        self.addCleanup(self.wave.close)
        self.home = Path(self.temporary.name) / "private home"
        self.home.mkdir()
        self.wave.client.env["HOME"] = str(self.home)

    def clipboard_output(self):
        return os.read(self.wave.fd, 65536) if select.select([self.wave.fd], [], [], .05)[0] else b""

    def test_nested_repository_export_is_private_ignored_and_copies_only_raw_path(self):
        exclude = self.root / ".git/info/exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text("# personal rules\n*.mine\n")
        state = self.wave.read()
        state["history"] = "first retained line\nUnicode π and spaces\n"
        self.wave.write(state)
        path = wave_export.export_scrollback(self.wave.client)
        self.assertEqual(path.parent, self.root / ".handoff")
        self.assertEqual(path.read_text(), "first retained line\nUnicode π and spaces\n")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        expected = b"\x1b]52;c;" + base64.b64encode(str(path).encode()) + b"\x07"
        self.assertEqual(self.clipboard_output(), expected)
        self.assertTrue(exclude.read_text().startswith("# personal rules\n*.mine\n"))
        self.assertEqual(exclude.read_text().count(".handoff/"), 1)
        ignored = subprocess.run(["git", "-C", str(self.root), "check-ignore", "-q", str(path)])
        self.assertEqual(ignored.returncode, 0)
        self.assertEqual(self.wave.read()["exports"], [[
            "-b", "block:" + self.wave.identity.block, "termscrollback",
        ]])

    def test_repeated_exports_are_distinct_and_keep_one_local_ignore_rule(self):
        first = wave_export.export_scrollback(self.wave.client)
        second = wave_export.export_scrollback(self.wave.client)
        self.assertNotEqual(first, second)
        self.assertTrue(first.exists() and second.exists())
        self.assertEqual((self.root / ".git/info/exclude").read_text().count(".handoff/"), 1)

    def test_non_repository_uses_home_without_translating_linux_path(self):
        plain = Path(self.temporary.name) / "plain cwd"
        plain.mkdir()
        other = WaveOperationsFixture(plain)
        self.addCleanup(other.close)
        other.client.env["HOME"] = str(self.home)
        path = wave_export.export_scrollback(other.client)
        self.assertEqual(path.parent, self.home / ".handoff")
        self.assertTrue(path.is_absolute())
        expected = b"\x1b]52;c;" + base64.b64encode(str(path).encode()) + b"\x07"
        self.assertEqual(os.read(other.fd, 65536), expected)

    def test_failed_scrollback_read_or_save_never_updates_clipboard(self):
        state = self.wave.read()
        state["scrollback_exit"] = 1
        self.wave.write(state)
        with self.assertRaises(subprocess.CalledProcessError):
            wave_export.export_scrollback(self.wave.client)
        self.assertFalse((self.root / ".handoff").exists())
        self.assertEqual(self.clipboard_output(), b"")
        state = self.wave.read()
        state["scrollback_exit"] = 0
        self.wave.write(state)
        (self.root / ".handoff").write_text("do not overwrite")
        with self.assertRaises(OSError):
            wave_export.export_scrollback(self.wave.client)
        self.assertEqual((self.root / ".handoff").read_text(), "do not overwrite")
        self.assertEqual(self.clipboard_output(), b"")
        (self.root / ".handoff").unlink()
        (self.root / ".handoff").mkdir()
        fd, incomplete = tempfile.mkstemp(dir=self.root / ".handoff")
        os.close(fd)
        # A read-only descriptor fails every write on any OS (macOS has no /dev/full).
        full = os.open(incomplete, os.O_RDONLY)
        # contract: Python tempfile.mkstemp returns an owned descriptor and absolute file path.
        with patch("tempfile.mkstemp", return_value=(full, incomplete)), self.assertRaises(OSError):
            wave_export.export_scrollback(self.wave.client)
        self.assertFalse(Path(incomplete).exists(), "failed write must remove its partial export")
        self.assertEqual(self.clipboard_output(), b"")

    def test_replaced_owner_during_read_and_symlinked_destination_are_rejected(self):
        state = self.wave.read()
        state["meta_after_scrollback"] = {OWNER_KEY: asdict(replace(self.wave.identity, start="1"))}
        self.wave.write(state)
        with self.assertRaises(ValueError):
            wave_export.export_scrollback(self.wave.client)
        self.assertFalse((self.root / ".handoff").exists(), "stale capture must not be saved")
        self.assertEqual(self.clipboard_output(), b"")
        state = self.wave.read()
        state["meta"][OWNER_KEY] = asdict(self.wave.identity)
        state.pop("meta_after_scrollback")
        self.wave.write(state)
        (self.root / ".handoff").symlink_to(self.home, target_is_directory=True)
        with self.assertRaises(ValueError):
            wave_export.export_scrollback(self.wave.client)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(self.clipboard_output(), b"")


if __name__ == "__main__":
    unittest.main()
