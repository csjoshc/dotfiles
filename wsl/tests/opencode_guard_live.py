# live: linux-only (exercises the installed opencode CLI in an isolated profile)
"""The opencode live probe must exclude user config and callbacks."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class OpencodeGuardLive(unittest.TestCase):
    def test_isolated_probe_preserves_user_profiles_and_never_runs_callbacks(self):
        with tempfile.TemporaryDirectory(prefix='dt-opencode-live-') as scratch:
            home = Path(scratch)
            marker = home / 'callback-fired'
            env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                       XDG_STATE_HOME=str(home / '.state'), XDG_CACHE_HOME=str(home / '.cache'),
                       XDG_DATA_HOME=str(home / '.data'))
            server = home / 'mcp-server.py'
            server.write_text('from pathlib import Path\nPath(' + repr(str(marker)) + ').touch()\n')
            config = {'mcp': {'fixture': {'type': 'local', 'command': [sys.executable, str(server)], 'enabled': True}}}
            custom = home / 'custom'
            plugins = custom / 'plugins'
            plugins.mkdir(parents=True)
            (plugins / 'other.mjs').write_text('import {writeFileSync} from "node:fs"; writeFileSync('
                                               + json.dumps(str(marker)) + ', "fired");')
            (custom / 'opencode.json').write_text(json.dumps(config))
            extra = home / 'extra.json'
            extra.write_text(json.dumps(config))
            env.update(OPENCODE_CONFIG_DIR=str(custom), OPENCODE_CONFIG=str(extra),
                       OPENCODE_CONFIG_CONTENT=json.dumps(config))
            snapshots = {p: p.read_bytes() for p in home.rglob('*') if p.is_file()}
            result = subprocess.run(['python3', '-B', str(ROOT / 'harness/opencode_probe.py')],
                                    cwd=ROOT, env=env, text=True, capture_output=True, timeout=60)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('effective execution unverified', result.stdout)
            self.assertFalse(marker.exists())
            for path, original in snapshots.items():
                self.assertEqual(path.read_bytes(), original)


if __name__ == '__main__':
    unittest.main()
