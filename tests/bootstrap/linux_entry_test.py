"""Run the actual Linux entry point against disposable homes and vaults."""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "linux/tests/fixtures"))
import mwg_stub  # noqa: E402

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="bootstrap-wsl.sh needs a Linux host")


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bootstrap integration ")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        tools = self.base / "bin"
        tools.mkdir()
        jq = shutil.which("jq")
        if not jq:
            self.fail("Linux integration tests require jq")
        shutil.copy2(jq, tools / "jq")
        # Account-database boundary: disposable HOME must never change the real user's shell.
        account = tools / "getent"
        account.write_text('#!/bin/sh\nprintf "test:x:1000:1000::%s:/usr/bin/zsh\\n" "$HOME"\n')
        account.chmod(0o755)
        # Stub installed harnesses so bootstrap configures their first-run roots.
        for agent in ("claude", "codex", "devin", "opencode"):
            executable = tools / agent
            executable.write_text("#!/bin/sh\nexit 0\n")
            executable.chmod(0o755)
        # OMP is an external CLI; the fake stores config.yml like the real one, so harness runs for real.
        (tools / "omp").symlink_to(ROOT / "harness/tests/fake_omp.py")
        # cc-safety-net laid out as npm installs it, so guard_install finds it instead of downloading.
        guard = self.base / "npm/lib/node_modules/cc-safety-net"
        (guard / "dist/pi").mkdir(parents=True)
        (guard / "dist/bin").mkdir()
        (guard / "package.json").write_text('{"name": "cc-safety-net"}')
        for entry in ("dist/index.js", "dist/pi/index.js"):
            (guard / entry).write_text("export default () => {};\n")
        (guard / "dist/bin/cc-safety-net.js").write_text("#!/bin/sh\nexit 0\n")
        (guard / "dist/bin/cc-safety-net.js").chmod(0o755)
        (tools / "cc-safety-net").symlink_to(guard / "dist/bin/cc-safety-net.js")
        # Answers mwg_status with the pinned version, so mwg_install never reaches npm.
        (tools / "modern-web-guidance").write_text(f"#!/bin/sh\n{mwg_stub.body()}\n")
        (tools / "modern-web-guidance").chmod(0o755)
        # DT_PARENT marks the run as dt's apply step, so bootstrap's final dt up --record is skipped:
        # it would hash every component-owned file (all of skills/) into the ledger, reads this test
        # does not exercise (tests/dt/record_test.py covers recording).
        self.env = dict(os.environ, HOME=str(self.home),
                        PATH=str(tools) + ":" + os.environ["PATH"], DT_PARENT="1",
                        CC_RULES_SRC=str(ROOT / "config/cc-safety-net/rules"),
                        GITCONFIG_SRC=str(ROOT / "git/gitconfig"), GH_GUARD_SRC=str(ROOT / "git/gh-guard.sh"),
                        VAULT_IGNORE_SRC=str(ROOT / "obsidian/vault.gitignore"),  # link-ok: the caller names the vault template the base library copies
                        MCP_TEMPLATE_SRC=str(ROOT / "skills/sync/references/mcp.example.json"),
                        SKILLS_LIB="utils/lib/skills.sh", PACKS_LIB=str(ROOT / "utils/lib/packs.sh"),
                        FREEBBUFF_BUILD_SRC=str(ROOT / "freebuff/build-herdr.sh"),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"))
        self.payload = self.base / "obsidian"
        (self.payload / "plugins/obsidian-git").mkdir(parents=True)
        (self.payload / "appearance.json").write_text('{"theme":"shared"}')
        (self.payload / "community-plugins.json").write_text('["obsidian-git"]')
        (self.payload / "plugins/obsidian-git/data.json").write_text(json.dumps({
            "commitMessage": "shared", "autoSaveInterval": 1, "autoPushInterval": 0,
            "autoPullInterval": 10, "autoPullOnBoot": True, "disablePush": False,
            "pullBeforePush": True}))
        self.env["BOOTSTRAP_OBSIDIAN_BASE"] = str(self.payload)

    def run_setup(self, *args):
        return subprocess.run(["bash", str(ROOT / "bootstrap-wsl.sh"), *map(str, args)],
                              env=self.env, capture_output=True, text=True)

    def run_admin(self, *args, env=None):
        """One utils/lib/admin.sh action on Linux, what dt pack, dt vault and dt hooks run."""
        return subprocess.run(["bash", str(ROOT / "utils/lib/admin.sh"), *map(str, args)],
                              env=env or self.env, capture_output=True, text=True)

    def test_shared_linux_agent_sync_preserves_wsl_dry_run_and_failure_contract(self):
        # Stub the two external boundaries, skillshare (never the real binary) and the MCP seed; the
        # python3 utils/lib/skills.sh runs for its pins is real. This asserts orchestration only.
        skillshare = self.base / "bin/skillshare"
        skillshare.write_text(
            '#!/bin/sh\n'
            'printf "%s\\n" "$*" >> "$HOME/skillshare-calls"\n'
            'if [ "$1" = sync ] && [ "${FAIL_SYNC:-0}" = 1 ]; then exit 19; fi\n')
        skillshare.chmod(0o755)
        python = self.base / "bin/python3"
        python.write_text(
            '#!/bin/sh\n'
            'case "$*" in *"/lib/shell/mcp_seed.py "*) printf "%s\\n" "$*" >> "$HOME/python-calls"; exit 0;; esac\n'  # link-ok: base package owns the shared shell library
            f'exec {shlex.quote(sys.executable)} "$@"\n')
        python.chmod(0o755)
        script = (
            'set -euo pipefail; REPO=$1; DRY=$2; SYNC=$3; INCOMPLETE=0; '
            'source "$REPO/$4"; '
            'if "$5"; then printf "complete=%s\\n" "$INCOMPLETE"; '
            'else [[ $INCOMPLETE == 1 ]] || exit 90; exit 1; fi'
        )

        def invoke(source, action, dry=1, sync=1, fail=False):
            return subprocess.run(
                ["bash", "-c", script, "test", str(ROOT), str(dry), str(sync), source, action],
                env=dict(self.env, FAIL_SYNC="1" if fail else "0"),
                capture_output=True, text=True)

        def calls(tool):
            return (self.home / f"{tool}-calls").read_text().splitlines()

        linux = invoke("lib/platform/agents.sh", "linux_agent_sync")  # link-ok: base package owns the platform library
        self.assertEqual(linux.returncode, 0, linux.stdout + linux.stderr)
        synced = ["sync -g --dry-run"]
        self.assertEqual(calls("skillshare"), synced)
        seeded = calls("python")
        self.assertEqual(len(seeded), 1, seeded)
        self.assertIn("/lib/shell/mcp_seed.py --dry-run ", seeded[0])  # link-ok: base package owns the shared shell library
        self.assertFalse((self.home / ".secrets/mcp.json").exists())

        skipped = invoke("linux/wsl/agents.sh", "wsl_agent_sync", sync=0)
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertIn("sync: skipped", skipped.stdout)
        self.assertEqual((calls("skillshare"), calls("python")), (synced, seeded))

        wsl = invoke("linux/wsl/agents.sh", "wsl_agent_sync")
        self.assertEqual(wsl.returncode, 0, wsl.stdout + wsl.stderr)
        self.assertEqual((calls("skillshare"), calls("python")), (synced * 2, seeded * 2))

        # Still a dry run: a real apply reaches `skillshare install` for a missing pin, whose outcome
        # depends on this checkout's skills/ (linux/tests/test_layers.py covers that path on a copy).
        failed = invoke("lib/platform/agents.sh", "linux_agent_sync", fail=True)
        self.assertEqual(failed.returncode, 1, failed.stdout + failed.stderr)
        self.assertIn("FAIL     skills.sh apply failed", failed.stderr)
        self.assertEqual((calls("skillshare"), calls("python")), (synced * 3, seeded * 2))

    def test_shared_config_is_wsl_independent_and_wsl_keeps_operation_order(self):
        # The Linux import must not pull in WSL's aliases, terminal hooks or shell setup.
        script = r'''
set -euo pipefail
REPO=$1; DRY=1; STAMP=test; SYNC=0; HOOKS=0; INCOMPLETE=0
source "$REPO/$2"
if [[ $2 == lib/platform/config.sh ]]; then  # link-ok: base package owns the platform library
  ! declare -F wsl_configure >/dev/null
  ! declare -F wsl_agent_hooks >/dev/null
  ! declare -F wsl_configure_base >/dev/null
fi
wsl_runtime_path() { echo runtime; }
wsl_configure_base() { echo base-links; }
wsl_default_shell() { echo login-shell; }
packs_install_all() { echo packs; }
linux_command() { [[ $1 == cc-safety-net ]]; }
guard_install() { echo guard-install; }
mwg_install() { echo mwg-install; }
guard_rules_sync() { echo guard-rules; }
linux_agent_sync() { echo skill-sync; }
wsl_agent_hooks() { echo wsl-notifications; }
linux_freebuff_build() { echo freebuff; }
if [[ $2 == lib/platform/config.sh ]]; then
  linux_configure_shared wsl
else
  wsl_configure
fi
'''
        def run(source):
            return subprocess.run(
                ["bash", "-c", script, "test", str(ROOT), source],
                env=self.env, capture_output=True, text=True)

        linux = run("lib/platform/config.sh")
        self.assertEqual(linux.returncode, 0, linux.stdout + linux.stderr)
        # A dry run installs no base links, so linux_configure_shared echoes its harness-apply call
        # instead of running it (dt_record's pattern in lib/shell/common.sh).
        shared = ["packs", "guard-install", "mwg-install", "guard-rules",
                  "[dry-run] harness-apply --profile wsl --stamp test --dry-run claude.gate claude.deny "
                  "devin.deny codex.gate devin.gate opencode.gate opencode.permissions omp.gate omp.defaults "
                  "claude.safety codex.safety devin.safety opencode.safety omp.safety claude.lint codex.lint "
                  "devin.lint omp.lint opencode.lint omp.herdr",
                  "skill-sync"]
        self.assertEqual(linux.stdout.splitlines(), shared)

        wsl = run("linux/wsl/config.sh")
        self.assertEqual(wsl.returncode, 0, wsl.stdout + wsl.stderr)
        # The Freebuff step runs for real: the script sets no NO_PACKAGES, so this covers its default.
        self.assertEqual(wsl.stdout.splitlines(), [
            "runtime", "base-links", "login-shell", *shared,
            "wsl-notifications", "freebuff",
            "Linux setup applied. Start login zsh; attach sessions with: tmux new-session -A -s main",
        ])

    def test_pack_remove_rejects_a_name_outside_the_registry(self):
        result = self.run_admin("--dry-run", "pack-remove", "../foreign")
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn("pack: invalid name", result.stderr)

    @pytest.mark.slow
    def test_full_config_rerun_and_no_write_dry_run(self):
        args = ("--no-packages", "--no-sync")
        dry = self.run_setup(*args, "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(list(self.home.iterdir()), [])
        real = self.run_setup(*args)
        self.assertEqual(real.returncode, 0, real.stderr)
        self.assertTrue((self.home / ".zshrc").is_symlink())
        self.assertIn("approvalMode: yolo", (self.home / ".omp/agent/config.yml").read_text())
        before = (self.home / ".gitconfig").read_bytes()
        self.assertEqual(self.run_setup(*args).returncode, 0)
        self.assertEqual((self.home / ".gitconfig").read_bytes(), before)

    def test_fresh_home_gets_gates_and_denies_without_notification_hooks(self):
        result = self.run_setup("--no-packages", "--no-sync")
        self.assertEqual(result.returncode, 0, result.stderr)
        # Through the link run_setup installed in this fake home: it resolves to this checkout's apply.py.
        checked = subprocess.run(
            [str(self.home / ".local/bin/harness-apply"), "--profile", "wsl", "--check",
             "claude.gate", "claude.deny", "devin.deny", "codex.gate", "devin.gate", "opencode.gate",
             "opencode.permissions", "omp.gate", "claude.lint", "devin.lint", "omp.lint", "opencode.lint"],
            env=self.env, capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        adapters = ROOT / "skills/hooks/adapters"
        self.assertEqual((self.home / ".omp/agent/extensions/edit-check.ts").resolve(),
                         (adapters / "omp/edit-check.ts").resolve())
        self.assertEqual((self.home / ".config/opencode/plugins/edit-check.ts").resolve(),
                         (adapters / "opencode/edit-check.ts").resolve())
        claude = json.loads((self.home / ".claude/settings.json").read_text())
        self.assertIn("PreToolUse", claude["hooks"])
        self.assertNotIn("Stop", claude["hooks"])
        lint = [g for g in claude["hooks"].get("PostToolUse", [])
                if any("edit_check.py" in h.get("command", "") for h in g["hooks"])]
        self.assertEqual(len(lint), 1, claude["hooks"])

    def isolated_runtime_tools(self):
        tools = self.base / "bin"
        yq = shutil.which("yq")
        if not yq:
            self.fail("Linux integration tests require yq")
        (tools / "yq").symlink_to(yq)
        (tools / "cc-safety-net").unlink()
        for name in ("bash", "sh", "python3", "git", "uname", "date", "dirname", "basename", "id",
                     "realpath", "readlink", "mkdir", "ln", "cp", "cat", "grep", "sed",
                     "stat", "chmod", "sort", "find", "cmp", "cut", "tr", "head", "tail", "mktemp", "rm", "awk"):
            destination = tools / name
            if not destination.exists():
                destination.symlink_to(cast(str, shutil.which(name, path="/usr/bin:/bin")))
        return tools

    def test_no_packages_initializes_linux_nvm_before_installing_the_guard(self):
        # A non-login WSL PATH may contain Windows npm and no Linux Node provider.
        tools = self.isolated_runtime_tools()
        fallback = tools / "npm"
        fallback.write_text('#!/bin/sh\necho windows > "$HOME/npm-provider"\nexit 91\n')
        fallback.chmod(0o755)
        runtime = self.home / ".nvm/runtime/bin"
        runtime.mkdir(parents=True)
        (runtime / "node").write_text("#!/bin/sh\nexit 0\n")
        (runtime / "node").chmod(0o755)
        # Match npm's bin/package layout, which the harness validates before registering hooks.
        package = self.base / "npm/lib/node_modules/cc-safety-net"
        (runtime / "npm").write_text(
            '#!/bin/sh\necho linux > "$HOME/npm-provider"\n'
            'mkdir -p "$HOME/.local/lib/node_modules" "$HOME/.local/bin"\n'
            f'cp -R "{package}" "$HOME/.local/lib/node_modules/"\n'
            'ln -s ../lib/node_modules/cc-safety-net/dist/bin/cc-safety-net.js '
            '"$HOME/.local/bin/cc-safety-net"\n')
        (runtime / "npm").chmod(0o755)
        nvm = self.home / ".nvm/nvm.sh"
        nvm.write_text('nvm() { if [[ $1 == use ]]; then '
                       'export PATH="$NVM_DIR/runtime/bin:$PATH"; fi; }\n')
        self.env.update(PATH=str(tools), NVM_DIR=str(nvm.parent))
        result = self.run_setup("--no-packages", "--no-sync")
        self.assertEqual((self.home / "npm-provider").read_text().strip(), "linux")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue((self.home / ".local/bin/cc-safety-net").is_symlink())

    def test_guard_check_initializes_existing_nvm_without_a_login_shell(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("requires Linux Node")
        tools = self.isolated_runtime_tools()
        runtime = self.home / ".nvm/runtime/bin"
        runtime.mkdir(parents=True)
        (runtime / "node").symlink_to(node)
        (runtime.parent.parent / "nvm.sh").write_text(
            'nvm() { export PATH="$NVM_DIR/runtime/bin:$PATH"; }\n')
        guard = self.home / ".local/bin/cc-safety-net"
        guard.parent.mkdir(parents=True)
        guard.write_text('#!/usr/bin/env node\nprocess.stdin.resume();\n'
                         'process.stdin.on("end", () => console.log(\'{"permissionDecision":"deny"}\'));\n')
        guard.chmod(0o755)
        shutil.copytree(ROOT / "config/cc-safety-net/rules", self.home / ".cc-safety-net/rules")
        result = subprocess.run(
            [str(tools / "bash"), str(ROOT / "utils/lib/check.sh"), "guard"],
            env=dict(self.env, PATH=str(tools), NVM_DIR=str(runtime.parent.parent)),
            capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout + result.stderr), (0, ""))

    def test_status_reports_a_guard_that_does_not_block(self):
        # The agent hooks fail open when cc-safety-net cannot run, so only status can notice.
        guard = self.home / ".local/bin/cc-safety-net"
        guard.parent.mkdir(parents=True)
        guard.write_text("#!/bin/sh\nexit 127\n")
        guard.chmod(0o755)
        self.assertIn("DRIFT    cc-safety-net ", subprocess.run(["bash", str(ROOT / "utils/lib/check.sh"), "guard"], env=self.env, capture_output=True, text=True).stdout)
        guard.write_text("#!/bin/sh\necho '{\"permissionDecision\":\"deny\"}'\n")
        self.assertNotIn("DRIFT    cc-safety-net ", subprocess.run(["bash", str(ROOT / "utils/lib/check.sh"), "guard"], env=self.env, capture_output=True, text=True).stdout)

    @unittest.skipUnless(str(ROOT).startswith('/mnt/'), 'requires a Windows-mounted checkout')
    def test_no_packages_refuses_windows_npm_without_executing_it(self):
        tools = self.isolated_runtime_tools()
        scratch = ROOT / '.agent-local'
        scratch.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='npm boundary ', dir=scratch) as directory:
            npm = Path(directory) / 'npm'
            npm.write_text('#!/bin/sh\ntouch "$HOME/windows-npm-ran"\nexit 0\n')
            npm.chmod(0o755)
            self.env.update(PATH=f"{directory}:{tools}",
                            NVM_DIR=str(self.home / 'absent-nvm'))
            result = self.run_setup('--no-packages', '--no-sync')
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Linux npm is required', result.stderr)
        self.assertFalse((self.home / 'windows-npm-ran').exists())

    def test_fresh_home_installs_a_template_that_blocks_agent_trailers(self):
        result = self.run_setup("--no-packages", "--no-sync")
        self.assertEqual(result.returncode, 0, result.stderr)
        # Template selection and existing-repo hook integration remain explicit user steps.
        template = self.home / ".config/git/template"
        repository = self.base / "new repository"
        initialized = subprocess.run(
            ["git", "init", "-q", "-b", "feat", f"--template={template}", str(repository)],
            env=self.env, capture_output=True, text=True)
        self.assertEqual(initialized.returncode, 0, initialized.stderr)
        committed = subprocess.run(
            ["git", "-C", str(repository), "-c", "user.name=Test", "-c",
             "user.email=test@example.com", "commit", "--allow-empty", "-F", "-"],
            input="feat: add a thing\n\nCo-Authored-By: Codex <codex@openai.com>\n",
            env=self.env, capture_output=True, text=True)
        self.assertNotEqual(committed.returncode, 0, committed.stdout + committed.stderr)
        self.assertIn("BLOCKED [commit-msg]", committed.stderr)

    def test_fresh_home_template_pushes_a_feature_branch_and_blocks_main(self):
        # The pre-push stub blocks every push when its guard is missing, so setup must link it too.
        result = self.run_setup("--no-packages", "--no-sync")
        self.assertEqual(result.returncode, 0, result.stderr)
        remote = self.base / "remote.git"
        repository = self.base / "pushing repository"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], env=self.env, check=True)
        subprocess.run(["git", "init", "-q", "-b", "feat",
                        f"--template={self.home / '.config/git/template'}", str(repository)],
                       env=self.env, check=True)

        def git(*args):
            return subprocess.run(
                ["git", "-C", str(repository), "-c", "user.name=Test", "-c",
                 "user.email=test@example.com", *args],
                env=self.env, capture_output=True, text=True)

        self.assertEqual(git("commit", "--allow-empty", "-m", "feat: add a thing").returncode, 0)
        self.assertEqual(git("remote", "add", "origin", str(remote)).returncode, 0)
        pushed = git("push", "-q", "origin", "feat")
        self.assertEqual(pushed.returncode, 0, pushed.stderr)
        blocked = git("push", "-q", "origin", "feat:main")
        self.assertNotEqual(blocked.returncode, 0, blocked.stderr)
        self.assertIn("direct push to main", blocked.stderr)

    def test_new_pack_profile_gets_merge_gate_during_setup(self):
        pack = self.base / "pack"
        (pack / "harness").mkdir(parents=True)
        (pack / "harness/profiles.json").write_text(json.dumps({"claude": ["~/.claude-pack"]}))
        # What dt pack add runs: register, then the full setup with its options.
        registered = self.run_admin("pack-add", pack)
        self.assertEqual(registered.returncode, 0, registered.stderr)
        result = self.run_setup("--no-packages", "--no-sync")
        self.assertEqual(result.returncode, 0, result.stderr)
        checked = subprocess.run(
            [str(self.home / ".local/bin/harness-apply"), "--profile", "wsl", "--check",
             "claude.gate"],
            env=self.env, capture_output=True, text=True)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        claude = json.loads((self.home / ".claude-pack/settings.json").read_text())
        self.assertIn("PreToolUse", claude["hooks"])
        self.assertNotIn("Stop", claude["hooks"])

    def test_installed_hook_runs_the_real_notification_helper(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text('{"theme":"preserve"}')
        result = self.run_setup("--no-packages", "--no-sync", "--agent-hooks")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(settings.read_text())
        self.assertEqual(data["theme"], "preserve")
        command = data["hooks"]["Stop"][0]["hooks"][0]["command"]
        event = subprocess.run(["bash", "-c", command], env=dict(self.env, TMUX=""),
                               capture_output=True, text=True)
        self.assertEqual(event.returncode, 0, event.stderr)

    def test_vault_add_update_capture_and_remove_preserve_notes_and_local_state(self):
        vault = self.home / "notes with spaces"
        vault.mkdir()
        (vault / "note.md").write_text("keep my note")
        (vault / ".obsidian").mkdir()
        (vault / ".obsidian/app.json").write_text('{"local":true}')
        result = self.run_admin("vault-add", vault)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(".obsidian/workspace.json", (vault / ".gitignore").read_text().splitlines())
        target = vault / ".obsidian/plugins/obsidian-git/data.json"
        data = json.loads(target.read_text())
        self.assertEqual(data["autoSaveInterval"], 0)
        self.assertTrue(data["disablePush"])
        self.assertFalse(data["pullBeforePush"])
        data["autoSaveInterval"] = 17
        target.write_text(json.dumps(data))
        self.assertEqual(self.run_admin("vault-add", vault, "update").returncode, 0)
        self.assertEqual(json.loads(target.read_text())["autoSaveInterval"], 17)
        (vault / ".obsidian/appearance.json").write_text('{"theme":"captured"}')
        self.assertEqual(self.run_admin("vault-capture", vault).returncode, 0)
        self.assertEqual(json.loads((self.payload / "appearance.json").read_text())["theme"], "captured")
        self.assertEqual(self.run_admin("vault-remove", vault).returncode, 0)
        self.assertEqual((vault / "note.md").read_text(), "keep my note")
        self.assertEqual((vault / ".obsidian/app.json").read_text(), '{"local":true}')
        self.assertFalse((vault / ".obsidian/appearance.json").is_symlink())

    def test_vault_capture_adds_enabled_plugins_and_removes_disabled_ones(self):
        for plugin in ("kept-plugin", "disabled-plugin"):
            directory = self.payload / "plugins" / plugin
            directory.mkdir()
            (directory / "main.js").write_text(plugin)
        (self.payload / "community-plugins.json").write_text(
            json.dumps(["kept-plugin", "disabled-plugin"]))
        vault = self.home / "capture-plugins"
        self.assertEqual(self.run_admin("vault-add", vault).returncode, 0)
        config = vault / ".obsidian"
        (config / "community-plugins.json").write_text(json.dumps(["kept-plugin", "added-plugin"]))
        added = config / "plugins/added-plugin"
        added.mkdir(parents=True)
        (added / "main.js").write_text("added")

        result = self.run_admin("vault-capture", vault)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.payload / "plugins/disabled-plugin").exists())
        self.assertEqual((self.payload / "plugins/added-plugin/main.js").read_text(), "added")
        self.assertEqual(json.loads((self.payload / "community-plugins.json").read_text()),
                         ["kept-plugin", "added-plugin"])

    def test_bootstrap_skip_plugins_drops_a_layer_plugin_from_seeds(self):
        # The engine drops skipped IDs from a new vault's enabled list but still
        # copies their files; Windows removals use BOOTSTRAP_REMOVE_PLUGINS.
        (self.payload / "plugins/obsidian-importer").mkdir()
        (self.payload / "plugins/obsidian-importer/main.js").write_text("x")
        plugins = json.loads((self.payload / "community-plugins.json").read_text())
        plugins.append("obsidian-importer")
        (self.payload / "community-plugins.json").write_text(json.dumps(plugins))
        vault = self.home / "skipped"
        with_skip = self.run_admin("vault-add", vault,
                                   env=dict(self.env, BOOTSTRAP_SKIP_PLUGINS="obsidian-excalidraw-plugin,obsidian-importer"))
        self.assertEqual(with_skip.returncode, 0, with_skip.stderr)
        enabled = json.loads((vault / ".obsidian/community-plugins.json").read_text())
        self.assertEqual(enabled, ["obsidian-git"])
        self.assertTrue((vault / ".obsidian/plugins/obsidian-importer/main.js").is_file())
        second = self.home / "unskipped"
        self.assertEqual(self.run_admin("vault-add", str(second)).returncode, 0)
        self.assertIn("obsidian-importer", json.loads((second / ".obsidian/community-plugins.json").read_text()))

    def test_bootstrap_remove_plugins_prunes_existing_vault_on_update(self):
        importer = self.payload / "plugins/obsidian-importer"
        importer.mkdir()
        (importer / "main.js").write_text("x")
        plugins = json.loads((self.payload / "community-plugins.json").read_text())
        plugins.append("obsidian-importer")
        (self.payload / "community-plugins.json").write_text(json.dumps(plugins))
        vault = self.home / "windows-vault"
        config = vault / ".obsidian"
        config.mkdir(parents=True)
        (config / "community-plugins.json").write_text(json.dumps(
            ["obsidian-git", "obsidian-excalidraw-plugin", "obsidian-importer"]))
        env = dict(self.env,
                   BOOTSTRAP_SKIP_PLUGINS="obsidian-excalidraw-plugin",
                   BOOTSTRAP_REMOVE_PLUGINS="obsidian-importer")
        result = self.run_admin("vault-add", vault, "update", env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((config / "community-plugins.json").read_text()),
                         ["obsidian-git", "obsidian-excalidraw-plugin"])

    def test_plugin_runtime_state_is_per_vault_and_not_drift(self):
        # TaskNotes rewrites its release marker at runtime; like the Git sync
        # keys this is vault-owned state, so add-vault keeps it and status
        # ignores it instead of reporting drift or overwriting the vault.
        (self.payload / "plugins/tasknotes").mkdir(parents=True)
        (self.payload / "plugins/tasknotes/data.json").write_text('{"editorWidth":480}')
        vault = self.home / "stateful"
        (vault / ".obsidian/plugins/tasknotes").mkdir(parents=True)
        (vault / ".obsidian/plugins/tasknotes/data.json").write_text(
            '{"editorWidth":480,"lastNotifiedReleaseVersion":"4.13.10"}')
        result = self.run_admin("vault-add", str(vault))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((vault / ".obsidian/plugins/tasknotes/data.json").read_text()),
                         {"editorWidth": 480, "lastNotifiedReleaseVersion": "4.13.10"})
        loop = '''set -euo pipefail
. "%s/lib/shell/common.sh"; . "%s/linux/wsl/packs.sh"; . "%s/lib/shell/vaults.sh"  # link-ok: base package owns the shared shell library
VAULT='%s'
while IFS=$'\\t' read -r rel src; do
  if ! vault_same "$rel" "$src" "$VAULT/.obsidian/$rel"; then
    printf 'drift: %%s\\n' "$rel"; exit 1
  fi
done < <(vault_files)
echo engine-status-ok
''' % (ROOT, ROOT, ROOT, vault)
        status = subprocess.run(["bash", "-c", loop],
                                env=dict(self.env, BOOTSTRAP_SKIP_PLUGINS="obsidian-importer"),
                                capture_output=True, text=True)
        self.assertEqual(status.returncode, 0, status.stderr + status.stdout)

    def test_vault_dry_run_and_duplicate_basename_are_safe(self):
        vault = self.home / "notes"
        result = self.run_admin("--dry-run", "vault-add", vault)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertEqual(self.run_admin("vault-add", vault).returncode, 0)
        other = self.base / "other/notes"
        other.parent.mkdir()
        self.assertNotEqual(self.run_admin("vault-add", other).returncode, 0)
        self.assertFalse(other.exists())


if __name__ == "__main__":
    unittest.main()
