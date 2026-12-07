"""Private Linux layers: real files/Git on a copy of the checkout; only external sync/hook boundaries stubbed."""
import importlib.util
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
sys.path.insert(0, str(ROOT / "linux/tests/fixtures"))
from skills_stub import install_step, pin_stub_skill  # noqa: E402

_spec = importlib.util.spec_from_file_location("impact", ROOT / "lib/tools/impact.py")  # link-ok: base package owns the repository tooling
assert _spec and _spec.loader
impact = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(impact)


def copy_checkout(dst: Path) -> list[str]:
    """What git sees of the checkout (tracked and untracked, not ignored) as a repo of its own, with
    skills/.metadata.json pinned to the stub skill; returns the pinned names."""
    impact.copy_checkout(ROOT, dst)
    # linux_git_hooks installs only into a checkout, and utils/lib/skills.sh asks git what it tracks.
    subprocess.run(["git", "-C", str(dst), "init", "-q"], check=True, capture_output=True,
                   env=dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull))
    impact.mark_unread(ROOT, dst)  # from here on test-impact counts a read in the copy
    return pin_stub_skill(dst)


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
        # Before the copy goes: test-impact is told which of its files these tests read.
        cls.addClassCleanup(impact.report_reads, ROOT, cls.repo)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="bootstrap layers ")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home with spaces"
        self.home.mkdir()
        self.env = dict(os.environ, HOME=str(self.home), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(self.home / ".gitconfig"),
                        CC_RULES_SRC=str(ROOT / "config/cc-safety-net/rules"), GITCONFIG_SRC=str(ROOT / "git/gitconfig"),
                        GH_GUARD_SRC=str(ROOT / "git/gh-guard.sh"), VAULT_IGNORE_SRC=str(ROOT / "obsidian/vault.gitignore"),  # link-ok: the caller names the vault template the base library copies
                        MCP_TEMPLATE_SRC=str(ROOT / "skills/sync/references/mcp.example.json"),
                        SKILLS_LIB="utils/lib/skills.sh", PACKS_LIB=str(ROOT / "utils/lib/packs.sh"),
                        FREEBBUFF_BUILD_SRC=str(ROOT / "freebuff/build-herdr.sh"))
        self.env['CODEX_HOME'] = str(self.home / '.codex')
        tools = self.base / 'tools/bin'
        tools.mkdir(parents=True)
        (tools / 'python3').symlink_to(sys.executable)
        # utils/lib/skills.sh's one external boundary: each call lands in $HOME/sync-order, in order, and
        # `install` writes the stub skill the copy pins.
        skillshare = tools / 'skillshare'
        skillshare.write_text('#!/bin/bash\necho "$*" >> "$HOME/sync-order"\n'
                              '[[ $1 == diff ]] && echo \'{"targets":[]}\'\n'
                              + install_step(self.pinned, shlex.quote(str(self.repo / "skills")))
                              + 'exit "${SYNC_FAIL:-0}"\n')
        skillshare.chmod(0o755)
        self.env['PATH'] = str(tools) + ':' + self.env.get('PATH', '/usr/bin:/bin')

    def run_layer(self, action, dry=0):
        pre = 'set -euo pipefail; REPO=$1; DRY=$2; STAMP=test; INCOMPLETE=0; HOOKS=0; SYNC=1; source "$REPO/lib/shell/common.sh"; source "$REPO/linux/wsl/packs.sh"; source "$REPO/linux/wsl/agents.sh"; '  # link-ok: base package owns the shared shell library
        return subprocess.run(["bash", "-c", pre + action, "test", str(self.repo), str(dry)], env=self.env, capture_output=True, text=True)

    def pack(self, name="private", order="50"):
        p = self.base / "private packs" / name
        p.mkdir(parents=True)
        for path, data in {"shell/work.zsh": "export WORK=1\n", "skills/private-skill/SKILL.md": "# private\n", "mcp/work.json": '{"mcpServers":{}}', "git/gitconfig.local.example": "[user]\n name = Example\n", "pack.sh": "#!/bin/bash\nexit 88\n", "Brewfile": 'abort "never run"\n'}.items():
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

    def hook_tools(self, gitleaks="echo 8.30.1"):
        """A pre-commit that logs its arguments to the returned file, and a gitleaks, alone on PATH."""
        tools = self.base / "bin"
        tools.mkdir()
        marker = self.base / "hook-calls"
        (tools / "pre-commit").write_text(
            """#!/bin/bash
printf "%s\\n" "$@" >> "$HOOK_MARKER"
if [[ " $* " == *" --hook-type pre-push "* ]]; then
  hook="$PWD/.git/hooks/pre-push"
  if [[ -e $hook ]] && ! grep -Fq "File generated by pre-commit" "$hook"; then
    mv "$hook" "$hook.legacy"
  fi
  cat >"$hook" <<'HOOK'
#!/usr/bin/env bash
# File generated by pre-commit
hook_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
legacy=$hook_dir/pre-push.legacy
if [[ -x $legacy ]]; then "$legacy" "$@"; fi
echo wsl >> "$HOOK_RUN_LOG"
HOOK
  chmod +x "$hook"
fi
exit "${HOOK_FAIL:-0}"
""")
        (tools / "gitleaks").write_text(f'#!/bin/bash\n{gitleaks}\n')
        for tool in tools.iterdir():
            tool.chmod(0o755)
        self.env.update(PATH=str(tools) + ":/usr/bin:/bin", HOOK_MARKER=str(marker),
                        HOOK_RUN_LOG=str(self.base / "hook-run.log"))
        return marker

    def test_git_hooks_require_gitleaks_and_propagate_installer_failure(self):
        marker = self.hook_tools(gitleaks="exit 127")
        self.assertNotEqual(self.run_layer("linux_git_hooks").returncode, 0)
        self.assertFalse(marker.exists())
        (self.base / "bin/gitleaks").write_text('#!/bin/bash\necho 8.30.1\n')
        self.assertEqual(self.run_layer("linux_git_hooks").returncode, 0)
        self.assertEqual(marker.read_text().splitlines(), ["install", "--hook-type", "pre-commit", "--hook-type",
                                                           "pre-push", "--hook-type", "post-merge", "--hook-type",
                                                           "post-rewrite"])
        self.env["HOOK_FAIL"] = "9"
        self.assertNotEqual(self.run_layer("linux_git_hooks").returncode, 0)

    def test_dt_hooks_dispatches_the_push_gate_only_to_wsl(self):
        marker = self.hook_tools()
        # The kernel release is what tells WSL from native Linux; every other uname question goes to the real one.
        uname = self.base / "bin/uname"
        uname.write_text(f'#!/bin/sh\n'
                         '[ "$1" = -s ] && [ -n "$UNAME_S" ] && exec echo "$UNAME_S"\n'
                         '[ "$1" = -r ] && exec echo "$KERNEL"\n'
                         f'exec {shutil.which("uname")} "$@"\n')
        uname.chmod(0o755)
        wsl = ["install", "--hook-type", "pre-commit", "--hook-type", "pre-push", "--hook-type",
               "post-merge", "--hook-type", "post-rewrite"]
        native = ["install", "--hook-type", "pre-commit", "--hook-type", "pre-push", "--hook-type", "post-merge",
                  "--hook-type", "post-rewrite"]

        def dt_hooks(kernel, *flags, interop=""):
            marker.unlink(missing_ok=True)
            result = subprocess.run(["bash", str(self.repo / "utils/lib/admin.sh"), *flags, "hooks"],
                                    env=dict(self.env, KERNEL=kernel, WSL_INTEROP=interop),
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return marker.read_text().splitlines() if marker.exists() else []

        hooks = self.repo / ".git/hooks"
        original = b'#!/bin/bash\necho native >> "$HOOK_RUN_LOG"\n'
        (hooks / "pre-push").write_bytes(original)
        (hooks / "pre-push").chmod(0o755)
        # The last release has only "wsl" in it, the one before only "microsoft": each arm is held.
        for kernel, expected in (("6.8.0-45-generic", native), ("6.6.87.2-microsoft-standard-WSL2", wsl),
                                 ("4.4.0-19041-Microsoft", wsl), ("6.1.0-custom-WSL2", wsl)):
            with self.subTest(kernel=kernel):
                self.assertEqual(dt_hooks(kernel), expected)
                before = {name: (hooks / name).read_bytes() for name in
                          ("pre-push", "pre-push.dotfiles-wsl", "pre-push.legacy", "pre-push.legacy.windows")
                          if (hooks / name).is_file()}
                self.assertEqual(dt_hooks(kernel, "--dry-run"), [], "a dry run installs nothing")
                after = {name: (hooks / name).read_bytes() for name in
                         ("pre-push", "pre-push.dotfiles-wsl", "pre-push.legacy", "pre-push.legacy.windows")
                         if (hooks / name).is_file()}
                self.assertEqual(after, before)

        self.assertEqual(dt_hooks("6.1.0-custom", interop="/run/WSL/123_interop"), wsl)

        dispatch = hooks / "pre-push"
        self.assertIn("dotfiles: WSL-aware push dispatch", dispatch.read_text())
        self.assertEqual((hooks / "pre-push.legacy.windows").read_bytes(), original)
        self.assertIn("dotfiles: Windows-only legacy hook", (hooks / "pre-push.legacy").read_text())
        self.assertTrue((hooks / "pre-push.dotfiles-wsl").is_file())
        dispatcher = dispatch.read_bytes()
        wsl_hook = (hooks / "pre-push.dotfiles-wsl").read_bytes()
        legacy = (hooks / "pre-push.legacy.windows").read_bytes()
        self.assertEqual(dt_hooks("6.6.87.2-microsoft-standard-WSL2"), wsl)
        self.assertEqual(dispatch.read_bytes(), dispatcher, "reinstall preserves the dispatcher")
        self.assertEqual((hooks / "pre-push.dotfiles-wsl").read_bytes(), wsl_hook)
        self.assertEqual((hooks / "pre-push.legacy.windows").read_bytes(), legacy)

        run_log = Path(self.env["HOOK_RUN_LOG"])
        run_log.unlink(missing_ok=True)
        windows_env = dict(self.env, UNAME_S="MINGW64_NT-10.0", KERNEL="windows", WSL_INTEROP="")
        result = subprocess.run(["bash", str(dispatch), "origin", "url", "refs/heads/change", "sha"],
                                env=windows_env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(run_log.read_text().splitlines(), ["native"])

        run_log.unlink()
        wsl_env = dict(self.env, UNAME_S="Linux", KERNEL="6.6.87.2-microsoft-standard-WSL2", WSL_INTEROP="")
        result = subprocess.run(["bash", str(dispatch), "origin", "url", "refs/heads/change", "sha"],
                                env=wsl_env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(run_log.read_text().splitlines(), ["wsl"])

        (hooks / "pre-push.legacy.windows").unlink()
        run_log.unlink()
        result = subprocess.run(["bash", str(dispatch), "origin", "url", "refs/heads/change", "sha"],
                                env=windows_env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(run_log.exists(), "Windows Git keeps the old no-hook behavior when no hook existed")


if __name__ == "__main__":
    unittest.main()
