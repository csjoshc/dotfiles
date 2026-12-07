"""OpenCode directory rewriting at the real Git/tmux process boundary."""
import json
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from test_shell import TREEHOUSE_LEASE_STUB, remove_tree

ROOT = Path(__file__).resolve().parents[2]


class OpenCodeCloneTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bootstrap opencode clone ')
        self.addCleanup(remove_tree, temporary)
        self.root = Path(temporary.name)
        self.repo = self.root / 'source repo'
        self.lease = self.root / 'leased worktree'
        self.socket = str(self.root / 'socket')
        self.record = self.root / 'record.json'
        self.acquired = self.root / 'acquired'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.env = dict(os.environ, TMUX='', TMUX_PANE='',
                        PATH=str(self.bin) + ':' + os.environ['PATH'])
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial',
                        '--allow-empty'], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'worktree', 'add', '-qb',
                        'lease', str(self.lease)], check=True)
        treehouse = self.bin / 'treehouse'
        self.env.update(LEASE=str(self.lease), ACQUIRED=str(self.acquired))
        treehouse.write_text(TREEHOUSE_LEASE_STUB)
        treehouse.chmod(0o755)
        # A CLI boundary recorder models documented v2 root option arities and
        # actually changes directory, so stale source arguments reproduce harm.
        self.agent = self.bin / 'opencode'
        self.agent.write_text(
            '#!/usr/bin/python3\nimport json,os,pathlib,sys,time\n'
            'args=sys.argv[1:]; positional=[]; i=int(bool(args) and args[0]=="mini"); tail=False\n'
            'while i<len(args):\n'
            ' a=args[i]\n'
            ' if tail: positional.append(a)\n'
            ' elif a=="--": tail=True\n'
            ' elif a in ("--prompt","--log-level","--session","-s","--server","--model","-m","--agent","--replay-limit"): i+=1\n'
            ' elif not a.startswith("-"): positional.append(a)\n'
            ' i+=1\n'
            'if positional: os.chdir(positional[0])\n'
            f'pathlib.Path({str(self.record)!r}).write_text(json.dumps([os.getcwd(),args]))\n'
            'time.sleep(120)\n')
        self.agent.chmod(0o755)
        self.addCleanup(lambda: self.tmux('kill-server', check=False))
        self.pane = self.tmux('-f', str(ROOT / 'lib/tmux/base.conf'), 'new-session', '-d',
                              '-s', 'source', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        self.env.update(TMUX=self.tmux('display-message', '-p',
                                      '#{socket_path},#{pid},0').stdout.strip(), TMUX_PANE=self.pane)

    def tmux(self, *args, check=True):
        return subprocess.run(['tmux', '-S', self.socket, *args], env=self.env,
                              capture_output=True, text=True, check=check, timeout=5)

    def clone(self, *args):
        return subprocess.run(['bash', str(ROOT / 'herdr/clone.sh'), str(self.agent), *args],
                              env=self.env, cwd=self.repo, capture_output=True, text=True, timeout=8)

    def test_root_tui_directory_is_rewritten_without_changing_option_values(self):
        literal = 'literal Ω $(touch injected) ' + str(self.repo)
        cases = [
            ([str(self.repo)], [str(self.lease)]),
            (['--standalone', '--prompt', literal, str(self.repo), '--log-level', 'error'],
             ['--standalone', '--prompt', literal, str(self.lease), '--log-level', 'error']),
            (['--prompt=' + literal, '--auto', './'],
             ['--prompt=' + literal, '--auto', str(self.lease)]),
            (['--', str(self.repo)], ['--', str(self.lease)]),
            (['--standalone'], ['--standalone', str(self.lease)]),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                result = self.clone(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                try:
                    deadline = time.monotonic() + 4
                    while not self.record.exists() and time.monotonic() < deadline:
                        time.sleep(.02)
                    self.assertTrue(self.record.exists(), 'cloned process did not start')
                    self.assertEqual(json.loads(self.record.read_text()), [str(self.lease), expected])
                    self.assertFalse((self.lease / 'injected').exists())
                    self.assertFalse((self.repo / 'injected').exists())
                finally:
                    self.tmux('kill-pane', '-t', result.stdout.strip(), check=False)
                    self.record.unlink(missing_ok=True)

    def test_ambiguous_or_session_bound_launches_refuse_before_acquiring_or_splitting(self):
        before = self.tmux('list-panes', '-a', '-F', '#{pane_id}').stdout
        for args in [('--session', 'ses_source'), ('--session=ses_source',), ('-sses_source',),
                     ('--continue',), ('-c',), ('--server', 'http://localhost:1234'),
                     ('--unknown-option', str(self.repo)), ('--prompt',),
                     ('run', 'message'), (str(self.repo), str(self.repo))]:
            with self.subTest(args=args):
                result = self.clone(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('OpenCode', result.stderr)
                self.assertFalse(self.acquired.exists(), 'unsafe request acquired a lease')
                self.assertFalse(self.record.exists())
                self.assertEqual(self.tmux('list-panes', '-a', '-F', '#{pane_id}').stdout, before)

    def test_fresh_mini_tui_uses_the_lease_without_appending_a_directory_argument(self):
        literal = 'literal Ω $(touch injected)'
        args = ['mini', '--standalone', '--model', 'provider/model', '--agent=build',
                '--replay', '--replay-limit', '20', '--prompt', literal]
        result = self.clone(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        deadline = time.monotonic() + 4
        while not self.record.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(self.record.exists())
        self.assertEqual(json.loads(self.record.read_text()), [str(self.lease), args])
        self.assertFalse((self.lease / 'injected').exists())

    def test_mini_session_and_unsupported_directory_forms_refuse_before_leasing(self):
        before = self.tmux('list-panes', '-a', '-F', '#{pane_id}').stdout
        for args in [('mini', '--session', 'ses_source'), ('mini', '--continue'),
                     ('mini', '--fork'), ('mini', '--server=http://localhost:1234'),
                     ('mini', str(self.repo)), ('mini', '--model'),
                     ('mini', '--unknown', 'value')]:
            with self.subTest(args=args):
                result = self.clone(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('OpenCode', result.stderr)
                self.assertFalse(self.acquired.exists())
                self.assertEqual(self.tmux('list-panes', '-a', '-F', '#{pane_id}').stdout, before)


if __name__ == '__main__':
    unittest.main()
