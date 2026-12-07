# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Installed OpenCode root-TUI clone acceptance, private HOME and no model turn."""
import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from test_shell import TREEHOUSE_LEASE_STUB

ROOT = Path(__file__).resolve().parents[2]


class OpenCodeCloneLive(unittest.TestCase):
    def test_installed_foreground_clone_opens_its_lease_in_the_real_runtime(self):
        self.check_clone(minimal=False)

    def test_installed_mini_foreground_clone_uses_its_leased_worktree(self):
        self.check_clone(minimal=True)

    def test_installed_root_fanout_opens_three_distinct_real_leases(self):
        self.check_clone(minimal=False, fanout=True)

    def test_installed_mini_fanout_opens_three_distinct_real_leases(self):
        self.check_clone(minimal=True, fanout=True)

    def check_clone(self, minimal, fanout=False):
        binary = shutil.which('opencode')
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        temporary = tempfile.TemporaryDirectory(prefix='bootstrap OpenCode live clone ')
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        home = root / 'home'
        record = root / 'locations.jsonl'
        plugin = home / '.config/opencode/plugins/clone-proof.js'
        plugin.parent.mkdir(parents=True)
        plugin.write_text('import {appendFileSync} from "node:fs";\n'
                          'export default {id:"clone-proof",setup(ctx){'
                          f'appendFileSync({json.dumps(str(record))},JSON.stringify(ctx.location.directory)+"\\n");'
                          '}};\n')
        env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
        env.update(HOME=str(home), TERM='xterm-256color',
                   XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                   XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'))
        socket = str(root / 'socket')

        def tmux(*args, check=True):
            return subprocess.run(['tmux', '-S', socket, *args], env=env,
                                  capture_output=True, text=True, check=check, timeout=5)

        self.addCleanup(lambda: tmux('kill-server', check=False))
        tmux('-f', str(ROOT / 'lib/tmux/base.conf'), 'new-session', '-d', '-s', 'clone',
             '-x', '160', '-y', '44', 'sleep 120')
        repo = root / 'source repo'
        lease = root / 'leased worktree'
        subprocess.run(['git', 'init', '-q', str(repo)], env=env, check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial',
                        '--allow-empty'], env=env, check=True)
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb', 'lease', str(lease)],
                       env=env, check=True)
        arguments = ['mini', '--standalone', '--no-replay'] if minimal else ['--standalone', str(repo)]
        source = tmux('new-window', '-d', '-P', '-F', '#{pane_id}', '-c', str(repo if minimal else root),
                      '/usr/bin/env', '-i', *[key + '=' + value for key, value in env.items()],
                      binary, *arguments).stdout.strip()

        def wait_location(directory, pane):
            deadline = time.monotonic() + 18
            while time.monotonic() < deadline:
                locations = [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []
                if str(directory) in locations:
                    return
                time.sleep(.1)
            self.fail('OpenCode did not load the directory context: ' +
                      tmux('capture-pane', '-p', '-t', pane).stdout[-2000:])

        wait_location(repo, source)
        source_before = tmux('display-message', '-p', '-t', source, '#{pane_pid} #{pane_current_path}').stdout
        if fanout:
            self.assertIsNotNone(shutil.which('treehouse'))
            tmux('resize-window', '-t', source, '-x', '160', '-y', '60')
        else:
            treehouse = root / 'treehouse'
            treehouse.write_text(TREEHOUSE_LEASE_STUB)
            treehouse.chmod(0o755)
        clone_env = dict(env, TMUX=tmux('display-message', '-p', '#{socket_path},#{pid},0').stdout.strip(),
                         TMUX_PANE=source, PATH=str(root) + ':' + env['PATH'], LEASE=str(lease),
                         TREEHOUSE_ROOT=str(root / 'pool'))
        result = subprocess.run(['bash', str(ROOT / ('herdr/fanout.sh' if fanout else 'herdr/clone.sh'))], cwd=root,
                                env=clone_env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        if fanout:
            created = set(tmux('list-panes', '-t', source, '-F', '#{pane_id}').stdout.split()) - {source}
            self.assertEqual(len(created), 3)
            directories = set()
            for pane in created:
                fields = subprocess.check_output(['python3', str(ROOT / 'herdr/pane-command.py'), pane], env=clone_env).split(b'\0')
                directory = Path(os.fsdecode(fields[0]))
                self.assertTrue(directory.is_relative_to(root / 'pool'))
                directories.add(str(directory))
                wait_location(directory, pane)
                if minimal:
                    self.assertEqual([os.fsdecode(item) for item in fields[2:-1]], arguments)
                else:
                    self.assertEqual(os.fsdecode(fields[-2]), str(directory))
                self.assertIn(b'--standalone', fields)
                self.assertEqual(subprocess.check_output(['git', '-C', str(directory), 'rev-parse', 'HEAD'],
                                                        env=env),
                                 subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], env=env))
            self.assertEqual(len(directories), 3)
            self.assertEqual(tmux('display-message', '-p', '-t', source, '#{pane_pid} #{pane_current_path}').stdout, source_before)
            self.assertFalse((home / '.local/state/opencode/service.json').exists())
            return
        clone = result.stdout.strip()
        wait_location(lease, clone)
        for pane, directory in ((source, repo), (clone, lease)):
            fields = subprocess.check_output(['python3', str(ROOT / 'herdr/pane-command.py'), pane],
                                             env=clone_env).split(b'\0')
            if minimal:
                self.assertEqual(os.fsdecode(fields[0]), str(directory))
                self.assertEqual([os.fsdecode(item) for item in fields[2:-1]], arguments)
            else:
                self.assertEqual(os.fsdecode(fields[-2]), str(directory))
            self.assertIn(b'--standalone', fields)
        self.assertFalse((home / '.local/state/opencode/service.json').exists(),
                         'standalone TUI must not register a shared service')


if __name__ == '__main__':
    unittest.main()
