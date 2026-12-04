"""`dt setup`: run this platform's bootstrap from the primary checkout, passing only the options it takes.

The fixture repo (dtcase.DtCase) gets fake bootstrap scripts that log their argv, cwd and DT_PARENT,
so nothing here sets up a machine.
"""
import os
import subprocess
import sys
from unittest import mock

import pytest
from dtcase import DT, THIS_PLATFORM, DtCase, load_dt


class SetupTests(DtCase):
    def setUp(self):
        super().setUp()
        self.log = self.base / "bootstrap.log"
        for name in ("bootstrap.sh", "bootstrap-wsl.sh", "bootstrap-linux.sh"):
            self.write(name, f'printf \'%s|%s|%s|%s\\n\' "{name}" "$*" "$PWD" "${{DT_PARENT-unset}}" >> "{self.log}"\n'
                             'echo "hello from bootstrap"\nexit "${FAKE_EXIT:-0}"\n', mode=0o755)

    def setup(self, platform, *args, kernel=None, **env):
        with mock.patch.object(load_dt().host_platform, "current_host",
                               return_value=load_dt().host_platform.classify_host(
                                   platform, kernel if kernel is not None else
                                   "microsoft" if platform == "linux" else "")):
            return self.dt("setup", *args, **env)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def test_mac_runs_bootstrap_sh_with_its_options_and_returns_its_exit_code(self):
        options = ["--dry-run", "--wezterm", "--rex", "--orca", "--local-llm", "--no-sync"]
        result = self.setup("darwin", *options, FAKE_EXIT="3")
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(self.calls(), [f"bootstrap.sh|{' '.join(options)}|{self.repo}|unset"])

    def test_linux_runs_bootstrap_wsl_sh_with_its_options(self):
        result = self.setup("linux", "--no-packages", "--agent-hooks", "--local-llm")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [f"bootstrap-wsl.sh|--no-packages --agent-hooks --local-llm|{self.repo}|unset"])

    def test_native_linux_runs_its_bootstrap_with_its_options(self):
        result = self.setup("linux", "--no-packages", "--no-sync", "--dry-run", kernel="6.18.0-raspi")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [f"bootstrap-linux.sh|--dry-run --no-packages --no-sync|{self.repo}|unset"])

    def test_an_option_this_platform_does_not_take_exits_2_and_runs_nothing(self):
        for platform, args in (("darwin", ["--no-packages"]), ("darwin", ["--agent-hooks"]),
                               ("linux", ["--wezterm"]), ("linux", ["--rex"]), ("linux", ["--orca"]),
                               ("darwin", ["--git-hooks"]), ("darwin", ["--add-pack", "x"]), ("darwin", ["extra"])):
            with self.subTest(platform=platform, args=args):
                result = self.setup(platform, *args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("usage: dt setup", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_native_windows_names_bootstrap_ps1_and_runs_nothing(self):
        result = self.setup("win32")
        self.assertEqual(result.returncode, 2)
        self.assertIn("bootstrap.ps1", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_linked_worktree_is_refused(self):
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "wt", str(wt))
        result = self.setup("darwin", DT_REPO=str(wt))
        self.assertEqual(result.returncode, 1)
        self.assertIn("linked worktree", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_bootstrap_records_even_when_dt_setup_runs_under_dt(self):
        self.setup("darwin", DT_PARENT="1")
        self.assertEqual(self.calls(), [f"bootstrap.sh||{self.repo}|unset"])

    @pytest.mark.skipif(THIS_PLATFORM not in ("mac", "wsl", "linux"), reason="needs a bash bootstrap")
    def test_bootstrap_output_reaches_the_terminal(self):
        # boundary reason: verify the executable forwards bootstrap stdout
        result = subprocess.run([sys.executable, "-B", str(DT), "setup"], cwd=str(self.base), text=True,
                                capture_output=True, timeout=30, env={**self.env, "PATH": os.environ["PATH"]})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("hello from bootstrap", result.stdout)
