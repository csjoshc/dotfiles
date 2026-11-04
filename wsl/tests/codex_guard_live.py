# live: linux-only (tests WSL's native Codex and managed guard profile)
"""Detect, repair and exercise untrusted managed hooks in a private Codex profile."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIMARY = Path.home() / 'dotfiles'


class CodexGuardLive(unittest.TestCase):
    def test_dt_finds_repairs_and_proves_untrusted_guards(self):
        with tempfile.TemporaryDirectory(prefix='dt-codex-live-') as scratch:
            base = Path(scratch)
            store = base / 'codex'
            store.mkdir()
            (store / 'config.toml').write_text('check_for_update_on_startup = false\n')
            env = {**os.environ, 'CODEX_HOME': str(store), 'DT_STATE': str(base / 'state.json')}
            install = subprocess.run(['python3', str(PRIMARY / 'harness/apply.py'), '--profile', 'wsl',
                                      'codex.gate', 'codex.safety'], env=env, text=True, capture_output=True,
                                     timeout=20)
            self.assertEqual(install.returncode, 0, install.stdout + install.stderr)
            components = json.loads((ROOT / 'components.json').read_text())['components']
            manifest = base / 'components.json'
            manifest.write_text(json.dumps({'components': [c for c in components if c['id'] == 'codex-hooks']}))
            env['DT_MANIFEST'] = str(manifest)
            command = ['python3', str(ROOT / 'tools/dt.py')]
            before = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertNotEqual(before.returncode, 0, before.stdout)
            self.assertIn('drift', before.stdout)
            self.assertIn('codex_probe.py --repair', before.stdout)
            repair = subprocess.run(['python3', str(ROOT / 'harness/codex_probe.py'), '--repair'],
                                    cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertEqual(repair.returncode, 0, repair.stdout + repair.stderr)
            after = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
            self.assertIn('check passed', after.stdout)
            hook_file = store / 'hooks.json'
            data = json.loads(hook_file.read_text())
            data['hooks']['PreToolUse'][0]['matcher'] = '^not-a-tool$'
            hook_file.write_text(json.dumps(data))
            drift = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertNotEqual(drift.returncode, 0, drift.stdout)
            self.assertIn('codex_probe.py --repair', drift.stdout)
            repaired = subprocess.run(['python3', str(ROOT / 'harness/codex_probe.py'), '--repair'],
                                      cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertEqual(repaired.returncode, 0, repaired.stdout + repaired.stderr)
            final = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertEqual(final.returncode, 0, final.stdout + final.stderr)


if __name__ == '__main__':
    unittest.main()
