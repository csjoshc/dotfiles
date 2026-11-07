"""Contract checks for generated terminal shortcut records."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "iterm2" / "lib"))
import iterm_profile as profile  # noqa: E402


class NativeExportTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == 'win32', 'requires native Windows')
    def test_native_windows_export_ignores_an_inherited_wsl_marker(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        import terminal_bindings
        with mock.patch.dict(os.environ, WSL_DISTRO_NAME='Ubuntu-24.04'):
            data = terminal_bindings.wezterm_records()
        rows = {row['id']: row for row in data['wezterm-windows']}
        self.assertEqual(rows['pane.split_right']['chord'], 'Alt+D')

    @unittest.skipUnless(sys.platform == 'linux' and os.environ.get('WSL_DISTRO_NAME') and shutil.which('wezterm.exe'),
                         'requires WSL and native Windows WezTerm')
    def test_wsl_inspects_native_windows_wezterm_with_a_windows_config_path(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        import terminal_bindings
        data = terminal_bindings.wezterm_records(shutil.which('wezterm.exe'))
        rows = {row['id']: row for row in data['wezterm-windows']}
        self.assertEqual(rows['pane.split_right']['chord'], 'Alt+D')
        self.assertEqual(rows['tab.rename']['chord'], 'Alt+Shift+L')

    def test_iterm_export_preserves_native_actions_and_prerequisites(self):
        rows = {row["id"]: row for row in profile.binding_records()}
        self.assertEqual(rows["pane.split_right"]["chord"], "⌘D")
        self.assertEqual(rows["pane.split_right"]["action"]["Action"], profile.SPLIT_VERTICALLY)
        self.assertEqual(rows["pane.close"]["status"], "default-unverified")
        self.assertIn("asks first", rows["pane.close"]["description"])
        self.assertEqual(rows["pane.clone_right"]["requires"], ["iTerm2 Python runtime and bootstrap daemon"])
        self.assertEqual(len(rows), len(profile.BINDINGS) + len(profile.HELP_ONLY) + len(profile.GAPS))


class WezTermExportTests(unittest.TestCase):
    def test_herdr_default_records_name_attention_and_broadcast_differences(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import terminal_bindings
        for records in terminal_bindings.wezterm_records().values():
            rows = {row["id"]: row for row in records}
            self.assertEqual(rows["pane.broadcast"]["status"], "configured")
            self.assertIn("Herdr popup", rows["pane.broadcast"]["description"])
            self.assertIn("Herdr", rows["agent.jump"]["description"])
            self.assertNotIn("waiting, then failed", rows["agent.jump"]["description"])
            self.assertEqual(rows["tab.new"]["status"], "configured")

    def test_platform_exports_use_real_binding_chords_and_ids(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import terminal_bindings
        data = terminal_bindings.wezterm_records()
        mac = {r["id"]: r for r in data["wezterm-mac"]}
        win = {r["id"]: r for r in data["wezterm-windows"]}
        self.assertEqual(mac["pane.split_right"]["chord"], "⌘D")
        self.assertEqual(win["pane.split_right"]["chord"], "Alt+D")
        self.assertEqual(win["pane.previous"]["key"], "phys:LeftBracket")
        self.assertEqual(win["pane.close"]["description"], "Close pane; an agent exits first")
        self.assertEqual(win["editing.word_back"]["status"], "shell-configured")
        self.assertEqual(win["tab.rename"]["chord"], "Alt+Shift+L")
        self.assertEqual(win["tab.new"]["chord"], "Alt+T")
        self.assertEqual(win["clipboard.copy_paste"]["chord"], "Alt+C / Alt+V")
        self.assertEqual(win["font.disable_ctrl_equals"]["status"], "disabled")
        for behavior, mac_chord, win_chord in (("space.previous", "⌘↑", "Alt+↑"), ("space.next", "⌘↓", "Alt+↓")):
            self.assertEqual((mac[behavior]["chord"], mac[behavior]["status"]), (mac_chord, "configured"))
            self.assertEqual((win[behavior]["chord"], win[behavior]["status"]), (win_chord, "configured"))
        self.assertEqual((mac["browser.open"]["chord"], win["browser.open"]["chord"]), ("⇧⌘O", "Alt+Shift+O"))
        # Not R: the NVIDIA overlay owns Alt+Shift+R on Windows (see tab.rename).
        self.assertEqual((mac["review.toggle"]["chord"], win["review.toggle"]["chord"]), ("⇧⌘V", "Alt+Shift+V"))
        self.assertEqual(len(mac), len(data["wezterm-mac"]))
        self.assertEqual(len(win), len(data["wezterm-windows"]))


class MatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / "tools"))
        import terminal_bindings
        cls.matrix = terminal_bindings

    def test_duplicate_ids_collisions_and_missing_targets_fail_closed(self):
        row = {"id": "pane.close", "status": "configured", "chord": "⌘W"}
        with self.assertRaisesRegex(ValueError, "duplicate.*id"):
            self.matrix.validate_records([row, dict(row)])
        with self.assertRaisesRegex(ValueError, "collision"):
            self.matrix.validate_records([row, dict(row, id="tab.close")])
        alias = dict(row, id="font.size", chord="Alt+= / Alt+C", bindings=[{"mods": "ALT", "key": "c"}])
        copy = dict(row, id="clipboard.copy_paste", chord="Alt+C / Alt+V", bindings=[{"mods": "ALT", "key": "c"}])
        with self.assertRaisesRegex(ValueError, "collision"):
            self.matrix.validate_records([alias, copy])
        with self.assertRaisesRegex(ValueError, "missing"):
            self.matrix.validate_targets({"iterm2-mac": [row]}, {})

    def test_matrix_includes_explicit_gaps_and_preserves_close_difference(self):
        data = self.matrix.build_matrix()
        rows = {r["id"]: r for r in data["behaviors"]}
        self.assertEqual(set(rows["pane.close"]["targets"]), set(self.matrix.TARGETS))
        self.assertEqual(rows["pane.pick"]["targets"]["iterm2-mac"]["status"], "unsupported")
        self.assertIn("asks first", rows["pane.close"]["targets"]["iterm2-mac"]["description"])
        self.assertIn("agent exits first", rows["pane.close"]["targets"]["wezterm-windows"]["description"])
        wt = rows["pane.split_right"]["targets"]["windows-terminal"]
        self.assertEqual(wt["chord"], "alt+shift+plus")
        self.assertEqual(wt["status"], "default-reference")
        self.assertEqual(data["sources"]["windows-terminal"]["version"], "v1.24.12741.0")
        self.assertEqual(data["verification"], "Configuration inspection only; no live GUI behavior verified.")
        warp = {behavior: rows[behavior]["targets"]["warp-mac"] for behavior in ("tab.previous", "pane.clone_right")}
        self.assertEqual((warp["tab.previous"]["chord"], warp["tab.previous"]["status"]), ("⌘←", "configured"))
        self.assertEqual(warp["pane.clone_right"]["status"], "unsupported")
        # Only Herdr has spaces; the other targets name the gap instead of reusing Cmd+Up/Down.
        for target in ("iterm2-mac", "warp-mac", "windows-terminal"):
            for behavior in ("space.previous", "space.next"):
                cell = rows[behavior]["targets"][target]
                self.assertEqual((cell["status"], cell["chord"]), ("unsupported", ""), f"{target}/{behavior}")
                self.assertIn("space", cell["description"])
        # terminal-browser is bound under Herdr only; every other target names the gap.
        for target in ("iterm2-mac", "warp-mac", "windows-terminal"):
            cell = rows["browser.open"]["targets"][target]
            self.assertEqual((cell["status"], cell["chord"]), ("unsupported", ""), target)
            self.assertIn("Herdr-first", cell["description"])
        for target in ("iterm2-mac", "warp-mac", "windows-terminal"):
            cell = rows["review.toggle"]["targets"][target]
            self.assertEqual((cell["status"], cell["chord"]), ("unsupported", ""), target)
            self.assertIn("reviewr", cell["description"])

    def test_generated_artifacts_are_current_and_stale_output_is_rejected(self):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "tools/terminal_bindings.py"), "--check"],
                                capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with tempfile.TemporaryDirectory() as directory:
            artifact = Path(directory) / "reference.md"
            artifact.write_text("old", encoding="utf-8")
            self.assertFalse(self.matrix.artifacts_current({artifact: "new"}))
            self.assertTrue(self.matrix.artifacts_current({artifact: "old"}))

    def test_scrollback_path_contract_covers_every_terminal_target(self):
        rows = {row["id"]: row for row in self.matrix.build_matrix()["behaviors"]}
        targets = rows["scrollback.save_handoff"]["targets"]
        for target, chord in (("iterm2-mac", "⇧⌘S"), ("wezterm-mac", "⇧⌘S"),
                              ("wezterm-windows", "Alt+Shift+S")):
            with self.subTest(target=target):
                self.assertEqual(targets[target]["status"], "configured")
                self.assertEqual(targets[target]["chord"], chord)
                self.assertEqual(targets[target]["description"],
                                 "Save scrollback to .handoff/ and copy absolute path")
        self.assertEqual(targets["iterm2-mac"]["action"]["Text"], "bootstrap_save_scrollback()")
        self.assertEqual(targets["iterm2-mac"]["requires"], ["iTerm2 Python runtime and bootstrap daemon"])
        self.assertIn(("AllowClipboardAccess", True), profile.PREFERENCES)
        self.assertEqual(targets["warp-mac"]["status"], "unsupported")
        self.assertIn("no action saves output to a file", targets["warp-mac"]["description"])
        self.assertEqual(targets["windows-terminal"]["status"], "unverified")
        self.assertIn("versioned Windows Terminal reference", targets["windows-terminal"]["description"])

    def test_jsonc_preserves_urls_comments_and_trailing_comma_text_in_strings(self):
        from windows_terminal_bindings import parse_jsonc, refresh
        self.assertEqual(parse_jsonc('{"url":"https://example.test",/* note */"text":",}",}'),
                         {"url": "https://example.test", "text": ",}"})
        with self.assertRaisesRegex(ValueError, "release tag"):
            refresh("../../main")


if __name__ == "__main__":
    unittest.main()
