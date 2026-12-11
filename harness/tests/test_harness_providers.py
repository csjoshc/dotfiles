"""The local-LLM providers and omp defaults: their keys, their files, and what a bad config does."""

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest import mock

import pytest

# harness/ holds codex/harnesslib/omp; seat it before importing them so this
# file collects standalone, not only after a sibling imported harness_case first.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import codex  # noqa: E402
import harnesslib  # noqa: E402
import omp  # noqa: E402
from harness_case import HarnessCase  # noqa: E402
from harnesslib import ADAPTERS, HARNESS, REPO  # noqa: E402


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

    def test_a_legacy_interpreter_hook_is_replaced_not_duplicated(self):
        # An earlier apply wrote the callback on bare `python3`; keeping both runs it twice.
        script = str(REPO / "herdr/codex_notify.py")  # link-ok: the WSL notify callback lives in herdr beside program_clone_lease, which it imports
        legacy = {"hooks": [{"type": "command", "command": f"python3 {script}", "timeout": 5}]}
        self.hooks.write_text(json.dumps({"hooks": {"UserPromptSubmit": [legacy]}}))
        result = self.apply("codex.notify", profile="wsl")
        self.assertIn("changed  codex.notify", result.stdout)
        commands = [h["command"] for group in json.loads(self.hooks.read_text())["hooks"]["UserPromptSubmit"]
                    for h in group["hooks"]]
        self.assertEqual(len(commands), 1, commands)
        self.assertTrue(commands[0].endswith(script), commands)
        self.assertNotEqual(commands[0], f"python3 {script}")
        self.assertEqual(self.apply("--check", "codex.notify", profile="wsl").returncode, 0)

    def test_a_pinned_python3_callback_is_not_stale_on_linux(self):
        # On Linux the tooling interpreter is /usr/bin/python3, whose basename matches the bare
        # form: the current hook must not be read as an earlier apply's and rewritten every run.
        with mock.patch("harnesslib.tooling_python", return_value="/usr/bin/python3"):
            self.apply("codex.notify", profile="wsl")
            before = self.hooks.read_text()
            self.assertEqual(self.apply("--check", "codex.notify", profile="wsl").returncode, 0)
            self.apply("codex.notify", profile="wsl")
            self.assertEqual(self.hooks.read_text(), before)

    def test_a_legacy_wsl_path_hook_is_replaced_in_both_wild_forms(self):
        # Before the herdr move the callback lived in wsl/; an install naming it there holds a
        # dead hook unless apply replaces that entry (bare and pinned forms) instead of appending.
        old = str(codex.LEGACY_NOTIFY_CALLBACK["wsl"])
        script = str(REPO / "herdr/codex_notify.py")
        pinned_old = harnesslib.python_command(old)

        def group(command, timeout=5):
            return {"hooks": [{"type": "command", "command": command, "timeout": timeout}]}

        self.hooks.write_text(json.dumps({"hooks": {
            "UserPromptSubmit": [group(f"python3 {old}")],
            "Stop": [group(pinned_old), group("personal")],
            "PermissionRequest": [group(pinned_old)],
        }}))
        self.assertIn("changed  codex.notify", self.apply("codex.notify", profile="wsl").stdout)
        hooks = json.loads(self.hooks.read_text())["hooks"]
        # Let apply write its own current Interrupt entry, then seat a legacy one beside it:
        # the pinned form apply renders cannot be reproduced from this process's HOME.
        current_entry = hooks["Interrupt"][0]
        hooks["Interrupt"].append(group(f"python3 {old}", 3))
        self.hooks.write_text(json.dumps({"hooks": hooks}))
        self.assertIn("changed  codex.notify", self.apply("codex.notify", profile="wsl").stdout)
        hooks = json.loads(self.hooks.read_text())["hooks"]
        for event, groups in hooks.items():
            commands = [h["command"] for g in groups for h in g["hooks"]]
            ours = [c for c in commands if c != "personal"]
            self.assertEqual(len(ours), 1, (event, commands))
            self.assertTrue(ours[0].endswith(script), (event, commands))
            self.assertNotIn(old, ours[0].replace(script, ""), (event, commands))
        self.assertIn("personal", [h["command"] for g in hooks["Stop"] for h in g["hooks"]])
        self.assertEqual(hooks["Interrupt"], [current_entry])
        self.assertEqual(self.apply("--check", "codex.notify", profile="wsl").returncode, 0)

    def test_inline_config_hooks_are_preserved_and_no_json_source_is_added(self):
        (self.codex / "config.toml").write_text("[hooks]\nStop = []\n")
        result = self.apply("codex", profile="wsl")
        self.assertIn("inline hooks", result.stdout)
        self.assertFalse(self.hooks.exists())

    def test_mac_permission_hook_joins_personal_entries(self):
        personal = {"hooks": [{"type": "command", "command": "personal"}]}
        self.hooks.write_text(json.dumps({"hooks": {"PermissionRequest": [personal]}}))
        self.assertIn("MISSING  codex.notify", self.apply("--check", "codex.notify").stdout)
        self.apply("codex.notify")
        hooks = json.loads(self.hooks.read_text())["hooks"]
        self.assertEqual(set(hooks), {"PermissionRequest"})
        ours = hooks["PermissionRequest"][1]["hooks"][0]
        self.assertEqual(hooks["PermissionRequest"][0], personal)
        self.assertTrue(ours["command"].endswith(str(REPO / "wezterm/codex_hook.py")), ours)
        self.assertEqual(ours["timeout"], 5)
        self.assertEqual(self.apply("--check", "codex.notify").returncode, 0)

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


class CodexProviderTests(HarnessCase):
    def setUp(self):
        super().setUp()
        self.codex = self.home / ".codex"
        self.codex.mkdir()
        self.config = self.codex / "config.toml"
        self.profile = self.codex / "local-qwen.config.toml"
        self.link = self.home / ".local/bin/qwen-38"
        self.link.parent.mkdir(parents=True, exist_ok=True)

    def opt_in(self):
        self.link.symlink_to(REPO / "llm/local_llm.py")

    def test_provider_follows_the_qwen_38_link(self):
        self.assertNotIn("codex.provider", self.apply("--check", "codex.provider").stdout)
        self.opt_in()
        self.assertIn("MISSING  codex.provider", self.apply("--check", "codex.provider").stdout)
        self.apply("codex.provider")
        data = tomllib.loads(self.config.read_text())
        provider = data["model_providers"]["llamacpp"]
        self.assertEqual(provider["base_url"], "http://127.0.0.1:8089/v1")
        self.assertEqual(provider["wire_api"], "responses")
        self.assertFalse(provider["requires_openai_auth"])
        self.assertNotIn("profiles", data)
        self.assertEqual(self.profile.read_text(), 'model = "qwen-38"\nmodel_provider = "llamacpp"\n')
        self.assertEqual(self.apply("--check", "codex.provider").returncode, 0)

    def test_provider_uses_the_saved_tailnet_endpoint(self):
        self.opt_in()
        endpoint = self.home / ".config/local-llm/endpoint"
        endpoint.parent.mkdir(parents=True)
        endpoint.write_text("https://qwen.tailnet.ts.net\n")
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.apply("codex.provider")
        providers = tomllib.loads(self.config.read_text())["model_providers"]
        self.assertEqual(providers["llamacpp"]["base_url"], "http://127.0.0.1:8089/v1")
        self.assertEqual(providers["llamacpp-remote"]["base_url"], "https://qwen.tailnet.ts.net/v1")
        self.assertEqual((self.codex / "remote-qwen.config.toml").read_text(),
                         'model = "qwen-38"\nmodel_provider = "llamacpp-remote"\n')
        endpoint.unlink()
        self.assertEqual(self.apply("codex.provider").returncode, 0)
        self.assertNotIn("llamacpp-remote", tomllib.loads(self.config.read_text())["model_providers"])
        self.assertFalse((self.codex / "remote-qwen.config.toml").exists())

    def test_provider_keeps_user_tables_and_reports_drift(self):
        self.opt_in()
        self.config.write_text('model = "gpt-5"\n\n[model_providers.mine]\nname = "kept"\n\n[mcp_servers.x]\ncommand = "y"\n')
        self.apply("codex.provider")
        data = tomllib.loads(self.config.read_text())
        self.assertEqual(data["model"], "gpt-5")
        self.assertEqual(data["model_providers"]["mine"], {"name": "kept"})
        self.assertEqual(data["mcp_servers"], {"x": {"command": "y"}})
        self.config.write_text(self.config.read_text().replace("http://127.0.0.1:8089/v1", "http://elsewhere/v1"))
        self.assertIn("DRIFT    codex.provider", self.apply("--check", "codex.provider").stdout)
        self.apply("codex.provider")
        data = tomllib.loads(self.config.read_text())
        self.assertEqual(data["model_providers"]["llamacpp"]["base_url"], "http://127.0.0.1:8089/v1")
        self.assertEqual(self.apply("--check", "codex.provider").returncode, 0)

    def test_provider_keeps_an_unowned_remote_profile(self):
        self.opt_in()
        remote = self.codex / "remote-qwen.config.toml"
        remote.write_text('model = "mine"\n')
        result = self.apply("codex.provider")
        self.assertIn("conflict", result.stdout)
        self.assertEqual(remote.read_text(), 'model = "mine"\n')

    def test_provider_replaces_its_own_block_without_duplicating(self):
        self.opt_in()
        self.config.write_text('[model_providers.llamacpp]\nname = "old"\nbase_url = "http://x/v1"\nextra = 1\n')
        self.profile.write_text('model = "other"\n')
        self.apply("codex.provider")
        text = self.config.read_text()
        data = tomllib.loads(text)
        self.assertEqual(data["model_providers"]["llamacpp"]["base_url"], "http://127.0.0.1:8089/v1")
        self.assertNotIn("extra", data["model_providers"]["llamacpp"])
        self.assertEqual(text.count("[model_providers.llamacpp]"), 1)
        self.assertEqual(self.profile.read_text(), 'model = "qwen-38"\nmodel_provider = "llamacpp"\n')
        self.assertEqual(self.apply("--check", "codex.provider").returncode, 0)

    def test_provider_removes_a_legacy_in_file_profile(self):
        self.opt_in()
        self.config.write_text('[profiles.local-qwen]\nmodel = "x"\n\n[profiles.other]\nmodel = "y"\n')
        self.apply("codex.provider")
        data = tomllib.loads(self.config.read_text())
        self.assertNotIn("local-qwen", data["profiles"])
        self.assertEqual(data["profiles"]["other"], {"model": "y"})
        self.assertEqual(self.apply("--check", "codex.provider").returncode, 0)

    def test_provider_leaves_an_unwritable_layout_alone(self):
        self.opt_in()
        before = 'model_providers = {llamacpp = {name = "inline"}}\n'
        self.config.write_text(before)
        result = self.apply("codex.provider")
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertIn("conflict codex.provider", result.stdout)
        self.assertEqual(self.config.read_text(), before)
        self.assertFalse(self.profile.exists())


class OmpProviderTests(HarnessCase):
    def setUp(self):
        super().setUp()
        # /opt/homebrew/bin leaves the test PATH with the agent CLIs it also holds, so yq gets a link.
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        yq = shutil.which("yq")
        assert yq is not None, "Mike Farah yq is required"
        (bin_dir / "yq").symlink_to(yq)
        self.env["PATH"] = f"{bin_dir}{os.pathsep}{self.env['PATH']}"
        self.agent = self.home / ".omp/agent"
        self.agent.mkdir(parents=True)
        self.models = self.agent / "models.yml"

    def opt_in(self):
        link = self.home / ".local/bin/qwen-38"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(REPO / "llm/local_llm.py")

    def entry(self, path=None):
        return json.loads(omp.yq_eval('.providers["llama.cpp"]', (path or self.models).read_text()))

    def test_provider_follows_the_qwen_38_link(self):
        self.assertNotIn("omp.provider", self.apply("--check", "omp.provider").stdout)
        self.opt_in()
        self.assertIn("MISSING  omp.provider", self.apply("--check", "omp.provider").stdout)
        self.assertEqual(self.apply("omp.provider").returncode, 0)
        self.assertEqual(self.entry(), {"baseUrl": "http://127.0.0.1:8089", "api": "openai-responses",
                                        "auth": "none", "discovery": {"type": "llama.cpp"}})
        self.assertEqual(self.apply("--check", "omp.provider").returncode, 0)

    def test_provider_uses_the_saved_tailnet_endpoint(self):
        self.opt_in()
        endpoint = self.home / ".config/local-llm/endpoint"
        endpoint.parent.mkdir(parents=True)
        endpoint.write_text("https://qwen.tailnet.ts.net\n")
        self.apply("omp.provider")
        self.assertEqual(self.entry()["baseUrl"], "http://127.0.0.1:8089")
        self.assertEqual(json.loads(omp.yq_eval('.providers["llama.cpp-remote"]', self.models.read_text()))["baseUrl"],
                         "https://qwen.tailnet.ts.net")
        endpoint.unlink()
        self.assertEqual(self.apply("omp.provider").returncode, 0)
        self.assertIsNone(json.loads(omp.yq_eval('.providers["llama.cpp-remote"]', self.models.read_text())))

    def test_provider_keeps_user_providers_and_reports_drift(self):
        self.opt_in()
        self.models.write_text('providers:\n  other:\n    baseUrl: http://kept/v1\n')
        self.apply("omp.provider")
        providers = json.loads(omp.yq_eval(".providers", self.models.read_text()))
        self.assertEqual(providers["other"], {"baseUrl": "http://kept/v1"})
        # Edit through yq so the file stays valid YAML.
        self.models.write_text(subprocess.run(
            ["yq", "eval", '-o=yaml', '.providers["llama.cpp"].baseUrl = "http://elsewhere"', "-"],
            input=self.models.read_text(), capture_output=True, text=True, check=True).stdout)
        self.assertIn("DRIFT    omp.provider", self.apply("--check", "omp.provider").stdout)
        self.apply("omp.provider")
        self.assertEqual(self.entry()["baseUrl"], "http://127.0.0.1:8089")
        self.assertEqual(self.apply("--check", "omp.provider").returncode, 0)

    def test_provider_edits_models_yaml_when_that_is_the_file(self):
        self.opt_in()
        self.models.unlink(missing_ok=True)
        alt = self.agent / "models.yaml"
        alt.write_text("providers: {}\n")
        self.assertEqual(self.apply("omp.provider").returncode, 0)
        self.assertTrue(alt.exists())
        self.assertFalse(self.models.exists())
        self.assertEqual(json.loads(omp.yq_eval('.providers["llama.cpp"]', alt.read_text()))["api"],
                         "openai-responses")

    def test_provider_conflicts_on_invalid_yaml_and_a_missing_root_skips(self):
        self.opt_in()
        self.models.write_text("providers: [broken\n")
        result = self.apply("omp.provider")
        self.assertEqual(result.returncode, 1)
        self.assertIn("conflict omp.provider", result.stdout)
        self.assertEqual(self.models.read_text(), "providers: [broken\n")
        shutil.rmtree(self.agent)
        self.assertIn("skip     omp: omp is not installed", self.apply("omp.provider").stdout)

    def test_provider_conflicts_without_yq(self):
        self.opt_in()
        self.models.write_text("providers: {}\n")
        (self.home / "bin/yq").unlink()
        self.env["PATH"] = f"{self.home / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin"
        result = self.apply("omp.provider")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("conflict omp.provider", result.stdout)
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(self.models.read_text(), "providers: {}\n")


@pytest.mark.slow

class OmpDefaultsTests(HarnessCase):
    def setUp(self):
        super().setUp()
        bin_dir = self.home / "bin"
        bin_dir.mkdir()
        (bin_dir / "omp").symlink_to(HARNESS / "tests/fake_omp.py")
        yq = shutil.which("yq")
        assert yq is not None, "Mike Farah yq >=4.47.1 is required"
        (bin_dir / "yq").symlink_to(yq)
        self.env["PATH"] = f"{bin_dir}{os.pathsep}{self.env['PATH']}"
        self.log = self.home / "omp.log"
        self.config = self.home / ".omp/agent/config.yml"

    def omp(self, *args):
        env = dict(self.env, OMP_PROFILE="default")
        subprocess.run([str(self.home / "bin/omp"), "config", *args], env=env, check=True, capture_output=True)

    def keys(self, path=None):
        return {".".join(path) for path in omp.present((path or self.config).read_text())}

    def test_missing_keys_are_set_on_a_fresh_profile_and_rerun_writes_nothing(self):
        result = self.apply("omp.defaults")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("changed  omp.defaults", result.stdout)
        self.assertEqual(self.keys(), set(omp.wanted()) | {"modelRoles", "tools", "startup", "todo", "plan", "goal",
                                                           "astEdit", "debug", "launch", "archive", "lsp", "browser", "task",
                                                           "eval", "eval.tools"})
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

    def test_aliases_and_merge_keys_follow_yaml_precedence(self):
        # Explicit keys win over a merge key; that row pins BOM.md's yq >=4.47.1 floor.
        self.config.parent.mkdir(parents=True)
        for text, missing in (
            ("base: &base {quiet: false}\nstartup: *base\n", False),
            ("base: &base {startup: {other: true}}\nstartup: {quiet: false}\n<<: *base\n", False),
            ("base: &base {startup: {quiet: false}}\nstartup: {other: true}\n<<: *base\n", True),
        ):
            with self.subTest(text=text):
                self.config.write_text(text)
                result = self.apply("--check", "omp.defaults")
                self.assertIn("MISSING  omp.defaults", result.stdout)
                self.assertEqual("startup.quiet" in result.stdout, missing)
                self.assertEqual(self.config.read_text(), text)
        self.assertFalse(self.log.exists())

    def test_quoted_and_explicit_values_are_present_but_dotted_literals_are_not(self):
        self.config.parent.mkdir(parents=True)
        text = ('"start\\u0075p": {quiet: false}\n\'modelRoles\': {default: null}\n'
                'task: {maxRecursionDepth: 0}\ndefaultThinkingLevel: ""\n"tools.approvalMode": yolo\n')
        self.config.write_text(text)
        result = self.apply("--check", "omp.defaults")
        for key in ("startup.quiet", "modelRoles.default", "task.maxRecursionDepth", "defaultThinkingLevel"):
            self.assertNotIn(key, result.stdout)
        self.assertIn("tools.approvalMode", result.stdout)
        self.assertEqual(self.config.read_text(), text)
        self.assertFalse(self.log.exists())

    def test_invalid_yaml_conflicts_without_writes_in_every_mode(self):
        self.config.parent.mkdir(parents=True)
        for text in ('startup: [fixture-secret\n', '"fixture-secret"\n', "[]\n",
                     "startup: *missing\n", "startup: {}\n---\ntask: {}\n"):
            self.config.write_text(text)
            for mode in ((), ("--check",), ("--dry-run",)):
                with self.subTest(text=text, mode=mode):
                    result = self.apply(*mode, "omp.defaults")
                    self.assertEqual(result.returncode, 1)
                    self.assertIn("conflict omp.defaults", result.stdout)
                    self.assertNotIn("fixture-secret", result.stdout + result.stderr)
                    self.assertEqual(self.config.read_text(), text)
        self.assertFalse(self.log.exists())

    def test_unavailable_or_broken_yq_conflicts_before_any_omp_command(self):
        for failure in (FileNotFoundError("fixture-secret"),
                        subprocess.CalledProcessError(2, ["yq"], stderr="fixture-secret")):
            with self.subTest(failure=failure), mock.patch("omp.subprocess.run", side_effect=failure) as parser:
                result = self.apply("omp.defaults")
                self.assertEqual(result.returncode, 1)
                self.assertIn("conflict omp.defaults", result.stdout)
                self.assertNotIn("fixture-secret", result.stdout + result.stderr)
                parser.assert_called_once()
                self.assertEqual(parser.call_args.args[0][0], "yq")
                self.assertFalse(self.config.exists())
        self.assertFalse(self.log.exists())

    def test_absent_omp_is_skip(self):
        (self.home / "bin/omp").unlink()
        result = self.apply("omp.defaults")
        self.assertEqual(result.returncode, 0)
        self.assertIn("skip     omp: omp is not installed", result.stdout)
        self.assertFalse((self.home / ".omp").exists())

    def test_a_pack_profile_gets_the_gate_but_never_the_defaults(self):
        # The pack owns its profile's provider, model and effort; this repo only adds its guard.
        gateway = self.home / ".omp/profiles/work/agent"
        self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
        # omp is installed (the fake on PATH), so the profile is created and gated on the first run.
        self.assertEqual(self.apply("omp").returncode, 0)
        link = gateway / "extensions/merge-gate.ts"
        self.assertEqual(link.resolve(), (ADAPTERS / "omp/merge-gate.ts").resolve())
        self.assertFalse((gateway / "config.yml").exists())
        self.assertIn(f"ok       omp.gate: {link}", self.apply("--check", "omp.gate").stdout)

    def test_defaults_alone_never_create_a_pack_profile(self):
        # WSL runs omp.defaults on every run; that part never writes to pack profiles.
        self.pack_profiles({"omp": ["~/.omp/profiles/work/agent"]})
        self.assertEqual(self.apply("omp.defaults").returncode, 0)
        self.assertFalse((self.home / ".omp/profiles/work/agent").exists())

    def test_defaults_run_from_a_named_session_still_target_the_default_profile(self):
        selected = self.home / ".omp/profiles/work/agent"
        selected.mkdir(parents=True)
        config = selected / "config.yml"
        config.write_text("modelRoles:\n  default: work/model\n")
        self.env["OMP_PROFILE"] = "work"
        self.assertEqual(self.apply("omp.defaults").returncode, 0)
        self.assertEqual(config.read_text(), "modelRoles:\n  default: work/model\n")
        self.assertIn("task.maxRecursionDepth", self.keys())

    def test_parser_reads_presence_from_flow_maps_comments_and_lists(self):
        # one level of flow mapping, e.g. modelRoles: {default: x}
        text = "# todo:\nmodelRoles: {default: a, \"smol\": b}\nlist:\n  - name: x\n'task':\n  maxRecursionDepth: 2\n"
        self.assertEqual(omp.present(text), {("modelRoles",), ("modelRoles", "default"), ("modelRoles", "smol"),
                                            ("list",), ("task",), ("task", "maxRecursionDepth")})
