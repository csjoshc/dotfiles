"""Contract checks for generated terminal shortcut records."""
import json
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
        self.assertEqual(len(mac), len(data["wezterm-mac"]))
        self.assertEqual(len(win), len(data["wezterm-windows"]))


class OrcaExportTests(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(ROOT / "tools"))
        import terminal_bindings
        self.matrix = terminal_bindings
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for relative in ("orca/settings.json", "orca/keybindings.json", "orca/plugin/orca-plugin.json"):
            destination = self.root / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text((ROOT / relative).read_text(encoding="utf-8"), encoding="utf-8")

    def edit(self, relative, change):
        path = self.root / relative
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data), encoding="utf-8")

    def export(self):
        from terminal_bindings_orca import export
        records, source = export(self.root)
        self.matrix.validate_records(records)
        return {row["id"]: row for row in records}, source

    def test_authored_handlers_and_native_defaults_have_distinct_provenance(self):
        rows, source = self.export()
        self.assertEqual(rows["pane.resize_left"]["bindings"], [{"mods": "CMD|CTRL", "key": "LeftArrow"}])
        self.assertEqual(rows["pane.resize_left"]["actions"][0]["command"], "resizeLeft")
        self.assertEqual(rows["pane.resize_left"]["status"], "configured")
        self.assertEqual(rows["pane.close"]["chord"], "⌘W")
        self.assertEqual(rows["pane.close"]["status"], "default-unverified")
        self.assertEqual(rows["pane.close"]["actions"][0]["command"], "terminal.closePane")
        self.assertEqual(rows["pane.to_tab"]["status"], "configured")
        self.assertEqual(rows["tab.select"]["chord"], " / ".join(f"⌘{i}" for i in range(1, 10)))
        self.assertEqual(source["native_overrides"]["workspace.selectByIndex"], ["Ctrl+1"])
        self.assertEqual(source["native_overrides"]["worktree.history.back"], [])
        self.assertEqual([a["command"] for a in rows["font.size"]["actions"]],
                         ["terminalFontIncrease", "terminalFontDecrease", "terminalFontReset"])
        for behavior in ("window.new", "pane.to_window", "pane.swap", "selection.copy_mode",
                         "selection.quick_select"):
            self.assertEqual(rows[behavior]["status"], "unsupported")
        self.assertEqual(source["unbound_commands"]["idleCleanup"]["status"], "unsupported")
        self.assertEqual(source["unbound_commands"]["gracefulClose"]["behavior"], "pane.close")

    def test_native_platform_overrides_disable_and_replace_inherited_chords(self):
        def change(data):
            data["keybindings"]["terminal.splitRight"] = ["Mod+R"]
            data["platforms"]["darwin"]["terminal.splitRight"] = ["Meta+Y"]
            data["platforms"]["darwin"]["terminal.closePane"] = []
        self.edit("orca/keybindings.json", change)
        rows, _ = self.export()
        self.assertEqual((rows["pane.split_right"]["chord"], rows["pane.split_right"]["status"]),
                         ("⌘Y", "configured"))
        self.assertEqual((rows["pane.close"]["chord"], rows["pane.close"]["status"]), ("", "unbound"))

    def test_manifest_binding_changes_flow_to_the_behavior_not_a_copied_catalog(self):
        def change(data):
            bindings = data["contributes"]["keybindings"]
            bindings[0]["key"] = "Mod+Shift+Y"
            bindings[:] = [binding for binding in bindings if binding["command"] != "fanOut"]
        self.edit("orca/plugin/orca-plugin.json", change)
        rows, _ = self.export()
        self.assertEqual(rows["pane.clone_right"]["chord"], "⇧⌘Y")
        self.assertEqual(rows["pane.fan_out"]["status"], "unbound")
        self.assertEqual(rows["pane.fan_out"]["chord"], "")

    def test_invalid_resize_chord_and_unknown_handlers_fail_closed(self):
        for binding, error in (({"command": "resizeLeft", "key": "Mod+Ctrl+ArrowLeft"}, "Mod.*Ctrl"),
                               ({"command": "unknownHandler", "key": "Mod+Y"}, "unknownHandler")):
            with self.subTest(binding=binding):
                self.edit("orca/plugin/orca-plugin.json",
                          lambda data, binding=binding: data["contributes"]["keybindings"].__setitem__(0, binding))
                with self.assertRaisesRegex(ValueError, error):
                    self.export()

    def test_native_plugin_collisions_include_expanded_digit_ranges(self):
        for chord in ("Meta+E", "Mod+9"):
            with self.subTest(chord=chord):
                self.edit("orca/keybindings.json",
                          lambda data, chord=chord: data["platforms"]["darwin"].update({"tab.rename": [chord]}))
                with self.assertRaisesRegex(ValueError, "collision"):
                    self.export()

    def test_settings_are_inspected_and_missing_authored_inputs_fail(self):
        self.edit("orca/settings.json", lambda data: data.update({"terminalFontSize": 17}))
        _, source = self.export()
        self.assertEqual(source["settings"]["terminalFontSize"], 17)
        (self.root / "orca/settings.json").unlink()
        with self.assertRaises(FileNotFoundError):
            self.export()

    def test_matrix_and_markdown_include_orca_without_changing_other_targets(self):
        reference = json.loads((ROOT / "docs/terminal-bindings.json").read_text(encoding="utf-8"))
        gaps = json.loads(self.matrix.GAPS.read_text(encoding="utf-8"))
        wezterm = {
            target: [row["targets"][target] for row in reference["behaviors"] if row["id"] not in gaps[target]]
            for target in ("wezterm-mac", "wezterm-windows")
        }
        with mock.patch.object(self.matrix, "wezterm_records", return_value=wezterm):
            data = self.matrix.build_matrix()
        self.assertIn("orca-mac", data["sources"])
        self.assertIn("orca/plugin/orca-plugin.json", data["definition_sha256"])
        self.assertIn("| Orca (Mac) |", self.matrix.render_markdown(data))
        for old, new in zip(reference["behaviors"], data["behaviors"], strict=True):
            for target in ("iterm2-mac", "wezterm-mac", "warp-mac", "wezterm-windows", "windows-terminal"):
                self.assertEqual(old["targets"][target], new["targets"][target])
            self.assertIn("orca-mac", new["targets"])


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
