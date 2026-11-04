# live: linux-only (exercises the installed claude CLI in an isolated profile)
"""The claude live probe must exclude user config and callbacks."""
import json
import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class ClaudeGuardLive(unittest.TestCase):
    def test_isolated_probe_preserves_user_profiles_and_never_runs_callbacks(self):
        with tempfile.TemporaryDirectory(prefix='dt-claude-live-') as scratch:
            home = Path(scratch)
            marker = home / 'callback-fired'
            env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                       XDG_STATE_HOME=str(home / '.state'), XDG_CACHE_HOME=str(home / '.cache'),
                       XDG_DATA_HOME=str(home / '.data'))
            profile = home / '.claude'
            profile.mkdir()
            env['CLAUDE_CONFIG_DIR'] = str(profile)
            (profile / 'settings.json').write_text(json.dumps({'hooks': {'SessionStart': [{'hooks': [
                {'type': 'command', 'command': 'touch ' + shlex.quote(str(marker))}]}]}}))
            packs = home / '.config/bootstrap/harness.d'
            packs.mkdir(parents=True)
            (packs / 'work.json').write_text(json.dumps({'claude': ['~/.claude-work']}))
            extra = home / '.claude-work'
            extra.mkdir()
            (extra / 'settings.json').write_bytes((profile / 'settings.json').read_bytes())
            snapshots = {p: p.read_bytes() for p in home.rglob('*') if p.is_file()}
            result = subprocess.run(['python3', '-B', str(ROOT / 'harness/claude_probe.py')],
                                    cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('effective execution unverified', result.stdout)
            self.assertFalse(marker.exists())
            for path, original in snapshots.items():
                self.assertEqual(path.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
