"""Merge rules for Warp's settings.toml and keybindings.yaml (warp/lib/warp_config.py)."""
import sys
import tomllib
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import warp_config as w  # noqa: E402

# The shape Warp writes: implicit parent tables, a comment, a multi-line literal-string array.
WARP_FILE = """[appearance]

[appearance.themes]
system_theme = false
theme = "dark"

# kept by Warp's toml_edit, so kept here too
[agents.execution_profiles.default]
command_denylist = [
  'bash(\\s.*)?',
  'rm(\\s.*)?',
]
name = "Default"

[general]
default_session_mode = "agent"
restore_session = false
"""


class SettingsTests(unittest.TestCase):
    def test_only_managed_values_change_and_the_rest_survives_verbatim(self):
        patched = w.patch_settings(WARP_FILE)
        doc = tomllib.loads(patched)
        self.assertEqual(doc["agents"]["execution_profiles"]["default"]["command_denylist"], ["bash(\\s.*)?", "rm(\\s.*)?"])
        self.assertFalse(doc["general"]["restore_session"])
        self.assertIn("# kept by Warp's toml_edit, so kept here too", patched)
        self.assertIn("  'rm(\\s.*)?',\n", patched)
        self.assertTrue(all(ok for ok, _ in w.settings_report(patched)))
        self.assertEqual(w.patch_settings(patched), patched)

    def test_a_missing_file_gets_exactly_the_managed_keys(self):
        leaves = {(table, key) for table, key, _ in w.SETTINGS}

        def walk(node, table):
            for key, value in node.items():
                if (table, key) in leaves or not isinstance(value, dict):
                    yield table, key
                else:
                    yield from walk(value, f"{table}.{key}" if table else key)

        text = w.patch_settings("")
        self.assertEqual(set(walk(tomllib.loads(text), "")), leaves)
        self.assertTrue(all(ok for ok, _ in w.settings_report(text)))

    def test_an_int_where_warp_wants_a_float_is_drift(self):
        text = "[appearance.text]\nfont_size = 14\n"
        self.assertIn((False, "setting appearance.text.font_size is 14, want 14.0"), list(w.settings_report(text)))
        self.assertEqual(tomllib.loads(w.patch_settings(text))["appearance"]["text"]["font_size"], 14.0)

    def test_a_layout_it_cannot_patch_fails_instead_of_corrupting(self):
        with self.assertRaisesRegex(ValueError, "cannot patch"):
            w.patch_settings('[appearance]\nthemes.theme = "dark"\n')

    def test_warp_written_subtable_form_of_managed_dict_is_repaired(self):
        text = (
            "[terminal.input]\nhonor_ps1 = false\n"
            "\n[terminal.input.extra_meta_keys]\nleft_alt = false\nright_alt = true\n"
        )
        patched = w.patch_settings(text)
        doc = tomllib.loads(patched)
        self.assertEqual(doc["terminal"]["input"]["extra_meta_keys"],
                         {"left_alt": True, "right_alt": False})
        self.assertIn("honor_ps1 = true", patched)
        self.assertTrue(all(ok for ok, _ in w.settings_report(patched)))


    def test_warp_written_child_table_is_collapsed_without_losing_siblings(self):
        text = (
            "[terminal.input]\nhonor_ps1 = false\n"
            "\n[terminal.input.extra_meta_keys]\n# keep this comment\nleft_alt = false\nright_alt = true\n"
            "\n[terminal]\nosc52_clipboard_access = \"disabled\"\n"
        )
        patched = w.patch_settings(text)
        doc = tomllib.loads(patched)
        self.assertEqual(doc["terminal"]["input"]["extra_meta_keys"],
                         {"left_alt": True, "right_alt": False})
        self.assertEqual(doc["terminal"]["osc52_clipboard_access"], "write_only")
        self.assertIn("# keep this comment", patched)
        self.assertTrue(all(ok for ok, _ in w.settings_report(patched)))
    def test_notification_preferences_are_managed_per_key_so_sound_stays_yours(self):
        text = "[notifications.preferences]\nmode = \"disabled\"\nplay_notification_sound = false\n"
        doc = tomllib.loads(w.patch_settings(text))["notifications"]["preferences"]
        self.assertEqual(doc["mode"], "enabled")
        self.assertTrue(doc["is_needs_attention_enabled"])
        self.assertFalse(doc["play_notification_sound"])

    def test_an_inline_preferences_table_is_refused_not_duplicated(self):
        # Warp writes it as a subtable; an inline table cannot take a [notifications.preferences] header.
        with self.assertRaisesRegex(ValueError, "cannot patch"):
            w.patch_settings('[notifications]\npreferences = { mode = "disabled" }\n')


class KeybindingTests(unittest.TestCase):
    def test_merge_keeps_your_bindings_and_overrides_only_managed_actions(self):
        text = "'workspace:new_tab': 'cmd-t'\nworkspace:activate_prev_tab: shift-cmd-{\nterminal:find: \"cmd-f\"\n"
        merged = w.parse_keybindings(w.merge_keybindings(text))
        self.assertEqual(merged["workspace:new_tab"], "cmd-t")
        self.assertEqual(merged["terminal:find"], "cmd-f")
        self.assertEqual(merged["workspace:activate_prev_tab"], "cmd-left")
        self.assertEqual(merged["editor_view:home"], "none")
        again = w.merge_keybindings(text)
        self.assertEqual(w.merge_keybindings(again), again)

    def test_a_file_that_is_not_a_flat_map_is_refused(self):
        for text in ("bindings:\n  terminal:find: cmd-f\n", "- cmd-f\n", "terminal:find: [cmd-f]\n"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                w.merge_keybindings(text)

    def test_tab_move_keys_unbind_the_input_selection_actions(self):
        bindings = w.keybindings()
        self.assertEqual(bindings["editor_view:select_to_line_start"], "none")
        self.assertEqual(bindings["editor_view:select_to_line_end"], "none")
        self.assertEqual(bindings["terminal:executing_command_move_cursor_home"], "none")
        self.assertEqual(bindings["terminal:executing_command_move_cursor_end"], "none")



if __name__ == "__main__":
    unittest.main()
