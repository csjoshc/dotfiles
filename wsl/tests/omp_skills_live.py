"""Installed OMP discovers the actual linked master skills without a provider prompt."""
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


class OmpSkills(unittest.TestCase):
    def test_rpc_discovers_linked_master_skills_and_honors_explicit_disable(self):
        binary = shutil.which('omp')
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        store = Path(__file__).resolve().parents[2] / 'skills'
        skills = [path for path in store.iterdir() if not path.name.startswith('.') and
                  (path / 'SKILL.md').is_file()]
        self.assertTrue(skills, 'install the configured WSL master skills first')
        with tempfile.TemporaryDirectory(prefix='bootstrap OMP skill discovery ') as scratch:
            root = Path(scratch)
            home = root / 'home'
            links = home / '.omp/agent/skills'
            links.mkdir(parents=True)
            for path in skills:
                (links / path.name).symlink_to(path.resolve(), target_is_directory=True)
            config = root / 'config.yml'
            config.write_text('startup:\n  checkUpdate: false\n  quiet: true\nmarketplace:\n  autoUpdate: off\n')
            env = {name: os.environ[name] for name in ('PATH', 'LANG') if name in os.environ}
            env.update(HOME=str(home),
                       XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                       XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'),
                       OMP_SKIP_SETUP='1')
            def commands(disabled=False):
                args = [cast(str, binary), '--mode', 'rpc', '--no-session', '--no-rules', '--no-lsp',
                        '--no-title', '--no-extensions', '--no-tools', '--config', str(config),
                        '--model', 'openai/gpt-5.2', '--cwd', str(root)]
                if disabled:
                    args.append('--no-skills')
                with (root / 'stderr.log').open('w+') as log:
                    process = subprocess.Popen(args, env=env, cwd=root, stdin=subprocess.PIPE,
                                               stdout=subprocess.PIPE, stderr=log)
                    try:
                        cast(IO[bytes], process.stdin).write(b'{"id":"skills-probe","type":"get_available_commands"}\n')
                        cast(IO[bytes], process.stdin).flush()
                        pending = b''
                        deadline = time.monotonic() + 15
                        while time.monotonic() < deadline:
                            self.assertIsNone(process.poll(), 'private OMP exited before discovery')
                            if not select.select([cast(IO[bytes], process.stdout)], [], [], .1)[0]:
                                continue
                            pending += os.read(cast(IO[bytes], process.stdout).fileno(), 65536)
                            while b'\n' in pending:
                                line, pending = pending.split(b'\n', 1)
                                response = json.loads(line)
                                if response.get('id') == 'skills-probe':
                                    self.assertTrue(response.get('success'), response)
                                    return response['data']['commands']
                        log.seek(0)
                        self.fail('skill discovery timed out: ' + log.read()[-2000:])
                    finally:
                        process.terminate()
                        try:
                            process.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.communicate(timeout=5)
            found = {command['name'] for command in commands() if command.get('source') == 'skill'}
            expected = {'skill:' + path.name for path in skills}
            self.assertTrue(expected <= found, 'missing master skills: ' + repr(sorted(expected - found)))
            self.assertFalse([command for command in commands(disabled=True) if command.get('source') == 'skill'])


if __name__ == '__main__':
    unittest.main()
