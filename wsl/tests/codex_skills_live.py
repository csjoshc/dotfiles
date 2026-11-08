"""Installed Codex app-server discovers linked skills without credentials or a turn."""
import json
import os
import select
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import IO, cast


class CodexSkills(unittest.TestCase):
    def test_private_app_server_discovers_all_linked_master_skills(self):
        binary = shutil.which('codex')
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        store = Path(__file__).resolve().parents[2] / 'skills'
        skills = [path for path in store.iterdir() if not path.name.startswith('.') and
                  (path / 'SKILL.md').is_file()]
        self.assertTrue(skills, 'install the WSL master skills first')
        with tempfile.TemporaryDirectory(prefix='bootstrap Codex skill discovery ') as scratch:
            root = Path(scratch)
            home = root / 'home'
            codex_home = home / '.codex'
            links = codex_home / 'skills'
            links.mkdir(parents=True)
            for path in skills:
                (links / path.name).symlink_to(path.resolve(), target_is_directory=True)
            env = {name: os.environ[name] for name in ('PATH', 'LANG') if name in os.environ}
            env.update(HOME=str(home), CODEX_HOME=str(codex_home),
                       XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                       XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'))
            with (root / 'stderr.log').open('w+') as log:
                process = subprocess.Popen([cast(str, binary), 'app-server', '--listen', 'stdio://'],
                    env=env, cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log)
                pending = b''
                try:
                    def send(value):
                        cast(IO[bytes], process.stdin).write(json.dumps(value).encode() + b'\n')
                        cast(IO[bytes], process.stdin).flush()
                    def receive(identifier):
                        nonlocal pending
                        deadline = time.monotonic() + 15
                        while time.monotonic() < deadline:
                            self.assertIsNone(process.poll(), 'private Codex app-server exited')
                            if not select.select([cast(IO[bytes], process.stdout)], [], [], .1)[0]:
                                continue
                            pending += os.read(cast(IO[bytes], process.stdout).fileno(), 65536)
                            while b'\n' in pending:
                                line, pending = pending.split(b'\n', 1)
                                response = json.loads(line)
                                if response.get('id') == identifier:
                                    self.assertNotIn('error', response, response)
                                    return response['result']
                        log.seek(0)
                        self.fail('Codex skill RPC timed out: ' + log.read()[-2000:])
                    send({'id': 1, 'method': 'initialize', 'params': {
                        'clientInfo': {'name': 'bootstrap_skill_acceptance', 'version': '1.0.0'}}})
                    receive(1)
                    send({'method': 'initialized', 'params': {}})
                    send({'id': 2, 'method': 'skills/list', 'params': {'cwds': [str(root)], 'forceReload': True}})
                    result = receive(2)
                    entry = next(row for row in result['data'] if row['cwd'] == str(root))
                    self.assertEqual(entry.get('errors', []), [])
                    found = {skill['name'] for skill in entry['skills'] if skill.get('enabled', True)}
                    expected = {path.name for path in skills}
                    self.assertTrue(expected <= found, 'missing master skills: ' + repr(sorted(expected - found)))
                finally:
                    process.terminate()
                    try:
                        process.communicate(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate(timeout=5)


if __name__ == '__main__':
    unittest.main()
