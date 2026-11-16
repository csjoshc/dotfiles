"""Noninteractive package checks use an existing Linux Node provider."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class RuntimeProvider(unittest.TestCase):
    def test_status_finds_nvm_default_without_installing_a_second_node(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            nvm = home / '.nvm'
            binaries = nvm / 'versions/node/v24.22.0/bin'
            binaries.mkdir(parents=True)
            for name, version in [('node', 'v24.22.0'), ('npm', '11.19.1')]:
                exe = binaries / name
                exe.write_text('#!/bin/sh\nprintf "%s\\n" "' + version + '"\n')
                exe.chmod(0o755)
            # nvm's documented noninteractive interface: source nvm.sh --no-use,
            # then nvm use --silent default. Only process PATH should change.
            (nvm / 'nvm.sh').write_text('nvm() { export PATH="$NVM_DIR/versions/node/v24.22.0/bin:$PATH"; }\n')
            (home / 'wsl').mkdir()
            (home / 'wsl/packages.tsv').write_text('node|22.0.0|nodejs|lts|-|tree\n')
            env = dict(os.environ, HOME=str(home), NVM_DIR=str(nvm), PATH='/usr/bin:/bin')
            env.pop('BASH_ENV', None)
            script = r'''
set -euo pipefail
REPO=$1
. "$2/linux/wsl/packages.sh"
linux_base_ready() { :; }
linux_apt_missing() { :; }
wsl_status_packages
[[ $- == *u* ]]
[[ $(command -v node) == "$HOME/.nvm/versions/node/v24.22.0/bin/node" ]]
[[ $(npm --version) == 11.19.1 ]]
'''
            result = subprocess.run(['bash', '-c', script, 'provider-test', str(home), str(ROOT)],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('ok node', result.stdout)
            self.assertFalse((home / '.local/share/bootstrap/node').exists())


if __name__ == '__main__':
    unittest.main()
