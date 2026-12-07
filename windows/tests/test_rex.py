"""The Rex client keymap contract; no real client or config written outside the temp root."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class RexKeymapTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bootstrap rex & ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.appdata = self.root / "roaming"
        self.env = dict(os.environ, REX_REPO=str(ROOT), APPDATA=str(self.appdata),
                        LOCALAPPDATA=str(self.root / "local"), USERPROFILE=str(self.root / "home"),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.root / "home/.gitconfig"))
        (self.root / "home").mkdir()
        self.config = self.appdata / "rex/init.lua"
        self.rex = self.root / "local/Superlogical/Rex/rex.exe"

    def run_ps(self, body):
        code = ("$ErrorActionPreference='Stop'; . (Join-Path $env:REX_REPO 'windows/lib/host.ps1'); "
                ". (Join-Path $env:REX_REPO 'windows/lib/rex.ps1'); " + body)
        return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", code],
                              env=self.env, capture_output=True, text=True)

    def install_client(self):
        self.rex.parent.mkdir(parents=True)
        self.rex.write_text("")

    def test_absent_client_writes_nothing_and_status_passes(self):
        cmd = "Set-BootstrapRexKeymap -RepoRoot $env:REX_REPO"
        for mode in ("-DryRun", "-Status"):
            with self.subTest(mode=mode):
                result = self.run_ps(cmd + " " + mode)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(self.config.exists())

    def test_installed_client_gets_the_repo_file_once(self):
        self.install_client()
        cmd = "Set-BootstrapRexKeymap -RepoRoot $env:REX_REPO"
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config.read_bytes(), (ROOT / "rex/client-keys.lua").read_bytes())
        self.assertEqual(self.run_ps(cmd + " -Status").returncode, 0)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([p.name for p in self.config.parent.iterdir()], ["init.lua"])

    def test_status_reports_a_different_file(self):
        self.install_client()
        self.config.parent.mkdir(parents=True)
        self.config.write_text('rex.bind("alt+left", "client.tab.previous")\n')
        result = self.run_ps("Set-BootstrapRexKeymap -RepoRoot $env:REX_REPO -Status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Rex client keymap differs", result.stderr)
        self.assertEqual(self.config.read_text(), 'rex.bind("alt+left", "client.tab.previous")\n')

    def test_drift_rewrite_keeps_a_backup(self):
        self.install_client()
        self.config.parent.mkdir(parents=True)
        self.config.write_text("old\n")
        result = self.run_ps("Set-BootstrapRexKeymap -RepoRoot $env:REX_REPO")
        self.assertEqual(result.returncode, 0, result.stderr)
        backups = sorted(p.name for p in self.config.parent.iterdir() if ".pre-bootstrap." in p.name)
        self.assertEqual(len(backups), 1)
        self.assertEqual(self.config.read_bytes(), (ROOT / "rex/client-keys.lua").read_bytes())

    def test_dry_run_leaves_a_different_file_alone(self):
        self.install_client()
        self.config.parent.mkdir(parents=True)
        self.config.write_text("old\n")
        result = self.run_ps("Set-BootstrapRexKeymap -RepoRoot $env:REX_REPO -DryRun")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config.read_text(), "old\n")


if __name__ == "__main__":
    unittest.main()
