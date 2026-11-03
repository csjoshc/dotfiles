"""Contract for the notes-store link check agents run before using the store."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "agents/notes-store-check.sh"


class NotesStoreCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="notes store ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.checkout = self.base / "dotfiles"
        (self.checkout / ".agent-local").mkdir(parents=True)
        self.vault = self.base / "vault" / "dotfiles"
        self.vault.mkdir(parents=True)
        self.link = self.checkout / ".agent-local/notes"
        self.env = {k: v for k, v in os.environ.items() if k != "WSL_DISTRO_NAME"}

    def run_check(self, *args, cwd=None, **extra):
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=str(cwd or self.checkout),
                              env={**self.env, **extra}, text=True, capture_output=True)

    def test_missing_link_exits_one_and_names_the_fix(self):
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(str(self.link), result.stderr)
        self.assertIn("ln -s", result.stderr)
        self.assertIn("dotfiles", result.stderr)

    def test_real_directory_is_refused_before_it_becomes_a_second_copy(self):
        self.link.mkdir()
        result = self.run_check()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("real directory", result.stderr)

    def test_dangling_and_non_directory_links_are_reported(self):
        self.link.symlink_to(self.base / "gone")
        result = self.run_check()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.link.unlink()
        note = self.base / "note.md"
        note.write_text("x")
        self.link.symlink_to(note)
        result = self.run_check()
        self.assertEqual(result.returncode, 3, result.stderr)

    def test_valid_link_prints_the_resolved_vault_folder(self):
        self.link.symlink_to(self.vault)
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), str(self.vault.resolve()))

    def test_quiet_and_explicit_checkout_argument(self):
        self.link.symlink_to(self.vault)
        result = self.run_check("-q", str(self.checkout), cwd=self.base)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_wsl_refuses_a_target_on_the_linux_filesystem(self):
        self.link.symlink_to(self.vault)
        result = self.run_check(WSL_DISTRO_NAME="Ubuntu-24.04")
        self.assertEqual(result.returncode, 4, result.stderr)
        self.assertIn("/mnt/c", result.stderr)

    def test_wsl_accepts_a_windows_mount_target(self):
        # /mnt/c is the Windows drive as WSL arranges it; elsewhere the case skips.
        mount = Path("/mnt/c")
        if not mount.is_dir():
            self.skipTest("requires /mnt/c")
        self.link.symlink_to(mount)
        result = self.run_check(WSL_DISTRO_NAME="Ubuntu-24.04")
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
