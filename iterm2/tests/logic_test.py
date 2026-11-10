#!/usr/bin/env python3
"""Pure tests for the iTerm2 port: theme, key map, agent jump, fan-out, notify encoding."""
import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "lib")
sys.path.insert(0, LIB)
import agent  # noqa: E402
import iterm_profile as profile  # noqa: E402


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.p = profile.profile()
        self.keys = self.p["Keyboard Map"]

    def test_theme_mocha_background(self):
        bg = self.p["Background Color"]
        self.assertAlmostEqual(bg["Red Component"], 0x1E / 255)
        self.assertAlmostEqual(bg["Green Component"], 0x1E / 255)
        self.assertAlmostEqual(bg["Blue Component"], 0x2E / 255)

    def test_font_and_scrollback(self):
        # The Brewfile installs the Nerd Font build; plain JetBrainsMono-Medium is absent.
        self.assertEqual(self.p["Normal Font"], "JetBrainsMonoNF-Medium 14")
        self.assertEqual(self.p["Scrollback Lines"], 20000)
        self.assertEqual(self.p["Columns"], 160)
        self.assertNotIn("Dim Inactive Split Panes", self.p)

    def test_profile_is_opaque_for_clean_screenshots(self):
        self.assertEqual(self.p["Transparency"], 0)
        self.assertFalse(self.p["Blur"])

    def test_native_window_frame_is_separate_from_terminal_tabs(self):
        self.assertEqual(self.p.get("Window Type"), 0)
        self.assertEqual(dict(profile.PREFERENCES)["TabStyleWithAutomaticOption"], 1)

    def test_dimming_is_a_whole_pane_overcast_that_also_covers_background_windows(self):
        prefs = dict(profile.PREFERENCES)
        self.assertIs(prefs["DimInactiveSplitPanes"], True)
        self.assertIs(prefs["DimOnlyText"], False)
        self.assertIs(prefs["DimBackgroundWindows"], True)
        self.assertEqual(prefs["SplitPaneDimmingAmount"], 0.28)
        self.assertEqual(profile.APP_INACTIVE_DIMMING, 0.36)

    def test_option_keys_match_wezterm_alt_defaults(self):
        self.assertEqual(self.p["Option Key Sends"], 2)
        self.assertEqual(self.p["Right Option Key Sends"], 0)

    def test_option_click_moves_the_cursor(self):
        self.assertIs(dict(profile.PREFERENCES)["OptionClickMovesCursor"], True)

    def test_invoke_action_id(self):
        self.assertEqual(profile.INVOKE, 60)
        chord = profile._chord(profile.DOWN, profile.CMD | profile.FN)
        self.assertEqual(self.keys[chord]["Action"], 60)
        self.assertEqual(self.keys[chord]["Text"], "bootstrap_jump_agent()")
        # Cmd+Shift+A retired in favour of Cmd+Down.
        self.assertNotIn(profile._chord(0x41, profile.CMD | profile.SHIFT), self.keys)

    def test_shifted_rpc_letters_use_uppercase_character_codes(self):
        entries = (
            ("E", "bootstrap_clone_down()"),
            ("G", "bootstrap_fan_out()"),
            ("S", "bootstrap_save_scrollback()"),
        )
        for letter, rpc in entries:
            chord = profile._chord(ord(letter), profile.CMD | profile.SHIFT)
            self.assertEqual(self.keys[chord]["Text"], rpc)
            self.assertNotIn(
                profile._chord(ord(letter.lower()), profile.CMD | profile.SHIFT),
                self.keys,
            )

    def test_stock_split_keys_are_explicitly_bound_to_bootstrap_profile(self):
        right = self.keys[profile._chord(ord("d"), profile.CMD)]
        down = self.keys[profile._chord(ord("D"), profile.CMD | profile.SHIFT)]
        self.assertEqual(right, {"Action": 29, "Text": profile.GUID})
        self.assertEqual(down, {"Action": 28, "Text": profile.GUID})

    def test_every_rpc_is_bound(self):
        bound = {entry["Text"] for entry in self.keys.values() if entry.get("Action") == 60}
        expected = {inv for _, _, inv, _ in profile.RPC_KEYS}
        self.assertEqual(bound, expected)

    def test_natural_text_editing(self):
        left = self.keys[profile._chord(profile.LEFT, profile.OPT | profile.FN)]
        self.assertEqual(left["Action"], profile.SEND_ESCAPE)
        self.assertEqual(left["Text"], "b")
        delete = self.keys[profile._chord(0x7F, profile.CMD)]
        self.assertEqual(delete["Action"], profile.SEND_HEX)
        self.assertEqual(delete["Text"], "0x15")

    def test_pane_focus_is_native(self):
        left = self.keys[profile._chord(profile.LEFT, profile.CMD | profile.OPT | profile.FN)]
        self.assertEqual(left["Action"], 18)

    def test_split_key_direction_uses_divider_orientation(self):
        self.assertEqual(self.keys[profile._chord(ord("d"), profile.CMD)]["Action"], 29)
        self.assertEqual(self.keys[profile._chord(ord("D"), profile.CMD | profile.SHIFT)]["Action"], 28)

    def test_stock_close_pane_key_is_not_overridden(self):
        self.assertNotIn(profile._chord(ord("w"), profile.CMD), self.keys)

    def _key(self, code, mods):
        return self.keys[profile._chord(code, mods)]

    def test_rename_tab_uses_native_edit_tab_title(self):
        entry = self._key(ord("L"), profile.CMD | profile.SHIFT)
        self.assertEqual(entry, {"Action": 25, "Text": "Edit Tab Title\nEdit Tab Title"})

    def test_move_pane_to_new_window_uses_native_session_move(self):
        entry = self.keys.get(profile._chord(ord("N"), profile.CMD | profile.SHIFT))
        self.assertEqual(entry, {"Action": 25, "Text": "Move Session to Window\nMove Session to Window"})
        self.assertIn(("Panes", "⇧⌘N", "Move pane to new window"), profile.SHORTCUTS)
        self.assertNotIn(profile._chord(ord("n"), profile.CMD | profile.CTRL), self.keys)
        self.assertNotIn(profile._chord(ord("n"), profile.CMD), self.keys)

    def test_broadcast_uses_native_current_tab_toggle(self):
        entry = self._key(ord("b"), profile.CMD)
        self.assertEqual(entry["Action"], 25)
        self.assertEqual(
            entry["Text"],
            "Broadcast Input to All Panes in Current Tab\n"
            "Broadcast Input.Broadcast Input to All Panes in Current Tab",
        )

    def test_cmd_ctrl_arrows_move_the_pane_divider_not_the_window(self):
        for code, word in ((profile.LEFT, "Left"), (profile.RIGHT, "Right"), (profile.UP, "Up"), (profile.DOWN, "Down")):
            entry = self._key(code, profile.CMD | profile.CTRL | profile.FN)
            self.assertEqual(
                entry,
                {"Action": 25, "Text": f"Move Divider {word}\nResize Split Pane.Move Divider {word}"},
            )
        window_resize = {49, 50, 51, 52}
        self.assertFalse(window_resize & {v["Action"] for v in self.keys.values()})

    def test_tab_and_pane_navigation_pins(self):
        cmd, shift = profile.CMD, profile.SHIFT
        self.assertEqual(self._key(profile.LEFT, cmd | profile.FN)["Action"], 2)
        self.assertEqual(self._key(profile.RIGHT, cmd | profile.FN)["Action"], 0)
        self.assertEqual(self._key(profile.LEFT, cmd | shift | profile.FN)["Action"], 33)
        self.assertEqual(self._key(profile.RIGHT, cmd | shift | profile.FN)["Action"], 34)
        self.assertEqual(self._key(ord("["), cmd)["Action"], 31)
        self.assertEqual(self._key(ord("]"), cmd)["Action"], 30)
        self.assertEqual(self._key(0x0D, cmd)["Action"], 23)

    def test_menu_backed_pane_and_tab_keys(self):
        cmd, shift = profile.CMD, profile.SHIFT
        self.assertEqual(self._key(ord("W"), cmd | shift)["Text"], "Close All Panes in Tab\nClose All Panes in Tab")
        self.assertEqual(self._key(ord("B"), cmd | shift)["Text"], "Move Session to Tab\nMove Session to Tab")
        self.assertEqual(self._key(0x0D, cmd | shift)["Text"], "Maximize Active Pane\nMaximize Active Pane")
        self.assertEqual(self._key(ord("k"), cmd)["Text"], "Clear Buffer\nClear Buffer")

    def test_shift_enter_sends_csi_u(self):
        entry = self._key(0x0D, profile.SHIFT)
        self.assertEqual(entry["Action"], 10)
        self.assertEqual(entry["Text"], "[13;2u")

    def test_help_rows_cover_every_bound_key(self):
        shown = [row[1] for row in profile.SHORTCUTS]
        self.assertIn("⇧⌘L", shown)
        self.assertIn("⌃⌘←", shown)
        self.assertIn("⇧⏎", shown)
        self.assertEqual(len(profile.SHORTCUTS), len(profile.BINDINGS) + len(profile.HELP_ONLY))

    def test_export_has_unique_behavior_ids_and_named_native_gaps(self):
        rows = profile.binding_records()
        self.assertEqual(len(rows), len({r["id"] for r in rows}))
        self.assertEqual({r["id"] for r in rows if r["status"] == "unsupported"},
                         {"pane.pick", "pane.swap", "agent.previous", "space.previous", "space.next", "review.toggle",
                          "pane.inspect"})
        # No agent order in iTerm2, so Cmd+Up keeps its stock scroll-one-line key; no spaces either.
        self.assertFalse([b for b in profile.BINDINGS if b[1] == profile.UP and b[2] == profile.CMD | profile.FN])
        self.assertFalse([b for b in profile.BINDINGS if b[1] in (profile.UP, profile.DOWN) and b[2] == profile.CMD | profile.SHIFT | profile.FN])
        self.assertEqual(next(r["chord"] for r in rows if r["id"] == "tab.rename"), "⇧⌘L")

    def test_dynamic_profiles_shape(self):
        data = profile.dynamic_profiles()
        self.assertEqual(len(data["Profiles"]), 1)
        json.dumps(data)


class AgentLogicTests(unittest.TestCase):
    def test_parse_status(self):
        self.assertEqual(agent.parse_status("waiting:12"), ("waiting", 12))
        self.assertIsNone(agent.parse_status("nope"))
        self.assertIsNone(agent.parse_status(""))

    def test_unseen_skips_focused_and_seen(self):
        self.assertIsNone(agent.unseen("waiting:1", "a", "a", {}))
        self.assertIsNone(agent.unseen("waiting:1", "a", "b", {"a": "waiting:1"}))
        self.assertEqual(agent.unseen("waiting:1", "a", "b", {}), ("waiting", 1))

    def test_jump_prefers_oldest_waiting(self):
        rows = [
            {"id": "done-old", "status": "done:1", "seen": {}},
            {"id": "wait-new", "status": "waiting:9", "seen": {}},
            {"id": "wait-old", "status": "waiting:2", "seen": {}},
            {"id": "focused", "status": "waiting:0", "seen": {}},
        ]
        self.assertEqual(agent.pick_next_agent(rows, "focused"), "wait-old")

    def test_jump_falls_back_to_done(self):
        rows = [
            {"id": "a", "status": "done:5", "seen": {}},
            {"id": "b", "status": "done:3", "seen": {}},
        ]
        self.assertEqual(agent.pick_next_agent(rows, "x"), "b")

    def test_jump_ranks_error_between_waiting_and_done(self):
        rows = [
            {"id": "done", "status": "done:1", "seen": {}},
            {"id": "err", "status": "error:2", "seen": {}},
            {"id": "wait", "status": "waiting:3", "seen": {}},
        ]
        self.assertEqual(agent.pick_next_agent(rows, "x"), "wait")
        self.assertEqual(agent.pick_next_agent(rows[:2], "x"), "err")

    def test_error_osc_is_red_and_asks_for_attention(self):
        self.assertIn("status=Failed;indicator=#f38ba8", agent.status_osc("error"))
        self.assertEqual(agent.tint_osc("error"), "\033]11;#4a2430\a")
        self.assertIn("RequestAttention=once", agent.attention_osc("error"))
        self.assertEqual(agent.attention_osc("done"), "")

    def test_jump_skips_seen(self):
        rows = [{"id": "a", "status": "waiting:1", "seen": {"a": "waiting:1"}}]
        self.assertIsNone(agent.pick_next_agent(rows, "x"))

    def test_fan_grid_laptop_and_ultrawide(self):
        self.assertEqual(agent.fan_grid(150, 44), (2, 2))
        self.assertEqual(agent.fan_grid(320, 50), (4, 2))
        self.assertEqual(agent.fan_grid(70, 20), (1, 1))

    def test_fan_grid_caps_at_eight(self):
        cols, rows = agent.fan_grid(800, 80)
        self.assertLessEqual(cols * rows, 8)

    def test_encode_decode_roundtrip(self):
        event = agent.encode_event("waiting", "w0t1p0:ABC", 99)
        self.assertEqual(agent.decode_event(event), event)
        self.assertIsNone(agent.decode_event({"verb": "nope", "session": "x"}))

    def test_status_osc_waiting_and_clear(self):
        waiting = agent.status_osc("waiting")
        self.assertIn("Waiting", waiting)
        self.assertIn("#f5a142", waiting)
        self.assertIn("status=;", agent.status_osc("clear"))

    def test_export_dir(self):
        self.assertEqual(agent.export_dir("/repo", "/home", "/repo"), "/repo/.agent-local/handoff")
        self.assertEqual(agent.export_dir(None, "/home", None), "/home/.agent-local/handoff")

    def test_relaunch_argv_skips_only_real_shells(self):
        self.assertIsNone(agent.relaunch_argv(None))
        self.assertIsNone(agent.relaunch_argv([]))
        self.assertIsNone(agent.relaunch_argv(["-zsh"]))
        self.assertIsNone(agent.relaunch_argv(["/bin/bash", "-l"]))
        # The old suffix check treated ssh as a shell.
        self.assertEqual(agent.relaunch_argv(["ssh", "host"]), ["ssh", "host"])
        self.assertEqual(agent.relaunch_argv(["claude"]), ["claude"])

    def test_parse_procargs2_reads_exact_argv(self):
        buf = struct.pack("i", 3) + b"/opt/bin/claude\0\0\0claude\0--name\0a b\0HOME=/x\0"
        self.assertEqual(agent.parse_procargs2(buf), ["claude", "--name", "a b"])
        self.assertIsNone(agent.parse_procargs2(struct.pack("i", 3) + b"/x\0\0claude\0"))
        self.assertIsNone(agent.parse_procargs2(b"\0\0"))

    def test_clone_script_runs_exact_argv_after_the_notice_and_removes_itself(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "clone.zsh")
            argv = ["printf", "%s|", "a b", "it's", "$HOME"]
            with open(path, "w") as f:
                f.write(agent.clone_script(path, argv, "No worktree: boom", shell="true"))
            out = subprocess.run(["/bin/zsh", "-f", path], capture_output=True, text=True, check=True)
            self.assertEqual(out.stdout, "bootstrap: No worktree: boom\na b|it's|$HOME|")
            self.assertFalse(os.path.exists(path))

    def test_clone_script_without_program_is_a_plain_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "clone.zsh")
            with open(path, "w") as f:
                f.write(agent.clone_script(path, None, None, shell="true"))
            out = subprocess.run(["/bin/zsh", "-f", path], capture_output=True, text=True, check=True)
            self.assertEqual(out.stdout, "")

    def test_split_command_only_accepts_parser_safe_paths(self):
        self.assertEqual(agent.split_command("/tmp/b-1.zsh"), "/bin/zsh -ic 'source /tmp/b-1.zsh'")
        for bad in ("/tmp/a b.zsh", "/tmp/a'b.zsh", "/tmp/a\\nb.zsh"):
            with self.assertRaises(ValueError):
                agent.split_command(bad)

    def test_tab_summary_prefers_unseen_waiting(self):
        self.assertEqual(agent.tab_summary([("done:1", None), ("waiting:2", None)]), "waiting")
        self.assertEqual(agent.tab_summary([("waiting:2", "waiting:2"), ("done:3", None)]), "done")
        self.assertEqual(agent.tab_summary([("error:2", None), ("done:3", None)]), "error")
        self.assertIsNone(agent.tab_summary([("waiting:2", "waiting:2"), (None, None)]))


if __name__ == "__main__":
    unittest.main(verbosity=1)
