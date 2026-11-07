"""Installed private OpenCode service discovers the real linked master skill store."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import cast


class OpenCodeSkills(unittest.TestCase):
    def test_private_service_discovers_all_linked_master_skills(self):
        binary = cast(str, shutil.which('opencode'))
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        store = Path(__file__).resolve().parents[2] / 'skills'
        expected = {path.name for path in store.iterdir() if not path.name.startswith('.') and
                    (path / 'SKILL.md').is_file()}
        self.assertTrue(expected, 'install the WSL master skills first')
        with tempfile.TemporaryDirectory(prefix='bootstrap OpenCode skills ') as scratch:
            root = Path(scratch)
            home = root / 'home'
            link = home / '.config/opencode/skills'
            link.parent.mkdir(parents=True)
            link.mkdir()
            for skill in store.iterdir():
                if not skill.name.startswith('.') and (skill / 'SKILL.md').is_file():
                    (link / skill.name).symlink_to(skill.resolve(), target_is_directory=True)
            env = {name: os.environ[name] for name in ('PATH', 'LANG') if name in os.environ}
            env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                       XDG_DATA_HOME=str(home / '.local/share'), XDG_STATE_HOME=str(home / '.local/state'),
                       XDG_CACHE_HOME=str(home / '.cache'), TMUX='', TMUX_PANE='')
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            with (root / 'server.log').open('w+') as log:
                server = subprocess.Popen([binary, 'serve', '--service', '--hostname', '127.0.0.1', '--port', str(port)],
                    cwd=root, env=env, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 15
                    while time.monotonic() < deadline:
                        self.assertIsNone(server.poll(), 'private OpenCode exited before discovery')
                        if (home / '.local/state/opencode/service.json').is_file():
                            break
                        time.sleep(.1)
                    else:
                        self.fail('private OpenCode did not publish discovery metadata')
                    deadline = time.monotonic() + 10
                    found = set()
                    while time.monotonic() < deadline:
                        # opencode exits before flushing a large reply into a pipe (cut at 256 KiB on
                        # macOS), so capture through a file.
                        reply = root / 'skills.json'
                        with reply.open('w') as out:
                            response = subprocess.run([binary, 'api', 'skill.list', '--param',
                                f'location[directory]={root}'], cwd=root, env=env, stdout=out,
                                stderr=subprocess.PIPE, text=True, timeout=5)
                        self.assertEqual(response.returncode, 0, response.stderr)
                        entries = json.loads(reply.read_text())['data']
                        found = {entry['name'] for entry in entries}
                        if expected <= found:
                            break
                        time.sleep(.1)
                    self.assertTrue(expected <= found, 'missing master skills: ' + repr(sorted(expected - found)) +
                                    '; discovered: ' + repr(sorted(found)))
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
