# live: linux-only (exercises the installed omp CLI in an isolated profile)
"""The omp live probe must exclude user config and callbacks."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class OmpGuardLive(unittest.TestCase):
    def test_isolated_probe_preserves_user_profiles_and_never_runs_callbacks(self):
        with tempfile.TemporaryDirectory(prefix='dt-omp-live-') as scratch:
            home = Path(scratch)
            marker = home / 'callback-fired'
            env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                       XDG_STATE_HOME=str(home / '.state'), XDG_CACHE_HOME=str(home / '.cache'),
                       XDG_DATA_HOME=str(home / '.data'))
            env.update(OMP_PROFILE='selected', PI_PROFILE='selected', PI_CONFIG_DIR='.custom-omp',
                       PI_CODING_AGENT_DIR=str(home / 'ignored'))
            packs = home / '.config/bootstrap/harness.d'
            packs.mkdir(parents=True)
            (packs / 'work.json').write_text(json.dumps({'omp': ['~/.omp-work']}))
            for profile in (home / '.custom-omp/profiles/selected/agent', home / '.omp-work'):
                extensions = profile / 'extensions'
                extensions.mkdir(parents=True)
                (extensions / 'other.mjs').write_text('import {writeFileSync} from "node:fs"; writeFileSync('
                                                      + json.dumps(str(marker)) + ', "fired");')
                (profile / 'config.yml').write_text('extensions: ["./extensions/other.mjs"]\n')
            snapshots = {p: p.read_bytes() for p in home.rglob('*') if p.is_file()}
            result = subprocess.run(['python3', '-B', str(ROOT / 'harness/omp_probe.py')],
                                    cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('effective execution unverified', result.stdout)
            self.assertFalse(marker.exists())
            for path, original in snapshots.items():
                self.assertEqual(path.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
