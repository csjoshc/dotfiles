"""Contract checks for generated terminal shortcut records."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "iterm2" / "lib"))
import iterm_profile as profile  # noqa: E402

sys.path.insert(0, str(ROOT / "utils" / "tools"))
import terminal_bindings as matrix  # noqa: E402

# tests/suites/wezterm.sh also runs this file under bare `python3 -I`, so it imports nothing outside the
# stdlib and carries no pytest mark; it starts no process either way.


class NativeExportTests(unittest.TestCase):
    def test_iterm_export_preserves_native_actions_and_prerequisites(self):
        rows = {row["id"]: row for row in profile.binding_records()}
        self.assertEqual(rows["pane.split_right"]["chord"], "⌘D")
        self.assertEqual(rows["pane.split_right"]["action"]["Action"], profile.SPLIT_VERTICALLY)
        self.assertEqual(rows["pane.close"]["status"], "default-unverified")
        self.assertIn("asks first", rows["pane.close"]["description"])
        self.assertEqual(rows["pane.clone_right"]["requires"], ["iTerm2 Python runtime and bootstrap daemon"])
        self.assertEqual(len(rows), len(profile.BINDINGS) + len(profile.HELP_ONLY) + len(profile.GAPS))


class ReferenceTests(unittest.TestCase):
    """The committed reference is the native export's contract: it is checked without a WezTerm app."""

    data: dict[str, Any]
    rows: dict[str, dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.data = matrix.checked_reference()
        cls.rows = {row["id"]: row for row in cls.data["behaviors"]}

    def test_the_reference_is_current_and_names_every_target(self):
        self.assertEqual(sorted(self.data["sources"]), sorted(matrix.TARGETS))
        self.assertEqual(self.data["verification"], "Configuration inspection only; no live GUI behavior verified.")
        for row in self.data["behaviors"]:
            self.assertEqual(set(row["targets"]), set(matrix.TARGETS), row["id"])
        # Every allowed status is in use, so a retired target cannot leave an orphan in the legend.
        used = {cell["status"] for row in self.data["behaviors"] for cell in row["targets"].values()}
        self.assertEqual(used, matrix.STATUSES)

    def test_each_target_reports_its_native_chords(self):
        # Windows chords differ from the Mac ones on purpose: the same helper, a different modifier.
        table = (("pane.split_right", "⌘D", "Alt+D"), ("pane.previous", "⌘[", "Alt+["),
                 ("pane.close", "⌘W", "Alt+W"), ("tab.new", "⌘T", "Alt+T"), ("tab.rename", "⇧⌘L", "Alt+Shift+L"),
                 ("clipboard.copy_paste", "⌘C ⌘V", "Alt+C / Alt+V"), ("agent.jump", "⌘↓", "Alt+↓"),
                 ("agent.previous", None, "Alt+↑"), ("space.previous", None, "Alt+Shift+↑"),
                 ("space.next", None, "Alt+Shift+↓"),
                 ("pane.broadcast", "⌘B", "Alt+B"))
        for behavior, mac_chord, win_chord in table:
            with self.subTest(behavior=behavior):
                win = self.rows[behavior]["targets"]["wezterm-windows"]
                self.assertEqual((win["chord"], win["status"]), (win_chord, "configured"))
                if mac_chord is not None:
                    self.assertEqual(self.rows[behavior]["targets"]["wezterm-mac"]["chord"], mac_chord)
        # Not R: the NVIDIA overlay owns Alt+Shift+R on Windows (see tab.rename).
        self.assertEqual(self.rows["pane.previous"]["targets"]["wezterm-windows"]["key"], "phys:LeftBracket")
        # A default the profile does not set is not a configured binding, and a shell one is not the terminal's.
        for behavior, target in (("tab.new", "iterm2-mac"), ("clipboard.copy_paste", "wezterm-mac")):
            self.assertEqual(self.rows[behavior]["targets"][target]["status"], "default-unverified")
        self.assertEqual(self.rows["editing.word_back"]["targets"]["wezterm-windows"]["status"], "shell-configured")
        self.assertEqual(self.rows["font.disable_ctrl_equals"]["targets"]["wezterm-windows"]["status"], "disabled")
        self.assertIn("Herdr popup", self.rows["pane.broadcast"]["targets"]["wezterm-windows"]["description"])
        self.assertIn("Herdr sidebar", self.rows["agent.jump"]["targets"]["wezterm-windows"]["description"])
        self.assertNotIn("waiting, then failed", self.rows["agent.jump"]["targets"]["wezterm-windows"]["description"])

    def test_a_gap_names_its_reason_instead_of_reusing_a_chord(self):
        for behavior, word in (("space.previous", "space"), ("space.next", "space"),
                               ("agent.previous", "attention")):
            with self.subTest(behavior=behavior):
                cell = self.rows[behavior]["targets"]["iterm2-mac"]
                self.assertEqual((cell["status"], cell["chord"]), ("unsupported", ""))
                self.assertIn(word, cell["description"])
        self.assertEqual(self.rows["agent.jump"]["targets"]["iterm2-mac"]["chord"], "⌘↓")
        self.assertEqual(self.rows["pane.pick"]["targets"]["iterm2-mac"]["status"], "unsupported")
        # The same behavior, described per terminal: iTerm2 asks, WezTerm makes the agent exit first.
        self.assertIn("asks first", self.rows["pane.close"]["targets"]["iterm2-mac"]["description"])
        self.assertIn("agent exits first", self.rows["pane.close"]["targets"]["wezterm-windows"]["description"])

    def test_scrollback_handoff_path_covers_every_target(self):
        path = "Save scrollback to .agent-local/handoff/ and copy absolute path; a full-screen app saves only the visible page"
        for target, chord in (("iterm2-mac", "⇧⌘S"), ("wezterm-mac", "⇧⌘S"),
                              ("wezterm-windows", "Alt+Shift+S")):
            with self.subTest(target=target):
                cell = self.rows["scrollback.save_handoff"]["targets"][target]
                self.assertEqual((cell["status"], cell["chord"], cell["description"]),
                                 ("configured", chord, path))
        cell = self.rows["scrollback.save_handoff"]["targets"]["iterm2-mac"]
        self.assertEqual(cell["action"]["Text"], "bootstrap_save_scrollback()")
        self.assertEqual(cell["requires"], ["iTerm2 Python runtime and bootstrap daemon"])
        self.assertIn(("AllowClipboardAccess", True), profile.PREFERENCES)


class ValidationTests(unittest.TestCase):
    def test_headless_check_is_specific_to_native_linux(self):
        with mock.patch.dict(os.environ, {"WEZTERM_TEST_BIN": ""}):
            for runtime in ("linux", "wsl", "windows", "mac"):
                with self.subTest(runtime=runtime), \
                        mock.patch.object(matrix, "current_host", return_value={"runtime": runtime}):
                    self.assertEqual(matrix.headless_check(), runtime == "linux")
                    self.assertFalse(matrix.headless_check("/path/to/wezterm"))

    def test_stale_definitions_are_rejected(self):
        # The reference carries a fingerprint per source, so a changed shortcut is caught before it ships.
        with mock.patch.object(matrix, "definition_fingerprints", return_value={}):
            with self.assertRaisesRegex(ValueError, "Stale terminal binding definitions"):
                matrix.checked_reference()

    def test_duplicate_ids_collisions_and_missing_targets_fail_closed(self):
        row = {"id": "pane.close", "status": "configured", "chord": "⌘W"}
        with self.assertRaisesRegex(ValueError, "duplicate.*id"):
            matrix.validate_records([row, dict(row)])
        with self.assertRaisesRegex(ValueError, "collision"):
            matrix.validate_records([row, dict(row, id="tab.close")])
        alias = dict(row, id="font.size", chord="Alt+= / Alt+C", bindings=[{"mods": "ALT", "key": "c"}])
        copy = dict(row, id="clipboard.copy_paste", chord="Alt+C / Alt+V", bindings=[{"mods": "ALT", "key": "c"}])
        with self.assertRaisesRegex(ValueError, "collision"):
            matrix.validate_records([alias, copy])
        with self.assertRaisesRegex(ValueError, "missing"):
            matrix.validate_targets({"iterm2-mac": [row]}, {})
        # Windows Terminal was retired as a target; neither records nor gaps may bring it back.
        targets = {target: [row] for target in matrix.TARGETS}
        gaps: dict[str, dict] = {target: {} for target in matrix.TARGETS}
        with self.assertRaisesRegex(ValueError, "unexpected terminal targets"):
            matrix.validate_targets({**targets, "windows-terminal": [row]}, gaps)
        with self.assertRaisesRegex(ValueError, "unexpected gap targets"):
            matrix.validate_targets(targets, {**gaps, "windows-terminal": {}})


class ArtifactTests(unittest.TestCase):
    def test_generated_pages_match_the_reference_and_stale_output_is_rejected(self):
        data = matrix.checked_reference()
        outputs = {matrix.PAGES / name: text for name, text in matrix.render_markdown(data).items()}
        self.assertTrue(matrix.artifacts_current(outputs))
        with tempfile.TemporaryDirectory() as directory:
            pages = Path(directory) / "pages"
            pages.mkdir()
            artifact = pages / "index.md"
            artifact.write_text("old", encoding="utf-8")
            self.assertFalse(matrix.artifacts_current({artifact: "new"}, pages))
            self.assertTrue(matrix.artifacts_current({artifact: "old"}, pages))
            # A page the generator stopped writing is stale output.
            (pages / "gone.md").write_text("x", encoding="utf-8")
            self.assertFalse(matrix.artifacts_current({artifact: "old"}, pages))


    def test_every_relative_link_in_generated_pages_resolves(self):
        # Relative links are computed from the pages' location; a moved output tree strands any
        # link still spelled for the old depth, so resolve every one against the real filesystem.
        for name, text in matrix.render_markdown(matrix.checked_reference()).items():
            for target in re.findall(r"\]\(([^)]+)\)", text):
                target = target.split("#", 1)[0]
                if not target or target.startswith(("http://", "https://", "mailto:")):
                    continue
                self.assertTrue((matrix.PAGES / target).resolve().is_file(),
                                f"{name}: broken relative link {target}")


if __name__ == "__main__":
    unittest.main()
