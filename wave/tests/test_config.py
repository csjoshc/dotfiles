"""Behavior checks for Wave's owned configuration keys."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "config.py"
spec = importlib.util.spec_from_file_location("wave_config", SOURCE)
assert spec and spec.loader
config = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = config
spec.loader.exec_module(config)


class ConfigTests(unittest.TestCase):
    def test_preserves_unrelated_nested_keys_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "配置 with space"
            root.mkdir()
            path = root / "connections.json"
            path.write_text(json.dumps({"other": {"cmd:env": {"KEEP": "yes"}},
                                        "wsl://Ubuntu-24.04": {"cmd:env": {"KEEP": "also"}}}))
            desired = config.desired_config("Ubuntu-24.04", "/mnt/c/trial β with space")
            plans = config.plan(root, desired)
            config.apply(plans)
            actual = json.loads(path.read_text())
            self.assertEqual(actual["other"], {"cmd:env": {"KEEP": "yes"}})
            self.assertEqual(actual["wsl://Ubuntu-24.04"]["cmd:env"]["KEEP"], "also")
            self.assertEqual(actual["wsl://Ubuntu-24.04"]["conn:shellpath"], "/usr/bin/zsh")
            self.assertEqual(actual["wsl://Ubuntu-24.04"]["cmd:initscript.zsh"],
                             "source '/mnt/c/trial β with space/wave/wsl.zsh'")
            self.assertEqual(config.plan(root, desired), [])

    def test_conflicting_owned_values_require_explicit_replacement_and_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "settings.json"
            original = '{"term:fontsize": 17, "unrelated": "preserve"}'
            path.write_text(original)
            changes = config.plan(root, {"settings.json": {"term:fontsize": 13}})
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                config.apply(changes)
            self.assertEqual(path.read_text(), original)
            backups = config.apply(changes, replace_owned=True)
            self.assertEqual(backups[0].read_text(), original)
            self.assertEqual(json.loads(path.read_text()), {"term:fontsize": 13, "unrelated": "preserve"})

    def test_invalid_json_and_shapes_are_preserved_before_any_write(self):
        for invalid in ("[1]", "{broken", '{"value":NaN}', '{"term:fontsize":13,"term:fontsize":14}',
                        '{"wsl://Ubuntu-24.04": []}'):
            with self.subTest(invalid=invalid), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                path = root / "connections.json"
                path.write_text(invalid)
                with self.assertRaises(ValueError):
                    config.plan(root, config.desired_config("Ubuntu-24.04", "/trial"))
                self.assertEqual(path.read_text(), invalid)
                self.assertFalse((root / "settings.json").exists())

    def test_status_and_dry_run_never_create_files(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "new configuration"
            common = ["config.py", "--config-dir", str(missing), "--distro", "Ubuntu-24.04",
                      "--runtime-root", "/mnt/c/runtime with space"]
            for mode, expected in (("--status", 1), ("--dry-run", 0)):
                with patch.object(sys, "argv", common + [mode]), patch("builtins.print"):
                    self.assertEqual(config.main(), expected)
                self.assertFalse(missing.exists())

    def test_failed_replace_reports_failure_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "settings.json"
            path.write_text('{"keep":true}')
            changes = config.plan(root, {"settings.json": {"term:fontsize": 13}})
            # contract: Python os.replace raises OSError when the replacement cannot be written.
            with patch.object(config.os, "replace", side_effect=OSError("disk write failed")):
                with self.assertRaisesRegex(OSError, "disk write failed"):
                    config.apply(changes)
            self.assertEqual(path.read_text(), '{"keep":true}')
            self.assertEqual(len(list(root.iterdir())), 2)

    def test_rejects_concurrent_edits_and_linked_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "settings.json"
            changes = config.plan(root, {"settings.json": {"term:fontsize": 13}})
            path.write_text('{"changed":true}')
            with self.assertRaisesRegex(ValueError, "changed since planning"):
                config.apply(changes)
            # contract: Python pathlib.Path.is_symlink returns a boolean without following the link.
            with patch.object(Path, "is_symlink", return_value=True):
                with self.assertRaisesRegex(ValueError, "linked"):
                    config.plan(root, {"settings.json": {"term:fontsize": 13}})

    def test_links_above_home_are_fine_but_links_below_it_are_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            real = Path(directory).resolve() / "real"
            (real / "home" / ".config").mkdir(parents=True)
            alias = Path(directory).resolve() / "alias"
            alias.symlink_to(real, target_is_directory=True)  # like macOS /var -> /private/var
            home = alias / "home"
            wanted = {"settings.json": {"term:fontsize": 13}}
            with patch.object(Path, "home", return_value=home):
                config.apply(config.plan(home / ".config", wanted))
                self.assertTrue((real / "home" / ".config" / "settings.json").exists())
                (real / "elsewhere").mkdir()
                (home / ".config" / "waveterm").symlink_to(real / "elsewhere", target_is_directory=True)
                with self.assertRaisesRegex(ValueError, "linked"):
                    config.plan(home / ".config" / "waveterm", wanted)

    def test_rejects_invalid_distro_and_runtime_paths(self):
        for distro in ("", "-bad", "Ubuntu\nOther"):
            with self.assertRaises(ValueError):
                config.desired_config(distro, "/trial")
        for path in ("C:\\trial", "relative", "/trial\nother"):
            with self.assertRaises(ValueError):
                config.desired_config("Ubuntu-24.04", path)


if __name__ == "__main__":
    unittest.main()
