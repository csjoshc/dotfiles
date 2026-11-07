"""Native WT notification transport writes only to the originating controlling tty."""
import fcntl
import os
import pty
import select
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class NativeNotifyTests(unittest.TestCase):
    def test_shell_cd_refreshes_native_project_titles_without_stdout_controls(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap native shell ') as temp:
            home = Path(temp)
            first, second, plain = [home / name for name in ('first repo', 'second repo', 'plain folder')]
            plain.mkdir()
            env = dict(os.environ, HOME=temp, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                       PATH=str(home / 'bin') + ':/usr/bin:/bin', WT_SESSION='test-native-shell', TMUX='')
            (home / 'bin').mkdir()
            for name in ('starship', 'fzf', 'zoxide'):
                tool = home / 'bin' / name
                tool.write_text('#!/bin/sh\nexit 0\n')
                tool.chmod(0o755)
            for repo in (first, second):
                subprocess.run(['git', 'init', '-qb', 'feature/titles', str(repo)], env=env, check=True)
            nested = second / 'nested'
            nested.mkdir()
            slave: int | None
            master, slave = pty.openpty()
            try:
                proc = subprocess.Popen(['zsh', '-dfc',
                    'source "$1"; _bootstrap_initial_pane_context; cd "$2"; cd "$3"',
                    'test', str(ROOT / 'wsl/zshrc'), str(nested), str(plain)], cwd=first, env=env,
                    stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                    preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
                stdout, stderr = proc.communicate(timeout=10)
                self.assertEqual(proc.returncode, 0, stderr)
                self.assertEqual(stdout, b'')
                os.close(slave)
                slave = None
                output = b''
                while select.select([master], [], [], .1)[0]:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
                expected = [b'first repo@feature/titles', b'second repo@feature/titles', b'plain folder']
                for title in expected:
                    self.assertIn(b'\x1b]0;' + title + b'\x1b\\', output)
                self.assertEqual(output.count(b'\x1b]0;'), 3)
            finally:
                os.close(master)
                if slave is not None:
                    os.close(slave)

    def notify(self, state, session='test-native-session', folder='project space', git_repo=False, detached=False,
               slow_git=False, agent_name='', task_name=''):
        with tempfile.TemporaryDirectory(prefix='bootstrap native notify ') as temp:
            cwd = Path(temp) / folder
            cwd.mkdir()
            git_env = dict(os.environ, HOME=temp, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')
            if git_repo:
                subprocess.run(['git', 'init', '-qb', 'feature/labels', str(cwd)], env=git_env, check=True)
                if detached:
                    subprocess.run(['git', '-C', str(cwd), '-c', 'user.name=Test', '-c',
                                    'user.email=test@example.invalid', 'commit', '-qm', 'initial',
                                    '--allow-empty'], env=git_env, check=True)
                    subprocess.run(['git', '-C', str(cwd), 'checkout', '--detach', '-q'], env=git_env, check=True)
                    self.git_commit = subprocess.check_output(['git', '-C', str(cwd), 'rev-parse',
                                                               '--short', 'HEAD'], env=git_env).strip()
                cwd = cwd / 'nested'
                cwd.mkdir()
            slave: int | None
            master, slave = pty.openpty()
            try:
                env = dict(git_env, WT_SESSION=session, TMUX='', TMUX_PANE='', BOOTSTRAP_AGENT_NAME=agent_name,
                           BOOTSTRAP_AGENT_TASK=task_name)
                if slow_git:
                    bindir = Path(temp) / 'bin'
                    bindir.mkdir()
                    git = bindir / 'git'
                    git.write_text('#!/usr/bin/python3\nimport os,sys,time\n'
                                   'if "--show-toplevel" in sys.argv:\n'
                                   ' time.sleep(1.2); print(os.environ["FAKE_GIT_ROOT"])\n'
                                   'else:\n time.sleep(2); print("main")\n')
                    git.chmod(0o755)
                    env.update(PATH=str(bindir) + ':' + env['PATH'], FAKE_GIT_ROOT=str(cwd))
                proc = subprocess.Popen(['bash', str(ROOT / 'wsl/notify.sh'), state],
                    cwd=cwd, env=env, stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    start_new_session=True, preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
                stdout, stderr = proc.communicate(timeout=5)
                os.close(slave)
                slave = None
                output = b''
                while select.select([master], [], [], .1)[0]:
                    try:
                        chunk = os.read(master, 65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    output += chunk
                self.assertEqual(proc.returncode, 0, stderr)
                self.assertEqual(stdout, b'', 'hook stdout must not contain terminal controls')
                return output
            finally:
                os.close(master)
                if slave is not None:
                    os.close(slave)

    def test_waiting_and_ready_publish_state_in_the_native_tab_title(self):
        self.assertIn(b'\x1b]0;[waiting] project space\x1b\\', self.notify('waiting'))
        self.assertIn(b'\x1b]0;[done] project space\x1b\\', self.notify('ready'))

    def test_clear_restores_a_plain_project_title(self):
        self.assertIn(b'\x1b]0;project space\x1b\\', self.notify('clear'))

    def test_agent_name_is_bounded_and_cannot_inject_terminal_controls(self):
        output = self.notify('waiting', agent_name='OMP\x1b\a\n' + 'x' * 100)
        expected = ('OMP' + 'x' * 29 + ' · project space').encode()
        self.assertIn(b'\x1b]0;[waiting] ' + expected + b'\x1b\\', output)
        self.assertEqual(output.count(b'\x1b]0;'), 1)

    def test_task_label_is_literal_bounded_and_requires_an_agent_name(self):
        output = self.notify('waiting', agent_name='OMP', task_name='Task #[fg=red]\x1b\a\n')
        self.assertIn('\x1b]0;[waiting] OMP · project space · Task #[fg=red]\x1b\\'.encode(), output)
        output = self.notify('waiting', agent_name='OMP', task_name='y' * 200)
        self.assertIn((' · ' + 'y' * 96 + '\x1b\\').encode(), output)
        self.assertNotIn(b'orphan task', self.notify('clear', task_name='orphan task'))

    def test_native_title_uses_repository_name_from_a_nested_directory(self):
        self.assertIn(b'\x1b]0;[waiting] project space@feature/labels\x1b\\',
                      self.notify('waiting', git_repo=True))

    def test_native_title_identifies_a_detached_checkout_by_commit(self):
        output = self.notify('waiting', git_repo=True, detached=True)
        self.assertIn(b'\x1b]0;[waiting] project space@' + self.git_commit + b'\x1b\\', output)

    def test_slow_git_metadata_cannot_exhaust_the_agent_hook_deadline(self):
        started = time.monotonic()
        output = self.notify('processing', slow_git=True)
        self.assertLess(time.monotonic() - started, 2.8)
        self.assertIn(b'\x1b]0;[processing] project space', output)
        self.assertTrue(output.endswith(b'\x1b]9;4;3;0\x07'))

    def test_native_progress_status_tracks_state_and_clears_after_completion(self):
        expected = {'processing': '3;0', 'waiting': '4;100', 'error': '2;100',
                    'done': '0;0', 'ready': '0;0', 'idle': '0;0', 'clear': '0;0'}
        for state, progress in expected.items():
            with self.subTest(state=state):
                output = self.notify(state)
                self.assertTrue(output.endswith(('\x1b]9;4;' + progress + '\x07').encode()), output)
                self.assertEqual(output.count(b'\x1b]9;4;'), 1)

    def test_other_terminals_remain_silent(self):
        self.assertEqual(self.notify('waiting', session=''), b'')

    def test_path_controls_cannot_inject_a_second_terminal_command(self):
        output = self.notify('waiting', folder='project\x1b]2;injected\x07')
        self.assertEqual(output.count(b'\x1b]0;'), 1)
        self.assertNotIn(b'\x1b]2;injected', output)


if __name__ == '__main__':
    unittest.main()
