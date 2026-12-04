"""The claude parts: notification hooks, the background status hook, pack profiles, the reply gate."""

# class ClaudeNotifyTests(HarnessCase):
#     def notify(self, state):
#         return shlex.quote(str(self.home / ".local/bin/wezterm-notify")) + " " + state
#
#     def test_missing_config_dir_is_skipped_and_nothing_is_created(self):
#         result = self.apply("claude.notify")
#         self.assertEqual(result.returncode, 0, result.stdout)
#         self.assertIn("skip", result.stdout)
#         self.assertFalse((self.home / ".claude").exists())
#
#     def test_empty_settings_get_every_mac_hook_with_this_home(self):
#         self.settings("{}")
#         self.assertEqual(self.apply("claude.notify").returncode, 0)
#         self.assertEqual(self.commands("Notification"), [self.notify("waiting")])
#         self.assertEqual(self.commands("Stop"), [self.notify("done")])
#         self.assertEqual(self.commands("StopFailure"), [self.notify("error")])
#         self.assertEqual(len(self.backups(self.home / ".claude")), 1)
#
#     def test_other_settings_and_hooks_survive_and_rerun_is_byte_identical(self):
#         # red-first: exempt only a type annotation for mypy --check-untyped-defs; behavior unchanged
#         original: dict[str, Any] = {"model": "x", "permissions": {"allow": ["Bash(ls)"]}, "hooks": {
#             "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "/bin/true"}]}],
#             "Notification": [{"hooks": [{"type": "command", "command": "/opt/other-status"}]}]}}
#         path = self.settings(original)
#         self.apply("claude.notify")
#         data = json.loads(path.read_text())
#         self.assertEqual({k: v for k, v in data.items() if k != "hooks"}, {k: v for k, v in original.items() if k != "hooks"})
#         self.assertEqual(data["hooks"]["PreToolUse"], original["hooks"]["PreToolUse"])
#         self.assertIn("/opt/other-status", self.commands("Notification"))
#         before, backups = path.read_bytes(), self.backups(path.parent)
#         again = self.apply("claude.notify", "--stamp", "again")
#         self.assertEqual(path.read_bytes(), before)
#         self.assertEqual(self.backups(path.parent), backups)
#         self.assertTrue(again.stdout.startswith("ok"))
#
#     def test_installed_real_world_shape_is_not_rewritten(self):
#         path = self.settings({"hooks": {
#             "Notification": [{"matcher": MATCHER, "hooks": [{"type": "command", "command": "/x/cc-status"},
#                                                             {"type": "command", "command": self.notify("waiting")}]}],
#             "StopFailure": [{"hooks": [{"type": "command", "command": self.notify("error")}]}],
#             "Stop": [{"hooks": [{"type": "command", "command": self.notify("done")}]}]}})
#         before = path.read_bytes()
#         self.assertEqual(self.apply("--check", "claude.notify").returncode, 0)
#         self.apply("claude.notify")
#         self.assertEqual(path.read_bytes(), before)
#         self.assertEqual(self.backups(path.parent), [])
#
#     def test_invalid_json_is_a_conflict_and_untouched(self):
#         path = self.settings("this is { not json")
#         result = self.apply("claude.notify")
#         self.assertEqual(result.returncode, 1)
#         self.assertIn("conflict", result.stdout)
#         self.assertEqual(path.read_text(), "this is { not json")
#         self.assertEqual(self.backups(path.parent), [])
#
#     def test_dry_run_and_check_write_nothing(self):
#         path = self.settings("{}")
#         dry = self.apply("--dry-run", "claude.notify")
#         self.assertIn("would", dry.stdout)
#         self.assertIn("(after apply)", dry.stderr)
#         self.assertNotIn("---", dry.stdout)
#         check = self.apply("--check", "claude.notify")
#         self.assertEqual(check.returncode, 1)
#         self.assertIn("MISSING", check.stdout)
#         self.assertEqual(path.read_text(), "{}")
#         self.assertEqual(self.backups(path.parent), [])
#
#     def test_dry_run_diff_never_prints_a_value_it_leaves_unchanged(self):
#         # A token beside the hunk was a context line; a file not in indent=2 form printed whole.
#         fake = "sk-fake-dry-run-0000"
#         shapes = {"context": json.dumps({"env": {"FAKE_API_TOKEN": fake}, "hooks": {}}, indent=2),
#                   "compact": json.dumps({"env": {"FAKE_API_TOKEN": fake}, "model": "opus"})}
#         for shape, text in shapes.items():
#             with self.subTest(shape):
#                 self.settings(text)
#                 dry = self.apply("--dry-run", "claude.notify")
#                 self.assertNotIn(fake, dry.stderr)
#                 self.assertIn(self.notify("waiting"), dry.stderr)
#
#     def test_file_mode_is_preserved(self):
#         path = self.settings("{}")
#         path.chmod(0o600)
#         self.apply("claude.notify")
#         self.assertEqual(path.stat().st_mode & 0o777, 0o600)
#
#     def test_notification_only_flags_prompts_that_need_input(self):
#         self.settings("{}")
#         self.apply("claude.notify")
#         group = json.loads(self.settings().read_text())["hooks"]["Notification"][0]
#         self.assertEqual(group["matcher"], MATCHER)
#
#     def test_an_unmatched_shared_group_loses_only_our_hook(self):
#         path = self.settings({"hooks": {"Notification": [{"hooks": [
#             {"type": "command", "command": "/x/cc-status"}, {"type": "command", "command": self.notify("waiting")}]}]}})
#         check = self.apply("--check", "claude.notify")
#         self.assertIn("DRIFT", check.stdout)
#         self.apply("claude.notify")
#         groups = json.loads(path.read_text())["hooks"]["Notification"]
#         self.assertEqual(groups[0], {"hooks": [{"type": "command", "command": "/x/cc-status"}]})
#         self.assertEqual(groups[1]["matcher"], MATCHER)
#         before = path.read_bytes()
#         self.apply("claude.notify", "--stamp", "again")
#         self.assertEqual(path.read_bytes(), before)
#
#     def test_wsl_profile_uses_the_linux_helper_and_its_events(self):
#         self.settings("{}")
#         self.apply("claude.notify", profile="wsl")
#         helper = shlex.quote(str(self.home / ".local/bin/bootstrap-notify"))
#         self.assertEqual(self.commands("UserPromptSubmit"), [helper + " processing"])
#         self.assertEqual(self.commands("StopFailure"), [helper + " error"])
#         self.assertEqual(self.commands("PostToolBatch"), [helper + " processing"])
#
#     def test_a_changed_state_replaces_the_old_helper_command(self):
#         helper = shlex.quote(str(self.home / ".local/bin/bootstrap-notify"))
#         path = self.settings({"hooks": {"StopFailure": [{"hooks": [
#             {"type": "command", "command": helper + " waiting"},
#             {"type": "command", "command": "/opt/keep"}]}]}})
#         check = self.apply("--check", "claude.notify", profile="wsl")
#         self.assertEqual(check.returncode, 1)
#         self.assertIn("DRIFT", check.stdout)
#         self.apply("claude.notify", profile="wsl")
#         self.assertEqual(self.commands("StopFailure"), ["/opt/keep", helper + " error"])
#         before = path.read_bytes()
#         self.apply("claude.notify", "--stamp", "again", profile="wsl")
#         self.assertEqual(path.read_bytes(), before)


# class ClaudeBackgroundTests(HarnessCase):
#     def status(self, **extra):
#         return {"type": "command", "command": str(self.home / ".config/iterm2/cc-status"), **extra}
#
#     def test_iterm2_status_runs_in_the_background_on_tool_events_only(self):
#         foreign = {"type": "command", "command": "/bin/true"}
#         path = self.settings({"hooks": {
#             "PreToolUse": [{"hooks": [self.status()]}, {"matcher": "Bash", "hooks": [foreign]}],
#             "PostToolUse": [{"hooks": [self.status(**{"async": False})]}],
#             "Stop": [{"hooks": [self.status()]}]}})
#         self.assertIn("MISSING  claude.background", self.apply("--check", "claude.background").stdout)
#         self.assertEqual(self.apply("claude.background").returncode, 0)
#         hooks = json.loads(path.read_text())["hooks"]
#         self.assertEqual(hooks["PreToolUse"][0]["hooks"], [self.status(**{"async": True})])
#         self.assertEqual(hooks["PostToolUse"][0]["hooks"], [self.status(**{"async": True})])
#         self.assertEqual(hooks["PreToolUse"][1]["hooks"], [foreign])
#         self.assertEqual(hooks["Stop"][0]["hooks"], [self.status()])  # not a per-call event
#         self.assertEqual(self.apply("--check", "claude.background").returncode, 0)
#
#     def test_without_iterm2_hooks_nothing_is_written(self):
#         path = self.settings({"model": "x"})
#         before = path.read_bytes()
#         self.assertIn("ok       claude.background", self.apply("claude.background").stdout)
#         self.assertEqual(path.read_bytes(), before)


# class ClaudeProfileTests(HarnessCase):
#     def test_no_pack_profile_means_only_the_default_root(self):
#         self.settings("{}")
#         self.assertNotIn(".g-claude", self.apply("claude").stdout)
#
#     def test_a_pack_profile_gets_the_same_keys_once_it_exists(self):
#         # A gateway launcher runs with CLAUDE_CONFIG_DIR=~/.g-claude; without the keys its tabs never flag.
#         self.settings("{}")
#         self.pack_profiles({"claude": ["~/.g-claude"]})
#         # Not installed here, so the pack profile waits for its folder instead of being created.
#         self.assertIn("skip     claude.notify: " + str(self.home / ".g-claude"), self.apply("claude").stdout)
#         gateway = self.home / ".g-claude/settings.json"
#         gateway.parent.mkdir()
#         gateway.write_text('{"model": "keep"}')
#         self.assertIn("MISSING", self.apply("--check", "claude.notify").stdout)
#         self.apply("claude")
#         data = json.loads(gateway.read_text())
#         self.assertEqual(data["model"], "keep")
#         self.assertIn("Stop", data["hooks"])
#         self.assertIn("Read(~/.config/secrets/**)", data["permissions"]["deny"])
#         self.assertEqual(self.apply("--check", "claude").returncode, 0)
#
#     def test_an_unreadable_drop_in_is_a_conflict_and_the_default_root_still_applies(self):
#         self.settings("{}")
#         self.pack_profiles("{not json")
#         result = self.apply("claude.notify")
#         self.assertEqual(result.returncode, 1, result.stdout)
#         self.assertIn("conflict claude.profiles:", result.stdout)
#         self.assertIn("Stop", json.loads(self.settings().read_text())["hooks"])
#
#     def test_a_drop_in_with_a_non_list_is_a_conflict(self):
#         self.settings("{}")
#         self.pack_profiles({"claude": "~/.g-claude"})
#         self.assertIn("conflict claude.profiles:", self.apply("claude.notify").stdout)
#
#     def test_a_relative_profile_path_is_a_conflict_not_a_folder_in_the_cwd(self):
#         self.install("claude")
#         self.pack_profiles({"claude": ["g-claude"]})
#         self.assertIn("conflict claude.profiles:", self.apply("claude.notify").stdout)
#         self.assertFalse((self.home / "g-claude").exists())


# class ReplyGateTests(HarnessCase):
#     CAP = harnesslib.MANAGED["claude"]["reply"]["max_words"]
#
#     def verdict(self, command, words):
#         payload = json.dumps({"hook_event_name": "Stop", "last_assistant_message": " ".join(["word"] * words)})
#         result = subprocess.run(["/bin/sh", "-c", command], input=payload, capture_output=True,
#                                 text=True, check=False, cwd="/")
#         self.assertEqual(result.returncode, 0, result.stderr)
#         return json.loads(result.stdout)["decision"] if result.stdout else None
#
#     def test_claude_registration_sends_a_long_reply_back_and_passes_a_short_one(self):
#         self.settings()
#         self.assertEqual(self.apply("claude.reply").returncode, 0)
#         hook = json.loads(self.settings().read_text())["hooks"]["Stop"][0]["hooks"][0]
#         self.assertEqual(hook["timeout"], harnesslib.MANAGED["claude"]["reply"]["timeout"])
#         self.assertEqual(self.verdict(hook["command"], self.CAP + 1), "block")
#         self.assertIsNone(self.verdict(hook["command"], self.CAP))
#
#     def test_claude_keeps_other_stop_hooks_and_a_second_apply_changes_nothing(self):
#         foreign = {"hooks": [{"type": "command", "command": "/bin/true"}]}
#         path = self.settings({"hooks": {"Stop": [foreign]}})
#         self.assertIn("MISSING", self.apply("--check", "claude.reply").stdout)
#         self.apply("claude.reply")
#         groups = json.loads(path.read_text())["hooks"]["Stop"]
#         self.assertEqual((len(groups), groups[0]), (2, foreign))
#         before = path.read_bytes()
#         self.assertEqual(self.apply("--check", "claude.reply").returncode, 0)
#         self.apply("claude.reply", "--stamp", "again")
#         self.assertEqual(path.read_bytes(), before)
#
#     def test_claude_stale_checkout_is_repointed_without_duplicating(self):
#         stale = {"hooks": [{"type": "command", "timeout": 5,
#                             "command": "python3 /old/worktree/hooks/reply-gate.py --max-words 9"}]}
#         path = self.settings({"hooks": {"Stop": [stale]}})
#         self.assertIn("DRIFT", self.apply("--check", "claude.reply").stdout)
#         self.apply("claude.reply")
#         groups = json.loads(path.read_text())["hooks"]["Stop"]
#         self.assertEqual(len(groups), 1)
#         self.assertIn(str(harnesslib.REPLY_GATE), groups[0]["hooks"][0]["command"])
#
#     def test_a_moved_checkout_exits_zero_not_pythons_two(self):
#         # Stop exit 2 means "keep going", so a missing script must never reach python.
#         self.settings()
#         self.apply("claude.reply")
#         command = self.commands("Stop")[0].replace(str(harnesslib.REPLY_GATE), "/nonexistent/hooks/reply-gate.py")
#         result = subprocess.run(["/bin/sh", "-c", command], input="{}", capture_output=True, text=True,
#                                 check=False, cwd="/")
#         self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))
#
#     def test_only_our_entry_is_replaced_and_lookalike_hooks_are_left_alone(self):
#         lookalike = {"hooks": [{"type": "command", "command": "/bin/my-reply-gate-logger.sh"},
#                                {"type": "command", "command": "/bin/keep-me"}]}
#         stale = {"hooks": [{"type": "command", "command": "/bin/other-tool"},
#                            {"type": "command", "command": "python3 /old/skills/hooks/reply-gate.py --max-words 9"}]}
#         path = self.settings({"hooks": {"Stop": [lookalike, stale]}})
#         self.apply("claude.reply")
#         groups = json.loads(path.read_text())["hooks"]["Stop"]
#         self.assertEqual(groups[0], lookalike)
#         self.assertEqual(groups[1]["hooks"][0]["command"], "/bin/other-tool")
#         self.assertIn(str(harnesslib.REPLY_GATE), groups[1]["hooks"][1]["command"])
#         self.assertEqual(len(groups), 2)
#
#     def test_notify_and_reply_share_the_stop_event(self):
#         self.settings()
#         self.assertEqual(self.apply("claude.notify", "claude.reply").returncode, 0)
#         commands = self.commands("Stop")
#         self.assertEqual(sum("reply-gate" in c for c in commands), 1)
#         self.assertEqual(sum("wezterm-notify" in c for c in commands), 1)
#
#     def test_a_pack_profile_gets_the_reply_hook(self):
#         self.settings()
#         self.pack_profiles({"claude": ["~/.g-claude"]})
#         (self.home / ".g-claude").mkdir()
#         self.assertEqual(self.apply("claude.reply").returncode, 0)
#         hook = json.loads((self.home / ".g-claude/settings.json").read_text())["hooks"]["Stop"][0]["hooks"][0]
#         self.assertEqual(self.verdict(hook["command"], self.CAP + 1), "block")
#
#     def test_codex_registration_answers_block_and_pass_and_is_idempotent(self):
#         codex = self.home / ".codex"
#         codex.mkdir()
#         (codex / "hooks.json").write_text(json.dumps({"description": "mine", "hooks": {"PreToolUse": []}}))
#         result = self.apply("codex.reply")
#         self.assertIn("/hooks", result.stdout)
#         data = json.loads((codex / "hooks.json").read_text())
#         self.assertEqual((data["description"], data["hooks"]["PreToolUse"]), ("mine", []))
#         command = data["hooks"]["Stop"][0]["hooks"][0]["command"]
#         self.assertEqual(self.verdict(command, self.CAP + 1), "block")
#         self.assertIsNone(self.verdict(command, 1))
#         before = (codex / "hooks.json").read_bytes()
#         self.apply("codex.reply", "--stamp", "again")
#         self.assertEqual((codex / "hooks.json").read_bytes(), before)
