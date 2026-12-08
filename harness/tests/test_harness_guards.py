"""The guard registrations: merge gate, adapter links, secret denies, safety net, malformed configs, the CLI."""

import importlib.util
import json
import os
import re
import shlex
import subprocess

import pytest
from harness_case import HarnessCase
from harnesslib import ADAPTERS, GATE, GATE_ENTRY, REPO, SAFETY_CHECK, command


class GateTests(HarnessCase):
    def gate_answer(self, command, gh):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": gh}})
        return subprocess.run(["/bin/sh", "-c", command], input=payload, capture_output=True,
                              text=True, check=False, cwd="/")

    def test_claude_registration_blocks_merges_and_allows_reads(self):
        self.settings()
        self.assertEqual(self.apply("claude.gate").returncode, 0)
        group = json.loads(self.settings().read_text())["hooks"]["PreToolUse"][0]
        hook = group["hooks"][0]
        # Claude Code runs a PreToolUse call whose hook timed out or crashed unless this is set.
        self.assertEqual((hook["timeout"], hook["onFailure"]), (5, "block"))
        self.assertEqual(self.gate_answer(hook["command"], "gh pr merge 1").returncode, 2)
        self.assertEqual(self.gate_answer(hook["command"], "gh pr view 1").returncode, 0)

    def test_claude_matcher_runs_the_gate_only_for_calls_it_reads(self):
        self.settings()
        self.apply("claude.gate")
        matcher = re.compile(json.loads(self.settings().read_text())["hooks"]["PreToolUse"][0]["matcher"])
        spec = importlib.util.spec_from_file_location("merge_gate", GATE)
        assert spec and spec.loader
        gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gate)
        # Claude names MCP tools mcp__<server>__<tool>; plugin servers add a plugin_ prefix.
        for name in sorted(gate.MCP_KNOWN):
            for tool in (f"mcp__github__{name}", f"mcp__plugin_gh_github__{name}", f"mcp__gh__github_{name}"):
                self.assertTrue(matcher.search(tool), tool)
        self.assertTrue(matcher.search("Bash"))
        for tool in ("Read", "Edit", "Grep", "mcp__github__get_pull_request", "mcp__memory__read_graph",
                     "mcp__github__merge_pull_request_status", "BashOutput"):
            self.assertFalse(matcher.search(tool), tool)

    def test_claude_stale_worktree_is_repointed_without_duplicating(self):
        stale = {"matcher": "^(Bash|mcp__.*)$", "hooks": [{
            "type": "command", "command": "python3 /old/worktree/hooks/merge-gate.py", "timeout": 5}]}
        foreign = {"matcher": "Bash", "hooks": [{"type": "command", "command": "/bin/true"}]}
        path = self.settings({"hooks": {"PreToolUse": [foreign, stale]}})
        self.assertIn("DRIFT", self.apply("--check", "claude.gate").stdout)
        self.apply("claude.gate")
        groups = json.loads(path.read_text())["hooks"]["PreToolUse"]
        self.assertEqual(len(groups), 3)
        self.assertEqual(groups[0], foreign)
        self.assertIn(str(GATE_ENTRY), groups[1]["hooks"][0]["command"])
        self.assertIn("worktree-guard", groups[2]["hooks"][0]["command"])
        self.assertEqual(self.apply("--check", "claude.gate").returncode, 0)

    def test_the_edit_guard_sits_beside_the_gate_and_is_idempotent(self):
        self.settings()
        self.assertEqual(self.apply("claude.gate").returncode, 0)
        groups = json.loads(self.settings().read_text())["hooks"]["PreToolUse"]
        guard = next(g for g in groups if "worktree-guard" in g["hooks"][0]["command"])
        self.assertEqual(guard["matcher"], "^(Edit|Write|MultiEdit)$")
        self.assertEqual((guard["hooks"][0]["timeout"], guard["hooks"][0]["onFailure"]), (5, "block"))
        before = self.settings().read_bytes()
        self.apply("claude.gate", "--stamp", "again")
        self.assertEqual(self.settings().read_bytes(), before)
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
        guard = data["hooks"]["PreToolUse"][1]
        self.assertEqual(guard["matcher"], "^(apply_patch|Edit|Write|MultiEdit)$")
        self.assertIn("worktree-guard", guard["hooks"][0]["command"])
        before = (codex / "hooks.json").read_bytes()
        self.apply("codex.gate", "--stamp", "again")
        self.assertEqual((codex / "hooks.json").read_bytes(), before)

    def test_an_installed_agent_gets_its_gate_before_its_first_launch(self):
        for agent in ("claude", "codex", "devin", "opencode"):
            self.install(agent)
        self.assertIn("MISSING  claude.root", self.apply("--check").stdout)
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn(str(GATE_ENTRY), (self.home / ".claude/settings.json").read_text())
        self.assertIn("merge-gate", (self.home / ".codex/hooks.json").read_text())  # via its adapter script
        self.assertIn(str(GATE_ENTRY), (self.home / ".config/devin/config.json").read_text())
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
        self.assertIn("skip     codex: codex is not installed", result.stdout)
        self.assertIn("skip     omp: omp is not installed", result.stdout)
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

    def test_omp_reply_link_reaches_every_profile_and_a_stale_one_is_repointed(self):
        self.install("omp")
        self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
        extensions = self.home / ".omp/agent/extensions"
        extensions.mkdir(parents=True)
        (extensions / "reply-gate.js").symlink_to("/tmp/not-the-adapter.js")
        self.assertIn("DRIFT", self.apply("--check", "omp.reply").stdout)
        self.assertEqual(self.apply("omp.reply").returncode, 0)
        links = [self.home / p / "extensions/reply-gate.js" for p in (".omp/agent", ".omp/profiles/work/agent")]
        self.assertEqual({link.resolve() for link in links}, {(ADAPTERS / "omp/reply-gate.js").resolve()})
        self.assertEqual(self.apply("--check", "omp.reply").returncode, 0)

    def test_omp_notify_link_is_mac_only(self):
        (self.home / ".omp/agent").mkdir(parents=True)
        link = self.home / ".omp/agent/extensions/wezterm-notify.js"
        self.assertEqual(self.apply("omp.notify", profile="wsl").returncode, 0)
        self.assertFalse(link.exists())
        self.assertEqual(self.apply("omp.notify").returncode, 0)
        self.assertEqual(link.resolve(), (REPO / "wezterm/omp/wezterm-notify.js").resolve())

    def test_omp_herdr_link_reaches_every_profile_on_mac_and_wsl(self):
        # Herdr has no OMP screen manifest, so every OMP profile in a Herdr pane needs the reporter.
        self.install("omp")
        self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
        links = [self.home / p / "extensions/herdr-state.js" for p in (".omp/agent", ".omp/profiles/work/agent")]
        self.assertEqual(self.apply("omp.herdr", profile="wsl").returncode, 0)
        self.assertEqual({link.resolve() for link in links}, {(REPO / "wezterm/omp/herdr-state.js").resolve()})
        for link in links:
            link.unlink()
        self.assertEqual(self.apply("omp.herdr").returncode, 0)
        self.assertEqual({link.resolve() for link in links}, {(REPO / "wezterm/omp/herdr-state.js").resolve()})
        self.assertEqual(self.apply("--check", "omp.herdr").returncode, 0)


class DevinTests(HarnessCase):
    def devin(self, data):
        path = self.home / ".config/devin/config.json"
        self.install("devin")
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data))
        return path

    @pytest.mark.pure
    def test_default_apply_disables_devin_attribution(self):
        self.install("devin")
        result = self.apply()
        self.assertEqual(result.returncode, 0, result.stdout)
        path = self.home / ".config/devin/config.json"
        self.assertIs(json.loads(path.read_text()).get("attribution"), False)
        before = path.read_bytes()
        self.assertEqual(self.apply().returncode, 0)
        self.assertEqual(path.read_bytes(), before)

    @pytest.mark.pure
    def test_devin_attribution_drift_and_repair_preserve_other_settings(self):
        unrelated = {"agent": {"model": "keep"}, "hooks": {"Stop": [
            {"hooks": [{"type": "command", "command": "/owned/status"}]}]}}
        path = self.devin(unrelated)
        for override, label in (({}, "MISSING"), ({"attribution": True}, "DRIFT"),
                                ({"attribution": 0}, "DRIFT")):
            with self.subTest(override=override):
                path.write_text(json.dumps({**unrelated, **override}))
                before = path.read_bytes()
                check = self.apply("--check", "devin.attribution")
                self.assertEqual(check.returncode, 1)
                self.assertIn(f"{label:8} devin.attribution", check.stdout)
                self.assertEqual(path.read_bytes(), before)
                dry = self.apply("--dry-run", "devin.attribution")
                self.assertEqual(dry.returncode, 0)
                self.assertIn("would    devin.attribution", dry.stdout)
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(self.apply("devin.attribution").returncode, 0)
                self.assertEqual(json.loads(path.read_text()), {**unrelated, "attribution": False})
                self.assertEqual(self.apply("--check", "devin.attribution").returncode, 0)
                before, backups = path.read_bytes(), self.backups(path.parent)
                self.assertEqual(self.apply("devin.attribution", "--stamp", "again").returncode, 0)
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(self.backups(path.parent), backups)

    @pytest.mark.pure
    def test_devin_imports_turn_off_opencode_and_keep_other_providers(self):
        path = self.devin({})
        for current, label, after in (
                ({}, "MISSING", {"opencode": False}),
                ({"read_config_from": {"cursor": False}}, "MISSING", {"cursor": False, "opencode": False}),
                ({"read_config_from": {"opencode": True, "zed": True}}, "DRIFT", {"opencode": False, "zed": True})):
            with self.subTest(current=current):
                path.write_text(json.dumps({"agent": {"model": "keep"}, **current}))
                check = self.apply("--check", "devin.imports")
                self.assertEqual(check.returncode, 1)
                self.assertIn(f"{label:8} devin.imports", check.stdout)
                self.assertEqual(self.apply("devin.imports").returncode, 0)
                self.assertEqual(json.loads(path.read_text()), {"agent": {"model": "keep"}, "read_config_from": after})
                self.assertEqual(self.apply("--check", "devin.imports").returncode, 0)
        path.write_text(json.dumps({"read_config_from": "all"}))
        before = path.read_bytes()
        result = self.apply("devin.imports")
        self.assertEqual(result.returncode, 1)
        self.assertIn("conflict devin.imports", result.stdout)
        self.assertEqual(path.read_bytes(), before)

    def test_devin_gate_uses_devin_tool_names_and_blocks_with_exit_2(self):
        # red-first: exempt preservation; Devin's registration must still block with exit 2 behind the filter.
        path = self.devin({})
        self.apply("devin.gate")
        group = json.loads(path.read_text())["hooks"]["PreToolUse"][0]
        self.assertEqual(group["matcher"], "^(exec|write_to_process|mcp_call_tool|mcp__.*)$")
        payload = json.dumps({"tool_name": "exec", "tool_input": {"command": "gh pr merge 1"}})
        answer = subprocess.run(["/bin/sh", "-c", group["hooks"][0]["command"]], input=payload,
                                capture_output=True, text=True, check=False, cwd="/")
        self.assertEqual(answer.returncode, 2, answer.stderr)
        guard = json.loads(path.read_text())["hooks"]["PreToolUse"][1]
        self.assertEqual(guard["matcher"], "^(edit|write|apply_patch)$")
        self.assertEqual(guard["hooks"][0]["command"], str(REPO / "skills/hooks/worktree-guard.py"))
        self.assertTrue(os.access(REPO / "skills/hooks/worktree-guard.py", os.X_OK))


class AvTests(HarnessCase):
    """av reaches each harness its own way; the keys that wire each one in are owned here."""

    def hooks(self, path, event):
        return [h["command"] for g in json.loads(path.read_text())["hooks"].get(event, []) for h in g["hooks"]]

    @pytest.mark.pure
    def test_devin_reports_and_takes_requests_on_its_lifecycle_events(self):
        path = self.home / ".config/devin/config.json"
        self.install("devin")
        path.parent.mkdir(parents=True)
        other = {"hooks": [{"type": "command", "command": "/opt/other"}]}
        path.write_text(json.dumps({"hooks": {"Stop": [other]}}))
        self.assertEqual(self.apply("devin.av").returncode, 0)
        av = command(str(self.python), str(self.home / ".local/bin/av"), "hook", "agent", "--harness", "devin")
        for event in ("SessionStart", "UserPromptSubmit", "SessionEnd"):
            self.assertEqual(self.hooks(path, event), [av])
        # Devin has no inbox: a blocked Stop is how it reads requests filed mid-turn.
        self.assertEqual(self.hooks(path, "Stop"), ["/opt/other", av])
        before = path.read_bytes()
        self.assertIn("ok       devin.av", self.apply("devin.av", "--stamp", "again").stdout)
        self.assertEqual(path.read_bytes(), before)

    @pytest.mark.pure
    def test_claude_takes_posts_without_holding_them_for_review(self):
        path = self.settings({"crossSessionInbound": "hold", "model": "opus"})
        self.assertIn("DRIFT    claude.inbound", self.apply("--check", "claude.inbound").stdout)
        self.assertEqual(self.apply("claude.inbound").returncode, 0)
        self.assertEqual(json.loads(path.read_text()), {"crossSessionInbound": "accept", "model": "opus"})
        self.assertEqual(self.apply("--check", "claude.inbound").returncode, 0)

    @pytest.mark.pure
    def test_a_bare_av_entry_is_replaced_where_it_sits(self):
        # An earlier apply wrote the hook bare, on whatever python3 the agent's PATH held: a Mac's
        # Apple 3.9. Appending the rendered command would leave both, and run the hook twice.
        path = self.home / ".config/devin/config.json"
        self.install("devin")
        path.parent.mkdir(parents=True)
        legacy = {"type": "command",
                  "command": "python3 " + shlex.quote(str(self.home / ".local/bin/av")) + " hook agent --harness devin"}
        other = {"type": "command", "command": "/opt/other"}
        path.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [other, legacy]}]}}))
        self.assertIn("changed  devin.av", self.apply("devin.av").stdout)
        wanted = command(str(self.python), str(self.home / ".local/bin/av"), "hook", "agent", "--harness", "devin")
        self.assertEqual(self.hooks(path, "Stop"), ["/opt/other", wanted])
        self.assertEqual(self.apply("--check", "devin.av").returncode, 0)

    def test_omp_inbox_extension_links_into_every_profile(self):
        self.install("omp")
        self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
        self.assertEqual(self.apply("omp.av").returncode, 0)
        links = [self.home / p / "extensions/av-inbox.js" for p in (".omp/agent", ".omp/profiles/work/agent")]
        self.assertEqual({link.resolve() for link in links}, {(REPO / "av/adapters/omp/av-inbox.js").resolve()})
        self.assertEqual(self.apply("--check", "omp.av").returncode, 0)


class DenyTests(HarnessCase):
    def test_claude_secret_read_deny_is_added_once_beside_user_rules(self):
        path = self.settings({"permissions": {"deny": ["Bash(rm:*)"], "allow": ["Bash(ls)"]}})
        self.apply("claude.deny")
        self.apply("claude.deny", "--stamp", "again")
        permissions = json.loads(path.read_text())["permissions"]
        self.assertEqual(permissions["deny"], ["Bash(rm:*)", "Read(~/.config/manicode/credentials.json)",
                                               "Read(~/.config/secrets/**)", "Read(~/.config/sops/**)",
                                               "Edit(~/.config/secrets/**)", "Edit(~/.config/sops/**)"])
        self.assertEqual(permissions["allow"], ["Bash(ls)"])

    def test_check_reports_a_removed_secret_read_deny(self):
        path = self.settings({})
        self.apply("claude.deny")
        self.settings({**json.loads(path.read_text()), "permissions": {"deny": []}})
        result = self.apply("--check", "claude.deny")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("MISSING  claude.deny", result.stdout)

    def test_devin_secret_deny_covers_reads_and_writes_beside_user_rules(self):
        config = self.home / ".config/devin/config.json"
        self.install("devin")
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"permissions": {"deny": ["Exec(rm)"], "allow": ["Exec(git)"]}}))
        self.apply("devin.deny")
        self.apply("devin.deny", "--stamp", "again")
        permissions = json.loads(config.read_text())["permissions"]
        self.assertEqual(permissions["deny"], ["Exec(rm)", "Read(~/.config/manicode/credentials.json)",
                                               "Read(~/.config/secrets/**)", "Read(~/.config/sops/**)",
                                               "Write(~/.config/secrets/**)", "Write(~/.config/sops/**)"])
        self.assertEqual(permissions["allow"], ["Exec(git)"])

    def test_check_reports_a_removed_devin_secret_deny(self):
        config = self.home / ".config/devin/config.json"
        self.install("devin")
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"permissions": {"deny": ["Read(~/.config/secrets/**)"]}}))
        result = self.apply("--check", "devin.deny")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("MISSING  devin.deny", result.stdout)

    def test_opencode_rules_append_after_user_rules_and_rerun_changes_nothing(self):
        config = self.home / ".config/opencode/opencode.json"
        config.parent.mkdir(parents=True)
        user = {"action": "external_directory", "resource": "*", "effect": "ask"}
        config.write_text(json.dumps({"permissions": [user]}))
        self.apply("opencode.permissions")
        rules = json.loads(config.read_text())["permissions"]
        self.assertEqual(rules[0], user)
        # Freebuff's sign-in token is one file, which its local build keeps out of the Keychain (BOM.md).
        self.assertEqual(rules[-3], {"action": "read", "effect": "deny",
                                     "resource": str(self.home / ".config/manicode/credentials.json")})
        # The age key unlocks every store, so it is denied beside them.
        self.assertEqual(rules[-2:], [{"action": "read", "resource": str(self.home / f".config/{name}/*"), "effect": "deny"}
                                      for name in ("secrets", "sops")])
        skills = {"action": "external_directory", "resource": str(REPO / "skills/*"), "effect": "allow"}
        self.assertEqual(rules[1], skills)
        self.assertEqual(rules[2], {**skills, "action": "read"})
        self.assertEqual(self.apply("--check", "opencode.permissions").returncode, 0)
        before = config.read_bytes()
        self.apply("opencode.permissions")
        self.assertEqual(config.read_bytes(), before)


    def test_opencode_provider_is_whole_entry_owned_and_follows_the_link(self):
        config = self.home / ".config/opencode/opencode.json"
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({"providers": {"other": {"name": "kept"}}}))
        self.assertNotIn("opencode.provider", self.apply("--check", "opencode.provider").stdout)
        link = self.home / ".local/bin/qwen-38"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(REPO / "llm/local_llm.py")
        self.assertIn("MISSING  opencode.provider", self.apply("--check", "opencode.provider").stdout)
        self.apply("opencode.provider", profile="wsl")
        self.assertIn("llamacpp", config.read_text())
        config.write_text(json.dumps({"providers": {"other": {"name": "kept"}}}))
        self.apply("opencode.provider")
        providers = json.loads(config.read_text())["providers"]
        self.assertEqual(providers["other"], {"name": "kept"})
        self.assertEqual(providers["llamacpp"]["models"]["qwen-38"]["limit"]["context"], 131072)
        self.assertNotIn("id", providers["llamacpp"])
        providers["llamacpp"]["settings"]["baseURL"] = "http://elsewhere/v1"
        config.write_text(json.dumps({"providers": providers}))
        self.assertIn("DRIFT    opencode.provider", self.apply("--check", "opencode.provider").stdout)
        self.apply("opencode.provider")
        self.assertEqual(self.apply("--check", "opencode.provider").returncode, 0)

    def test_opencode_provider_uses_the_saved_tailnet_endpoint(self):
        link = self.home / ".local/bin/qwen-38"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(REPO / "llm/local_llm.py")
        endpoint = self.home / ".config/local-llm/endpoint"
        endpoint.parent.mkdir(parents=True)
        endpoint.write_text("https://qwen.tailnet.ts.net\n")
        config = self.home / ".config/opencode/opencode.json"
        config.parent.mkdir(parents=True)
        config.write_text("{}")
        self.apply("opencode.provider")
        providers = json.loads(config.read_text())["providers"]
        self.assertEqual(providers["llamacpp"]["settings"]["baseURL"], "http://127.0.0.1:8089/v1")
        self.assertEqual(providers["llamacpp-remote"]["settings"]["baseURL"], "https://qwen.tailnet.ts.net/v1")
        endpoint.unlink()
        self.assertEqual(self.apply("opencode.provider").returncode, 0)
        self.assertNotIn("llamacpp-remote", json.loads(config.read_text())["providers"])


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
        self.assertIn(str(GATE_ENTRY), self.settings().read_text())

    def test_claude_hook_sits_beside_the_gate_covers_every_tool_and_is_idempotent(self):
        _, binary = self.guard()
        self.settings({})
        self.assertEqual(self.apply("claude.gate", "claude.safety").returncode, 0)
        hooks = self.hook_commands(self.settings())
        self.assertIn((None, shlex.quote(str(binary)) + " hook --coding-cli"), hooks)
        self.assertTrue(any(str(GATE_ENTRY) in command for _, command in hooks))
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
        self.install("devin")
        devin = self.home / ".config/devin"
        devin.mkdir(parents=True)
        self.assertEqual(self.apply("codex.safety", "devin.safety").returncode, 0)
        guard = shlex.quote(str(binary))
        self.assertEqual(self.hook_commands(self.home / ".codex/hooks.json"), [(None, guard + " hook --codex")])
        self.assertEqual(self.hook_commands(devin / "config.json"), [(None, guard + " hook --devin")])
        hook = json.loads((devin / "config.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]
        answer = subprocess.run(["/bin/sh", "-c", hook["command"]], capture_output=True, text=True, check=False)
        self.assertEqual(answer.stdout.strip(), "guard hook --devin")

    def test_claude_and_devin_also_get_a_session_start_check_and_codex_does_not(self):
        _, binary = self.guard()
        self.settings({})
        (self.home / ".codex").mkdir()
        self.install("devin")
        devin = self.home / ".config/devin"
        devin.mkdir(parents=True)
        self.assertEqual(self.apply("claude.safety", "codex.safety", "devin.safety").returncode, 0)
        check = f"/bin/sh {shlex.quote(str(SAFETY_CHECK))} {shlex.quote(str(binary))}"
        self.assertEqual(self.hook_commands(self.settings(), "SessionStart"), [(None, check + " --coding-cli")])
        self.assertEqual(self.hook_commands(devin / "config.json", "SessionStart"), [(None, check + " --devin")])
        # Codex skips a hook it has not been shown in /hooks, so a new registration there would be dead.
        self.assertNotIn("SessionStart", json.loads((self.home / ".codex/hooks.json").read_text())["hooks"])
        hook = json.loads((devin / "config.json").read_text())["hooks"]["SessionStart"][0]["hooks"][0]
        self.assertEqual(hook["timeout"], 10)
        answer = subprocess.run(["/bin/sh", "-c", hook["command"]], capture_output=True, text=True, check=False)
        # The stand-in guard blocks nothing, so the registered command reaches it and warns.
        self.assertIn("did not block", json.loads(answer.stdout)["hookSpecificOutput"]["additionalContext"])
        before = self.settings().read_bytes()
        self.assertEqual(self.apply("--check", "claude.safety", "devin.safety").returncode, 0)
        self.apply("claude.safety", "--stamp", "again")
        self.assertEqual(self.settings().read_bytes(), before)

    def test_a_config_from_before_the_session_start_check_reports_it_missing(self):
        _, binary = self.guard()
        self.settings({"hooks": {"PreToolUse": [{"hooks": [
            {"type": "command", "command": shlex.quote(str(binary)) + " hook --coding-cli", "timeout": 30}]}]}})
        result = self.apply("--check", "claude.safety")
        self.assertEqual(result.returncode, 1)
        self.assertIn("MISSING  claude.safety", result.stdout)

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
        self.pack_profiles({"claude": ["~/.g-claude"], "omp": ["~/.omp/profiles/work/agent"]})
        (self.home / ".g-claude").mkdir()
        (self.home / ".omp/profiles/work/agent").mkdir(parents=True)
        self.assertEqual(self.apply("claude.safety", "omp.safety").returncode, 0)
        self.assertIn((None, shlex.quote(str(binary)) + " hook --coding-cli"),
                      self.hook_commands(self.home / ".g-claude/settings.json"))
        self.assertTrue((self.home / ".omp/profiles/work/agent/extensions/cc-safety-net.js").is_symlink())

    def test_a_binary_outside_the_package_is_a_conflict(self):
        binary = self.home / ".local/bin/cc-safety-net"
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text("#!/bin/sh\n")
        binary.chmod(0o755)
        self.settings({})
        result = self.apply("claude.safety")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("conflict claude.safety", result.stdout)


class CliTests(HarnessCase):
    def test_the_script_exits_1_on_drift_and_0_once_applied(self):
        # red-first: exempt pins the script's exit status, which in-process apply calls no longer reach
        self.settings("{}")
        check = self.script("--check", "claude.notify")
        self.assertEqual(check.returncode, 1)
        self.assertIn("MISSING", check.stdout)
        self.assertEqual(self.script("claude.notify").returncode, 0)

    def test_a_bad_argument_exits_nonzero_naming_it(self):
        # red-first: exempt pins the script's SystemExit handling, which in-process calls bypass
        bad = self.script("nope")
        self.assertEqual((bad.returncode, bad.stderr), (1, "unknown part: nope\n"))
        self.assertEqual(self.script("--check", "--dry-run").returncode, 2)
