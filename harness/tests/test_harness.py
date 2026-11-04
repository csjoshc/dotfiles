"""harness/apply.py owns its keys in each harness config and leaves everything else alone."""
import json
import os
import shlex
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
ADAPTERS = REPO / "skills/hooks/adapters"
MATCHER = "^(permission_prompt|elicitation_dialog|elicitation_url_dialog|agent_needs_input)$"
ROOTS = ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "XDG_CONFIG_HOME", "PI_CODING_AGENT_DIR")
AGENTS = ("claude", "codex", "devin", "opencode", "omp")
sys.path.insert(0, str(HARNESS))
import harnesslib  # noqa: E402
import omp  # noqa: E402


class HarnessCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="harness home ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.env = {k: v for k, v in os.environ.items() if k not in ROOTS}
        self.env["HOME"] = str(self.home)
        # A real agent CLI on PATH counts as installed and would create its root in the throwaway home.
        path = self.env.get("PATH", "").split(os.pathsep)
        hidden = (*AGENTS, "cc-safety-net")  # a real global guard would be found instead of the test's
        self.env["PATH"] = os.pathsep.join(d for d in path if not any((Path(d) / a).exists() for a in hidden))

    def install(self, agent):
        """A stand-in CLI where the agent's own installer would put it."""
        exe = self.home / ".local/bin" / agent
        exe.parent.mkdir(parents=True, exist_ok=True)
        exe.write_text("#!/bin/sh\nexit 0\n")
        exe.chmod(0o755)

    def apply(self, *args, profile="mac"):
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
        """Stand in for lib/packs.sh linking a pack's harness/profiles.json into harness.d."""
        dropins = self.home / ".config/bootstrap/harness.d"
        dropins.mkdir(parents=True, exist_ok=True)
        (dropins / name).write_text(data if isinstance(data, str) else json.dumps(data))


class ClaudeNotifyTests(HarnessCase):
    def notify(self, state):
        return shlex.quote(str(self.home / ".local/bin/wezterm-notify")) + " " + state

    def test_missing_config_dir_is_skipped_and_nothing_is_created(self):
        result = self.apply("claude.notify")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("skip", result.stdout)
        self.assertFalse((self.home / ".claude").exists())

    def test_empty_settings_get_every_mac_hook_with_this_home(self):
        self.settings("{}")
        self.assertEqual(self.apply("claude.notify").returncode, 0)
        self.assertEqual(self.commands("Notification"), [self.notify("waiting")])
        self.assertEqual(self.commands("Stop"), [self.notify("done")])
        self.assertEqual(self.commands("StopFailure"), [self.notify("error")])
        self.assertEqual(len(self.backups(self.home / ".claude")), 1)

    def test_other_settings_and_hooks_survive_and_rerun_is_byte_identical(self):
        original = {"model": "x", "permissions": {"allow": ["Bash(ls)"]}, "hooks": {
            "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "/bin/true"}]}],
            "Notification": [{"hooks": [{"type": "command", "command": "/opt/other-status"}]}]}}
        path = self.settings(original)
        self.apply("claude.notify")
        data = json.loads(path.read_text())
        self.assertEqual({k: v for k, v in data.items() if k != "hooks"}, {k: v for k, v in original.items() if k != "hooks"})
        self.assertEqual(data["hooks"]["PreToolUse"], original["hooks"]["PreToolUse"])
        self.assertIn("/opt/other-status", self.commands("Notification"))
        before, backups = path.read_bytes(), self.backups(path.parent)
        again = self.apply("claude.notify", "--stamp", "again")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.backups(path.parent), backups)
        self.assertTrue(again.stdout.startswith("ok"))

    def test_installed_real_world_shape_is_not_rewritten(self):
        path = self.settings({"hooks": {
            "Notification": [{"matcher": MATCHER, "hooks": [{"type": "command", "command": "/x/cc-status"},
                                                            {"type": "command", "command": self.notify("waiting")}]}],
            "StopFailure": [{"hooks": [{"type": "command", "command": self.notify("error")}]}],
            "Stop": [{"hooks": [{"type": "command", "command": self.notify("done")}]}]}})
        before = path.read_bytes()
        self.assertEqual(self.apply("--check", "claude.notify").returncode, 0)
        self.apply("claude.notify")
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.backups(path.parent), [])

    def test_invalid_json_is_a_conflict_and_untouched(self):
        path = self.settings("this is { not json")
        result = self.apply("claude.notify")
        self.assertEqual(result.returncode, 1)
        self.assertIn("conflict", result.stdout)
        self.assertEqual(path.read_text(), "this is { not json")
        self.assertEqual(self.backups(path.parent), [])

    def test_dry_run_and_check_write_nothing(self):
        path = self.settings("{}")
        dry = self.apply("--dry-run", "claude.notify")
        self.assertIn("would", dry.stdout)
        self.assertIn("(after apply)", dry.stderr)
        self.assertNotIn("---", dry.stdout)
        check = self.apply("--check", "claude.notify")
        self.assertEqual(check.returncode, 1)
        self.assertIn("MISSING", check.stdout)
        self.assertEqual(path.read_text(), "{}")
        self.assertEqual(self.backups(path.parent), [])

    def test_dry_run_diff_never_prints_a_value_it_leaves_unchanged(self):
        # A token beside the hunk was a context line; a file not in indent=2 form printed whole.
        fake = "sk-fake-dry-run-0000"
        shapes = {"context": json.dumps({"env": {"FAKE_API_TOKEN": fake}, "hooks": {}}, indent=2),
                  "compact": json.dumps({"env": {"FAKE_API_TOKEN": fake}, "model": "opus"})}
        for shape, text in shapes.items():
            with self.subTest(shape):
                self.settings(text)
                dry = self.apply("--dry-run", "claude.notify")
                self.assertNotIn(fake, dry.stderr)
                self.assertIn(self.notify("waiting"), dry.stderr)

    def test_file_mode_is_preserved(self):
        path = self.settings("{}")
        path.chmod(0o600)
        self.apply("claude.notify")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_notification_only_flags_prompts_that_need_input(self):
        self.settings("{}")
        self.apply("claude.notify")
        group = json.loads(self.settings().read_text())["hooks"]["Notification"][0]
        self.assertEqual(group["matcher"], MATCHER)

    def test_an_unmatched_shared_group_loses_only_our_hook(self):
        path = self.settings({"hooks": {"Notification": [{"hooks": [
            {"type": "command", "command": "/x/cc-status"}, {"type": "command", "command": self.notify("waiting")}]}]}})
        check = self.apply("--check", "claude.notify")
        self.assertIn("DRIFT", check.stdout)
        self.apply("claude.notify")
        groups = json.loads(path.read_text())["hooks"]["Notification"]
        self.assertEqual(groups[0], {"hooks": [{"type": "command", "command": "/x/cc-status"}]})
        self.assertEqual(groups[1]["matcher"], MATCHER)
        before = path.read_bytes()
        self.apply("claude.notify", "--stamp", "again")
        self.assertEqual(path.read_bytes(), before)

    def test_wsl_profile_uses_the_linux_helper_and_its_events(self):
        self.settings("{}")
        self.apply("claude.notify", profile="wsl")
        helper = shlex.quote(str(self.home / ".local/bin/bootstrap-notify"))
        self.assertEqual(self.commands("UserPromptSubmit"), [helper + " processing"])
        self.assertEqual(self.commands("StopFailure"), [helper + " waiting"])
        self.assertEqual(self.commands("PostToolBatch"), [helper + " processing"])


class ClaudeProfileTests(HarnessCase):
    def test_no_pack_profile_means_only_the_default_root(self):
        self.settings("{}")
        self.assertNotIn(".g-claude", self.apply("claude").stdout)

    def test_a_pack_profile_gets_the_same_keys_once_it_exists(self):
        # A gateway launcher runs with CLAUDE_CONFIG_DIR=~/.g-claude; without the keys its tabs never flag.
        self.settings("{}")
        self.pack_profiles({"claude": ["~/.g-claude"]})
        # Not installed here, so the pack profile waits for its folder instead of being created.
        self.assertIn("skip     claude.notify: " + str(self.home / ".g-claude"), self.apply("claude").stdout)
        gateway = self.home / ".g-claude/settings.json"
        gateway.parent.mkdir()
        gateway.write_text('{"model": "keep"}')
        self.assertIn("MISSING", self.apply("--check", "claude.notify").stdout)
        self.apply("claude")
        data = json.loads(gateway.read_text())
        self.assertEqual(data["model"], "keep")
        self.assertIn("Stop", data["hooks"])
        self.assertIn("Read(~/.config/secrets/**)", data["permissions"]["deny"])
        self.assertEqual(self.apply("--check", "claude").returncode, 0)

    def test_an_unreadable_drop_in_is_a_conflict_and_the_default_root_still_applies(self):
        self.settings("{}")
        self.pack_profiles("{not json")
        result = self.apply("claude.notify")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("conflict claude.profiles:", result.stdout)
        self.assertIn("Stop", json.loads(self.settings().read_text())["hooks"])

    def test_a_drop_in_with_a_non_list_is_a_conflict(self):
        self.settings("{}")
        self.pack_profiles({"claude": "~/.g-claude"})
        self.assertIn("conflict claude.profiles:", self.apply("claude.notify").stdout)

    def test_a_relative_profile_path_is_a_conflict_not_a_folder_in_the_cwd(self):
        self.install("claude")
        self.pack_profiles({"claude": ["g-claude"]})
        self.assertIn("conflict claude.profiles:", self.apply("claude.notify").stdout)
        self.assertFalse((self.home / "g-claude").exists())


class GateTests(HarnessCase):
    def gate_answer(self, command, gh):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": gh}})
        return subprocess.run(["/bin/sh", "-c", command], input=payload, capture_output=True,
                              text=True, check=False, cwd="/")

    def test_claude_registration_blocks_merges_and_allows_reads(self):
        self.settings()
        self.assertEqual(self.apply("claude.gate").returncode, 0)
        group = json.loads(self.settings().read_text())["hooks"]["PreToolUse"][0]
        self.assertEqual((group["matcher"], group["hooks"][0]["timeout"]), ("^(Bash|mcp__.*)$", 5))
        self.assertEqual(self.gate_answer(group["hooks"][0]["command"], "gh pr merge 1").returncode, 2)
        self.assertEqual(self.gate_answer(group["hooks"][0]["command"], "gh pr view 1").returncode, 0)

    def test_claude_stale_worktree_is_repointed_without_duplicating(self):
        stale = {"matcher": "^(Bash|mcp__.*)$", "hooks": [{
            "type": "command", "command": "python3 /old/worktree/hooks/merge-gate.py", "timeout": 5}]}
        foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/bin/true"}]}
        path = self.settings({"hooks": {"PreToolUse": [foreign, stale]}})
        self.assertIn("DRIFT", self.apply("--check", "claude.gate").stdout)
        self.apply("claude.gate")
        groups = json.loads(path.read_text())["hooks"]["PreToolUse"]
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0], foreign)
        self.assertIn(str(GATE), groups[1]["hooks"][0]["command"])
        self.assertEqual(self.apply("--check", "claude.gate").returncode, 0)

    def test_codex_registration_answers_deny_and_allow_and_is_idempotent(self):
        codex = self.home / ".codex"
        codex.mkdir()
        (codex / "hooks.json").write_text(json.dumps({"description": "mine", "hooks": {"Stop": []}}))
        result = self.apply("codex.gate")
        self.assertIn("/hooks", result.stdout)
        data = json.loads((codex / "hooks.json").read_text())
        self.assertEqual((data["description"], data["hooks"]["Stop"]), ("mine", []))
        command = data["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        denied = self.gate_answer(command, "gh pr merge 1")
        self.assertEqual(json.loads(denied.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(self.gate_answer(command, "gh pr view 1").stdout.strip(), "")
        before = (codex / "hooks.json").read_bytes()
        self.apply("codex.gate", "--stamp", "again")
        self.assertEqual((codex / "hooks.json").read_bytes(), before)

    def test_an_installed_agent_gets_its_gate_before_its_first_launch(self):
        for agent in ("claude", "codex", "devin", "opencode"):
            self.install(agent)
        self.assertIn("MISSING  claude.root", self.apply("--check").stdout)
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(str(GATE), (self.home / ".claude/settings.json").read_text())
        self.assertIn("merge-gate", (self.home / ".codex/hooks.json").read_text())  # via its adapter script
        self.assertIn(str(GATE), (self.home / ".config/devin/config.json").read_text())
        self.assertTrue((self.home / ".config/opencode/plugins/merge-gate.ts").is_symlink())
        self.assertFalse((self.home / ".omp").exists(), "omp is not installed here")
        self.assertEqual(self.apply("--check", "claude", "codex", "devin", "opencode").returncode, 0)

    def test_dry_run_creates_no_root_for_an_installed_agent(self):
        self.install("claude")
        self.assertIn("would    claude.root", self.apply("--dry-run", "claude").stdout)
        self.assertFalse((self.home / ".claude").exists())

    def test_default_run_skips_every_harness_that_is_not_installed(self):
        self.settings()
        result = self.apply("--check")
        self.assertIn("skip     codex.gate", result.stdout)
        self.assertIn("skip     omp.gate", result.stdout)
        self.assertFalse((self.home / ".codex").exists() or (self.home / ".omp").exists())

    def test_opencode_wrong_link_is_repointed_and_a_real_file_is_kept(self):
        plugins = self.home / ".config/opencode/plugins"
        plugins.mkdir(parents=True)
        (plugins / "merge-gate.ts").symlink_to("/tmp/not-the-adapter.ts")
        self.assertIn("DRIFT", self.apply("--check", "opencode.gate").stdout)
        self.assertEqual(self.apply("opencode.gate").returncode, 0)
        self.assertEqual((plugins / "merge-gate.ts").resolve(), (ADAPTERS / "opencode/merge-gate.ts").resolve())
        (plugins / "merge-gate.ts").unlink()
        (plugins / "merge-gate.ts").write_text("// mine\n")
        self.assertEqual(self.apply("opencode.gate").returncode, 1)
        self.assertEqual((plugins / "merge-gate.ts").read_text(), "// mine\n")

    def test_omp_extension_link(self):
        (self.home / ".omp/agent").mkdir(parents=True)
        self.assertEqual(self.apply("omp.gate").returncode, 0)
        link = self.home / ".omp/agent/extensions/merge-gate.ts"
        self.assertEqual(link.resolve(), (ADAPTERS / "omp/merge-gate.ts").resolve())
        self.assertEqual(self.apply("--check", "omp.gate").returncode, 0)

    def test_omp_reply_extension_link_is_repointed_when_stale(self):
        extensions = self.home / ".omp/agent/extensions"
        extensions.mkdir(parents=True)
        (extensions / "reply-gate.js").symlink_to("/tmp/not-the-adapter.js")
        self.assertIn("DRIFT", self.apply("--check", "omp.reply").stdout)
        self.assertEqual(self.apply("omp.reply").returncode, 0)
        self.assertEqual((extensions / "reply-gate.js").resolve(), (ADAPTERS / "omp/reply-gate.js").resolve())
        self.assertEqual(self.apply("--check", "omp.reply").returncode, 0)

    def test_omp_notify_link_is_mac_only(self):
        (self.home / ".omp/agent").mkdir(parents=True)
        link = self.home / ".omp/agent/extensions/wezterm-notify.js"
        self.assertEqual(self.apply("omp.notify", profile="wsl").returncode, 0)
        self.assertFalse(link.exists())
        self.assertEqual(self.apply("omp.notify").returncode, 0)
        self.assertEqual(link.resolve(), (REPO / "wezterm/omp/wezterm-notify.js").resolve())


class ReplyGateTests(HarnessCase):
    CAP = harnesslib.MANAGED["reply_gate"]["max_words"]

    def verdict(self, command, words):
        payload = json.dumps({"hook_event_name": "Stop", "last_assistant_message": " ".join(["word"] * words)})
        result = subprocess.run(["/bin/sh", "-c", command], input=payload, capture_output=True,
                                text=True, check=False, cwd="/")
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["decision"] if result.stdout else None

    def test_claude_registration_sends_a_long_reply_back_and_passes_a_short_one(self):
        self.settings()
        self.assertEqual(self.apply("claude.reply").returncode, 0)
        hook = json.loads(self.settings().read_text())["hooks"]["Stop"][0]["hooks"][0]
        self.assertEqual(hook["timeout"], harnesslib.MANAGED["reply_gate"]["timeout"])
        self.assertEqual(self.verdict(hook["command"], self.CAP + 1), "block")
        self.assertIsNone(self.verdict(hook["command"], self.CAP))

    def test_claude_keeps_other_stop_hooks_and_a_second_apply_changes_nothing(self):
        foreign = {"hooks": [{"type": "command", "command": "/bin/true"}]}
        path = self.settings({"hooks": {"Stop": [foreign]}})
        self.assertIn("MISSING", self.apply("--check", "claude.reply").stdout)
        self.apply("claude.reply")
        groups = json.loads(path.read_text())["hooks"]["Stop"]
        self.assertEqual((len(groups), groups[0]), (2, foreign))
        before = path.read_bytes()
        self.assertEqual(self.apply("--check", "claude.reply").returncode, 0)
        self.apply("claude.reply", "--stamp", "again")
        self.assertEqual(path.read_bytes(), before)

    def test_claude_stale_checkout_is_repointed_without_duplicating(self):
        stale = {"hooks": [{"type": "command", "timeout": 5,
                            "command": "python3 /old/worktree/hooks/reply-gate.py --max-words 9"}]}
        path = self.settings({"hooks": {"Stop": [stale]}})
        self.assertIn("DRIFT", self.apply("--check", "claude.reply").stdout)
        self.apply("claude.reply")
        groups = json.loads(path.read_text())["hooks"]["Stop"]
        self.assertEqual(len(groups), 1)
        self.assertIn(str(harnesslib.REPLY_GATE), groups[0]["hooks"][0]["command"])

    def test_a_moved_checkout_exits_zero_not_pythons_two(self):
        # Stop exit 2 means "keep going", so a missing script must never reach python.
        self.settings()
        self.apply("claude.reply")
        command = self.commands("Stop")[0].replace(str(harnesslib.REPLY_GATE), "/nonexistent/hooks/reply-gate.py")
        result = subprocess.run(["/bin/sh", "-c", command], input="{}", capture_output=True, text=True,
                                check=False, cwd="/")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_only_our_entry_is_replaced_and_lookalike_hooks_are_left_alone(self):
        lookalike = {"hooks": [{"type": "command", "command": "/bin/my-reply-gate-logger.sh"},
                               {"type": "command", "command": "/bin/keep-me"}]}
        stale = {"hooks": [{"type": "command", "command": "/bin/other-tool"},
                           {"type": "command", "command": "python3 /old/skills/hooks/reply-gate.py --max-words 9"}]}
        path = self.settings({"hooks": {"Stop": [lookalike, stale]}})
        self.apply("claude.reply")
        groups = json.loads(path.read_text())["hooks"]["Stop"]
        self.assertEqual(groups[0], lookalike)
        self.assertEqual(groups[1]["hooks"][0]["command"], "/bin/other-tool")
        self.assertIn(str(harnesslib.REPLY_GATE), groups[1]["hooks"][1]["command"])
        self.assertEqual(len(groups), 2)

    def test_notify_and_reply_share_the_stop_event(self):
        self.settings()
        self.assertEqual(self.apply("claude.notify", "claude.reply").returncode, 0)
        commands = self.commands("Stop")
        self.assertEqual(sum("reply-gate" in c for c in commands), 1)
        self.assertEqual(sum("wezterm-notify" in c for c in commands), 1)

    def test_codex_registration_answers_block_and_pass_and_is_idempotent(self):
        codex = self.home / ".codex"
        codex.mkdir()
        (codex / "hooks.json").write_text(json.dumps({"description": "mine", "hooks": {"PreToolUse": []}}))
        result = self.apply("codex.reply")
        self.assertIn("/hooks", result.stdout)
        data = json.loads((codex / "hooks.json").read_text())
        self.assertEqual((data["description"], data["hooks"]["PreToolUse"]), ("mine", []))
        command = data["hooks"]["Stop"][0]["hooks"][0]["command"]
        self.assertEqual(self.verdict(command, self.CAP + 1), "block")
        self.assertIsNone(self.verdict(command, 1))
        before = (codex / "hooks.json").read_bytes()
        self.apply("codex.reply", "--stamp", "again")
        self.assertEqual((codex / "hooks.json").read_bytes(), before)


class RetiredAndDevinTests(HarnessCase):
    def devin(self, data):
        path = self.home / ".config/devin/config.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data))
        return path

    def test_a_retired_hook_is_reported_and_removed_and_its_neighbours_stay(self):
        # A Stop hook for the deleted diff-pane.sh failed with exit 127 after every Devin turn.
        stale = {"type": "command", "command": str(REPO / "skills/hooks/diff-pane.sh"), "timeout": 5}
        mine = {"type": "command", "command": "/opt/mine"}
        path = self.devin({"theme_mode": "dark", "hooks": {
            "Stop": [{"matcher": "", "hooks": [stale]}],
            "Notification": [{"hooks": [stale, mine]}]}})
        self.assertIn("DRIFT    devin.retired", self.apply("--check", "devin.retired").stdout)
        self.assertEqual(self.apply("devin.retired").returncode, 0)
        data = json.loads(path.read_text())
        self.assertEqual(data["theme_mode"], "dark")
        self.assertNotIn("Stop", data["hooks"])
        self.assertEqual(data["hooks"]["Notification"], [{"hooks": [mine]}])
        self.assertEqual(self.apply("--check", "devin.retired").returncode, 0)

    def test_retired_verify_gate_is_removed(self):
        stale = {"type": "command", "command": str(REPO / "skills/hooks/verify-gate.sh")}
        path = self.devin({"hooks": {"PreToolUse": [{"hooks": [stale]}]}})
        self.assertEqual(self.apply("devin.retired").returncode, 0)
        self.assertNotIn("PreToolUse", json.loads(path.read_text())["hooks"])

    def test_devin_gate_runs_the_script_directly_with_devin_tool_names(self):
        path = self.devin({})
        self.apply("devin.gate")
        group = json.loads(path.read_text())["hooks"]["PreToolUse"][0]
        self.assertEqual(group["matcher"], "^(exec|write_to_process|mcp_call_tool|mcp__.*)$")
        self.assertEqual(group["hooks"][0]["command"], str(GATE))
        self.assertTrue(os.access(GATE, os.X_OK))


class DenyTests(HarnessCase):
    def test_claude_secret_read_deny_is_added_once_beside_user_rules(self):
        path = self.settings({"permissions": {"deny": ["Bash(rm:*)"], "allow": ["Bash(ls)"]}})
        self.apply("claude.deny")
        self.apply("claude.deny", "--stamp", "again")
        permissions = json.loads(path.read_text())["permissions"]
        self.assertEqual(permissions["deny"], ["Bash(rm:*)", "Read(~/.config/secrets/**)"])
        self.assertEqual(permissions["allow"], ["Bash(ls)"])

    def test_opencode_rules_append_after_user_rules_and_drop_the_legacy_store(self):
        config = self.home / ".config/opencode/opencode.json"
        config.parent.mkdir(parents=True)
        user = {"action": "external_directory", "resource": "*", "effect": "ask"}
        legacy = {"action": "read", "resource": "~/.skills/*", "effect": "allow"}
        config.write_text(json.dumps({"permissions": [user, legacy]}))
        self.apply("opencode.permissions")
        rules = json.loads(config.read_text())["permissions"]
        self.assertEqual(rules[0], user)
        self.assertNotIn(legacy, rules)
        self.assertEqual(rules[-1], {"action": "read", "resource": str(self.home / ".config/secrets/*"), "effect": "deny"})
        self.assertEqual(self.apply("--check", "opencode.permissions").returncode, 0)


class CodexNotifyTests(HarnessCase):
    def setUp(self):
        super().setUp()
        self.codex = self.home / ".codex"
        self.codex.mkdir()
        self.hooks = self.codex / "hooks.json"

    def test_wsl_lifecycle_hooks_keep_personal_entries_and_modes(self):
        self.hooks.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "personal"}]}]}}))
        self.hooks.chmod(0o640)
        self.apply("codex.notify", profile="wsl")
        hooks = json.loads(self.hooks.read_text())["hooks"]
        self.assertEqual(set(hooks), {"UserPromptSubmit", "Interrupt", "Stop", "PermissionRequest"})
        self.assertEqual(hooks["Stop"][0]["hooks"][0]["command"], "personal")
        self.assertEqual(hooks["Interrupt"][0]["hooks"][0]["timeout"], 3)
        self.assertEqual(self.hooks.stat().st_mode & 0o777, 0o640)
        backup = self.codex / "hooks.json.pre-bootstrap.test"
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_inline_config_hooks_are_preserved_and_no_json_source_is_added(self):
        (self.codex / "config.toml").write_text("[hooks]\nStop = []\n")
        result = self.apply("codex", profile="wsl")
        self.assertIn("inline hooks", result.stdout)
        self.assertFalse(self.hooks.exists())

    def test_mac_config_notify_is_checked_never_written(self):
        config = self.codex / "config.toml"
        config.write_text('notify = ["/other/client", "turn-ended"]\nmodel = "keep"\n')
        before = config.read_bytes()
        result = self.apply("codex.notify")
        self.assertEqual(result.returncode, 0)
        self.assertIn("note     codex.config_notify", result.stdout)
        self.assertIn("DRIFT    codex.config_notify", self.apply("--check", "codex.notify").stdout)
        self.assertEqual(config.read_bytes(), before)
        want = str(self.home / ".local/bin/wezterm-notify-codex")
        config.write_text(f'notify = ["{want}", "--then", "/other/client"]\n')
        self.assertEqual(self.apply("--check", "codex.notify").returncode, 0)

    def test_a_concurrent_writer_is_never_overwritten(self):
        self.hooks.write_text("{}\n")
        create = harnesslib.tempfile.mkstemp

        def concurrent(*args, **kwargs):
            result = create(*args, **kwargs)
            self.hooks.write_text('{"description":"concurrent writer"}\n')
            return result

        with mock.patch.object(harnesslib.tempfile, "mkstemp", side_effect=concurrent):
            with self.assertRaisesRegex(harnesslib.Conflict, "changed during the merge"):
                harnesslib.save(self.hooks, {"hooks": {}}, b"{}\n", "test")
        self.assertEqual(json.loads(self.hooks.read_text()), {"description": "concurrent writer"})
        self.assertEqual(list(self.codex.glob(".hooks.json.*")), [])



class OmpDefaultsTests(HarnessCase):
    def setUp(self):
        super().setUp()
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        (bin_dir / "omp").symlink_to(HARNESS / "tests/fake_omp.py")
        self.env["PATH"] = f"{bin_dir}{os.pathsep}{self.env['PATH']}"
        self.log = self.home / "omp.log"
        self.env["FAKE_OMP_LOG"] = str(self.log)
        self.config = self.home / ".omp/agent/config.yml"

    def omp(self, *args, root=None):
        env = dict(self.env, PI_CODING_AGENT_DIR=str(root or self.config.parent))
        subprocess.run([str(self.home / "bin/omp"), "config", *args], env=env, check=True, capture_output=True)

    def keys(self, path=None):
        return omp.present((path or self.config).read_text())

    def test_missing_keys_are_set_on_a_fresh_profile_and_rerun_writes_nothing(self):
        result = self.apply("omp.defaults")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("changed  omp.defaults", result.stdout)
        self.assertEqual(self.keys(), set(omp.wanted()) | {"modelRoles", "tools", "startup", "todo", "plan", "goal",
                                                           "astEdit", "debug", "launch", "archive", "lsp", "browser", "task"})
        self.assertIn("approvalMode: yolo", self.config.read_text())
        self.log.unlink()
        again = self.apply("omp.defaults")
        self.assertIn("ok       omp.defaults", again.stdout)
        self.assertFalse(self.log.exists())

    def test_existing_values_win_and_a_record_keeps_its_other_entries(self):
        self.omp("set", "defaultThinkingLevel", "low")
        self.omp("set", "modelRoles", '{"smol": "x/small"}')
        self.assertEqual(self.apply("omp.defaults").returncode, 0)
        text = self.config.read_text()
        self.assertIn("defaultThinkingLevel: low", text)
        self.assertIn("smol: x/small", text)
        self.assertIn("default: anthropic/claude-sonnet-5-5", text)

    def test_check_and_dry_run_report_missing_and_run_nothing(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text("startup:\n  quiet: false\n")
        check = self.apply("--check", "omp.defaults")
        self.assertEqual(check.returncode, 1)
        self.assertIn("MISSING  omp.defaults", check.stdout)
        self.assertNotIn("startup.quiet", check.stdout)
        self.assertIn("would    omp.defaults", self.apply("--dry-run", "omp.defaults").stdout)
        self.assertEqual(self.config.read_text(), "startup:\n  quiet: false\n")
        self.assertFalse(self.log.exists())

    def test_absent_omp_is_skip(self):
        (self.home / "bin/omp").unlink()
        result = self.apply("omp.defaults")
        self.assertEqual(result.returncode, 0)
        self.assertIn("skip     omp.defaults: omp is not installed", result.stdout)
        self.assertFalse((self.home / ".omp").exists())

    def test_a_pack_profile_gets_the_gate_but_never_the_defaults(self):
        # The pack owns its profile's provider, model and effort; this repo only adds its guard.
        gateway = self.home / ".g-omp"
        self.pack_profiles({"omp": ["~/.g-omp"]})
        # omp is installed (the fake on PATH), so the profile is created and gated on the first run.
        self.assertEqual(self.apply("omp").returncode, 0)
        link = gateway / "extensions/merge-gate.ts"
        self.assertEqual(link.resolve(), (ADAPTERS / "omp/merge-gate.ts").resolve())
        self.assertFalse((gateway / "config.yml").exists())
        self.assertIn(f"ok       omp.gate: {link}", self.apply("--check", "omp.gate").stdout)

    def test_defaults_alone_never_create_a_pack_profile(self):
        # WSL runs omp.defaults on every run; that part never writes to pack profiles.
        self.pack_profiles({"omp": ["~/.g-omp"]})
        self.assertEqual(self.apply("omp.defaults").returncode, 0)
        self.assertFalse((self.home / ".g-omp").exists())

    def test_parser_reads_presence_from_flow_maps_comments_and_lists(self):
        text = "# todo:\nmodelRoles: {default: a, \"smol\": b}\nlist:\n  - name: x\n'task':\n  maxRecursionDepth: 2\n"
        self.assertEqual(omp.present(text), {"modelRoles", "modelRoles.default", "modelRoles.smol", "list", "task",
                                             "task.maxRecursionDepth"})


class MalformedConfigTests(HarnessCase):
    """A config in an unexpected shape is a reported conflict, never a traceback that stops later harnesses."""

    def assert_conflict_and_untouched(self, result, part, path, before):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"conflict {part}", result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(path.read_text(), before)

    def test_a_hook_group_that_is_not_an_object_is_a_conflict(self):
        before = json.dumps({"hooks": {"Stop": ["x"]}})
        path = self.settings(before)
        self.assert_conflict_and_untouched(self.apply("claude.notify"), "claude.notify", path, before)

    def test_an_opencode_rule_that_is_not_an_object_is_a_conflict(self):
        path = self.home / ".config/opencode/opencode.json"
        path.parent.mkdir(parents=True)
        before = json.dumps({"permissions": ["x"]})
        path.write_text(before)
        self.assert_conflict_and_untouched(self.apply("opencode.permissions"), "opencode.permissions", path, before)

    def test_invalid_codex_toml_is_a_conflict_and_later_harnesses_still_run(self):
        config = self.home / ".codex/config.toml"
        config.parent.mkdir()
        config.write_text("notify = [")
        self.settings({})
        result = self.apply("codex", "claude.deny")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("conflict codex.gate", result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("Read(~/.config/secrets/**)", self.settings().read_text())
        self.assertEqual(config.read_text(), "notify = [")


class SafetyTests(HarnessCase):
    """cc-safety-net: one global npm install; each agent gets a hook or a link pointing at it."""

    def guard(self):
        """Lay out a global npm install: the package, and a bin link on PATH into its dist/bin."""
        package = self.home / ".local/lib/node_modules/cc-safety-net"
        for entry in ("dist/index.js", "dist/pi/index.js"):
            (package / entry).parent.mkdir(parents=True, exist_ok=True)
            (package / entry).write_text("export default () => {};\n")
        (package / "package.json").write_text(json.dumps({"name": "cc-safety-net"}))
        script = package / "dist/bin/cc-safety-net.js"
        script.parent.mkdir(parents=True)
        script.write_text('#!/bin/sh\necho "guard $*"\n')
        script.chmod(0o755)
        binary = self.home / ".local/bin/cc-safety-net"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.symlink_to(script)
        return package, binary

    def hook_commands(self, path, event="PreToolUse"):
        groups = json.loads(path.read_text())["hooks"][event]
        return [(g.get("matcher"), h["command"]) for g in groups for h in g["hooks"]]

    def test_no_global_install_is_a_skip_and_the_other_parts_still_apply(self):
        self.settings({})
        result = self.apply("claude")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("skip     claude.safety: cc-safety-net is not installed", result.stdout)
        self.assertIn(str(GATE), self.settings().read_text())

    def test_claude_hook_sits_beside_the_gate_covers_every_tool_and_is_idempotent(self):
        _, binary = self.guard()
        self.settings({})
        self.assertEqual(self.apply("claude.gate", "claude.safety").returncode, 0)
        hooks = self.hook_commands(self.settings())
        self.assertIn((None, shlex.quote(str(binary)) + " hook --coding-cli"), hooks)
        self.assertTrue(any(str(GATE) in command for _, command in hooks))
        before = self.settings().read_bytes()
        self.assertEqual(self.apply("--check", "claude.safety").returncode, 0)
        self.apply("claude.safety", "--stamp", "again")
        self.assertEqual(self.settings().read_bytes(), before)

    def test_a_removed_hook_is_missing_and_a_moved_binary_is_drift(self):
        _, binary = self.guard()
        path = self.settings({})
        self.apply("claude.safety")
        path.write_text("{}")
        result = self.apply("--check", "claude.safety")
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING  claude.safety", result.stdout)
        self.settings({"hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": "/old/node/bin/cc-safety-net hook --coding-cli", "timeout": 30}]}]}})
        self.assertIn("DRIFT    claude.safety", self.apply("--check", "claude.safety").stdout)
        self.apply("claude.safety")
        self.assertEqual(self.hook_commands(path), [(None, shlex.quote(str(binary)) + " hook --coding-cli")])

    def test_codex_and_devin_hooks_use_their_own_flags(self):
        _, binary = self.guard()
        (self.home / ".codex").mkdir()
        devin = self.home / ".config/devin"
        devin.mkdir(parents=True)
        self.assertEqual(self.apply("codex.safety", "devin.safety").returncode, 0)
        guard = shlex.quote(str(binary))
        self.assertEqual(self.hook_commands(self.home / ".codex/hooks.json"), [(None, guard + " hook --codex")])
        self.assertEqual(self.hook_commands(devin / "config.json"), [(None, guard + " hook --devin")])
        hook = json.loads((devin / "config.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]
        answer = subprocess.run(["/bin/sh", "-c", hook["command"]], capture_output=True, text=True, check=False)
        self.assertEqual(answer.stdout.strip(), "guard hook --devin")

    def test_opencode_and_omp_link_the_package_entries(self):
        package, _ = self.guard()
        (self.home / ".config/opencode").mkdir(parents=True)
        (self.home / ".omp/agent").mkdir(parents=True)
        self.assertEqual(self.apply("opencode.safety", "omp.safety").returncode, 0)
        opencode = self.home / ".config/opencode/plugins/cc-safety-net.js"
        extension = self.home / ".omp/agent/extensions/cc-safety-net.js"
        self.assertEqual(opencode.resolve(), (package / "dist/index.js").resolve())
        self.assertEqual(extension.resolve(), (package / "dist/pi/index.js").resolve())
        self.assertEqual(self.apply("--check", "opencode.safety", "omp.safety").returncode, 0)

    def test_pack_profiles_get_the_guard_too(self):
        _, binary = self.guard()
        self.pack_profiles({"claude": ["~/.g-claude"], "omp": ["~/.g-omp"]})
        (self.home / ".g-claude").mkdir()
        (self.home / ".g-omp").mkdir()
        self.assertEqual(self.apply("claude.safety", "omp.safety").returncode, 0)
        self.assertIn((None, shlex.quote(str(binary)) + " hook --coding-cli"),
                      self.hook_commands(self.home / ".g-claude/settings.json"))
        self.assertTrue((self.home / ".g-omp/extensions/cc-safety-net.js").is_symlink())

    def test_a_binary_outside_the_package_is_a_conflict(self):
        binary = self.home / ".local/bin/cc-safety-net"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\n")
        binary.chmod(0o755)
        self.settings({})
        result = self.apply("claude.safety")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("conflict claude.safety", result.stdout)


if __name__ == "__main__":
    unittest.main()
