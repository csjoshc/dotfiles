# live: linux-only (exercises WSL's installed OMP and managed profiles)
"""Detect and repair OMP guard drift in private default and pack profiles."""
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PRIMARY = Path.home() / 'dotfiles'


class OMPGuardLive(unittest.TestCase):
    def test_dt_repairs_and_proves_default_and_pack_profiles(self):
        with tempfile.TemporaryDirectory(prefix='dt-omp-live-') as scratch:
            home = Path(scratch)
            (home / 'dotfiles').symlink_to(PRIMARY.resolve())
            binary = home / '.local/bin/cc-safety-net'
            binary.parent.mkdir(parents=True)
            guard = shutil.which('cc-safety-net')
            self.assertIsNotNone(guard)
            binary.symlink_to(Path(guard).resolve())
            packs = home / '.config/bootstrap/harness.d'
            packs.mkdir(parents=True)
            (packs / 'work.json').write_text(json.dumps({'omp': ['~/.omp-work']}))
            originals = {}
            for root in (home / '.omp/agent', home / '.omp-work'):
                root.mkdir(parents=True)
                database = root / 'agent.db'
                with sqlite3.connect(database) as db:
                    db.execute('CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at INTEGER NOT NULL)')
                    db.execute('INSERT INTO settings VALUES (?, ?, ?)', ('probe.fixture', 'true', 1))
                originals[database] = database.read_bytes()
            env = {**os.environ, 'HOME': str(home), 'PI_CODING_AGENT_DIR': str(home / '.omp/agent'),
                   'XDG_CONFIG_HOME': str(home / '.config'), 'XDG_CACHE_HOME': str(home / '.cache'),
                   'XDG_STATE_HOME': str(home / '.state'), 'XDG_DATA_HOME': str(home / '.data'),
                   'DT_STATE': str(home / 'state.json')}
            components = json.loads((ROOT / 'components.json').read_text())['components']
            manifest = home / 'components.json'
            manifest.write_text(json.dumps({'components': [c for c in components if c['id'] == 'omp-hooks']}))
            env['DT_MANIFEST'] = str(manifest)
            command = ['python3', str(ROOT / 'tools/dt.py')]
            before = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertNotEqual(before.returncode, 0, before.stdout)
            self.assertIn('omp_probe.py --repair', before.stdout)
            repair = subprocess.run(['python3', str(ROOT / 'harness/omp_probe.py'), '--repair'],
                                    cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(repair.returncode, 0, repair.stdout + repair.stderr)
            self.assertTrue((home / '.omp/agent/extensions/merge-gate.ts').is_symlink())
            self.assertTrue((home / '.omp-work/extensions/merge-gate.ts').is_symlink())
            for database, before_bytes in originals.items():
                self.assertEqual(database.read_bytes(), before_bytes)
            after = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=40)
            self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
            self.assertIn('check passed', after.stdout)
            for database, before_bytes in originals.items():
                self.assertEqual(database.read_bytes(), before_bytes)


if __name__ == '__main__':
    unittest.main()
