"""harness/apply.py owns its keys in each harness config and leaves everything else alone."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parents[1]
REPO = HARNESS.parent
APPLY = HARNESS / "apply.py"
GATE = REPO / "skills/hooks/merge-gate.py"
GATE_ENTRY = REPO / "skills/hooks/merge-gate.sh"
SAFETY_CHECK = REPO / "skills/hooks/safety-check.sh"
ADAPTERS = REPO / "skills/hooks/adapters"
MATCHER = "^(permission_prompt|elicitation_dialog|elicitation_url_dialog|agent_needs_input)$"
AGENTS = ("claude", "codex", "devin", "opencode", "omp")
sys.path.insert(0, str(HARNESS))
import apply  # noqa: E402
import python_runtime  # noqa: E402  (harnesslib put lib/ on sys.path)


class ProfileDefault(unittest.TestCase):
    def test_profile_defaults_to_the_classified_runtime(self):
        """A bare apply.py call writes this host's keys; native Linux must not fall back to wsl."""
        for runtime, expected in (("mac", "mac"), ("wsl", "wsl"), ("linux", "linux"), ("windows", "wsl")):
            with self.subTest(runtime=runtime), mock.patch.object(
                    apply.host_platform, "current_host", return_value={"host": "x", "runtime": runtime}):
                self.assertEqual(apply.build_parser().parse_args([]).profile, expected)


class HarnessCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="harness home ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = dict(os.environ)  # the root conftest.py already dropped tests/caller_env.txt
        self.env["HOME"] = str(self.home)
        self.env.pop("XDG_CONFIG_HOME", None)
        # A real agent CLI on PATH counts as installed and would create its root in the throwaway home.
        path = self.env.get("PATH", "").split(os.pathsep)
        hidden = (*AGENTS, "cc-safety-net")  # a real global guard would be found instead of the test's
        self.env["PATH"] = os.pathsep.join(d for d in path if not any((Path(d) / a).exists() for a in hidden))
        # Hooks render the tooling interpreter under HOME (lib/python_runtime.py); the tests run them.
        self.python = Path(python_runtime.tooling_python(home=self.home))
        if self.python.is_relative_to(self.home):
            self.python.parent.mkdir(parents=True, exist_ok=True)
            self.python.symlink_to(sys.executable)

    def install(self, agent):
        """A stand-in CLI where the agent's own installer would put it."""
        exe = self.home / ".local/bin" / agent
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)

    def apply(self, *args, profile="mac"):
        """apply.main in this process; cwd is the home, so a relative-path write lands where a test looks."""
        argv = ["--profile", profile, "--stamp", "test", *args]
        out, err = io.StringIO(), io.StringIO()
        with (mock.patch.dict(os.environ, self.env, clear=True), contextlib.chdir(self.home),
              contextlib.redirect_stdout(out), contextlib.redirect_stderr(err)):
            code = apply.main(argv)
        return subprocess.CompletedProcess(argv, code, out.getvalue(), err.getvalue())

    def script(self, *args, profile="mac"):
        return subprocess.run([sys.executable, "-B", str(APPLY), "--profile", profile, "--stamp", "test", *args],
                              capture_output=True, text=True, env=self.env, check=False, cwd=self.home)

    def settings(self, data=None):
        path = self.home / ".claude/settings.json"
        path.parent.mkdir(exist_ok=True)
        if data is not None:
            path.write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def commands(self, event):
        data = json.loads(self.settings().read_text())
        return [h["command"] for g in data["hooks"].get(event, []) for h in g["hooks"]]

    def backups(self, directory):
        return list(directory.glob("*.pre-bootstrap.*"))

    def pack_profiles(self, data, name="50-pack-profiles.json"):
        """Stand in for utils/lib/packs.sh linking a pack's harness/profiles.json into harness.d."""
        dropins = self.home / ".config/bootstrap/harness.d"
        dropins.mkdir(parents=True, exist_ok=True)
        (dropins / name).write_text(data if isinstance(data, str) else json.dumps(data))


class CodexLintTests(HarnessCase):
    def test_codex_edit_check_is_installed_once(self):
        profile = self.home / ".codex"
        profile.mkdir()
        path = profile / "hooks.json"
        other = {"hooks": [{"type": "command", "command": "/bin/true"}]}
        path.write_text(json.dumps({"hooks": {"PostToolUse": [other]}}))

        result = self.apply("codex.lint")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("/hooks", result.stdout)
        groups = json.loads(path.read_text())["hooks"]["PostToolUse"]
        self.assertEqual(len(groups), 2)
        self.assertIn(other, groups)
        owned = next(group for group in groups if group != other)
        self.assertEqual(owned["matcher"], "^apply_patch$")
        self.assertTrue(owned["hooks"][0]["command"].endswith("skills/hooks/edit_check.py"))
        before = path.read_bytes()
        self.assertEqual(self.apply("codex.lint").returncode, 0)
        self.assertEqual(path.read_bytes(), before)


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


# class GateTests(HarnessCase):
#     def gate_answer(self, command, gh):
#         payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": gh}})
#         return subprocess.run(["/bin/sh", "-c", command], input=payload, capture_output=True,
#                               text=True, check=False, cwd="/")
#
#     def test_claude_registration_blocks_merges_and_allows_reads(self):
#         self.settings()
#         self.assertEqual(self.apply("claude.gate").returncode, 0)
#         group = json.loads(self.settings().read_text())["hooks"]["PreToolUse"][0]
#         hook = group["hooks"][0]
#         # Claude Code runs a PreToolUse call whose hook timed out or crashed unless this is set.
#         self.assertEqual((hook["timeout"], hook["onFailure"]), (5, "block"))
#         self.assertEqual(self.gate_answer(hook["command"], "gh pr merge 1").returncode, 2)
#         self.assertEqual(self.gate_answer(hook["command"], "gh pr view 1").returncode, 0)
#
#     def test_claude_matcher_runs_the_gate_only_for_calls_it_reads(self):
#         self.settings()
#         self.apply("claude.gate")
#         matcher = re.compile(json.loads(self.settings().read_text())["hooks"]["PreToolUse"][0]["matcher"])
#         spec = importlib.util.spec_from_file_location("merge_gate", GATE)
#         assert spec and spec.loader
#         gate = importlib.util.module_from_spec(spec)
#         spec.loader.exec_module(gate)
#         # Claude names MCP tools mcp__<server>__<tool>; plugin servers add a plugin_ prefix.
#         for name in sorted(gate.MCP_KNOWN):
#             for tool in (f"mcp__github__{name}", f"mcp__plugin_gh_github__{name}", f"mcp__gh__github_{name}"):
#                 self.assertTrue(matcher.search(tool), tool)
#         self.assertTrue(matcher.search("Bash"))
#         for tool in ("Read", "Edit", "Grep", "mcp__github__get_pull_request", "mcp__memory__read_graph",
#                      "mcp__github__merge_pull_request_status", "BashOutput"):
#             self.assertFalse(matcher.search(tool), tool)
#
#     def test_claude_stale_worktree_is_repointed_without_duplicating(self):
#         stale = {"matcher": "^(Bash|mcp__.*)$", "hooks": [{
#             "type": "command", "command": "python3 /old/worktree/hooks/merge-gate.py", "timeout": 5}]}
#         foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/bin/true"}]}
#         path = self.settings({"hooks": {"PreToolUse": [foreign, stale]}})
#         self.assertIn("DRIFT", self.apply("--check", "claude.gate").stdout)
#         self.apply("claude.gate")
#         groups = json.loads(path.read_text())["hooks"]["PreToolUse"]
#         self.assertEqual(len(groups), 3)
#         self.assertEqual(groups[0], foreign)
#         self.assertIn(str(GATE_ENTRY), groups[1]["hooks"][0]["command"])
#         self.assertIn("worktree-guard", groups[2]["hooks"][0]["command"])
#         self.assertEqual(self.apply("--check", "claude.gate").returncode, 0)
#
#     def test_the_edit_guard_sits_beside_the_gate_and_is_idempotent(self):
#         self.settings()
#         self.assertEqual(self.apply("claude.gate").returncode, 0)
#         groups = json.loads(self.settings().read_text())["hooks"]["PreToolUse"]
#         guard = next(g for g in groups if "worktree-guard" in g["hooks"][0]["command"])
#         self.assertEqual(guard["matcher"], "^(Edit|Write|MultiEdit)$")
#         self.assertEqual((guard["hooks"][0]["timeout"], guard["hooks"][0]["onFailure"]), (5, "block"))
#         before = self.settings().read_bytes()
#         self.apply("claude.gate", "--stamp", "again")
#         self.assertEqual(self.settings().read_bytes(), before)
#         self.assertEqual(self.apply("--check", "claude.gate").returncode, 0)
#
#     def test_codex_registration_answers_deny_and_allow_and_is_idempotent(self):
#         codex = self.home / ".codex"
#         codex.mkdir()
#         (codex / "hooks.json").write_text(json.dumps({"description": "mine", "hooks": {"Stop": []}}))
#         result = self.apply("codex.gate")
#         self.assertIn("/hooks", result.stdout)
#         data = json.loads((codex / "hooks.json").read_text())
#         self.assertEqual((data["description"], data["hooks"]["Stop"]), ("mine", []))
#         command = data["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
#         denied = self.gate_answer(command, "gh pr merge 1")
#         self.assertEqual(json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
#         self.assertEqual(self.gate_answer(command, "gh pr view 1").stdout.strip(), "")
#         guard = data["hooks"]["PreToolUse"][1]
#         self.assertEqual(guard["matcher"], "^(apply_patch|Edit|Write|MultiEdit)$")
#         self.assertIn("worktree-guard", guard["hooks"][0]["command"])
#         before = (codex / "hooks.json").read_bytes()
#         self.apply("codex.gate", "--stamp", "again")
#         self.assertEqual((codex / "hooks.json").read_bytes(), before)
#
#     def test_an_installed_agent_gets_its_gate_before_its_first_launch(self):
#         for agent in ("claude", "codex", "devin", "opencode"):
#             self.install(agent)
#         self.assertIn("MISSING  claude.root", self.apply("--check").stdout)
#         result = self.apply()
#         self.assertEqual(result.returncode, 0, result.stdout)
#         self.assertIn(str(GATE_ENTRY), (self.home / ".claude/settings.json").read_text())
#         self.assertIn("merge-gate", (self.home / ".codex/hooks.json").read_text())  # via its adapter script
#         self.assertIn(str(GATE_ENTRY), (self.home / ".config/devin/config.json").read_text())
#         self.assertTrue((self.home / ".config/opencode/plugins/merge-gate.ts").is_symlink())
#         self.assertFalse((self.home / ".omp").exists(), "omp is not installed here")
#         self.assertEqual(self.apply("--check", "claude", "codex", "devin", "opencode").returncode, 0)
#
#     def test_dry_run_creates_no_root_for_an_installed_agent(self):
#         self.install("claude")
#         self.assertIn("would    claude.root", self.apply("--dry-run", "claude").stdout)
#         self.assertFalse((self.home / ".claude").exists())
#
#     def test_default_run_skips_every_harness_that_is_not_installed(self):
#         self.settings()
#         result = self.apply("--check")
#         self.assertIn("skip     codex.gate", result.stdout)
#         self.assertIn("skip     omp.gate", result.stdout)
#         self.assertFalse((self.home / ".codex").exists() or (self.home / ".omp").exists())
#
#     def test_opencode_wrong_link_is_repointed_and_a_real_file_is_kept(self):
#         plugins = self.home / ".config/opencode/plugins"
#         plugins.mkdir(parents=True)
#         (plugins / "merge-gate.ts").symlink_to("/tmp/not-the-adapter.ts")
#         self.assertIn("DRIFT", self.apply("--check", "opencode.gate").stdout)
#         self.assertEqual(self.apply("opencode.gate").returncode, 0)
#         self.assertEqual((plugins / "merge-gate.ts").resolve(), (ADAPTERS / "opencode/merge-gate.ts").resolve())
#         (plugins / "merge-gate.ts").unlink()
#         (plugins / "merge-gate.ts").write_text("// mine\n")
#         self.assertEqual(self.apply("opencode.gate").returncode, 1)
#         self.assertEqual((plugins / "merge-gate.ts").read_text(), "// mine\n")
#
#     def test_omp_extension_link(self):
#         (self.home / ".omp/agent").mkdir(parents=True)
#         self.assertEqual(self.apply("omp.gate").returncode, 0)
#         link = self.home / ".omp/agent/extensions/merge-gate.ts"
#         self.assertEqual(link.resolve(), (ADAPTERS / "omp/merge-gate.ts").resolve())
#         self.assertEqual(self.apply("--check", "omp.gate").returncode, 0)
#
#     def test_omp_reply_link_reaches_every_profile_and_a_stale_one_is_repointed(self):
#         self.install("omp")
#         self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
#         extensions = self.home / ".omp/agent/extensions"
#         extensions.mkdir(parents=True)
#         (extensions / "reply-gate.js").symlink_to("/tmp/not-the-adapter.js")
#         self.assertIn("DRIFT", self.apply("--check", "omp.reply").stdout)
#         self.assertEqual(self.apply("omp.reply").returncode, 0)
#         links = [self.home / p / "extensions/reply-gate.js" for p in (".omp/agent", ".omp/profiles/work/agent")]
#         self.assertEqual({link.resolve() for link in links}, {(ADAPTERS / "omp/reply-gate.js").resolve()})
#         self.assertEqual(self.apply("--check", "omp.reply").returncode, 0)
#
#     def test_omp_notify_link_is_mac_only(self):
#         (self.home / ".omp/agent").mkdir(parents=True)
#         link = self.home / ".omp/agent/extensions/wezterm-notify.js"
#         self.assertEqual(self.apply("omp.notify", profile="wsl").returncode, 0)
#         self.assertFalse(link.exists())
#         self.assertEqual(self.apply("omp.notify").returncode, 0)
#         self.assertEqual(link.resolve(), (REPO / "wezterm/omp/wezterm-notify.js").resolve())
#
#     def test_omp_herdr_link_reaches_every_profile_on_mac_and_wsl(self):
#         # Herdr has no OMP screen manifest, so every OMP profile in a Herdr pane needs the reporter.
#         self.install("omp")
#         self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
#         links = [self.home / p / "extensions/herdr-state.js" for p in (".omp/agent", ".omp/profiles/work/agent")]
#         self.assertEqual(self.apply("omp.herdr", profile="wsl").returncode, 0)
#         self.assertEqual({link.resolve() for link in links}, {(REPO / "wezterm/omp/herdr-state.js").resolve()})
#         for link in links:
#             link.unlink()
#         self.assertEqual(self.apply("omp.herdr").returncode, 0)
#         self.assertEqual({link.resolve() for link in links}, {(REPO / "wezterm/omp/herdr-state.js").resolve()})
#         self.assertEqual(self.apply("--check", "omp.herdr").returncode, 0)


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


# class DevinTests(HarnessCase):
#     def devin(self, data):
#         path = self.home / ".config/devin/config.json"
#         path.parent.mkdir(parents=True)
#         path.write_text(json.dumps(data))
#         return path
#
#     @pytest.mark.pure
#     def test_default_apply_disables_devin_attribution(self):
#         self.install("devin")
#         result = self.apply()
#         self.assertEqual(result.returncode, 0, result.stdout)
#         path = self.home / ".config/devin/config.json"
#         self.assertIs(json.loads(path.read_text()).get("attribution"), False)
#         before = path.read_bytes()
#         self.assertEqual(self.apply().returncode, 0)
#         self.assertEqual(path.read_bytes(), before)
#
#     @pytest.mark.pure
#     def test_devin_attribution_drift_and_repair_preserve_other_settings(self):
#         unrelated = {"agent": {"model": "keep"}, "hooks": {"Stop": [
#             {"hooks": [{"type": "command", "command": "/owned/status"}]}]}}
#         path = self.devin(unrelated)
#         for override, label in (({}, "MISSING"), ({"attribution": True}, "DRIFT"),
#                                 ({"attribution": 0}, "DRIFT")):
#             with self.subTest(override=override):
#                 path.write_text(json.dumps({**unrelated, **override}))
#                 before = path.read_bytes()
#                 check = self.apply("--check", "devin.attribution")
#                 self.assertEqual(check.returncode, 1)
#                 self.assertIn(f"{label:8} devin.attribution", check.stdout)
#                 self.assertEqual(path.read_bytes(), before)
#                 dry = self.apply("--dry-run", "devin.attribution")
#                 self.assertEqual(dry.returncode, 0)
#                 self.assertIn("would    devin.attribution", dry.stdout)
#                 self.assertEqual(path.read_bytes(), before)
#                 self.assertEqual(self.apply("devin.attribution").returncode, 0)
#                 self.assertEqual(json.loads(path.read_text()), {**unrelated, "attribution": False})
#                 self.assertEqual(self.apply("--check", "devin.attribution").returncode, 0)
#                 before, backups = path.read_bytes(), self.backups(path.parent)
#                 self.assertEqual(self.apply("devin.attribution", "--stamp", "again").returncode, 0)
#                 self.assertEqual(path.read_bytes(), before)
#                 self.assertEqual(self.backups(path.parent), backups)
#
#     @pytest.mark.pure
#     def test_devin_imports_turn_off_opencode_and_keep_other_providers(self):
#         path = self.devin({})
#         for current, label, after in (
#                 ({}, "MISSING", {"opencode": False}),
#                 ({"read_config_from": {"cursor": False}}, "MISSING", {"cursor": False, "opencode": False}),
#                 ({"read_config_from": {"opencode": True, "zed": True}}, "DRIFT", {"opencode": False, "zed": True})):
#             with self.subTest(current=current):
#                 path.write_text(json.dumps({"agent": {"model": "keep"}, **current}))
#                 check = self.apply("--check", "devin.imports")
#                 self.assertEqual(check.returncode, 1)
#                 self.assertIn(f"{label:8} devin.imports", check.stdout)
#                 self.assertEqual(self.apply("devin.imports").returncode, 0)
#                 self.assertEqual(json.loads(path.read_text()), {"agent": {"model": "keep"}, "read_config_from": after})
#                 self.assertEqual(self.apply("--check", "devin.imports").returncode, 0)
#         path.write_text(json.dumps({"read_config_from": "all"}))
#         before = path.read_bytes()
#         result = self.apply("devin.imports")
#         self.assertEqual(result.returncode, 1)
#         self.assertIn("conflict devin.imports", result.stdout)
#         self.assertEqual(path.read_bytes(), before)
#
#     def test_devin_gate_uses_devin_tool_names_and_blocks_with_exit_2(self):
#         # red-first: exempt preservation; Devin's registration must still block with exit 2 behind the filter.
#         path = self.devin({})
#         self.apply("devin.gate")
#         group = json.loads(path.read_text())["hooks"]["PreToolUse"][0]
#         self.assertEqual(group["matcher"], "^(exec|write_to_process|mcp_call_tool|mcp__.*)$")
#         payload = json.dumps({"tool_name": "exec", "tool_input": {"command": "gh pr merge 1"}})
#         answer = subprocess.run(["/bin/sh", "-c", group["hooks"][0]["command"]], input=payload,
#                                 capture_output=True, text=True, check=False, cwd="/")
#         self.assertEqual(answer.returncode, 2, answer.stderr)
#         guard = json.loads(path.read_text())["hooks"]["PreToolUse"][1]
#         self.assertEqual(guard["matcher"], "^(edit|write|apply_patch)$")
#         self.assertEqual(guard["hooks"][0]["command"], str(REPO / "skills/hooks/worktree-guard.py"))
#         self.assertTrue(os.access(REPO / "skills/hooks/worktree-guard.py", os.X_OK))


# class AvTests(HarnessCase):
#     """av reaches each harness its own way; the keys that wire each one in are owned here."""
#
#     def hooks(self, path, event):
#         return [h["command"] for g in json.loads(path.read_text())["hooks"].get(event, []) for h in g["hooks"]]
#
#     @pytest.mark.pure
#     def test_devin_reports_and_takes_requests_on_its_lifecycle_events(self):
#         path = self.home / ".config/devin/config.json"
#         path.parent.mkdir(parents=True)
#         other = {"hooks": [{"type": "command", "command": "/opt/other"}]}
#         path.write_text(json.dumps({"hooks": {"Stop": [other]}}))
#         self.assertEqual(self.apply("devin.av").returncode, 0)
#         av = shlex.quote(str(self.home / ".local/bin/av")) + " hook agent --harness devin"
#         for event in ("SessionStart", "UserPromptSubmit", "SessionEnd"):
#             self.assertEqual(self.hooks(path, event), [av])
#         # Devin has no inbox: a blocked Stop is how it reads requests filed mid-turn.
#         self.assertEqual(self.hooks(path, "Stop"), ["/opt/other", av])
#         before = path.read_bytes()
#         self.assertIn("ok       devin.av", self.apply("devin.av", "--stamp", "again").stdout)
#         self.assertEqual(path.read_bytes(), before)
#
#     @pytest.mark.pure
#     def test_claude_takes_posts_without_holding_them_for_review(self):
#         path = self.settings({"crossSessionInbound": "hold", "model": "opus"})
#         self.assertIn("DRIFT    claude.inbound", self.apply("--check", "claude.inbound").stdout)
#         self.assertEqual(self.apply("claude.inbound").returncode, 0)
#         self.assertEqual(json.loads(path.read_text()), {"crossSessionInbound": "accept", "model": "opus"})
#         self.assertEqual(self.apply("--check", "claude.inbound").returncode, 0)
#
#     def test_omp_inbox_extension_links_into_every_profile(self):
#         self.install("omp")
#         self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
#         self.assertEqual(self.apply("omp.av").returncode, 0)
#         links = [self.home / p / "extensions/av-inbox.js" for p in (".omp/agent", ".omp/profiles/work/agent")]
#         self.assertEqual({link.resolve() for link in links}, {(REPO / "av/adapters/omp/av-inbox.js").resolve()})
#         self.assertEqual(self.apply("--check", "omp.av").returncode, 0)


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


# class DenyTests(HarnessCase):
#     def test_claude_secret_read_deny_is_added_once_beside_user_rules(self):
#         path = self.settings({"permissions": {"deny": ["Bash(rm:*)"], "allow": ["Bash(ls)"]}})
#         self.apply("claude.deny")
#         self.apply("claude.deny", "--stamp", "again")
#         permissions = json.loads(path.read_text())["permissions"]
#         self.assertEqual(permissions["deny"], ["Bash(rm:*)", "Read(~/.config/manicode/credentials.json)",
#                                                "Read(~/.config/secrets/**)", "Read(~/.config/sops/**)",
#                                                "Edit(~/.config/secrets/**)", "Edit(~/.config/sops/**)"])
#         self.assertEqual(permissions["allow"], ["Bash(ls)"])
#
#     def test_check_reports_a_removed_secret_read_deny(self):
#         path = self.settings({})
#         self.apply("claude.deny")
#         self.settings({**json.loads(path.read_text()), "permissions": {"deny": []}})
#         result = self.apply("--check", "claude.deny")
#         self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
#         self.assertIn("MISSING  claude.deny", result.stdout)
#
#     def test_devin_secret_deny_covers_reads_and_writes_beside_user_rules(self):
#         config = self.home / ".config/devin/config.json"
#         config.parent.mkdir(parents=True)
#         config.write_text(json.dumps({"permissions": {"deny": ["Exec(rm)"], "allow": ["Exec(git)"]}}))
#         self.apply("devin.deny")
#         self.apply("devin.deny", "--stamp", "again")
#         permissions = json.loads(config.read_text())["permissions"]
#         self.assertEqual(permissions["deny"], ["Exec(rm)", "Read(~/.config/manicode/credentials.json)",
#                                                "Read(~/.config/secrets/**)", "Read(~/.config/sops/**)",
#                                                "Write(~/.config/secrets/**)", "Write(~/.config/sops/**)"])
#         self.assertEqual(permissions["allow"], ["Exec(git)"])
#
#     def test_check_reports_a_removed_devin_secret_deny(self):
#         config = self.home / ".config/devin/config.json"
#         config.parent.mkdir(parents=True)
#         config.write_text(json.dumps({"permissions": {"deny": ["Read(~/.config/secrets/**)"]}}))
#         result = self.apply("--check", "devin.deny")
#         self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
#         self.assertIn("MISSING  devin.deny", result.stdout)
#
#     def test_opencode_rules_append_after_user_rules_and_rerun_changes_nothing(self):
#         config = self.home / ".config/opencode/opencode.json"
#         config.parent.mkdir(parents=True)
#         user = {"action": "external_directory", "resource": "*", "effect": "ask"}
#         config.write_text(json.dumps({"permissions": [user]}))
#         self.apply("opencode.permissions")
#         rules = json.loads(config.read_text())["permissions"]
#         self.assertEqual(rules[0], user)
#         # Freebuff's sign-in token is one file, which its local build keeps out of the Keychain (BOM.md).
#         self.assertEqual(rules[-3], {"action": "read", "effect": "deny",
#                                      "resource": str(self.home / ".config/manicode/credentials.json")})
#         # The age key unlocks every store, so it is denied beside them.
#         self.assertEqual(rules[-2:], [{"action": "read", "resource": str(self.home / f".config/{name}/*"), "effect": "deny"}
#                                       for name in ("secrets", "sops")])
#         skills = {"action": "external_directory", "resource": str(REPO / "skills/*"), "effect": "allow"}
#         self.assertEqual(rules[1], skills)
#         self.assertEqual(rules[2], {**skills, "action": "read"})
#         self.assertEqual(self.apply("--check", "opencode.permissions").returncode, 0)
#         before = config.read_bytes()
#         self.apply("opencode.permissions")
#         self.assertEqual(config.read_bytes(), before)
#
#
#     def test_opencode_provider_is_whole_entry_owned_and_follows_the_link(self):
#         config = self.home / ".config/opencode/opencode.json"
#         config.parent.mkdir(parents=True)
#         config.write_text(json.dumps({"providers": {"other": {"name": "kept"}}}))
#         self.assertNotIn("opencode.provider", self.apply("--check", "opencode.provider").stdout)
#         link = self.home / ".local/bin/qwen-38"
#         link.parent.mkdir(parents=True, exist_ok=True)
#         link.symlink_to(REPO / "llm/local_llm.py")
#         self.assertIn("MISSING  opencode.provider", self.apply("--check", "opencode.provider").stdout)
#         self.apply("opencode.provider", profile="wsl")
#         self.assertIn("llamacpp", config.read_text())
#         config.write_text(json.dumps({"providers": {"other": {"name": "kept"}}}))
#         self.apply("opencode.provider")
#         providers = json.loads(config.read_text())["providers"]
#         self.assertEqual(providers["other"], {"name": "kept"})
#         self.assertEqual(providers["llamacpp"]["models"]["qwen-38"]["limit"]["context"], 131072)
#         self.assertNotIn("id", providers["llamacpp"])
#         providers["llamacpp"]["settings"]["baseURL"] = "http://elsewhere/v1"
#         config.write_text(json.dumps({"providers": providers}))
#         self.assertIn("DRIFT    opencode.provider", self.apply("--check", "opencode.provider").stdout)
#         self.apply("opencode.provider")
#         self.assertEqual(self.apply("--check", "opencode.provider").returncode, 0)
#
#     def test_opencode_provider_uses_the_saved_tailnet_endpoint(self):
#         link = self.home / ".local/bin/qwen-38"
#         link.parent.mkdir(parents=True, exist_ok=True)
#         link.symlink_to(REPO / "llm/local_llm.py")
#         endpoint = self.home / ".config/local-llm/endpoint"
#         endpoint.parent.mkdir(parents=True)
#         endpoint.write_text("https://qwen.tailnet.ts.net\n")
#         config = self.home / ".config/opencode/opencode.json"
#         config.parent.mkdir(parents=True)
#         config.write_text("{}")
#         self.apply("opencode.provider")
#         providers = json.loads(config.read_text())["providers"]
#         self.assertEqual(providers["llamacpp"]["settings"]["baseURL"], "http://127.0.0.1:8089/v1")
#         self.assertEqual(providers["llamacpp-remote"]["settings"]["baseURL"], "https://qwen.tailnet.ts.net/v1")
#         endpoint.unlink()
#         self.assertEqual(self.apply("opencode.provider").returncode, 0)
#         self.assertNotIn("llamacpp-remote", json.loads(config.read_text())["providers"])


# class CodexNotifyTests(HarnessCase):
#     def setUp(self):
#         super().setUp()
#         self.codex = self.home / ".codex"
#         self.codex.mkdir()
#         self.hooks = self.codex / "hooks.json"
#
#     def test_wsl_lifecycle_hooks_keep_personal_entries_and_modes(self):
#         self.hooks.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "personal"}]}]}}))
#         self.hooks.chmod(0o640)
#         self.apply("codex.notify", profile="wsl")
#         hooks = json.loads(self.hooks.read_text())["hooks"]
#         self.assertEqual(set(hooks), {"UserPromptSubmit", "Interrupt", "Stop", "PermissionRequest"})
#         self.assertEqual(hooks["Stop"][0]["hooks"][0]["command"], "personal")
#         self.assertEqual(hooks["Interrupt"][0]["hooks"][0]["timeout"], 3)
#         self.assertEqual(self.hooks.stat().st_mode & 0o777, 0o640)
#         backup = self.codex / "hooks.json.pre-bootstrap.test"
#         self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
#
#     def test_inline_config_hooks_are_preserved_and_no_json_source_is_added(self):
#         (self.codex / "config.toml").write_text("[hooks]\nStop = []\n")
#         result = self.apply("codex", profile="wsl")
#         self.assertIn("inline hooks", result.stdout)
#         self.assertFalse(self.hooks.exists())
#
#     def test_mac_permission_hook_joins_personal_entries(self):
#         personal = {"hooks": [{"type": "command", "command": "personal"}]}
#         self.hooks.write_text(json.dumps({"hooks": {"PermissionRequest": [personal]}}))
#         self.assertIn("MISSING  codex.notify", self.apply("--check", "codex.notify").stdout)
#         self.apply("codex.notify")
#         hooks = json.loads(self.hooks.read_text())["hooks"]
#         self.assertEqual(set(hooks), {"PermissionRequest"})
#         ours = hooks["PermissionRequest"][1]["hooks"][0]
#         self.assertEqual(hooks["PermissionRequest"][0], personal)
#         self.assertTrue(ours["command"].endswith(str(REPO / "wezterm/codex_hook.py")), ours)
#         self.assertEqual(ours["timeout"], 5)
#         self.assertEqual(self.apply("--check", "codex.notify").returncode, 0)
#
#     def test_mac_config_notify_is_checked_never_written(self):
#         config = self.codex / "config.toml"
#         config.write_text('notify = ["/other/client", "turn-ended"]\nmodel = "keep"\n')
#         before = config.read_bytes()
#         result = self.apply("codex.notify")
#         self.assertEqual(result.returncode, 0)
#         self.assertIn("note     codex.config_notify", result.stdout)
#         self.assertIn("DRIFT    codex.config_notify", self.apply("--check", "codex.notify").stdout)
#         self.assertEqual(config.read_bytes(), before)
#         want = str(self.home / ".local/bin/wezterm-notify-codex")
#         config.write_text(f'notify = ["{want}", "--then", "/other/client"]\n')
#         self.assertEqual(self.apply("--check", "codex.notify").returncode, 0)
#
#     def test_a_concurrent_writer_is_never_overwritten(self):
#         self.hooks.write_text("{}\n")
#         create = harnesslib.tempfile.mkstemp
#
#         def concurrent(*args, **kwargs):
#             result = create(*args, **kwargs)
#             self.hooks.write_text('{"description":"concurrent writer"}\n')
#             return result
#
#         with mock.patch.object(harnesslib.tempfile, "mkstemp", side_effect=concurrent):
#             with self.assertRaisesRegex(harnesslib.Conflict, "changed during the merge"):
#                 harnesslib.save(self.hooks, {"hooks": {}}, b"{}\n", "test")
#         self.assertEqual(json.loads(self.hooks.read_text()), {"description": "concurrent writer"})
#         self.assertEqual(list(self.codex.glob(".hooks.json.*")), [])


# class CodexProviderTests(HarnessCase):
#     def setUp(self):
#         super().setUp()
#         self.codex = self.home / ".codex"
#         self.codex.mkdir()
#         self.config = self.codex / "config.toml"
#         self.profile = self.codex / "local-qwen.config.toml"
#         self.link = self.home / ".local/bin/qwen-38"
#         self.link.parent.mkdir(parents=True, exist_ok=True)
#
#     def opt_in(self):
#         self.link.symlink_to(REPO / "llm/local_llm.py")
#
#     def test_provider_follows_the_qwen_38_link(self):
#         self.assertNotIn("codex.provider", self.apply("--check", "codex.provider").stdout)
#         self.opt_in()
#         self.assertIn("MISSING  codex.provider", self.apply("--check", "codex.provider").stdout)
#         self.apply("codex.provider")
#         data = tomllib.loads(self.config.read_text())
#         provider = data["model_providers"]["llamacpp"]
#         self.assertEqual(provider["base_url"], "http://127.0.0.1:8089/v1")
#         self.assertEqual(provider["wire_api"], "responses")
#         self.assertFalse(provider["requires_openai_auth"])
#         self.assertNotIn("profiles", data)
#         self.assertEqual(self.profile.read_text(), 'model = "qwen-38"\nmodel_provider = "llamacpp"\n')
#         self.assertEqual(self.apply("--check", "codex.provider").returncode, 0)
#
#     def test_provider_uses_the_saved_tailnet_endpoint(self):
#         self.opt_in()
#         endpoint = self.home / ".config/local-llm/endpoint"
#         endpoint.parent.mkdir(parents=True)
#         endpoint.write_text("https://qwen.tailnet.ts.net\n")
#         self.config.parent.mkdir(parents=True, exist_ok=True)
#         self.apply("codex.provider")
#         providers = tomllib.loads(self.config.read_text())["model_providers"]
#         self.assertEqual(providers["llamacpp"]["base_url"], "http://127.0.0.1:8089/v1")
#         self.assertEqual(providers["llamacpp-remote"]["base_url"], "https://qwen.tailnet.ts.net/v1")
#         self.assertEqual((self.codex / "remote-qwen.config.toml").read_text(),
#                          'model = "qwen-38"\nmodel_provider = "llamacpp-remote"\n')
#         endpoint.unlink()
#         self.assertEqual(self.apply("codex.provider").returncode, 0)
#         self.assertNotIn("llamacpp-remote", tomllib.loads(self.config.read_text())["model_providers"])
#         self.assertFalse((self.codex / "remote-qwen.config.toml").exists())
#
#     def test_provider_keeps_user_tables_and_reports_drift(self):
#         self.opt_in()
#         self.config.write_text('model = "gpt-5"\n\n[model_providers.mine]\nname = "kept"\n\n[mcp_servers.x]\ncommand = "y"\n')
#         self.apply("codex.provider")
#         data = tomllib.loads(self.config.read_text())
#         self.assertEqual(data["model"], "gpt-5")
#         self.assertEqual(data["model_providers"]["mine"], {"name": "kept"})
#         self.assertEqual(data["mcp_servers"], {"x": {"command": "y"}})
#         self.config.write_text(self.config.read_text().replace("http://127.0.0.1:8089/v1", "http://elsewhere/v1"))
#         self.assertIn("DRIFT    codex.provider", self.apply("--check", "codex.provider").stdout)
#         self.apply("codex.provider")
#         data = tomllib.loads(self.config.read_text())
#         self.assertEqual(data["model_providers"]["llamacpp"]["base_url"], "http://127.0.0.1:8089/v1")
#         self.assertEqual(self.apply("--check", "codex.provider").returncode, 0)
#
#     def test_provider_keeps_an_unowned_remote_profile(self):
#         self.opt_in()
#         remote = self.codex / "remote-qwen.config.toml"
#         remote.write_text('model = "mine"\n')
#         result = self.apply("codex.provider")
#         self.assertIn("conflict", result.stdout)
#         self.assertEqual(remote.read_text(), 'model = "mine"\n')
#
#     def test_provider_replaces_its_own_block_without_duplicating(self):
#         self.opt_in()
#         self.config.write_text('[model_providers.llamacpp]\nname = "old"\nbase_url = "http://x/v1"\nextra = 1\n')
#         self.profile.write_text('model = "other"\n')
#         self.apply("codex.provider")
#         text = self.config.read_text()
#         data = tomllib.loads(text)
#         self.assertEqual(data["model_providers"]["llamacpp"]["base_url"], "http://127.0.0.1:8089/v1")
#         self.assertNotIn("extra", data["model_providers"]["llamacpp"])
#         self.assertEqual(text.count("[model_providers.llamacpp]"), 1)
#         self.assertEqual(self.profile.read_text(), 'model = "qwen-38"\nmodel_provider = "llamacpp"\n')
#         self.assertEqual(self.apply("--check", "codex.provider").returncode, 0)
#
#     def test_provider_removes_a_legacy_in_file_profile(self):
#         self.opt_in()
#         self.config.write_text('[profiles.local-qwen]\nmodel = "x"\n\n[profiles.other]\nmodel = "y"\n')
#         self.apply("codex.provider")
#         data = tomllib.loads(self.config.read_text())
#         self.assertNotIn("local-qwen", data["profiles"])
#         self.assertEqual(data["profiles"]["other"], {"model": "y"})
#         self.assertEqual(self.apply("--check", "codex.provider").returncode, 0)
#
#     def test_provider_leaves_an_unwritable_layout_alone(self):
#         self.opt_in()
#         before = 'model_providers = {llamacpp = {name = "inline"}}\n'
#         self.config.write_text(before)
#         result = self.apply("codex.provider")
#         self.assertEqual(result.returncode, 1, result.stdout)
#         self.assertIn("conflict codex.provider", result.stdout)
#         self.assertEqual(self.config.read_text(), before)
#         self.assertFalse(self.profile.exists())


# class OmpProviderTests(HarnessCase):
#     def setUp(self):
#         super().setUp()
#         # /opt/homebrew/bin leaves the test PATH with the agent CLIs it also holds, so yq gets a link.
#         bin_dir = self.home / "bin"
#         bin_dir.mkdir()
#         yq = shutil.which("yq")
#         assert yq is not None, "Mike Farah yq is required"
#         (bin_dir / "yq").symlink_to(yq)
#         self.env["PATH"] = f"{bin_dir}{os.pathsep}{self.env['PATH']}"
#         self.agent = self.home / ".omp/agent"
#         self.agent.mkdir(parents=True)
#         self.models = self.agent / "models.yml"
#
#     def opt_in(self):
#         link = self.home / ".local/bin/qwen-38"
#         link.parent.mkdir(parents=True, exist_ok=True)
#         link.symlink_to(REPO / "llm/local_llm.py")
#
#     def entry(self, path=None):
#         return json.loads(omp.yq_eval('.providers["llama.cpp"]', (path or self.models).read_text()))
#
#     def test_provider_follows_the_qwen_38_link(self):
#         self.assertNotIn("omp.provider", self.apply("--check", "omp.provider").stdout)
#         self.opt_in()
#         self.assertIn("MISSING  omp.provider", self.apply("--check", "omp.provider").stdout)
#         self.assertEqual(self.apply("omp.provider").returncode, 0)
#         self.assertEqual(self.entry(), {"baseUrl": "http://127.0.0.1:8089", "api": "openai-responses",
#                                         "auth": "none", "discovery": {"type": "llama.cpp"}})
#         self.assertEqual(self.apply("--check", "omp.provider").returncode, 0)
#
#     def test_provider_uses_the_saved_tailnet_endpoint(self):
#         self.opt_in()
#         endpoint = self.home / ".config/local-llm/endpoint"
#         endpoint.parent.mkdir(parents=True)
#         endpoint.write_text("https://qwen.tailnet.ts.net\n")
#         self.apply("omp.provider")
#         self.assertEqual(self.entry()["baseUrl"], "http://127.0.0.1:8089")
#         self.assertEqual(json.loads(omp.yq_eval('.providers["llama.cpp-remote"]', self.models.read_text()))["baseUrl"],
#                          "https://qwen.tailnet.ts.net")
#         endpoint.unlink()
#         self.assertEqual(self.apply("omp.provider").returncode, 0)
#         self.assertIsNone(json.loads(omp.yq_eval('.providers["llama.cpp-remote"]', self.models.read_text())))
#
#     def test_provider_keeps_user_providers_and_reports_drift(self):
#         self.opt_in()
#         self.models.write_text('providers:\n  other:\n    baseUrl: http://kept/v1\n')
#         self.apply("omp.provider")
#         providers = json.loads(omp.yq_eval(".providers", self.models.read_text()))
#         self.assertEqual(providers["other"], {"baseUrl": "http://kept/v1"})
#         # Edit through yq so the file stays valid YAML.
#         self.models.write_text(subprocess.run(
#             ["yq", "eval", '-o=yaml', '.providers["llama.cpp"].baseUrl = "http://elsewhere"', "-"],
#             input=self.models.read_text(), capture_output=True, text=True, check=True).stdout)
#         self.assertIn("DRIFT    omp.provider", self.apply("--check", "omp.provider").stdout)
#         self.apply("omp.provider")
#         self.assertEqual(self.entry()["baseUrl"], "http://127.0.0.1:8089")
#         self.assertEqual(self.apply("--check", "omp.provider").returncode, 0)
#
#     def test_provider_edits_models_yaml_when_that_is_the_file(self):
#         self.opt_in()
#         self.models.unlink(missing_ok=True)
#         alt = self.agent / "models.yaml"
#         alt.write_text("providers: {}\n")
#         self.assertEqual(self.apply("omp.provider").returncode, 0)
#         self.assertTrue(alt.exists())
#         self.assertFalse(self.models.exists())
#         self.assertEqual(json.loads(omp.yq_eval('.providers["llama.cpp"]', alt.read_text()))["api"],
#                          "openai-responses")
#
#     def test_provider_conflicts_on_invalid_yaml_and_a_missing_root_skips(self):
#         self.opt_in()
#         self.models.write_text("providers: [broken\n")
#         result = self.apply("omp.provider")
#         self.assertEqual(result.returncode, 1)
#         self.assertIn("conflict omp.provider", result.stdout)
#         self.assertEqual(self.models.read_text(), "providers: [broken\n")
#         shutil.rmtree(self.agent)
#         self.assertIn("skip     omp.provider", self.apply("omp.provider").stdout)
#
#     def test_provider_conflicts_without_yq(self):
#         self.opt_in()
#         self.models.write_text("providers: {}\n")
#         (self.home / "bin/yq").unlink()
#         self.env["PATH"] = f"{self.home / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin"
#         result = self.apply("omp.provider")
#         self.assertEqual(result.returncode, 1, result.stderr)
#         self.assertIn("conflict omp.provider", result.stdout)
#         self.assertNotIn("Traceback", result.stderr)
#         self.assertEqual(self.models.read_text(), "providers: {}\n")


# @pytest.mark.slow
# class OmpDefaultsTests(HarnessCase):
#     def setUp(self):
#         super().setUp()
#         bin_dir = self.home / "bin"
#         bin_dir.mkdir()
#         (bin_dir / "omp").symlink_to(HARNESS / "tests/fake_omp.py")
#         yq = shutil.which("yq")
#         assert yq is not None, "Mike Farah yq >=4.47.1 is required"
#         (bin_dir / "yq").symlink_to(yq)
#         self.env["PATH"] = f"{bin_dir}{os.pathsep}{self.env['PATH']}"
#         self.log = self.home / "omp.log"
#         self.config = self.home / ".omp/agent/config.yml"
#
#     def omp(self, *args):
#         env = dict(self.env, OMP_PROFILE="default")
#         subprocess.run([str(self.home / "bin/omp"), "config", *args], env=env, check=True, capture_output=True)
#
#     def keys(self, path=None):
#         return {".".join(path) for path in omp.present((path or self.config).read_text())}
#
#     def test_missing_keys_are_set_on_a_fresh_profile_and_rerun_writes_nothing(self):
#         result = self.apply("omp.defaults")
#         self.assertEqual(result.returncode, 0, result.stdout)
#         self.assertIn("changed  omp.defaults", result.stdout)
#         self.assertEqual(self.keys(), set(omp.wanted()) | {"modelRoles", "tools", "startup", "todo", "plan", "goal",
#                                                            "astEdit", "debug", "launch", "archive", "lsp", "browser", "task",
#                                                            "eval", "eval.tools"})
#         self.assertIn("approvalMode: yolo", self.config.read_text())
#         self.log.unlink()
#         again = self.apply("omp.defaults")
#         self.assertIn("ok       omp.defaults", again.stdout)
#         self.assertFalse(self.log.exists())
#
#     def test_existing_values_win_and_a_record_keeps_its_other_entries(self):
#         self.omp("set", "defaultThinkingLevel", "low")
#         self.omp("set", "modelRoles", '{"smol": "x/small"}')
#         self.assertEqual(self.apply("omp.defaults").returncode, 0)
#         text = self.config.read_text()
#         self.assertIn("defaultThinkingLevel: low", text)
#         self.assertIn("smol: x/small", text)
#         self.assertIn("default: anthropic/claude-sonnet-5-5", text)
#
#     def test_check_and_dry_run_report_missing_and_run_nothing(self):
#         self.config.parent.mkdir(parents=True)
#         self.config.write_text("startup:\n  quiet: false\n")
#         check = self.apply("--check", "omp.defaults")
#         self.assertEqual(check.returncode, 1)
#         self.assertIn("MISSING  omp.defaults", check.stdout)
#         self.assertNotIn("startup.quiet", check.stdout)
#         self.assertIn("would    omp.defaults", self.apply("--dry-run", "omp.defaults").stdout)
#         self.assertEqual(self.config.read_text(), "startup:\n  quiet: false\n")
#         self.assertFalse(self.log.exists())
#
#     def test_aliases_and_merge_keys_follow_yaml_precedence(self):
#         # Explicit keys win over a merge key; that row pins BOM.md's yq >=4.47.1 floor.
#         self.config.parent.mkdir(parents=True)
#         for text, missing in (
#             ("base: &base {quiet: false}\nstartup: *base\n", False),
#             ("base: &base {startup: {other: true}}\nstartup: {quiet: false}\n<<: *base\n", False),
#             ("base: &base {startup: {quiet: false}}\nstartup: {other: true}\n<<: *base\n", True),
#         ):
#             with self.subTest(text=text):
#                 self.config.write_text(text)
#                 result = self.apply("--check", "omp.defaults")
#                 self.assertIn("MISSING  omp.defaults", result.stdout)
#                 self.assertEqual("startup.quiet" in result.stdout, missing)
#                 self.assertEqual(self.config.read_text(), text)
#         self.assertFalse(self.log.exists())
#
#     def test_quoted_and_explicit_values_are_present_but_dotted_literals_are_not(self):
#         self.config.parent.mkdir(parents=True)
#         text = ('"start\\u0075p": {quiet: false}\n\'modelRoles\': {default: null}\n'
#                 'task: {maxRecursionDepth: 0}\ndefaultThinkingLevel: ""\n"tools.approvalMode": yolo\n')
#         self.config.write_text(text)
#         result = self.apply("--check", "omp.defaults")
#         for key in ("startup.quiet", "modelRoles.default", "task.maxRecursionDepth", "defaultThinkingLevel"):
#             self.assertNotIn(key, result.stdout)
#         self.assertIn("tools.approvalMode", result.stdout)
#         self.assertEqual(self.config.read_text(), text)
#         self.assertFalse(self.log.exists())
#
#     def test_invalid_yaml_conflicts_without_writes_in_every_mode(self):
#         self.config.parent.mkdir(parents=True)
#         for text in ('startup: [fixture-secret\n', '"fixture-secret"\n', "[]\n",
#                      "startup: *missing\n", "startup: {}\n---\ntask: {}\n"):
#             self.config.write_text(text)
#             for mode in ((), ("--check",), ("--dry-run",)):
#                 with self.subTest(text=text, mode=mode):
#                     result = self.apply(*mode, "omp.defaults")
#                     self.assertEqual(result.returncode, 1)
#                     self.assertIn("conflict omp.defaults", result.stdout)
#                     self.assertNotIn("fixture-secret", result.stdout + result.stderr)
#                     self.assertEqual(self.config.read_text(), text)
#         self.assertFalse(self.log.exists())
#
#     def test_unavailable_or_broken_yq_conflicts_before_any_omp_command(self):
#         for failure in (FileNotFoundError("fixture-secret"),
#                         subprocess.CalledProcessError(2, ["yq"], stderr="fixture-secret")):
#             with self.subTest(failure=failure), mock.patch("omp.subprocess.run", side_effect=failure) as parser:
#                 result = self.apply("omp.defaults")
#                 self.assertEqual(result.returncode, 1)
#                 self.assertIn("conflict omp.defaults", result.stdout)
#                 self.assertNotIn("fixture-secret", result.stdout + result.stderr)
#                 parser.assert_called_once()
#                 self.assertEqual(parser.call_args.args[0][0], "yq")
#                 self.assertFalse(self.config.exists())
#         self.assertFalse(self.log.exists())
#
#     def test_absent_omp_is_skip(self):
#         (self.home / "bin/omp").unlink()
#         result = self.apply("omp.defaults")
#         self.assertEqual(result.returncode, 0)
#         self.assertIn("skip     omp.defaults: omp is not installed", result.stdout)
#         self.assertFalse((self.home / ".omp").exists())
#
#     def test_a_pack_profile_gets_the_gate_but_never_the_defaults(self):
#         # The pack owns its profile's provider, model and effort; this repo only adds its guard.
#         gateway = self.home / ".omp/profiles/work/agent"
#         self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
#         # omp is installed (the fake on PATH), so the profile is created and gated on the first run.
#         self.assertEqual(self.apply("omp").returncode, 0)
#         link = gateway / "extensions/merge-gate.ts"
#         self.assertEqual(link.resolve(), (ADAPTERS / "omp/merge-gate.ts").resolve())
#         self.assertFalse((gateway / "config.yml").exists())
#         self.assertIn(f"ok       omp.gate: {link}", self.apply("--check", "omp.gate").stdout)
#
#     def test_defaults_alone_never_create_a_pack_profile(self):
#         # WSL runs omp.defaults on every run; that part never writes to pack profiles.
#         self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
#         self.assertEqual(self.apply("omp.defaults").returncode, 0)
#         self.assertFalse((self.home / ".omp/profiles/work/agent").exists())
#
#     def test_defaults_run_from_a_named_session_still_target_the_default_profile(self):
#         selected = self.home / ".omp/profiles/work/agent"
#         selected.mkdir(parents=True)
#         config = selected / "config.yml"
#         config.write_text("modelRoles:\n  default: work/model\n")
#         self.env["OMP_PROFILE"] = "work"
#         self.assertEqual(self.apply("omp.defaults").returncode, 0)
#         self.assertEqual(config.read_text(), "modelRoles:\n  default: work/model\n")
#         self.assertIn("task.maxRecursionDepth", self.keys())
#
#     def test_parser_reads_presence_from_flow_maps_comments_and_lists(self):
#         # one level of flow mapping, e.g. modelRoles: {default: x}
#         text = "# todo:\nmodelRoles: {default: a, \"smol\": b}\nlist:\n  - name: x\n'task':\n  maxRecursionDepth: 2\n"
#         self.assertEqual(omp.present(text), {("modelRoles",), ("modelRoles", "default"), ("modelRoles", "smol"),
#                                             ("list",), ("task",), ("task", "maxRecursionDepth")})


# class MalformedConfigTests(HarnessCase):
#     """A config in an unexpected shape is a reported conflict, never a traceback that stops later harnesses."""
#
#     def assert_conflict_and_untouched(self, result, part, path, before):
#         self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
#         self.assertIn(f"conflict {part}", result.stdout)
#         self.assertNotIn("Traceback", result.stderr)
#         self.assertEqual(path.read_text(), before)
#
#     def test_a_hook_group_that_is_not_an_object_is_a_conflict(self):
#         before = json.dumps({"hooks": {"Stop": ["x"]}})
#         path = self.settings(before)
#         self.assert_conflict_and_untouched(self.apply("claude.notify"), "claude.notify", path, before)
#
#     def test_an_opencode_rule_that_is_not_an_object_is_a_conflict(self):
#         path = self.home / ".config/opencode/opencode.json"
#         path.parent.mkdir(parents=True)
#         before = json.dumps({"permissions": ["x"]})
#         path.write_text(before)
#         self.assert_conflict_and_untouched(self.apply("opencode.permissions"), "opencode.permissions", path, before)
#
#     def test_invalid_codex_toml_is_a_conflict_and_later_harnesses_still_run(self):
#         config = self.home / ".codex/config.toml"
#         config.parent.mkdir()
#         config.write_text("notify = [")
#         self.settings({})
#         result = self.apply("codex", "claude.deny")
#         self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
#         self.assertIn("conflict codex.gate", result.stdout)
#         self.assertNotIn("Traceback", result.stderr)
#         self.assertIn("Read(~/.config/secrets/**)", self.settings().read_text())
#         self.assertEqual(config.read_text(), "notify = [")


# class SafetyTests(HarnessCase):
#     """cc-safety-net: one global npm install; each agent gets a hook or a link pointing at it."""
#
#     def guard(self):
#         """Lay out a global npm install: the package, and a bin link on PATH into its dist/bin."""
#         package = self.home / ".local/lib/node_modules/cc-safety-net"
#         for entry in ("dist/index.js", "dist/pi/index.js"):
#             (package / entry).parent.mkdir(parents=True, exist_ok=True)
#             (package / entry).write_text("export default () => {};\n")
#         (package / "package.json").write_text(json.dumps({"name": "cc-safety-net"}))
#         script = package / "dist/bin/cc-safety-net.js"
#         script.parent.mkdir(parents=True)
#         script.write_text('#!/bin/sh\necho "guard $*"\n')
#         script.chmod(0o755)
#         binary = self.home / ".local/bin/cc-safety-net"
#         binary.parent.mkdir(parents=True, exist_ok=True)
#         binary.symlink_to(script)
#         return package, binary
#
#     def hook_commands(self, path, event="PreToolUse"):
#         groups = json.loads(path.read_text())["hooks"][event]
#         return [(g.get("matcher"), h["command"]) for g in groups for h in g["hooks"]]
#
#     def test_no_global_install_is_a_skip_and_the_other_parts_still_apply(self):
#         self.settings({})
#         result = self.apply("claude")
#         self.assertEqual(result.returncode, 0, result.stdout)
#         self.assertIn("skip     claude.safety: cc-safety-net is not installed", result.stdout)
#         self.assertIn(str(GATE_ENTRY), self.settings().read_text())
#
#     def test_claude_hook_sits_beside_the_gate_covers_every_tool_and_is_idempotent(self):
#         _, binary = self.guard()
#         self.settings({})
#         self.assertEqual(self.apply("claude.gate", "claude.safety").returncode, 0)
#         hooks = self.hook_commands(self.settings())
#         self.assertIn((None, shlex.quote(str(binary)) + " hook --coding-cli"), hooks)
#         self.assertTrue(any(str(GATE_ENTRY) in command for _, command in hooks))
#         before = self.settings().read_bytes()
#         self.assertEqual(self.apply("--check", "claude.safety").returncode, 0)
#         self.apply("claude.safety", "--stamp", "again")
#         self.assertEqual(self.settings().read_bytes(), before)
#
#     def test_a_removed_hook_is_missing_and_a_moved_binary_is_drift(self):
#         _, binary = self.guard()
#         path = self.settings({})
#         self.apply("claude.safety")
#         path.write_text("{}")
#         result = self.apply("--check", "claude.safety")
#         self.assertEqual(result.returncode, 1)
#         self.assertIn("MISSING  claude.safety", result.stdout)
#         self.settings({"hooks": {"PreToolUse": [{"hooks": [
#             {"type": "command", "command": "/old/node/bin/cc-safety-net hook --coding-cli", "timeout": 30}]}]}})
#         self.assertIn("DRIFT    claude.safety", self.apply("--check", "claude.safety").stdout)
#         self.apply("claude.safety")
#         self.assertEqual(self.hook_commands(path), [(None, shlex.quote(str(binary)) + " hook --coding-cli")])
#
#     def test_codex_and_devin_hooks_use_their_own_flags(self):
#         _, binary = self.guard()
#         (self.home / ".codex").mkdir()
#         devin = self.home / ".config/devin"
#         devin.mkdir(parents=True)
#         self.assertEqual(self.apply("codex.safety", "devin.safety").returncode, 0)
#         guard = shlex.quote(str(binary))
#         self.assertEqual(self.hook_commands(self.home / ".codex/hooks.json"), [(None, guard + " hook --codex")])
#         self.assertEqual(self.hook_commands(devin / "config.json"), [(None, guard + " hook --devin")])
#         hook = json.loads((devin / "config.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]
#         answer = subprocess.run(["/bin/sh", "-c", hook["command"]], capture_output=True, text=True, check=False)
#         self.assertEqual(answer.stdout.strip(), "guard hook --devin")
#
#     def test_claude_and_devin_also_get_a_session_start_check_and_codex_does_not(self):
#         _, binary = self.guard()
#         self.settings({})
#         (self.home / ".codex").mkdir()
#         devin = self.home / ".config/devin"
#         devin.mkdir(parents=True)
#         self.assertEqual(self.apply("claude.safety", "codex.safety", "devin.safety").returncode, 0)
#         check = f"/bin/sh {shlex.quote(str(SAFETY_CHECK))} {shlex.quote(str(binary))}"
#         self.assertEqual(self.hook_commands(self.settings(), "SessionStart"), [(None, check + " --coding-cli")])
#         self.assertEqual(self.hook_commands(devin / "config.json", "SessionStart"), [(None, check + " --devin")])
#         # Codex skips a hook it has not been shown in /hooks, so a new registration there would be dead.
#         self.assertNotIn("SessionStart", json.loads((self.home / ".codex/hooks.json").read_text())["hooks"])
#         hook = json.loads((devin / "config.json").read_text())["hooks"]["SessionStart"][0]["hooks"][0]
#         self.assertEqual(hook["timeout"], 10)
#         answer = subprocess.run(["/bin/sh", "-c", hook["command"]], capture_output=True, text=True, check=False)
#         # The stand-in guard blocks nothing, so the registered command reaches it and warns.
#         self.assertIn("did not block", json.loads(answer.stdout)["hookSpecificOutput"]["additionalContext"])
#         before = self.settings().read_bytes()
#         self.assertEqual(self.apply("--check", "claude.safety", "devin.safety").returncode, 0)
#         self.apply("claude.safety", "--stamp", "again")
#         self.assertEqual(self.settings().read_bytes(), before)
#
#     def test_a_config_from_before_the_session_start_check_reports_it_missing(self):
#         _, binary = self.guard()
#         self.settings({"hooks": {"PreToolUse": [{"hooks": [
#             {"type": "command", "command": shlex.quote(str(binary)) + " hook --coding-cli", "timeout": 30}]}]}})
#         result = self.apply("--check", "claude.safety")
#         self.assertEqual(result.returncode, 1)
#         self.assertIn("MISSING  claude.safety", result.stdout)
#
#     def test_opencode_and_omp_link_the_package_entries(self):
#         package, _ = self.guard()
#         (self.home / ".config/opencode").mkdir(parents=True)
#         (self.home / ".omp/agent").mkdir(parents=True)
#         self.assertEqual(self.apply("opencode.safety", "omp.safety").returncode, 0)
#         opencode = self.home / ".config/opencode/plugins/cc-safety-net.js"
#         extension = self.home / ".omp/agent/extensions/cc-safety-net.js"
#         self.assertEqual(opencode.resolve(), (package / "dist/index.js").resolve())
#         self.assertEqual(extension.resolve(), (package / "dist/pi/index.js").resolve())
#         self.assertEqual(self.apply("--check", "opencode.safety", "omp.safety").returncode, 0)
#
#     def test_pack_profiles_get_the_guard_too(self):
#         _, binary = self.guard()
#         self.pack_profiles({"claude": ["~/.g-claude"], "omp": ["~/.omp/profiles/work/agent"]})
#         (self.home / ".g-claude").mkdir()
#         (self.home / ".omp/profiles/work/agent").mkdir(parents=True)
#         self.assertEqual(self.apply("claude.safety", "omp.safety").returncode, 0)
#         self.assertIn((None, shlex.quote(str(binary)) + " hook --coding-cli"),
#                       self.hook_commands(self.home / ".g-claude/settings.json"))
#         self.assertTrue((self.home / ".omp/profiles/work/agent/extensions/cc-safety-net.js").is_symlink())
#
#     def test_a_binary_outside_the_package_is_a_conflict(self):
#         binary = self.home / ".local/bin/cc-safety-net"
#         binary.parent.mkdir(parents=True, exist_ok=True)
#         binary.write_text("#!/bin/sh\n")
#         binary.chmod(0o755)
#         self.settings({})
#         result = self.apply("claude.safety")
#         self.assertEqual(result.returncode, 1, result.stdout)
#         self.assertIn("conflict claude.safety", result.stdout)


# class CliTests(HarnessCase):
#     def test_the_script_exits_1_on_drift_and_0_once_applied(self):
#         # red-first: exempt pins the script's exit status, which in-process apply calls no longer reach
#         self.settings("{}")
#         check = self.script("--check", "claude.notify")
#         self.assertEqual(check.returncode, 1)
#         self.assertIn("MISSING", check.stdout)
#         self.assertEqual(self.script("claude.notify").returncode, 0)
#
#     def test_a_bad_argument_exits_nonzero_naming_it(self):
#         # red-first: exempt pins the script's SystemExit handling, which in-process calls bypass
#         bad = self.script("nope")
#         self.assertEqual((bad.returncode, bad.stderr), (1, "unknown part: nope\n"))
#         self.assertEqual(self.script("--check", "--dry-run").returncode, 2)


if __name__ == "__main__":
    unittest.main()
