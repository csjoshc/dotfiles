"""Command-line selection and refusals use the same owned native source contract."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support_runtime import WaveFixture

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'linux', 'requires real Linux PTY ownership')
class CliTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.wave = WaveFixture(temporary.name)
        self.addCleanup(self.wave.close)
        self.wave.client.env['PATH'] = temporary.name + ':' + self.wave.client.env['PATH']

    def invoke(self, *args):
        return subprocess.run([sys.executable, str(ROOT / 'cli.py'), *args], env=self.wave.client.env,
                              capture_output=True, text=True, timeout=10)

    def test_inspection_reports_only_the_explicit_validated_owner(self):
        result = self.invoke('inspect', '--block', self.wave.identity.block)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['pid'], self.wave.pid)
        state = self.wave.read()
        state['meta']['dotfiles:owner']['start'] = '1'
        self.wave.write(state)
        result = self.invoke('inspect')
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, '')

    def test_unsupported_clone_and_invalid_status_do_not_launch_a_block(self):
        result = self.invoke('clone')
        self.assertEqual(result.returncode, 1)
        self.assertIn('No lease was allocated', result.stderr)
        result = self.invoke('status', 'unknown')
        self.assertEqual(result.returncode, 2)
        self.assertFalse(any(call[0] in {'run', 'term'} for call in self.wave.read()['calls']))


if __name__ == '__main__':
    unittest.main()
