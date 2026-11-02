"""Wave WSL startup must change the OS cwd rather than only block metadata."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == 'linux', 'requires Linux zsh')
class StartupTests(unittest.TestCase):
    def test_startup_enters_native_metadata_directory_before_agent_registration(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            desired = home / 'project space 日本語'
            desired.mkdir()
            for name, body in {
                'wsh': '#!/bin/sh\nprintf "%s\\n" "$STARTUP_CWD"\n',
                'python3': '#!/bin/sh\n/usr/bin/python3 -c "import os;print(os.getcwd())" > "$REGISTER_CWD"\n',
            }.items():
                path = home / name
                path.write_text(body)
                path.chmod(0o700)
            driver = home / 'driver.zsh'
            driver.write_text('source "$1"\n/usr/bin/python3 -c "import os;print(os.getcwd())"\n')
            receipt = home / 'registered-cwd'
            env = dict(os.environ, PATH=str(home) + ':/usr/bin:/bin', TMUX='',
                       WAVETERM_BLOCKID='11111111-1111-4111-8111-111111111111',
                       WAVETERM_CONN='wsl://Ubuntu-24.04', STARTUP_CWD=str(desired), REGISTER_CWD=str(receipt))
            result = subprocess.run(['zsh', str(driver), str(ROOT / 'wsl.zsh')], cwd=home, env=env,
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(desired))
            self.assertEqual(receipt.read_text().strip(), str(desired))


if __name__ == '__main__':
    unittest.main()
