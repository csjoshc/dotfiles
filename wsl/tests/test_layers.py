"""Private Linux layers: real files/Git on a copy of the checkout; only external sync/hook boundaries stubbed."""
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
# skills/.metadata.json pins each upstream skill by the hashes of its gitignored install, which a fresh
# checkout (the container's tree) does not hold and the stub cannot fetch. The copy pins the same names to
# this one file, which the stub's `install` writes, so the sync layer runs as on a fresh machine, offline.
STUB_SKILL = "# stub of the install skillshare makes from skills/.metadata.json\n"


def copy_checkout(dst: Path) -> list[str]:
    """What git sees of the checkout (tracked and untracked, not ignored) as a repo of its own, with
    skills/.metadata.json pinned to the stub skill; returns the pinned names."""
    listing = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-coz", "--exclude-standard"], check=True,
                             capture_output=True).stdout
    for rel in filter(None, listing.decode().split("\0")):
        src = ROOT / rel
        if not os.path.lexists(src):
            continue  # deleted but still in the index
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst / rel, follow_symlinks=False)
    # wsl_git_hooks installs only into a checkout, and utils/lib/skills.sh asks git what it tracks.
    subprocess.run(["git", "-C", str(dst), "init", "-q"], check=True, capture_output=True,
                   env=dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull))
    meta = dst / "skills/.metadata.json"
    if not meta.exists():
        return []
    data = json.loads(meta.read_text())
    for entry in data["entries"].values():
        entry["file_hashes"] = {"SKILL.md": "sha256:" + hashlib.sha256(STUB_SKILL.encode()).hexdigest()}
    meta.write_text(json.dumps(data, indent=2) + "\n")
    return sorted(data["entries"])


class LayersTests(unittest.TestCase):
    repo: Path
    pinned: list[str]

    @classmethod
    def setUpClass(cls):
        # One copy per process: the layers write into HOME, and the only write into the copy is the
        # stub install, which the test that asserts on it removes first.
        tmp = tempfile.TemporaryDirectory(prefix="bootstrap layers repo ")
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name) / "repo"
        cls.pinned = copy_checkout(cls.repo)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bootstrap layers ")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home with spaces"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"))
        self.env['CODEX_HOME'] = str(self.home / '.codex')
        tools = self.base / 'tools/bin'
        tools.mkdir(parents=True)
        (tools / 'python3').symlink_to(sys.executable)
        # utils/lib/skills.sh's one external boundary: each call lands in $HOME/sync-order, in order, and
        # `install` writes the stub skill the copy pins.
        skillshare = tools / 'skillshare'
        skillshare.write_text('#!/bin/bash\necho "$*" >> "$HOME/sync-order"\n'
                              '[[ $1 == diff ]] && echo \'{"targets":[]}\'\n'
                              f'if [[ $1 == install ]]; then for n in {" ".join(self.pinned)}; do\n'
                              f'  d={shlex.quote(str(self.repo / "skills"))}/$n && mkdir -p "$d" && printf \'%s\\n\' \'{STUB_SKILL.rstrip()}\' > "$d/SKILL.md"\n'
                              'done; fi\nexit "${SYNC_FAIL:-0}"\n')
        skillshare.chmod(0o755)
        self.env['PATH'] = str(tools) + ':' + self.env.get('PATH', '/usr/bin:/bin')

    def run_layer(self, action, dry=0):
        pre = 'set -euo pipefail; REPO=$1; DRY=$2; STAMP=test; INCOMPLETE=0; HOOKS=0; GITHOOKS=0; SYNC=1; source "$REPO/utils/lib/common.sh"; source "$REPO/utils/lib/secrets.sh"; source "$REPO/wsl/lib/packs.sh"; source "$REPO/wsl/lib/agents.sh"; '
        return subprocess.run(["bash", "-c", pre + action, "test", str(self.repo), str(dry)], env=self.env, capture_output=True, text=True)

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
        p = self.pack()
        q = self.pack("earlier")
        self.assertEqual(self.add_install(p).returncode, 0)
        self.assertEqual(self.add_install(q, "10").returncode, 0)
        r = self.run_layer("packs_list")
        self.assertEqual([s.split()[0] for s in r.stdout.splitlines()], ["10", "50"])
        shell = self.home / ".zshrc.d/50-private-work.zsh"
        self.assertEqual(shell.resolve(), p / "shell/work.zsh")
        self.assertFalse((self.home / ".skills").exists())
        foreign = self.home / ".zshrc.d/foreign.zsh"
        foreign.write_text("preserve")
        (p / "shell/work.zsh").unlink()
        self.assertEqual(self.run_layer("packs_install_all").returncode, 0)
        self.assertFalse(shell.is_symlink())
        self.assertEqual(foreign.read_text(), "preserve")
        self.assertEqual(self.run_layer("pack_remove private").returncode, 0)
        self.assertTrue(p.is_dir())
        self.assertFalse((self.home / ".config/bootstrap/packs.d/50-private").is_symlink())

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

    def test_sync_runs_skillshare_and_seeds_private_starter(self):
        self.assertTrue(self.pinned, "skills/.metadata.json pins nothing")
        for name in self.pinned:  # a fresh checkout has no install
            shutil.rmtree(self.repo / "skills" / name, ignore_errors=True)
        r = self.run_layer("wsl_agent_sync")
        self.assertEqual(r.returncode, 0, r.stderr)
        master = self.home / ".secrets/mcp.json"
        data = json.loads(master.read_text())
        self.assertEqual(data["mcpServers"], {})
        self.assertFalse(data["_exampleServers"]["example-http"]["enabled"])
        self.assertEqual(master.stat().st_mode & 0o777, 0o600)
        # A fresh checkout: the pinned skill is installed, then the roots are synced.
        self.assertEqual((self.home / "sync-order").read_text().splitlines(), ["install -g", "sync -g"])
        self.assertFalse((self.home / ".skills").exists())
        self.assertEqual(self.run_layer("wsl_agent_sync", dry=1).returncode, 0)
        self.assertEqual((self.home / "sync-order").read_text().splitlines()[-1], "sync -g --dry-run")
        master.write_text('{"mcpServers":{"mine":{"command":"keep"}}}')
        before = master.read_bytes()
        self.assertEqual(self.run_layer("wsl_agent_sync").returncode, 0)
        self.assertEqual(master.read_bytes(), before)

    def test_sync_failure_propagates_without_legacy_mcp_writer(self):
        self.env["SYNC_FAIL"] = "8"
        self.assertNotEqual(self.run_layer("wsl_agent_sync").returncode, 0)
        self.assertFalse((self.home / ".skills").exists())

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
        original: dict[str, Any] = {"theme": "keep", "hooks": {
            "Stop": [{"hooks": [{"type": "command", "command": "my-hook"}]}],
            "Notification": [
                {'hooks': [{'type': 'command', 'command': waiting}]},
                {'matcher': 'auth_success', 'hooks': [{'type': 'command', 'command': 'my-notification'}]},
            ]}}
        settings.write_text(json.dumps(original))
        before = settings.read_bytes()
        self.assertEqual(self.run_layer("wsl_agent_hooks").returncode, 0)
        self.assertEqual(settings.read_bytes(), before)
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
            'type': 'command', 'command': shlex.quote(str(self.home / '.local/bin/bootstrap-notify')) + ' error'}]}])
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
        precommit.write_text('#!/bin/bash\nprintf "%s\\n" "$@" >> "$HOOK_MARKER"\nexit "${HOOK_FAIL:-0}"\n')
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
        self.assertEqual(marker.read_text().splitlines(), ["install", "--hook-type", "pre-commit", "--hook-type",
                                                           "post-merge", "--hook-type", "post-rewrite"])
        self.env["HOOK_FAIL"] = "9"
        self.assertNotEqual(self.run_layer("GITHOOKS=1; wsl_git_hooks").returncode, 0)


if __name__ == "__main__":
    unittest.main()
