"""Public helper entry points must execute from a normal Linux Git checkout."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class HelperExecutableTests(unittest.TestCase):
    def test_public_helpers_execute_from_the_git_index(self):
        expected = [('herdr/fanout.sh', 'run inside tmux', 1),
                    ('herdr/scrollback.py', 'run inside a tmux or Herdr pane', 1),
                    ('herdr/jump-agent.py', 'usage:', 1),
                    ('bin/notes-store-check.sh', 'is missing', 1)]
        for source, diagnostic, code in expected:
            with self.subTest(source=source), tempfile.TemporaryDirectory(prefix='bootstrap executable ') as temp:
                # Installed helpers link into the checkout, so their sys.path insert finds herdr_backend in herdr/.
                siblings = subprocess.run(['git', 'ls-files', '--', f':(glob){Path(source).parent}/*.py',
                                           'herdr/*.py'],
                                          cwd=ROOT, check=True, capture_output=True, text=True).stdout.split()
                paths = [source, *(path for path in siblings if path != source)]
                subprocess.run(['git', 'checkout-index', '--prefix=' + temp + '/', '--', *paths],
                               cwd=ROOT, check=True, capture_output=True)
                # git hands these over without a file being read, and test-impact takes what a test
                # depends on from the files it read: `test-impact prove` failed this test until it read them.
                for path in paths:
                    (ROOT / path).read_bytes()
                env = dict(os.environ, HOME=temp, TMUX='', TMUX_PANE='')
                try:
                    # cwd outside any repo: notes-store-check resolves the cwd repo's primary checkout.
                    result = subprocess.run([str(Path(temp) / source)], env=env, cwd=temp,
                                            capture_output=True, text=True, timeout=5)
                except PermissionError:
                    self.fail(f'{source} is not executable in a Git checkout')
                self.assertEqual(result.returncode, code, result.stderr)
                if diagnostic:
                    self.assertIn(diagnostic, result.stderr)


if __name__ == '__main__':
    unittest.main()
