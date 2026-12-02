"""Contract checks for generated terminal shortcut records."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "iterm2" / "lib"))
import iterm_profile as profile  # noqa: E402

sys.path.insert(0, str(ROOT / "utils" / "tools"))


class NativeExportTests(unittest.TestCase):
#     @unittest.skipUnless(sys.platform == 'win32', 'requires native Windows')
#     def test_native_windows_export_ignores_an_inherited_wsl_marker(self):
#         with mock.patch.dict(os.environ, WSL_DISTRO_NAME='Ubuntu-24.04'):
#             data = matrix.wezterm_records()
#         rows = {row['id']: row for row in data['wezterm-windows']}
#         self.assertEqual(rows['pane.split_right']['chord'], 'Alt+D')

#     @unittest.skipUnless(sys.platform == 'linux' and os.environ.get('WSL_DISTRO_NAME') and shutil.which('wezterm.exe'),
#                          'requires WSL and native Windows WezTerm')
#     def test_wsl_inspects_native_windows_wezterm_with_a_windows_config_path(self):
#         data = matrix.wezterm_records(shutil.which('wezterm.exe'))
#         rows = {row['id']: row for row in data['wezterm-windows']}
#         self.assertEqual(rows['pane.split_right']['chord'], 'Alt+D')
#         self.assertEqual(rows['tab.rename']['chord'], 'Alt+Shift+L')

    def test_iterm_export_preserves_native_actions_and_prerequisites(self):
        rows = {row["id"]: row for row in profile.binding_records()}
        self.assertEqual(rows["pane.split_right"]["chord"], "⌘D")
        self.assertEqual(rows["pane.split_right"]["action"]["Action"], profile.SPLIT_VERTICALLY)
        self.assertEqual(rows["pane.close"]["status"], "default-unverified")
        self.assertIn("asks first", rows["pane.close"]["description"])
        self.assertEqual(rows["pane.clone_right"]["requires"], ["iTerm2 Python runtime and bootstrap daemon"])
        self.assertEqual(len(rows), len(profile.BINDINGS) + len(profile.HELP_ONLY) + len(profile.GAPS))


# @unittest.skipIf(matrix.headless_check(), "native export requires a desktop WezTerm target")
# class WezTermExportTests(unittest.TestCase):
#     def test_herdr_default_records_name_attention_and_broadcast_differences(self):
#         for records in matrix.wezterm_records().values():
#             rows = {row["id"]: row for row in records}
#             self.assertEqual(rows["pane.broadcast"]["status"], "configured")
#             self.assertIn("Herdr popup", rows["pane.broadcast"]["description"])
#             self.assertIn("Herdr", rows["agent.jump"]["description"])
#             self.assertNotIn("waiting, then failed", rows["agent.jump"]["description"])
#             self.assertEqual(rows["tab.new"]["status"], "configured")
#
#     def test_platform_exports_use_real_binding_chords_and_ids(self):
#         data = matrix.wezterm_records()
#         mac = {r["id"]: r for r in data["wezterm-mac"]}
#         win = {r["id"]: r for r in data["wezterm-windows"]}
#         self.assertEqual(mac["pane.split_right"]["chord"], "⌘D")
#         self.assertEqual(win["pane.split_right"]["chord"], "Alt+D")
#         self.assertEqual(win["pane.previous"]["key"], "phys:LeftBracket")
#         self.assertEqual(win["pane.close"]["description"], "Close pane; an agent exits first")
#         self.assertEqual(win["editing.word_back"]["status"], "shell-configured")
#         self.assertEqual(win["tab.rename"]["chord"], "Alt+Shift+L")
#         self.assertEqual(win["tab.new"]["chord"], "Alt+T")
#         self.assertEqual(win["clipboard.copy_paste"]["chord"], "Alt+C / Alt+V")
#         self.assertEqual(win["font.disable_ctrl_equals"]["status"], "disabled")
#         for behavior, mac_chord, win_chord in (("agent.previous", "⌘↑", "Alt+↑"), ("agent.jump", "⌘↓", "Alt+↓"),
#                                                ("space.previous", "⇧⌘↑", "Alt+Shift+↑"), ("space.next", "⇧⌘↓", "Alt+Shift+↓")):
#             self.assertEqual((mac[behavior]["chord"], mac[behavior]["status"]), (mac_chord, "configured"))
#             self.assertEqual((win[behavior]["chord"], win[behavior]["status"]), (win_chord, "configured"))
#         # Not R: the NVIDIA overlay owns Alt+Shift+R on Windows (see tab.rename).
#         self.assertEqual((mac["review.toggle"]["chord"], win["review.toggle"]["chord"]), ("⇧⌘V", "Alt+Shift+V"))
#         self.assertEqual(len(mac), len(data["wezterm-mac"]))
#         self.assertEqual(len(win), len(data["wezterm-windows"]))


# class MatrixTests(unittest.TestCase):
#     @staticmethod
#     def data() -> dict[str, Any]:
#         return matrix.checked_reference() if matrix.headless_check() else matrix.build_matrix()
#
#     def test_headless_check_is_specific_to_native_linux(self) -> None:
#         with mock.patch.dict(os.environ, {"WEZTERM_TEST_BIN": ""}):
#             for runtime in ("linux", "wsl", "windows", "mac"):
#                 with self.subTest(runtime=runtime), mock.patch.object(matrix, "current_host", return_value={"runtime": runtime}):
#                     self.assertEqual(matrix.headless_check(), runtime == "linux")
#                     self.assertFalse(matrix.headless_check("/path/to/wezterm"))
#
#     def test_headless_reference_rejects_stale_binding_definitions(self) -> None:
#         with mock.patch.object(matrix, "definition_fingerprints", return_value={}):
#             with self.assertRaisesRegex(ValueError, "Stale terminal binding definitions"):
#                 matrix.checked_reference()
#
#     def test_duplicate_ids_collisions_and_missing_targets_fail_closed(self):
#         row = {"id": "pane.close", "status": "configured", "chord": "⌘W"}
#         with self.assertRaisesRegex(ValueError, "duplicate.*id"):
#             matrix.validate_records([row, dict(row)])
#         with self.assertRaisesRegex(ValueError, "collision"):
#             matrix.validate_records([row, dict(row, id="tab.close")])
#         alias = dict(row, id="font.size", chord="Alt+= / Alt+C", bindings=[{"mods": "ALT", "key": "c"}])
#         copy = dict(row, id="clipboard.copy_paste", chord="Alt+C / Alt+V", bindings=[{"mods": "ALT", "key": "c"}])
#         with self.assertRaisesRegex(ValueError, "collision"):
#             matrix.validate_records([alias, copy])
#         with self.assertRaisesRegex(ValueError, "missing"):
#             matrix.validate_targets({"iterm2-mac": [row]}, {})
#         # Windows Terminal was retired as a target; neither records nor gaps may bring it back.
#         targets = {target: [row] for target in matrix.TARGETS}
#         gaps: dict[str, dict] = {target: {} for target in matrix.TARGETS}
#         with self.assertRaisesRegex(ValueError, "unexpected terminal targets"):
#             matrix.validate_targets({**targets, "windows-terminal": [row]}, gaps)
#         with self.assertRaisesRegex(ValueError, "unexpected gap targets"):
#             matrix.validate_targets(targets, {**gaps, "windows-terminal": {}})
#
#     def test_matrix_includes_explicit_gaps_and_preserves_close_difference(self):
#         data = self.data()
#         rows = {r["id"]: r for r in data["behaviors"]}
#         self.assertEqual(set(rows["pane.close"]["targets"]), set(matrix.TARGETS))
#         self.assertEqual(rows["pane.pick"]["targets"]["iterm2-mac"]["status"], "unsupported")
#         self.assertIn("asks first", rows["pane.close"]["targets"]["iterm2-mac"]["description"])
#         self.assertIn("agent exits first", rows["pane.close"]["targets"]["wezterm-windows"]["description"])
#         self.assertEqual(set(data["sources"]), set(matrix.TARGETS))
#         self.assertEqual(data["verification"], "Configuration inspection only; no live GUI behavior verified.")
#         # Every allowed status is in use, so a retired target cannot leave an orphan in the legend.
#         used = {cell["status"] for row in data["behaviors"] for cell in row["targets"].values()}
#         self.assertEqual(used, matrix.STATUSES)
#         # Only Herdr has spaces and an agent order; iTerm2 names each gap instead of reusing the chord.
#         for behavior, word in (("space.previous", "space"), ("space.next", "space"), ("agent.previous", "attention")):
#             cell = rows[behavior]["targets"]["iterm2-mac"]
#             self.assertEqual((cell["status"], cell["chord"]), ("unsupported", ""), behavior)
#             self.assertIn(word, cell["description"])
#         self.assertEqual(rows["agent.jump"]["targets"]["iterm2-mac"]["chord"], "⌘↓")
#         cell = rows["review.toggle"]["targets"]["iterm2-mac"]
#         self.assertEqual((cell["status"], cell["chord"]), ("unsupported", ""))
#         self.assertIn("reviewr", cell["description"])
#
#     def test_generated_artifacts_are_current_and_stale_output_is_rejected(self):
#         result = subprocess.run([sys.executable, "-B", str(ROOT / "utils/tools/terminal_bindings.py"), "--check"],
#                                 capture_output=True, text=True, encoding="utf-8", timeout=60)
#         self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
#         with tempfile.TemporaryDirectory() as directory:
#             pages = Path(directory) / "pages"
#             pages.mkdir()
#             artifact = pages / "index.md"
#             artifact.write_text("old", encoding="utf-8")
#             self.assertFalse(matrix.artifacts_current({artifact: "new"}, pages))
#             self.assertTrue(matrix.artifacts_current({artifact: "old"}, pages))
#             # A page the generator stopped writing is stale output.
#             orphan = pages / "gone.md"
#             orphan.write_text("x", encoding="utf-8")
#             self.assertFalse(matrix.artifacts_current({artifact: "old"}, pages))
#
#     def test_scrollback_path_contract_covers_every_terminal_target(self):
#         rows = {row["id"]: row for row in self.data()["behaviors"]}
#         targets = rows["scrollback.save_handoff"]["targets"]
#         for target, chord in (("iterm2-mac", "⇧⌘S"), ("wezterm-mac", "⇧⌘S"),
#                               ("wezterm-windows", "Alt+Shift+S")):
#             with self.subTest(target=target):
#                 self.assertEqual(targets[target]["status"], "configured")
#                 self.assertEqual(targets[target]["chord"], chord)
#                 self.assertEqual(targets[target]["description"],
#                                  "Save scrollback to .agent-local/handoff/ and copy absolute path; "
#                                  "a full-screen app saves only the visible page")
#         self.assertEqual(targets["iterm2-mac"]["action"]["Text"], "bootstrap_save_scrollback()")
#         self.assertEqual(targets["iterm2-mac"]["requires"], ["iTerm2 Python runtime and bootstrap daemon"])
#         self.assertIn(("AllowClipboardAccess", True), profile.PREFERENCES)


if __name__ == "__main__":
    unittest.main()
