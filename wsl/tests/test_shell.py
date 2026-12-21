"""Linux shell contracts; run inside WSL with python3 -m unittest."""
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[2]

# The installed Treehouse contract exposes identity/holder JSON. Keep boundary
# fixtures honest while real lifecycle acceptance runs against the installed tool.
TREEHOUSE_LEASE_STUB = '''#!/usr/bin/python3
import json,os,sys
from pathlib import Path
a=sys.argv[1:]
if a[0]=="return": sys.exit(0)
if os.environ.get("ACQUIRED"): Path(os.environ["ACQUIRED"]).touch()
lease=os.environ["LEASE"]
print(json.dumps(dict(path=lease,lease_id="fixture-lease",lease_holder=a[a.index("--lease-holder")+1])) if "--json" in a else lease)
sys.exit(int(os.environ.get("LEASE_EXIT","0")))
'''


def remove_tree(tmp):
    """Clean up a temp dir that a launch may still be writing into.

    clone.sh and fanout.sh start a detached lease sweep that creates .git/bootstrap-lease-sweep.lock
    in the source repo, and it can land while rmtree walks .git (ENOTEMPTY). Once it has written
    its one file the next attempt succeeds.
    """
    for _ in range(50):
        try:
            return tmp.cleanup()
        except OSError:
            time.sleep(.1)
    tmp.cleanup()


class BaseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bootstrap shell ")
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.repo = Path(self.tmp.name) / "repo with spaces"
        self.repo.mkdir()
        for name in ["wsl", "linux", "utils", "lib", "git", "zsh", "bin", "config", "fresh", "freebuff",
                     "herdr"]:
            shutil.copytree(ROOT / name, self.repo / name)
        # The files the base links take from skills/, av/ and harness/, without the rest of those trees.
        for name in ["lib/tools/coupling.py", "lib/tools/impact.py", "skills/tdd/scripts/tdd.py", "av/av.py", "av/av_attach.py", "harness/apply.py", "av/component.json", "skills/component.json", "harness/component.json"]:  # link-ok: a fixture copy; every link run requires both av files and the three manifests that declare their rows (lib/shell/links.sh)
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, self.repo / name)
        self.env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"),
                        CC_RULES_SRC=str(self.repo / "config/cc-safety-net/rules"),
                        GITCONFIG_SRC=str(self.repo / "git/gitconfig"), GH_GUARD_SRC=str(self.repo / "git/gh-guard.sh"),
                        VAULT_IGNORE_SRC=str(self.repo / "obsidian/vault.gitignore"),  # link-ok: the caller names the vault template the base library copies
                        FREEBBUFF_BUILD_SRC=str(self.repo / "freebuff/build-herdr.sh"))

    def run_base(self, action="wsl_configure_base", dry=0):
        script = ('set -euo pipefail; REPO=$1; DRY=$2; STAMP=test; INCOMPLETE=0; '
                  'CC_RULES_SRC=$REPO/config/cc-safety-net/rules; GITCONFIG_SRC=$REPO/git/gitconfig; '
                  'GH_GUARD_SRC=$REPO/git/gh-guard.sh; VAULT_IGNORE_SRC=$REPO/obsidian/vault.gitignore; '
                  'PACKS_LIB=$REPO/utils/lib/packs.sh; MCP_TEMPLATE_SRC=$REPO/skills/sync/references/mcp.example.json; '
                  'SKILLS_LIB=skills/skills.sh; FREEBBUFF_BUILD_SRC=$REPO/freebuff/build-herdr.sh; '
                  'source "$REPO/lib/shell/common.sh"; source "$REPO/wsl/shell.sh"; ') + action  # link-ok: base package owns the shared shell library
        return subprocess.run(["bash", "-c", script, "test", str(self.repo), str(dry)], env=self.env, text=True, capture_output=True)

    def test_link_discovery_failure_stops_configure_and_status(self):
        manifest = self.repo / "av/component.json"
        manifest.write_text(json.dumps(json.loads(manifest.read_text()), indent=2))
        self.env["BOOTSTRAP_WSL_WINDOWS_HOST"] = "1"
        result = self.run_base("wsl_configure_base || exit 1")
        self.assertIn("links_load:", result.stderr)
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.home / "dotfiles").is_symlink())
        self.assertFalse((self.home / ".gitconfig").exists())
        self.env["BOOTSTRAP_WSL_WINDOWS_HOST"] = "0"
        self.assertIn("shared include missing", self.run_base("wsl_shell_status").stdout)
        result = self.run_base("wsl_git_setup; wsl_shell_status || exit 1")
        self.assertEqual(result.returncode, 1)

    def test_shared_git_setup_does_not_replace_local_identity(self):
        subprocess.run(["git", "config", "--global", "user.email", "local@example.invalid"],
                       env=self.env, check=True)
        result = self.run_base("linux_git_setup")
        self.assertEqual(result.returncode, 0, result.stderr)
        configured = subprocess.run(["git", "config", "--global", "--get", "user.email"],
                                    env=self.env, capture_output=True, text=True, check=True)
        self.assertEqual(configured.stdout.strip(), "local@example.invalid")
        includes = subprocess.run(
            ["git", "config", "--file", str(self.home / ".gitconfig"), "--get-all", "include.path"],
            env=self.env, capture_output=True, text=True, check=True)
        self.assertEqual(includes.stdout.strip(), str(self.repo / "git/gitconfig"))
        self.assertEqual(self.run_base("linux_git_setup").returncode, 0)

    @pytest.mark.slow
    def test_base_links_backups_rerun_and_real_git_identity(self):
        (self.home / ".zshrc").write_text("old shell\n")
        subprocess.run(["git", "config", "--global", "user.name", "Actual User"], env=self.env, check=True)
        subprocess.run(["git", "config", "--global", "credential.helper", "keep-me"], env=self.env, check=True)
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / ".zshrc.pre-bootstrap.test").read_text(), "old shell\n")
        self.assertEqual((self.home / ".zshrc").resolve(), (self.repo / "linux/zshrc").resolve())
        self.assertEqual((self.home / "AGENTS.md").resolve(), (self.repo / "config/global-agent-rules.md").resolve())
        self.assertFalse(os.path.isabs(os.readlink(self.home / ".zshrc")))
        self.assertFalse(os.path.isabs(os.readlink(self.home / ".codex/AGENTS.md")))
        self.assertEqual((self.home / ".AGENTS.md").resolve(), (self.home / "AGENTS.md").resolve())
        self.assertFalse((self.home / ".gitconfig").is_symlink())
        self.assertEqual(self.run_base().returncode, 0)
        for key, expected in [("user.name", "Actual User"), ("credential.helper", "keep-me"), ("user.useConfigOnly", "true")]:
            p = subprocess.run(["git", "config", "--includes", "--global", "--get", key], env=self.env, text=True, capture_output=True)
            self.assertEqual(p.stdout.strip(), expected)
        includes = subprocess.check_output(["git", "config", "--file", str(self.home / ".gitconfig"), "--get-all", "include.path"], env=self.env, text=True)
        self.assertEqual(includes.splitlines(), [str(self.repo / "git/gitconfig")])
        self.assertEqual(self.run_base("wsl_shell_status").returncode, 0)
        (self.home / ".zshrc").unlink()
        self.assertNotEqual(self.run_base("wsl_shell_status").returncode, 0)

    def test_workspace_picker_is_linked_with_backup_and_rerun(self):
        helper = self.home / '.local/bin/bootstrap-workspace'
        helper.parent.mkdir(parents=True)
        helper.write_text('# prior workspace helper\n')
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(helper.is_symlink())
        self.assertEqual(helper.resolve(), (self.repo / 'herdr/workspace.py').resolve())
        self.assertEqual(Path(str(helper) + '.pre-bootstrap.test').read_text(), '# prior workspace helper\n')
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    @pytest.mark.slow
    def test_base_setup_does_not_create_a_checkout_alias(self):
        shortcut = self.home / 'bootstrap'
        shortcut.mkdir()
        (shortcut / 'personal.txt').write_text('keep this directory\n')
        result = self.run_base(dry=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(shortcut.is_symlink())
        self.assertEqual((shortcut / 'personal.txt').read_text(), 'keep this directory\n')
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(shortcut.is_symlink())
        self.assertEqual((shortcut / 'personal.txt').read_text(), 'keep this directory\n')
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    def test_checkout_already_at_shortcut_is_never_moved(self):
        checkout = self.home / 'bootstrap'
        shutil.move(str(self.repo), checkout)
        self.repo = checkout
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(checkout.is_symlink())
        self.assertTrue((checkout / 'linux/zshrc').is_file())
        self.assertFalse((self.home / 'bootstrap.pre-bootstrap.test').exists())
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    def test_checkout_under_shortcut_directory_is_never_moved(self):
        shortcut = self.home / 'bootstrap'
        shortcut.mkdir()
        checkout = shortcut / 'checkout'
        shutil.move(str(self.repo), checkout)
        self.repo = checkout
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(shortcut.is_symlink())
        self.assertTrue((checkout / 'linux/zshrc').is_file())
        self.assertFalse((self.home / 'bootstrap.pre-bootstrap.test').exists())
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    def test_image_opener_is_linked_with_backup_and_rerun(self):
        helper = self.home / '.local/bin/bootstrap-open-image'
        helper.parent.mkdir(parents=True)
        helper.write_text('# prior image helper\n')
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(helper.is_symlink())
        self.assertEqual(helper.resolve(), (self.repo / 'herdr/open-image.py').resolve())  # link-ok: the open-* helpers live with quick-select in herdr/
        self.assertEqual(Path(str(helper) + '.pre-bootstrap.test').read_text(), '# prior image helper\n')
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    def test_inline_image_renderer_is_linked_with_backup_and_rerun(self):
        helper = self.home / '.local/bin/bootstrap-inline-image'
        helper.parent.mkdir(parents=True)
        helper.write_text('# prior renderer\n')
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(helper.is_symlink())
        self.assertEqual(helper.resolve(), (self.repo / 'wsl/inline-image.py').resolve())
        self.assertEqual(Path(str(helper) + '.pre-bootstrap.test').read_text(), '# prior renderer\n')
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    @pytest.mark.slow
    def test_file_opener_is_linked_with_backup_and_rerun(self):
        helper = self.home / '.local/bin/bootstrap-open-file'
        helper.parent.mkdir(parents=True)
        helper.write_text('# prior opener\n')
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(helper.is_symlink())
        self.assertEqual(helper.resolve(), (self.repo / 'herdr/open-file.py').resolve())  # link-ok: the open-* helpers live with quick-select in herdr/
        self.assertEqual(Path(str(helper) + '.pre-bootstrap.test').read_text(), '# prior opener\n')
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    def test_opencode_notification_plugin_is_linked_with_backup_and_rerun(self):
        plugin = self.home / '.config/opencode/plugins/bootstrap-notify.js'
        plugin.parent.mkdir(parents=True)
        plugin.write_text('// personal old adapter\n')
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(plugin.is_symlink())
        self.assertEqual(plugin.resolve(), (self.repo / 'wsl/opencode/bootstrap-notify.js').resolve())
        self.assertEqual(Path(str(plugin) + '.pre-bootstrap.test').read_text(), '// personal old adapter\n')
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    def test_omp_notification_extension_is_linked_with_backup_and_rerun(self):
        extension = self.home / '.omp/agent/extensions/bootstrap-notify.js'
        extension.parent.mkdir(parents=True)
        extension.write_text('// prior local extension\n')
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(extension.is_symlink())
        self.assertEqual(extension.resolve(), (self.repo / 'wsl/omp/bootstrap-notify.js').resolve())
        self.assertEqual(Path(str(extension) + '.pre-bootstrap.test').read_text(), '// prior local extension\n')
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    def test_fresh_editor_config_and_herdr_worktree_links(self):
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        for target, source in [(self.home / '.config/fresh/config.json', 'fresh/config.json'),
                               (self.home / '.config/fresh/init.ts', 'fresh/init.ts'),
                               (self.home / '.config/fresh/themes', 'fresh/themes'),
                               (self.home / '.local/bin/herdr-worktree', 'herdr/herdr_worktree.py')]:
            with self.subTest(target=target):
                self.assertTrue(target.is_symlink())
                self.assertEqual(target.resolve(), (self.repo / source).resolve())
        self.assertEqual(self.run_base().returncode, 0)
        self.assertEqual(self.run_base('wsl_shell_status').returncode, 0)

    def test_base_setup_without_neovim_preserves_existing_editor_config(self):
        editor = self.home / ".config/nvim"
        editor.mkdir(parents=True)
        (editor / "init.lua").write_text("-- my existing editor\n")
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((editor / "init.lua").read_text(), "-- my existing editor\n")
        self.assertFalse(editor.is_symlink())
        self.assertEqual(self.run_base("wsl_shell_status").returncode, 0)

    def test_windows_host_checkout_gets_relative_dotfiles_alias(self):
        self.env["BOOTSTRAP_WSL_WINDOWS_HOST"] = "1"
        alias = self.home / "dotfiles"
        dry_run = self.run_base(dry=1)
        self.assertEqual(dry_run.returncode, 0, dry_run.stdout + dry_run.stderr)
        self.assertIn("dotfiles", dry_run.stdout)
        self.assertFalse(alias.exists())
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(alias.is_symlink())
        self.assertFalse(os.path.isabs(os.readlink(alias)))
        self.assertEqual(alias.resolve(), self.repo.resolve())
        self.assertEqual(self.run_base("wsl_shell_status").returncode, 0)

    def test_native_dotfiles_checkout_is_accepted_on_windows_host(self):
        self.env["BOOTSTRAP_WSL_WINDOWS_HOST"] = "1"
        alias = self.home / "dotfiles"
        self.repo.rename(alias)
        self.repo = alias

        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertTrue(alias.is_dir())
        self.assertFalse(alias.is_symlink())
        self.assertEqual(self.run_base("wsl_shell_status").returncode, 0)

    def test_windows_host_checkout_preserves_foreign_bootstrap_alias(self):
        self.env["BOOTSTRAP_WSL_WINDOWS_HOST"] = "1"
        old = self.home / "bootstrap" / "checkout"
        old.mkdir(parents=True)
        alias = self.home / "dotfiles"
        alias.symlink_to(old, target_is_directory=True)
        result = self.run_base()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(alias.resolve(), old.resolve())

    def test_windows_host_checkout_refuses_to_replace_a_real_dotfiles_directory(self):
        self.env["BOOTSTRAP_WSL_WINDOWS_HOST"] = "1"
        alias = self.home / "dotfiles"
        alias.mkdir()
        marker = alias / "private.txt"
        marker.write_text("preserve\n")
        result = self.run_base()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(marker.read_text(), "preserve\n")
        self.assertFalse(alias.is_symlink())

    def test_dry_run_does_not_write(self):
        p = self.run_base(dry=1)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_default_login_shell_is_configured_idempotently_and_checked(self):
        tools = self.home / "bin"
        tools.mkdir()
        state = self.home / "login-shell"
        state.write_text("/bin/bash")
        for name, body in {
            "getent": 'printf "me:x:1000:1000::%s:%s\\n" "$HOME" "$(cat "$HOME/login-shell")"',
            "id": 'echo me',
            "sudo": 'exec "$@"',
            "chsh": 'printf "%s" "$2" > "$HOME/login-shell"; echo changed >> "$HOME/changes"',
        }.items():
            script = tools / name
            script.write_text("#!/bin/sh\n" + body + "\n")
            script.chmod(0o755)
        self.env["PATH"] = str(tools) + ":" + os.environ["PATH"]
        self.assertNotEqual(self.run_base("wsl_default_shell_status").returncode, 0)
        self.assertEqual(self.run_base("wsl_default_shell", dry=1).returncode, 0)
        self.assertEqual(state.read_text(), "/bin/bash")
        applied = self.run_base("wsl_default_shell")
        self.assertEqual(applied.returncode, 0, applied.stderr)
        self.assertEqual(state.read_text(), "/usr/bin/zsh")
        self.assertEqual(self.run_base("wsl_default_shell_status").returncode, 0)
        self.assertEqual(self.run_base("wsl_default_shell").returncode, 0)
        self.assertEqual((self.home / "changes").read_text(), "changed\n")

    def test_wsl_links_match_the_recorded_list(self):
        # red-first: exempt characterization; the WSL list from before it was built by the shared+WSL rows the manifests declare.
        script = 'REPO=$1; . "$REPO/lib/shell/common.sh"; . "$REPO/wsl/shell.sh"; wsl_base_links; printf "%s\\0" "${WSL_BASE_LINKS[@]}"'
        out = subprocess.run(["bash", "-c", script, "test", str(self.repo)], env=self.env,
                             capture_output=True, text=True, check=True).stdout.split("\0")[:-1]
        short = [s.replace(f"{self.repo}/", "").replace(f"{self.home}/", "~/") for s in out]
        self.assertEqual(sorted(zip(short[::2], short[1::2], strict=True)), sorted([
            ("av/av.py", "~/.local/bin/av"),
            ("av/av_attach.py", "~/.local/bin/av-attach"),
            ("bin/agent-notify.sh", "~/.local/bin/bootstrap-notify"),
            ("bin/guard/protect-branches.sh", "~/.config/git/protect-branches"),
            ("bin/guard/protect-refs.sh", "~/.config/git/protect-refs"),
            ("bin/guard/reject-agent-trailer.sh", "~/.config/git/reject-agent-trailer"),
            ("bin/guard/warn-leave-main.sh", "~/.config/git/warn-leave-main"),
            ("bin/memory-context.sh", "~/.local/bin/agent-memory-context"),
            ("bin/notes-store-check.sh", "~/.local/bin/notes-store-check"),
            ("config/cc-safety-net/policy.json", "~/.cc-safety-net/policy.json"),
            ("config/global-agent-rules.md", "~/AGENTS.md"),
            ("config/skillshare.yaml", "~/.config/skillshare/config.yaml"),
            ("freebuff/agents/buffy-subagents.ts", "~/.agents/buffy-subagents.ts"),
            ("freebuff/agents/explorer.ts", "~/.agents/explorer.ts"),
            ("freebuff/agents/verifier.ts", "~/.agents/verifier.ts"),
            ("freebuff/launch.py", "~/.local/bin/freebuff-worktree"),
            ("fresh/config.json", "~/.config/fresh/config.json"),
            ("fresh/init.ts", "~/.config/fresh/init.ts"),
            ("fresh/themes", "~/.config/fresh/themes"),
            ("git/ignore", "~/.config/git/ignore"),
            ("git/template", "~/.config/git/template"),
            ("git/tidy.sh", "~/.local/bin/git-tidy"),
            ("harness/apply.py", "~/.local/bin/harness-apply"),
            ("lib/tools/coupling.py", "~/.local/bin/coupling"),
            ("lib/tools/impact.py", "~/.local/bin/test-impact"),
            ("skills/tdd/scripts/tdd.py", "~/.local/bin/tdd"),
            ("herdr/clone.sh", "~/.local/bin/bootstrap-clone"),
            ("herdr/fanout.sh", "~/.local/bin/bootstrap-fanout"),
            ("herdr/herdr_worktree.py", "~/.local/bin/herdr-worktree"),
            ("wsl/inline-image.py", "~/.local/bin/bootstrap-inline-image"),
            ("herdr/jump-agent.py", "~/.local/bin/bootstrap-jump-agent"),
            ("wsl/omp/bootstrap-notify.js", "~/.omp/agent/extensions/bootstrap-notify.js"),
            ("herdr/open-file.py", "~/.local/bin/bootstrap-open-file"),  # link-ok: expected install row for the file opener, linked from its herdr home beside quick-select
            ("herdr/open-image.py", "~/.local/bin/bootstrap-open-image"),  # link-ok: expected install row for the image opener, linked from its herdr home beside quick-select
            ("wsl/opencode/bootstrap-notify.js", "~/.config/opencode/plugins/bootstrap-notify.js"),
            ("herdr/quick-select.py", "~/.local/bin/bootstrap-quick-select"),
            ("herdr/scrollback.py", "~/.local/bin/bootstrap-save-scrollback"),
            ("herdr/select-pane.py", "~/.local/bin/bootstrap-select-pane"),
            ("lib/tmux/base.conf", "~/.tmux.conf"),
            ("herdr/workspace.py", "~/.local/bin/bootstrap-workspace"),
            ("linux/zshrc", "~/.zshrc"),
            ("zsh/starship.toml", "~/.config/starship.toml"),
            ("~/AGENTS.md", "~/.AGENTS.md"),
            ("~/AGENTS.md", "~/.codex/AGENTS.md"),
            ("~/AGENTS.md", "~/.config/opencode/AGENTS.md"),
        ]))

    def test_missing_source_and_foreign_git_symlink_fail_without_dangling_links(self):
        # red-first: exempt characterization; validation runs over the whole list before any link.
        (self.repo / "zsh/starship.toml").unlink()
        p = self.run_base()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(f"base: missing {self.repo}/zsh/starship.toml", p.stderr)
        self.assertEqual([path for path in self.home.rglob("*") if path.is_symlink()], [])
        other = self.home / "foreign"
        other.write_text("[user]\n name = Keep\n")
        (self.home / ".gitconfig").symlink_to(other)
        self.assertNotEqual(self.run_base().returncode, 0)
        self.assertEqual(other.read_text(), "[user]\n name = Keep\n")

    def test_local_identity_signing_and_memory_preserved(self):
        local = self.home / ".gitconfig.local"
        local.write_text('[user]\n name = Local Person\n email = local@example.com\n[commit]\n gpgsign = false\n')
        memory = self.home / "AGENTS.md"
        memory.write_text("my memory\n")
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.home / "AGENTS.md.pre-bootstrap.test").read_text(), "my memory\n")
        self.assertEqual(memory.resolve(), (self.repo / "config/global-agent-rules.md").resolve())
        self.assertEqual(subprocess.check_output(["git", "config", "--includes", "--global", "user.email"], env=self.env, text=True).strip(), "local@example.com")
        self.assertEqual(subprocess.check_output(["git", "config", "--includes", "--global", "commit.gpgsign"], env=self.env, text=True).strip(), "false")

    def test_managed_git_symlink_migrates_without_editing_source(self):
        src = self.repo / "git/gitconfig"
        before = src.read_bytes()
        (self.home / ".gitconfig").symlink_to(src)
        result = self.run_base()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.home / ".gitconfig").is_symlink())
        self.assertEqual(src.read_bytes(), before)

    def test_nvm_loads_only_on_demand_and_default_node_tools_resolve(self):
        nvm = self.home / '.nvm'
        (nvm / 'alias').mkdir(parents=True)
        node_bin = nvm / 'versions/node/v24.22.0/bin'
        node_bin.mkdir(parents=True)
        node = node_bin / 'node'
        node.write_text('#!/bin/sh\nprintf "node-ready\\n"\n')
        node.chmod(0o755)
        older = nvm / 'versions/node/v24.9.0/bin'
        older.mkdir(parents=True)
        (older / 'node').write_text('#!/bin/sh\nprintf "old-node\\n"\n')
        (older / 'node').chmod(0o755)
        (nvm / 'nvm.sh').write_text('print loaded >> "$HOME/nvm-loads"\nnvm() { print -r -- "nvm:$*"; }\n')
        (nvm / 'bash_completion').write_text('export NVM_COMPLETION_READY=1\n')
        command = ('source "$1"; [[ ! -e $HOME/nvm-loads ]] || exit 41; '
                   'node; nvm use default; nvm current; '
                   '[[ $(<"$HOME/nvm-loads") == loaded && $NVM_COMPLETION_READY == 1 ]] || exit 42')
        aliases = nvm / 'alias/lts'
        aliases.mkdir()
        (aliases / '*').write_text('lts/krypton\n')
        (aliases / 'krypton').write_text('v24.22.0\n')
        for default in ('24', '24.22', '24.22.0', 'v24.22.0', 'lts/*'):
            with self.subTest(default=default):
                (nvm / 'alias/default').write_text(default + '\n')
                (self.home / 'nvm-loads').unlink(missing_ok=True)
                result = subprocess.run(['zsh', '-dfc', command, 'test', str(ROOT / 'linux/zshrc')],
                                        env=dict(self.env, PATH='/usr/bin:/bin'), capture_output=True, text=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
                self.assertEqual(result.stdout.splitlines(), ['node-ready', 'nvm:use default', 'nvm:current'])
                self.assertEqual((self.home / 'nvm-loads').read_text(), 'loaded\n')

    def test_nvm_alias_cycle_does_not_block_shell_startup(self):
        nvm = self.home / '.nvm'
        (nvm / 'alias').mkdir(parents=True)
        (nvm / 'alias/default').write_text('cycle\n')
        (nvm / 'alias/cycle').write_text('default\n')
        (nvm / 'nvm.sh').write_text('print should-not-load\n')
        result = subprocess.run(['zsh', '-dfc', 'source "$1"; print shell-ready',
                                 'test', str(ROOT / 'linux/zshrc')], env=dict(self.env, PATH='/usr/bin:/bin'),
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'shell-ready')

    def test_login_profile_initializes_tools_and_passes_omp_through(self):
        tools = self.home / "bin"
        tools.mkdir()
        for name, output in {"starship": "export PROMPT_READY=1", "fzf": "export FZF_READY=1",
                             "zoxide": "export ZOXIDE_READY=1"}.items():
            path = tools / name
            path.write_text("#!/bin/sh\nprintf '%s\\n' " + shlex.quote(output) + "\n")
            path.chmod(0o755)
        omp = tools / 'omp'
        omp.write_text('#!/bin/sh\nprintf "%s\\n" "omp/19.0.0" "$@"\nexit 23\n')
        omp.chmod(0o755)
        overlay = self.home / ".zshrc.d"
        overlay.mkdir()
        (overlay / "local.zsh").write_text('export OVERLAY_PROMPT=$PROMPT_READY\n')
        env = dict(self.env, PATH=str(tools) + ":" + os.environ["PATH"])
        # Local acceptance can use an extracted interpreter; CI uses installed zsh.
        prefix = env.get("BOOTSTRAP_TEST_ZSH_ROOT", "")
        init = ""
        if prefix:
            init = 'module_path=(' + shlex.quote(prefix + '/usr/lib/x86_64-linux-gnu/zsh/5.9') + ' $module_path); fpath=(' + shlex.quote(prefix + '/usr/share/zsh/functions/Completion') + ' $fpath); '
        command = (init + 'source "$1"; print -r -- "$PROMPT_READY|$FZF_READY|$ZOXIDE_READY|$OVERLAY_PROMPT|$HISTSIZE"; '
                   '(( ${+functions[omp]} == 0 )) || exit 41; omp \'one two\' \'$literal;[value]\'')
        result = subprocess.run(["zsh", "-dfc", command, "test", str(ROOT / "linux/zshrc")],
                                env=env, capture_output=True, text=True, input="", timeout=20)
        self.assertIn("1|1|1|1|100000", result.stdout)
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-3:], ['omp/19.0.0', 'one two', '$literal;[value]'])
        self.assertNotIn("pinned", result.stderr)

    def test_ordinary_interactive_and_login_shells_load_bootstrap_without_manual_source(self):
        # red-first: exempt characterization of existing startup; guards the real default-launch contract.
        tools = self.home / "bin"
        tools.mkdir()
        for name, variable in [("starship", "PROMPT_READY"), ("fzf", "FZF_READY"),
                               ("zoxide", "ZOXIDE_READY")]:
            path = tools / name
            path.write_text("#!/bin/sh\necho 'export " + variable + "=1'\n")
            path.chmod(0o755)
        self.assertEqual(self.run_base().returncode, 0)
        env = dict(self.env, PATH=str(tools) + ":" + os.environ["PATH"])
        for mode in ("-ic", "-lic"):
            with self.subTest(mode=mode):
                result = subprocess.run(["zsh", mode,
                    '[[ $PROMPT_READY == 1 && $FZF_READY == 1 && $ZOXIDE_READY == 1 && $HISTSIZE == 100000 ]] && print BOOTSTRAP_READY'],
                    env=env, capture_output=True, text=True, input="", timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("BOOTSTRAP_READY", result.stdout)


class ConfigHeaderTests(unittest.TestCase):
    def test_config_names_itself_the_exception_and_both_state_the_incomplete_policy(self):
        config = (ROOT / "wsl/config.sh").read_text()
        check = (ROOT / "wsl/check.sh").read_text()
        # config.sh is the composition root shell.sh's no-linux rule exempts, and says why.
        self.assertIn("declared exception", config)
        self.assertIn("no-linux-import rule", config)
        # Both headers state the INCOMPLETE asymmetry and point at each other.
        self.assertIn("INCOMPLETE policy:", config)
        self.assertIn("freebuff", config)
        self.assertIn("wsl/check.sh differs on purpose", config)
        self.assertIn("INCOMPLETE policy (the asymmetry with wsl/config.sh, on purpose)", check)
        self.assertIn("never sets INCOMPLETE", check)


@unittest.skipUnless(shutil.which("tmux"), "requires real tmux")
class TmuxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bootstrap tmux ")
        self.addCleanup(remove_tree, self.tmp)
        self.root = Path(self.tmp.name)
        self.socket = str(self.root / "socket")
        self.tmux("-f", str(ROOT / "lib/tmux/base.conf"), "new-session", "-d", "-s", "test", "sleep 120")
        self.addCleanup(lambda: self.tmux("kill-server", check=False))
        self.tmux('source-file', str(ROOT / 'lib/tmux/base.conf'))  # Syntax errors must fail, not silently leave defaults.
        self.pane = self.tmux("display-message", "-p", "#{pane_id}").stdout.strip()
        self.env = dict(os.environ, TMUX=self.tmux("display-message", "-p", "#{socket_path},#{pid},0").stdout.strip(), TMUX_PANE=self.pane)

    def tmux(self, *args, check=True):
        return subprocess.run(["tmux", "-S", self.socket, *args], text=True, capture_output=True, check=check)

    def helper(self, name, *args, env=None, cwd=None):
        path = ROOT / name if "/" in name else ROOT / "herdr" / name
        return subprocess.run(["bash", str(path), *args], env=env or self.env, cwd=cwd, text=True, capture_output=True)

    def test_notify_targets_only_current_pane_and_clears(self):
        second = self.tmux("split-window", "-d", "-P", "-F", "#{pane_id}", "sleep 120").stdout.strip()
        for state in ("waiting", "done", "clear"):
            p = self.helper("lib/notify-tmux.sh", state)
            self.assertEqual(p.returncode, 0, p.stderr)
            value = self.tmux("show-options", "-p", "-v", "-t", self.pane, "@bootstrap_agent", check=False).stdout.strip()
            self.assertEqual(value, "" if state == "clear" else state)
            self.assertEqual(self.tmux("show-options", "-p", "-v", "-t", second, "@bootstrap_agent", check=False).stdout, "")
        self.assertNotEqual(self.helper("lib/notify-tmux.sh", "invalid").returncode, 0)
        clean_env = dict(self.env, TMUX="", TMUX_PANE="")
        self.assertEqual(self.helper("lib/notify-tmux.sh", "done", env=clean_env).returncode, 0)

    def test_notify_tracks_state_age_without_reordering_repeated_events(self):
        for state in ('processing', 'waiting', 'ready', 'error', 'idle'):
            result = self.helper('lib/notify-tmux.sh', state)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = 'done' if state == 'ready' else state
            self.assertEqual(self.tmux('show-options', '-pv', '-t', self.pane, '@bootstrap_agent').stdout.strip(), expected)
            stamp = self.tmux('show-options', '-pv', '-t', self.pane, '@bootstrap_agent_since').stdout.strip()
            self.assertRegex(stamp, r'^\d+$')
            self.assertEqual(self.helper('lib/notify-tmux.sh', state).returncode, 0)
            self.assertEqual(self.tmux('show-options', '-pv', '-t', self.pane, '@bootstrap_agent_since').stdout.strip(), stamp)
        self.assertEqual(self.helper('lib/notify-tmux.sh', 'clear').returncode, 0)
        self.assertEqual(self.tmux('show-options', '-pv', '-t', self.pane,
                                  '@bootstrap_agent_since', check=False).stdout.strip(), '')

    def test_clone_single_executable_path_with_spaces(self):
        repo = self.root / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=t@example.com", "commit", "-qm", "initial", "--allow-empty"], check=True)
        lease = self.root / "lease"
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "lease", str(lease)], check=True)
        treehouse = self.root / "treehouse"
        treehouse.write_text(TREEHOUSE_LEASE_STUB)
        treehouse.chmod(0o755)
        record = self.root / "record"
        agent = self.root / "agent with spaces"
        agent.write_text('#!/bin/sh\nprintf "%s" "$PWD" > ' + shlex.quote(str(record)) + '\n')
        agent.chmod(0o755)
        env = dict(self.env, PATH=str(self.root) + ":" + os.environ["PATH"], LEASE=str(lease), RECORD=str(record))
        result = self.helper("clone.sh", str(agent), env=env, cwd=repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        for _ in range(40):
            if record.exists():
                break
            time.sleep(.05)
        self.assertTrue(record.exists(), "single executable with spaces was not launched")
        self.assertEqual(record.read_text(), str(lease))

    def test_clone_split_direction_size_and_returned_pane_id(self):
        repo = self.root / 'source'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty'], check=True)
        lease = self.root / 'lease'
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb', 'lease', str(lease)], check=True)
        treehouse = self.root / 'treehouse'
        treehouse.write_text(TREEHOUSE_LEASE_STUB)
        treehouse.chmod(0o755)
        env = dict(self.env, PATH=str(self.root) + ':' + os.environ['PATH'], LEASE=str(lease),
                   BOOTSTRAP_CLONE_DIRECTION='right', BOOTSTRAP_CLONE_PERCENT='60')
        before = self.tmux('display-message', '-p', '-t', self.pane, '#{pane_width} #{pane_height}').stdout.split()
        result = self.helper('clone.sh', 'sleep', '120', env=env, cwd=repo)
        self.assertEqual(result.returncode, 0, result.stderr)
        new_pane = result.stdout.strip()
        self.assertRegex(new_pane, r'^%\d+$')
        after = self.tmux('display-message', '-p', '-t', new_pane, '#{pane_width} #{pane_height}').stdout.split()
        self.assertEqual(after[1], before[1], 'right split must preserve pane height')
        self.assertGreater(int(after[0]), int(before[0]) // 2, 'new pane should take 60 percent')
        for direction, percent in [('diagonal', '50'), ('right', '0'), ('down', '100'), ('down', 'x')]:
            bad = self.helper('clone.sh', 'sleep', '120', env=dict(env,
                              BOOTSTRAP_CLONE_DIRECTION=direction, BOOTSTRAP_CLONE_PERCENT=percent), cwd=repo)
            self.assertNotEqual(bad.returncode, 0)
        self.assertEqual(len(self.tmux('list-panes', '-F', '#{pane_id}').stdout.splitlines()), 2)

    def test_clone_without_argv_reads_real_foreground_process(self):
        repo = self.root / 'source'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty'], check=True)
        lease = self.root / 'lease'
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb', 'lease', str(lease)], check=True)
        treehouse = self.root / 'treehouse'
        treehouse.write_text(TREEHOUSE_LEASE_STUB)
        treehouse.chmod(0o755)
        agent = self.root / 'agent.py'
        record = self.root / 'argv.json'
        agent.write_text('import json,os,pathlib,sys,time\n'
                         'if os.getcwd()!=sys.argv[1]: pathlib.Path(sys.argv[2]).write_text(json.dumps([os.getcwd(),sys.argv[3:]]))\n'
                         'time.sleep(120)\n')
        source = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', '-c', str(repo),
                           'python3', str(agent), str(repo), str(record), 'literal space', '$(touch injected)').stdout.strip()
        env = dict(self.env, TMUX_PANE=source, PATH=str(self.root) + ':' + os.environ['PATH'], LEASE=str(lease))
        # Deliberately invoke from another cwd: source process cwd must win.
        result = self.helper('clone.sh', env=env, cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
# The stub's write_text creates the file before it writes it: read the content, not the path.
        launched = None
        for _ in range(500):
            try:
                launched = json.loads(record.read_text())
                break
            except (OSError, ValueError):
                time.sleep(.02)
        self.assertEqual(launched, [str(lease), ['literal space', '$(touch injected)']],
                         'foreground program was not cloned')
        self.assertFalse((lease / 'injected').exists())

    def test_omp_clone_cwd_flag_cannot_redirect_back_to_the_source_checkout(self):
        self.assert_clone_cwd_flags('omp', ('--cwd', '--cwd='))

    def test_codex_clone_cd_flags_cannot_redirect_back_to_the_source_checkout(self):
        self.assert_clone_cwd_flags('codex', ('-C', '--cd', '--cd='))

    def test_codex_clone_compact_cd_flag_keeps_the_leased_checkout(self):
        self.assert_clone_cwd_flags('codex', ('-C{}', '-C={}'))

    @unittest.skipUnless(shutil.which('node'), 'requires Linux Node')
    def test_codex_npm_launcher_clone_keeps_cd_in_the_leased_checkout(self):
        self.assert_clone_cwd_flags('codex', ('-C', '--cd', '--cd='), node_wrapper=True)

    @unittest.skipUnless(shutil.which('node'), 'requires Linux Node')
    def test_codex_npm_clone_compact_cd_flag_keeps_the_leased_checkout(self):
        self.assert_clone_cwd_flags('codex', ('-C{}', '-C={}'), node_wrapper=True)

    def assert_clone_cwd_flags(self, program, options, node_wrapper=False):
        repo = self.root / 'source repo'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty'], check=True)
        lease = self.root / 'leased worktree'
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb', 'lease', str(lease)], check=True)
        bindir = self.root / 'bin'
        bindir.mkdir()
        treehouse = bindir / 'treehouse'
        treehouse.write_text(TREEHOUSE_LEASE_STUB)
        treehouse.chmod(0o755)
        agent = bindir / program
        record = self.root / 'record.json'
        agent.write_text('#!/usr/bin/python3\nimport json,os,pathlib,sys,time\n'
                         'args=sys.argv[1:]\n'
                         'directory=args[0].split("=",1)[1] if "=" in args[0] else (args[0][2:] if args[0].startswith("-C") and len(args[0])>2 else args[1])\n'
                         'os.chdir(directory)\n'
                         f'pathlib.Path({str(record)!r}).write_text(json.dumps([os.getcwd(),args]))\n'
                         'time.sleep(120)\n')
        agent.chmod(0o755)
        argv = [str(agent)]
        if node_wrapper:
            entrypoint = bindir / '@openai/codex/bin/codex.js'
            entrypoint.parent.mkdir(parents=True)
            entrypoint.write_text('const fs=require("fs"); const args=process.argv.slice(2);\n'
                                  'process.chdir(args[0].includes("=")?args[0].split("=").slice(1).join("="):(args[0].startsWith("-C")&&args[0].length>2?args[0].slice(2):args[1]));\n'
                                  f'fs.writeFileSync({json.dumps(str(record))},JSON.stringify([process.cwd(),args]));\n'
                                  'setInterval(()=>{},10000);\n')
            agent.unlink()
            agent.symlink_to(entrypoint)
            argv = [cast(str, shutil.which('node')), str(agent)]
        env = dict(self.env, PATH=str(bindir) + ':' + os.environ['PATH'], LEASE=str(lease))
        for option in options:
            if '{}' in option:
                flags, expected = [option.format(repo)], [option.format(lease)]
            else:
                flags = [option + str(repo)] if option.endswith('=') else [option, str(repo)]
                expected = [option + str(lease)] if option.endswith('=') else [option, str(lease)]
            with self.subTest(flags=flags):
                literals = (['--system-prompt', '--cwd=/literal', '--append-system-prompt', '--cwd']
                            if program == 'omp' else [])
                result = self.helper('clone.sh', *argv, *flags, *literals, '--', '--cd=keep', 'literal --cwd=keep', cwd=repo, env=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                try:
                    # The stub's write_text creates the file before it writes it: read the content, not the path.
                    launched = None
                    for _ in range(500):
                        try:
                            launched = json.loads(record.read_text())
                            break
                        except (OSError, ValueError):
                            time.sleep(.02)
                    self.assertEqual(launched,
                                     [str(lease), [*expected, *literals, '--', '--cd=keep', 'literal --cwd=keep']])
                finally:
                    self.tmux('kill-pane', '-t', result.stdout.strip(), check=False)
                    record.unlink(missing_ok=True)

    def test_clone_bare_shell_opens_a_shell_without_a_worktree_lease(self):
        self.tmux('set-option', '-g', 'default-shell', '/bin/sh')
        source = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', '-c', str(self.root),
                           'zsh', '-f').stdout.strip()
        result = self.helper('clone.sh', env=dict(self.env, TMUX_PANE=source), cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        pane = result.stdout.strip()
        self.assertRegex(pane, r'^%\d+$')
        # tmux lists a pane before its spawn's cwd is visible to osdep_get_cwd;
        # until then pane_current_path expands to '', so poll it on fresh panes.
        for _ in range(100):
            path = self.tmux('display-message', '-p', '-t', pane,
                             '#{pane_current_path}', check=False).stdout.strip()
            if path == str(self.root):
                break
            time.sleep(.02)
        self.assertEqual(path, str(self.root))

    def test_clone_requires_real_different_worktree_and_preserves_argv(self):
        repo = self.root / "source repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=t@example.com", "commit", "-qm", "initial", "--allow-empty"], check=True)
        worktree = self.root / "leased worktree"
        subprocess.run(["git", "-C", str(repo), "worktree", "add", "-qb", "lease", str(worktree)], check=True)
        bindir = self.root / "bin"
        bindir.mkdir()
        treehouse = bindir / "treehouse"
        treehouse.write_text(TREEHOUSE_LEASE_STUB)
        treehouse.chmod(0o755)
        env = dict(self.env, PATH=str(bindir) + ":" + os.environ["PATH"], LEASE=str(worktree))
        record = self.root / "argv.json"
        agent = self.root / "record.py"
        # The record lands by atomic replace, so the exists() poll below never reads a half-written file.
        agent.write_text('import json,os,sys; tmp=sys.argv[1]+".tmp"; f=open(tmp,"w"); '
                         'f.write(json.dumps([os.getcwd(),sys.argv[2:]])); f.close(); os.replace(tmp,sys.argv[1])\n')
        argv = ["python3", str(agent), str(record), "space value", "$(touch should-not-exist)", "a'b; c"]
        for lease, code in [(str(worktree), "2"), (str(repo), "0"), (str(self.root), "0")]:
            badenv = dict(env, LEASE=lease, LEASE_EXIT=code)
            p = self.helper("clone.sh", *argv, cwd=repo, env=badenv)
            self.assertNotEqual(p.returncode, 0, p.stdout)
            self.assertFalse(record.exists())
        p = self.helper("clone.sh", *argv, cwd=repo, env=env)
        self.assertEqual(p.returncode, 0, p.stderr)
        for _ in range(40):
            if record.exists():
                break
            time.sleep(.05)
        import json
        self.assertTrue(record.exists(), p.stderr)
        self.assertEqual(json.loads(record.read_text()), [str(worktree), argv[3:]])
        self.assertFalse((worktree / "should-not-exist").exists())
        self.assertNotEqual(self.helper("clone.sh", *argv, cwd=repo, env=dict(env, TMUX="")).returncode, 0)


if __name__ == "__main__":
    unittest.main()
