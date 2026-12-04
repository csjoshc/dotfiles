"""The lint part: one PostToolUse group that runs edit_check.py after file edits."""

# class LintTests(HarnessCase):
#     """The lint part: one PostToolUse group that runs edit_check.py after file edits."""
#
#     CLAUDE = "^(Edit|Write|MultiEdit)$"
#     DEVIN = "^(edit|write|apply_patch)$"
#
#     def lint_group(self, matcher):
#         command = shlex.quote(str(self.python)) + " " + shlex.quote(str(REPO / "skills/hooks/edit_check.py"))
#         return {"matcher": matcher, "hooks": [{"type": "command", "command": command, "timeout": 15}]}
#
#     def post_tool_use(self, path):
#         return json.loads(path.read_text())["hooks"]["PostToolUse"]
#
#     def devin(self):
#         path = self.home / ".config/devin/config.json"
#         path.parent.mkdir(parents=True)
#         path.write_text("{}")
#         return path
#
#     def test_claude_lint_hook_runs_edit_check_after_file_edits(self):
#         path = self.settings("{}")
#         result = self.apply("claude.lint")
#         self.assertEqual(result.returncode, 0, result.stdout)
#         self.assertEqual(self.post_tool_use(path), [self.lint_group(self.CLAUDE)])
#
#     def test_lint_part_is_idempotent_and_keeps_foreign_hooks(self):
#         status = {"hooks": [{"type": "command", "command": str(self.home / ".config/iterm2/cc-status"), "async": True}]}
#         other = {"matcher": "Write", "hooks": [{"type": "command", "command": "/opt/formatter"}]}
#         path = self.settings({"hooks": {"PostToolUse": [status, other]}})
#         # background sets async on cc-status hooks; it must leave the lint group alone.
#         self.assertEqual(self.apply("claude.lint", "claude.background").returncode, 0)
#         before = path.read_bytes()
#         again = self.apply("claude.lint", "claude.background", "--stamp", "again")
#         self.assertIn("ok       claude.lint", again.stdout)
#         self.assertEqual(path.read_bytes(), before)
#         self.assertEqual(self.post_tool_use(path), [status, other, self.lint_group(self.CLAUDE)])
#
#     def test_devin_lint_hook_uses_devin_tool_names(self):
#         path = self.devin()
#         self.assertEqual(self.apply("devin.lint").returncode, 0)
#         self.assertEqual(self.post_tool_use(path), [self.lint_group(self.DEVIN)])
#
#     def test_devin_refuses_a_prompt_nobody_is_there_to_answer(self):
#         # A prompt has no timeout: one at night held a drive for seven hours. Another tool's hook on
#         # the same event stays, and a second apply changes nothing.
#         path = self.devin()
#         other = {"matcher": "", "hooks": [{"type": "command", "command": "/opt/status"}]}
#         path.write_text(json.dumps({"hooks": {"PermissionRequest": [other]}}))
#         self.assertEqual(self.apply("devin.unattended").returncode, 0)
#         command = shlex.quote(str(self.python)) + " " + shlex.quote(str(REPO / "skills/hooks/unattended-prompt.py"))
#         ours = {"matcher": "", "hooks": [{"type": "command", "command": command, "timeout": 5}]}
#         hooks = json.loads(path.read_text())["hooks"]
#         # It decides on PermissionRequest and notes the user's messages on UserPromptSubmit.
#         self.assertEqual((hooks["PermissionRequest"], hooks["UserPromptSubmit"]), ([other, ours], [ours]))
#         self.assertTrue((REPO / "skills/hooks/unattended-prompt.py").is_file())
#         self.assertIn("ok       devin.unattended", self.apply("--check", "devin.unattended").stdout)
#
#     def test_check_reports_missing_lint_part(self):
#         self.settings("{}")
#         self.devin()
#         check = self.apply("--check", "claude.lint", "devin.lint")
#         self.assertEqual(check.returncode, 1, check.stdout)
#         self.assertIn("MISSING  claude.lint", check.stdout)
#         self.assertIn("MISSING  devin.lint", check.stdout)
#         self.apply("claude.lint", "devin.lint")
#         check = self.apply("--check", "claude.lint", "devin.lint")
#         self.assertEqual(check.returncode, 0, check.stdout)
#         self.assertIn("ok       claude.lint", check.stdout)
#         self.assertIn("ok       devin.lint", check.stdout)
#
#     def test_lint_matchers_cover_exactly_the_file_edit_tools(self):
#         managed = json.loads((HARNESS / "managed.json").read_text())
#         for harness, edits, others in (
#             ("claude", ("Edit", "Write", "MultiEdit"), ("Read", "Bash", "NotebookEdit")),
#             ("devin", ("edit", "write", "apply_patch"), ("exec", "read", "notebook_edit")),
#         ):
#             matcher = re.compile(managed[harness]["lint"]["matcher"])
#             for tool in edits:
#                 self.assertTrue(matcher.search(tool), f"{harness} {tool}")
#             for tool in others:
#                 self.assertFalse(matcher.search(tool), f"{harness} {tool}")
#
#     def test_drifted_lint_group_is_replaced(self):
#         foreign = {"matcher": "Write", "hooks": [{"type": "command", "command": "/opt/formatter"}]}
#         stale = {"matcher": "^(Edit|Write)$", "hooks": [
#             {"type": "command", "command": "python3 /old/worktree/skills/hooks/edit_check.py", "timeout": 15}]}
#         path = self.settings({"hooks": {"PostToolUse": [foreign, stale, foreign]}})
#         self.assertIn("DRIFT    claude.lint", self.apply("--check", "claude.lint").stdout)
#         self.apply("claude.lint")
#         self.assertEqual(self.post_tool_use(path), [foreign, self.lint_group(self.CLAUDE), foreign])
#
#     def test_a_pack_profile_gets_the_lint_hook(self):
#         self.settings("{}")
#         self.pack_profiles({"claude": ["~/.g-claude"]})
#         (self.home / ".g-claude").mkdir()
#         self.assertEqual(self.apply("claude.lint").returncode, 0)
#         self.assertEqual(self.post_tool_use(self.home / ".g-claude/settings.json"), [self.lint_group(self.CLAUDE)])
#
#     def adapters(self):
#         """Stand-in adapter files, so the link resolves whether or not the repo adapters exist yet."""
#         root = self.home / "adapters"
#         for name in ("omp", "opencode"):
#             (root / name).mkdir(parents=True)
#             (root / name / "edit-check.ts").write_text("export default () => {};\n")
#         for module in ("omp", "opencode"):
#             patcher = mock.patch(f"{module}.ADAPTERS", root)
#             patcher.start()
#             self.addCleanup(patcher.stop)
#         return root
#
#     def test_omp_lint_links_the_extension_in_every_profile(self):
#         adapters = self.adapters()
#         (self.home / ".omp/agent").mkdir(parents=True)
#         work = self.home / ".omp/profiles/work/agent"
#         work.mkdir(parents=True)
#         self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
#         self.assertEqual(self.apply("omp.lint").returncode, 0)
#         for profile in (self.home / ".omp/agent", work):
#             link = profile / "extensions/edit-check.ts"
#             self.assertEqual(os.readlink(link), str(adapters / "omp/edit-check.ts"))
#         again = self.apply("omp.lint", "--stamp", "again")
#         self.assertEqual(again.stdout.count("ok       omp.lint"), 2, again.stdout)
#
#     def test_opencode_lint_links_the_plugin(self):
#         adapters = self.adapters()
#         root = self.home / ".config/opencode"
#         root.mkdir(parents=True)
#         self.assertIn("MISSING  opencode.lint", self.apply("--check", "opencode.lint").stdout)
#         self.assertEqual(self.apply("opencode.lint").returncode, 0)
#         self.assertEqual(os.readlink(root / "plugins/edit-check.ts"), str(adapters / "opencode/edit-check.ts"))
#         check = self.apply("--check", "opencode.lint")
#         self.assertEqual(check.returncode, 0, check.stdout)
#         self.assertIn("ok       opencode.lint", check.stdout)
#
#     def test_lint_link_never_replaces_a_real_file(self):
#         self.adapters()
#         mine = [self.home / ".omp/agent/extensions/edit-check.ts",
#                 self.home / ".config/opencode/plugins/edit-check.ts"]
#         for path in mine:
#             path.parent.mkdir(parents=True)
#             path.write_text("// mine\n")
#         result = self.apply("omp.lint", "opencode.lint")
#         self.assertEqual(result.returncode, 1, result.stdout)
#         self.assertIn("conflict omp.lint", result.stdout)
#         self.assertIn("conflict opencode.lint", result.stdout)
#         for path in mine:
#             self.assertFalse(path.is_symlink())
#             self.assertEqual(path.read_text(), "// mine\n")
