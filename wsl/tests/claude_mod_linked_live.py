"""Native local mod uses updated source even while its cache version stays old."""
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import claude_approval_interrupt_live as support
import claude_input_live as terminal
import claude_mcp_call_live as call


class ClaudeLinkedMod(support.ClaudeApprovalInterrupt):
    def launch_options(self, config):
        options = call.ClaudeMcpCallFixture.launch_options(self, config)
        private_repo = self.root / 'private source'
        source = private_repo / 'linux/wsl/claude-status'
        shutil.copytree(terminal.ROOT / 'linux/wsl/claude-status', source,
                        ignore=shutil.ignore_patterns('types', 'tsconfig.json', '__pycache__'))
        # Hook reconciliation reads both mergers from $REPO, including this private source.
        shutil.copytree(terminal.ROOT / 'harness', private_repo / 'harness',
                        ignore=shutil.ignore_patterns('tests', '__pycache__'))
        (private_repo / 'herdr').mkdir(parents=True, exist_ok=True)
        shutil.copy2(terminal.ROOT / 'herdr/codex_notify.py', private_repo / 'herdr/codex_notify.py')  # link-ok: codex_notify lives in herdr beside program_clone_lease, which it imports
        manifest = source / '.claude-plugin/plugin.json'
        data = json.loads(manifest.read_text())
        current_version = data['version']
        data['version'] = '0.0.1'
        manifest.write_text(json.dumps(data))
        module = source / 'hooks/register.js'
        current_module = module.read_text()
        module.write_text('export function register(on) {}\n')
        result = subprocess.run([sys.executable, str(source / 'install.py')], env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        backups = set(config.rglob('*.pre-bootstrap-status-*'))
        self.assertTrue(backups)
        data['version'] = current_version
        manifest.write_text(json.dumps(data))
        module.write_text(current_module)

        notifier = Path(self.env['HOME']) / '.local/bin/bootstrap-notify'
        notifier.parent.mkdir(parents=True)
        notifier.symlink_to(terminal.ROOT / 'bin' / 'notify-tmux.sh')
        script = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=linked; HOOKS=1; '
                  'source "$2/linux/wsl/agents.sh"; wsl_agent_hooks')
        result = subprocess.run(['bash', '-c', script, 'test', str(private_repo), str(terminal.ROOT)],
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('already installed; config preserved', result.stdout)
        self.assertEqual(set(config.rglob('*.pre-bootstrap-status-*')), backups,
                         'unchanged live source must not trigger another install/backup')
        entries = json.loads(subprocess.check_output(['claude', 'plugin', 'list', '--json'],
                                                      env=self.env, text=True, timeout=10))
        entry = next(item for item in entries if item['id'] == 'bootstrap-status@bootstrap-local')
        self.assertEqual(entry['version'], '0.0.1')
        self.assertEqual(entry['folderVersion'], current_version)
        self.assertEqual(Path(entry['readFromFolder']), source)
        self.settings = config / 'settings.json'
        # Inherited native permission-cancellation regression must execute the
        # new folder's status handler; the original cached mod has no handler.
        return [*options, '--settings', str(self.settings)]


if __name__ == '__main__':
    unittest.main()
