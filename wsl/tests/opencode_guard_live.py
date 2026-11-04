# live: linux-only (exercises WSL's installed OpenCode and managed plugins)
"""Detect and repair OpenCode guard drift using a private config and data store."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIMARY = Path.home() / 'dotfiles'


class OpenCodeGuardLive(unittest.TestCase):
    def test_dt_repairs_and_proves_managed_plugins(self):
        with tempfile.TemporaryDirectory(prefix='dt-opencode-live-') as scratch:
            home = Path(scratch)
            (home / 'dotfiles').symlink_to(PRIMARY.resolve())
            binary = home / '.local/bin/cc-safety-net'
            binary.parent.mkdir(parents=True)
            guard = shutil.which('cc-safety-net')
            self.assertIsNotNone(guard)
            binary.symlink_to(Path(guard).resolve())
            env = {**os.environ, 'HOME': str(home), 'XDG_CONFIG_HOME': str(home / '.config'),
                   'XDG_STATE_HOME': str(home / '.state'), 'XDG_DATA_HOME': str(home / '.data'),
                   'DT_STATE': str(home / 'state.json')}
            env.pop('OPENCODE_CONFIG', None)
            marker = home / 'mcp-started'
            server = home / 'mcp-server.py'
            server.write_text('from pathlib import Path\nPath(' + repr(str(marker)) + ').touch()\n')
            env['OPENCODE_CONFIG_CONTENT'] = json.dumps({'mcp': {'fixture': {
                'type': 'local', 'command': [sys.executable, str(server)], 'enabled': True}}})
            components = json.loads((ROOT / 'components.json').read_text())['components']
            manifest = home / 'components.json'
            manifest.write_text(json.dumps({'components': [c for c in components if c['id'] == 'opencode-hooks']}))
            env['DT_MANIFEST'] = str(manifest)
            command = ['python3', str(ROOT / 'tools/dt.py')]
            before = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertNotEqual(before.returncode, 0, before.stdout)
            self.assertIn('opencode_probe.py --repair', before.stdout)
            repair = subprocess.run(['python3', str(ROOT / 'harness/opencode_probe.py'), '--repair'],
                                    cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(repair.returncode, 0, repair.stdout + repair.stderr)
            self.assertTrue((home / '.config/opencode/plugins/merge-gate.ts').is_symlink())
            after = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
            self.assertIn('check passed', after.stdout)
            self.assertFalse(marker.exists(), 'probe started a configured MCP server')


if __name__ == '__main__':
    unittest.main()
