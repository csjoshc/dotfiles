# live: linux-only (exercises WSL's installed Claude and managed profiles)
"""Detect and repair Claude guard drift in private default and pack profiles."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIMARY = ROOT


class ClaudeGuardLive(unittest.TestCase):
    def test_status_repairs_registrations_and_cli_is_verified_in_isolation(self):
        with tempfile.TemporaryDirectory(prefix='dt-claude-live-') as scratch:
            home = Path(scratch)
            (home / 'dotfiles').symlink_to(PRIMARY.resolve())
            binary = home / '.local/bin/cc-safety-net'
            binary.parent.mkdir(parents=True)
            guard = shutil.which('cc-safety-net')
            self.assertIsNotNone(guard)
            binary.symlink_to(Path(guard).resolve())
            packs = home / '.config/bootstrap/harness.d'
            packs.mkdir(parents=True)
            (packs / 'work.json').write_text(json.dumps({'claude': ['~/.claude-work']}))
            env = {**os.environ, 'HOME': str(home), 'CLAUDE_CONFIG_DIR': str(home / '.claude'),
                   'XDG_CONFIG_HOME': str(home / '.config'), 'XDG_CACHE_HOME': str(home / '.cache'),
                   'XDG_STATE_HOME': str(home / '.state'), 'XDG_DATA_HOME': str(home / '.data'),
                   'DT_STATE': str(home / 'state.json')}
            components = json.loads((ROOT / 'components.json').read_text())['components']
            manifest = home / 'components.json'
            manifest.write_text(json.dumps({'components': [c for c in components if c['id'] == 'claude-hooks']}))
            env['DT_MANIFEST'] = str(manifest)
            command = ['python3', str(ROOT / 'tools/dt.py')]
            before = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertNotEqual(before.returncode, 0, before.stdout)
            self.assertIn('claude_probe.py --repair', before.stdout)
            repair = subprocess.run(['python3', str(ROOT / 'harness/claude_probe.py'), '--repair'],
                                    cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(repair.returncode, 0, repair.stdout + repair.stderr)
            self.assertTrue((home / '.claude/settings.json').is_file())
            self.assertTrue((home / '.claude-work/settings.json').is_file())
            marker = home / 'callback-fired'
            for config in (home / '.claude', home / '.claude-work'):
                settings = config / 'settings.json'
                data = json.loads(settings.read_text())
                data['hooks']['SessionStart'] = [{'hooks': [{'type': 'command',
                    'command': 'touch ' + str(marker)}]}]
                settings.write_text(json.dumps(data))
            snapshots = {p: p.read_bytes() for p in home.rglob('*') if p.is_file() and not p.is_symlink()}
            isolated = subprocess.run(['python3', '-B', str(ROOT / 'harness/claude_probe.py'), '--isolated'],
                                      cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(isolated.returncode, 0, isolated.stdout + isolated.stderr)
            self.assertIn('effective execution unverified', isolated.stdout)
            after = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
            self.assertIn('check passed', after.stdout)
            self.assertFalse(marker.exists())
            for path, before_bytes in snapshots.items():
                self.assertEqual(path.read_bytes(), before_bytes)


if __name__ == '__main__':
    unittest.main()
