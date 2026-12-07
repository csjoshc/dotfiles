"""`dt guard`, `dt pack`, `dt repo`, `dt vault` and `dt hooks`: each runs one utils/lib/admin.sh action from the primary checkout.

The fixture repo (dtcase.DtCase) gets a fake admin.sh and fake bootstrap scripts that log their argv, so
these tests pin the routing; tests/bootstrap runs the real admin.sh against a throwaway home.
"""
from unittest import mock

import pytest
from dtcase import DtCase, load_dt


class AdminTests(DtCase):
    def setUp(self):
        super().setUp()
        self.log = self.base / "calls.log"
        self.write("utils/lib/admin.sh", f'printf \'admin.sh|%s\\n\' "$*" >> "{self.log}"\nexit "${{ADMIN_EXIT:-0}}"\n',
                   mode=0o755)
        for name in ("bootstrap.sh", "bootstrap-wsl.sh"):
            self.write(name, f'printf \'{name}|%s\\n\' "$*" >> "{self.log}"\n', mode=0o755)
        self.folder = self.base / "a folder"
        self.folder.mkdir()

    def run_dt(self, *args, platform="darwin", **env):
        with mock.patch.object(load_dt().host_platform, "current_host",
                               return_value=load_dt().host_platform.classify_host(
                                   platform, "microsoft" if platform == "linux" else "")):
            return self.dt(*args, **env)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    @pytest.mark.slow
    def test_each_verb_runs_its_admin_action_with_absolute_paths(self):
        cases = [
            (["pack", "remove", "acme"], "pack-remove acme"),
            (["repo", "add", "a folder"], f"repo-add {self.folder}"),
            (["repo", "remove", "a folder"], f"repo-remove {self.folder}"),
            (["vault", "add", "a folder"], f"vault-add {self.folder}"),
            (["vault", "add", "a folder", "--update"], f"vault-add {self.folder} update"),
            (["vault", "capture", "a folder"], f"vault-capture {self.folder}"),
            (["vault", "remove", "a folder", "--dry-run"], f"--dry-run vault-remove {self.folder}"),
            (["hooks"], "hooks"),
        ]
        for args, call in cases:
            with self.subTest(args=args):
                self.log.unlink(missing_ok=True)
                result = self.run_dt(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.calls(), [f"admin.sh|{call}"])

    @pytest.mark.slow
    def test_pack_add_registers_then_runs_setup_with_its_options(self):
        result = self.run_dt("pack", "add", str(self.folder), "--order", "07", "--no-sync", "--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [f"admin.sh|--dry-run pack-add {self.folder} 07", "bootstrap.sh|--dry-run --no-sync"])

    @pytest.mark.slow
    def test_pack_add_on_linux_takes_linux_setup_options(self):
        result = self.run_dt("pack", "add", str(self.folder), "--no-packages", platform="linux")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.calls(), [f"admin.sh|pack-add {self.folder}", "bootstrap-wsl.sh|--no-packages"])

    def test_guard_update_runs_its_admin_action(self):
        for args, call in ((["guard", "update"], "guard-update"),
                           (["guard", "update", "--dry-run"], "--dry-run guard-update")):
            with self.subTest(args=args):
                self.log.unlink(missing_ok=True)
                result = self.run_dt(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.calls(), [f"admin.sh|{call}"])

    def test_guard_update_on_native_windows_says_where_it_runs(self):
        result = self.run_dt("guard", "update", platform="win32")
        self.assertEqual(result.returncode, 2)
        self.assertIn("run in WSL", result.stderr)
        self.assertEqual(self.calls(), [])

    def test_a_failed_admin_action_returns_its_code_and_runs_no_setup(self):
        result = self.run_dt("pack", "add", str(self.folder), ADMIN_EXIT="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.calls(), [f"admin.sh|pack-add {self.folder}"])

    @pytest.mark.slow
    def test_bad_arguments_exit_2_and_run_nothing(self):
        for platform, args in (("darwin", ["pack"]), ("darwin", ["pack", "add"]),
                               ("darwin", ["vault", "capture", "x", "--update"]), ("darwin", ["hooks", "extra"]),
                               ("linux", ["pack", "add", "x", "--wezterm"]), ("linux", ["repo", "add", "x"])):
            with self.subTest(platform=platform, args=args):
                self.assertEqual(self.run_dt(*args, platform=platform).returncode, 2)
        self.assertEqual(self.calls(), [])

    @pytest.mark.slow
    def test_a_word_that_is_not_a_leading_command_is_an_error_not_the_drift_report(self):
        for args in (["vaults", "add", "x"], ["hook"], ["--json", "up"]):
            with self.subTest(args=args):
                result = self.run_dt(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn(f"unexpected '{args[-1] if args[0] == '--json' else args[0]}'", result.stderr)
                self.assertEqual(result.stdout, "")
        self.assertEqual(self.calls(), [])

    @pytest.mark.slow
    def test_a_linked_worktree_may_only_dry_run(self):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "fakes")  # a linked worktree checks out only what is committed
        wt = self.base / "wt"
        self.git("worktree", "add", "-q", "-b", "wt", str(wt))
        refused = self.run_dt("hooks", DT_REPO=str(wt))
        self.assertEqual(refused.returncode, 1)
        self.assertIn("linked worktree", refused.stderr)
        self.assertEqual(self.calls(), [])
        self.assertEqual(self.run_dt("hooks", "--dry-run", DT_REPO=str(wt)).returncode, 0)
        self.assertEqual(self.calls(), ["admin.sh|--dry-run hooks"])

    @pytest.mark.slow
    def test_native_windows_names_the_bootstrap_ps1_switch(self):
        result = self.run_dt("vault", "add", str(self.folder), platform="win32")
        self.assertEqual(result.returncode, 2)
        self.assertIn("bootstrap.ps1", result.stderr)
        self.assertEqual(self.calls(), [])
