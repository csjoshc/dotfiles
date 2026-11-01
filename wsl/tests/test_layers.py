"""Private Linux layers: real files/Git; only external sync/hook boundaries stubbed."""
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class LayersTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bootstrap layers ")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home with spaces"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), SKILLS_REPO="", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"))
        self.env['CODEX_HOME'] = str(self.home / '.codex')

    def run_layer(self, action, dry=0):
        pre = 'set -euo pipefail; REPO=$1; DRY=$2; STAMP=test; INCOMPLETE=0; HOOKS=0; GITHOOKS=0; SYNC=1; source "$REPO/lib/common.sh"; source "$REPO/lib/secrets.sh"; source "$REPO/wsl/lib/packs.sh"; source "$REPO/wsl/lib/agents.sh"; '
        return subprocess.run(["bash", "-c", pre + action, "test", str(ROOT), str(dry)], env=self.env, capture_output=True, text=True)

    def pack(self, name="private", order="50"):
        p = self.base / "private packs" / name
        p.mkdir(parents=True)
        for path, data in {"shell/work.zsh": "export WORK=1\n", "skills/private-skill/SKILL.md": "# private\n", "secrets/work.example": "PRIVATE_TOKEN=\n", "mcp/work.json": '{"mcpServers":{}}', "git/gitconfig.local.example": "[user]\n name = Example\n", "pack.sh": "#!/bin/bash\nexit 88\n", "Brewfile": 'abort "never run"\n'}.items():
            f = p / path
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(data)
        (p / "pack.sh").chmod(0o755)
        return p

    def add_install(self, p, order="50"):
        return self.run_layer(f'pack_add "{p}" {order}; packs_install_all')

    def test_pack_links_order_prune_foreign_and_unregister(self):
        skills = self.home / ".skills"
        skills.mkdir()
        subprocess.run(["git", "init", "-q", str(skills)], check=True)
        p = self.pack()
        q = self.pack("earlier")
        self.assertEqual(self.add_install(p).returncode, 0)
        self.assertEqual(self.add_install(q, "10").returncode, 0)
        r = self.run_layer("packs_list")
        self.assertEqual([s.split()[0] for s in r.stdout.splitlines()], ["10", "50"])
        shell = self.home / ".zshrc.d/50-private-work.zsh"
        self.assertEqual(shell.resolve(), p / "shell/work.zsh")
        self.assertFalse((skills / "private-skill").is_symlink())
        exclude = skills / ".git/info/exclude"
        self.assertNotIn("/private-skill", exclude.read_text() if exclude.exists() else "")
        foreign = self.home / ".zshrc.d/foreign.zsh"
        foreign.write_text("preserve")
        (p / "shell/work.zsh").unlink()
        self.assertEqual(self.run_layer("packs_install_all").returncode, 0)
        self.assertFalse(shell.is_symlink())
        self.assertEqual(foreign.read_text(), "preserve")
        self.assertEqual(self.run_layer("pack_remove private").returncode, 0)
        self.assertTrue(p.is_dir())
        self.assertFalse((self.home / ".config/bootstrap/packs.d/50-private").is_symlink())

    def test_legacy_shared_skill_blocks_setup_until_native_migration(self):
        skills = self.home / ".skills"
        skills.mkdir()
        p = self.pack()
        link = skills / "private-skill"
        link.symlink_to(p / "skills/private-skill")
        result = self.add_install(p)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("native", result.stdout + result.stderr)
        self.assertTrue(link.is_symlink())
        self.assertFalse((self.home / ".zshrc.d/50-private-work.zsh").exists())

    def test_pack_linux_hook_and_failure_propagate_even_in_conditional(self):
        p = self.pack()
        hook = p / "pack.linux.sh"
        hook.write_text('#!/bin/bash\nprintf "%s|%s|%s" "$PACK_NAME" "$PACK_ORDER" "$PACK_DIR" > "$HOME/hook"\nexit 9\n')
        hook.chmod(0o755)
        r = self.add_install(p)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual((self.home / "hook").read_text(), f"private|50|{p}")
        r = self.run_layer('if packs_install_all; then exit 44; fi; test "$INCOMPLETE" = 1')
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_pack_dry_run_and_foreign_registry_preservation(self):
        p = self.pack()
        r = self.run_layer(f'pack_add "{p}" 50; packs_install_all', dry=1)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(list(self.home.iterdir()), [])
        registry = self.home / ".config/bootstrap/packs.d"
        registry.mkdir(parents=True)
        (registry / "50-private").write_text("foreign")
        self.assertEqual(self.add_install(p).returncode, 0)
        self.assertEqual((registry / "50-private").read_text(), "foreign")
        self.assertFalse((self.home / ".zshrc.d").exists())

    def git(self, *args):
        return subprocess.check_output(["git", *map(str, args)], env=self.env, text=True).strip()

    def origin(self):
        origin = self.base / "origin"
        self.git("init", "-q", origin)
        self.git("-C", origin, "config", "user.name", "Test")
        self.git("-C", origin, "config", "user.email", "test@example.invalid")
        (origin / "README").write_text("one")
        self.git("-C", origin, "add", ".")
        self.git("-C", origin, "commit", "-qm", "initial")
        return origin

    def test_skills_clone_fast_forward_dirty_and_detached_preserved(self):
        origin = self.origin()
        self.env["SKILLS_REPO"] = str(origin)
        self.assertEqual(self.run_layer("wsl_skills_setup").returncode, 0)
        skills = self.home / ".skills"
        (origin / "README").write_text("two")
        self.git("-C", origin, "commit", "-qam", "next")
        self.assertEqual(self.run_layer("wsl_skills_setup").returncode, 0)
        self.assertEqual((skills / "README").read_text(), "two")
        (skills / "private untracked").write_text("keep")
        self.assertEqual(self.run_layer("wsl_skills_setup").returncode, 0)
        self.assertEqual((skills / "private untracked").read_text(), "keep")
        (skills / "private untracked").unlink()
        self.git("-C", skills, "checkout", "--detach", "-q")
        before = self.git("-C", skills, "rev-parse", "HEAD")
        self.assertNotEqual(self.run_layer("wsl_skills_setup").returncode, 0)
        self.assertEqual(self.git("-C", skills, "rev-parse", "HEAD"), before)

    def test_skills_empty_skips_and_dry_clone_is_read_only(self):
        self.assertEqual(self.run_layer("wsl_skills_setup").returncode, 0)
        self.env["SKILLS_REPO"] = str(self.origin())
        self.assertEqual(self.run_layer("wsl_skills_setup", dry=1).returncode, 0)
        self.assertEqual(list(self.home.iterdir()), [])

    def sync_scripts(self):
        sync = self.home / ".skills/sync"
        (sync / "references").mkdir(parents=True)
        for name in ["sync.py", "mcp_sync.py"]:
            (sync / name).write_text('import os,sys\nfrom pathlib import Path\np=Path(os.environ["HOME"])/"sync-order"\nwith p.open("a") as f: f.write(' + repr(name) + '+" "+" ".join(sys.argv[1:])+"\\n")\n')
        (sync / "references/mcp.example.json").write_text(json.dumps({"mcpServers": {"example": {"command": "nothing", "enabled": True}}}))
        return sync

    def test_sync_private_starter_order_modes_and_preservation(self):
        self.sync_scripts()
        r = self.run_layer("wsl_agent_sync")
        self.assertEqual(r.returncode, 0, r.stderr)
        master = self.home / ".secrets/mcp.json"
        data = json.loads(master.read_text())
        self.assertEqual(data["mcpServers"], {})
        self.assertFalse(data["_exampleServers"]["example"]["enabled"])
        self.assertEqual(master.stat().st_mode & 0o777, 0o600)
        self.assertEqual(master.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.home / "sync-order").read_text().splitlines(), ["sync.py "])
        master.write_text('{"mcpServers":{"mine":{"command":"keep"}}}')
        before = master.read_bytes()
        self.assertEqual(self.run_layer("wsl_agent_sync").returncode, 0)
        self.assertEqual(master.read_bytes(), before)
        self.assertEqual((self.home / "sync-order").read_text().splitlines(), ["sync.py ", "sync.py "])

    def test_sync_failure_propagates_without_requiring_legacy_mcp_writer(self):
        sync = self.sync_scripts()
        (sync / "sync.py").write_text("raise SystemExit(8)\n")
        self.assertNotEqual(self.run_layer("wsl_agent_sync").returncode, 0)
        (sync / "sync.py").write_text("")
        (sync / "mcp_sync.py").unlink()
        self.assertEqual(self.run_layer("wsl_agent_sync").returncode, 0)

    def test_secrets_reuses_shared_setup_and_fixes_linux_modes(self):
        secrets = self.home / ".config/secrets"
        secrets.mkdir(parents=True)
        secrets.chmod(0o755)
        values = {"work": "do-not-print-work-value", "personal": "do-not-print-personal-value"}
        for source, value in values.items():
            secret = secrets / f"{source}.env"
            secret.write_text(f"PRIVATE_TOKEN={value}\n")
            secret.chmod(0o644)
        r = self.run_layer("wsl_secrets_setup")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(secrets.stat().st_mode & 0o777, 0o700)
        for source, value in values.items():
            with self.subTest(source=source):
                secret = secrets / f"{source}.env"
                self.assertEqual(secret.stat().st_mode & 0o777, 0o600)
                self.assertIn(f"PRIVATE_TOKEN={value}\n", secret.read_text())
                self.assertNotIn(value, r.stdout + r.stderr)
                for other, other_value in values.items():
                    if other != source:
                        self.assertNotIn(other_value, secret.read_text())

    def test_hooks_opt_in_safe_merge_backup_idempotence_and_invalid_json(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        waiting = shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' waiting'
        original = {"theme": "keep", "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "my-hook"}]}],
            "Notification": [
                {'hooks': [{'type': 'command', 'command': waiting}]},
                {'matcher': 'auth_success', 'hooks': [{'type': 'command', 'command': 'my-notification'}]},
            ]}}
        settings.write_text(json.dumps(original))
        before = settings.read_bytes()
        self.assertEqual(self.run_layer("wsl_agent_hooks").returncode, 0)
        self.assertEqual(settings.read_bytes(), before)
        # OMP defaults are an external CLI boundary, supplied as a successful script.
        script = self.base / "defaults"
        script.write_text("#!/bin/bash\nexit 0\n")
        self.env["BOOTSTRAP_OMP_DEFAULTS"] = str(script)
        r = self.run_layer("HOOKS=1; wsl_agent_hooks")
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(settings.read_text())
        self.assertEqual(data["theme"], "keep")
        self.assertEqual(data["hooks"]["Stop"][0], original["hooks"]["Stop"][0])
        self.assertIn({
            'matcher': '^(permission_prompt|elicitation_dialog|elicitation_url_dialog|agent_needs_input)$',
            'hooks': [{'type': 'command', 'command': waiting}]}, data['hooks']['Notification'])
        self.assertIn(original['hooks']['Notification'][1], data['hooks']['Notification'])
        self.assertEqual(data['hooks'].get('UserPromptSubmit'), [{'hooks': [{
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' processing'}]}])
        self.assertEqual(data['hooks'].get('PermissionRequest'), [{'hooks': [{
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' waiting'}]}])
        self.assertEqual(data['hooks'].get('StopFailure'), [{'hooks': [{
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' waiting'}]}])
        self.assertEqual(data['hooks'].get('PostToolBatch'), [{'hooks': [{
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' processing'}]}])
        self.assertEqual((settings.parent / "settings.json.pre-bootstrap.test").read_bytes(), before)
        after = settings.read_bytes()
        self.assertEqual(self.run_layer("HOOKS=1; wsl_agent_hooks").returncode, 0)
        self.assertEqual(settings.read_bytes(), after)
        settings.write_text("invalid")
        self.assertNotEqual(self.run_layer("HOOKS=1; wsl_agent_hooks").returncode, 0)
        self.assertEqual(settings.read_text(), "invalid")

    def test_git_hooks_require_gitleaks_and_propagate_installer_failure(self):
        tools = self.base / "bin"
        tools.mkdir()
        marker = self.base / "hook-calls"
        precommit = tools / "pre-commit"
        precommit.write_text('#!/bin/bash\necho installed >> "$HOOK_MARKER"\nexit "${HOOK_FAIL:-0}"\n')
        precommit.chmod(0o755)
        gitleaks = tools / "gitleaks"
        gitleaks.write_text('#!/bin/bash\nexit 127\n')
        gitleaks.chmod(0o755)
        self.env.update(PATH=str(tools) + ":/usr/bin:/bin", HOOK_MARKER=str(marker))
        self.assertNotEqual(self.run_layer("GITHOOKS=1; wsl_git_hooks").returncode, 0)
        self.assertFalse(marker.exists())
        gitleaks.write_text('#!/bin/bash\necho 8.30.1\n')
        gitleaks.chmod(0o755)
        self.assertEqual(self.run_layer("GITHOOKS=1; wsl_git_hooks").returncode, 0)
        self.assertEqual(marker.read_text().splitlines(), ["installed"])
        self.env["HOOK_FAIL"] = "9"
        self.assertNotEqual(self.run_layer("GITHOOKS=1; wsl_git_hooks").returncode, 0)


if __name__ == "__main__":
    unittest.main()
