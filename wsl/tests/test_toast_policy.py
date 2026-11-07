"""Exercise notification eligibility against real tmux clients on private PTYs."""
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / 'wsl/toast_policy.py'


class ToastPolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap toast policy ')
        self.addCleanup(self.tmp.cleanup)
        self.socket = str(Path(self.tmp.name) / 'socket')
        self.env = dict(os.environ, TERM='xterm-256color', TMUX='', TMUX_PANE='')
        self.tmux('-f', '/dev/null', 'new-session', '-d', '-s', 'source', 'sleep 120')
        self.addCleanup(lambda: self.tmux('kill-server', check=False))
        self.tmux('set-option', '-g', 'focus-events', 'on')
        self.pane = self.tmux('display-message', '-p', '#{pane_id}').stdout.strip()
        self.env['TMUX'] = self.tmux('display-message', '-p', '#{socket_path},#{pid},0').stdout.strip()
        self.clients = []
        self.addCleanup(self.close_clients)

    def tmux(self, *args, check=True):
        return subprocess.run(['tmux', '-S', self.socket, *args], env=self.env,
                              capture_output=True, text=True, check=check, timeout=3)

    def close_clients(self):
        for master, process in self.clients:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=3)
            os.close(master)

    def until(self, condition):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            for master, _ in self.clients:
                while select.select([master], [], [], 0)[0]:
                    try:
                        os.read(master, 65536)
                    except OSError:
                        break
            if condition():
                return
            time.sleep(.01)
        self.fail('private tmux client did not reach expected state')

    def attach(self, session='source'):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 100, 800, 480))
        process = subprocess.Popen(['tmux', '-S', self.socket, 'attach-session', '-t', session],
            env=self.env, stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        self.clients.append((master, process))
        self.until(lambda: str(process.pid) in self.tmux('list-clients', '-F', '#{client_pid}').stdout.splitlines())
        self.until(lambda: not termios.tcgetattr(master)[3] & termios.ICANON)
        return master, process

    def focus(self, client, focused):
        master, process = client
        os.write(master, b'\x1b[I' if focused else b'\x1b[O')
        def changed():
            rows = self.tmux('list-clients', '-F', '#{client_pid}\t#{client_flags}').stdout.splitlines()
            return any(pid == str(process.pid) and ('focused' in flags.split(',')) == focused
                       for pid, flags in (row.split('\t') for row in rows))
        self.until(changed)

    def state(self, value='waiting', age=0, since=None):
        self.since = str(since if since is not None else time.time_ns() - int(age * 1e9))
        self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent', value)
        self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent_since', self.since)

    def claim(self, pane=None, env=None):
        result = subprocess.run(['python3', str(HELPER), pane or self.pane],
            env=env or self.env, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_fresh_unfocused_waiting_and_done_claim_once(self):
        self.focus(self.attach(), False)
        for state in ('waiting', 'done'):
            with self.subTest(state=state):
                self.state(state)
                self.assertEqual(self.claim(), state)
                self.assertEqual(self.claim(), '')

    def test_focused_first_observation_is_consumed_before_focus_loss(self):
        client = self.attach()
        self.state()
        self.assertEqual(self.claim(), '')
        self.focus(client, False)
        self.assertEqual(self.claim(), '')
        self.state()
        self.assertEqual(self.claim(), 'waiting')

    def test_stale_future_malformed_and_other_states_never_claim(self):
        self.focus(self.attach(), False)
        for value, age, since in [('waiting', 31, None), ('done', -5, None),
                ('waiting', 0, 'not-a-time'), ('processing', 0, None),
                ('idle', 0, None), ('error', 0, None)]:
            with self.subTest(value=value, age=age, since=since):
                self.state(value, age, since)
                self.assertEqual(self.claim(), '')

    def test_no_attached_client_consumes_event_without_late_notification(self):
        self.state()
        self.assertEqual(self.claim(), '')
        self.focus(self.attach(), False)
        self.assertEqual(self.claim(), '')

    def test_focused_client_in_linked_session_suppresses_notification(self):
        self.focus(self.attach(), False)
        self.tmux('new-session', '-d', '-s', 'linked', 'sleep 120')
        self.tmux('link-window', '-s', 'source:0', '-t', 'linked:1')
        linked = self.attach('linked')
        self.state()
        self.assertEqual(self.claim(), '')
        self.focus(linked, False)
        self.assertEqual(self.claim(), '')
        self.state()
        self.assertEqual(self.claim(), 'waiting')

    def test_unrelated_focused_session_does_not_suppress(self):
        self.focus(self.attach(), False)
        self.tmux('new-session', '-d', '-s', 'unrelated', 'sleep 120')
        self.attach('unrelated')
        self.state()
        self.assertEqual(self.claim(), 'waiting')

    def test_noncurrent_window_is_eligible_and_focus_events_off_suppresses(self):
        client = self.attach()
        self.tmux('new-window', '-t', 'source:', 'sleep 120')
        self.focus(client, False)
        self.state()
        self.assertEqual(self.claim(), 'waiting')
        self.tmux('set-option', '-g', 'focus-events', 'off')
        self.state()
        self.assertEqual(self.claim(), '')

    def test_concurrent_observers_claim_exactly_once(self):
        self.focus(self.attach(), False)
        self.state()
        processes = [subprocess.Popen(['python3', str(HELPER), self.pane], env=self.env,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for _ in range(12)]
        results = [p.communicate(timeout=8) for p in processes]
        self.assertEqual([p.returncode for p in processes], [0] * 12, results)
        self.assertEqual(sorted(out.strip() for out, _ in results), [''] * 11 + ['waiting'])

    def test_clear_and_new_event_of_same_state_can_claim_again(self):
        self.focus(self.attach(), False)
        self.state()
        self.assertEqual(self.claim(), 'waiting')
        self.tmux('set-option', '-pu', '-t', self.pane, '@bootstrap_agent')
        self.tmux('set-option', '-pu', '-t', self.pane, '@bootstrap_agent_since')
        self.assertEqual(self.claim(), '')
        self.state()
        self.assertEqual(self.claim(), 'waiting')

    def test_control_client_cannot_establish_unfocused_visibility(self):
        process = subprocess.Popen(['tmux', '-S', self.socket, '-C', 'attach-session', '-t', 'source'],
            env=self.env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True)
        self.addCleanup(lambda: process.poll() is None and process.kill())  # type: ignore[func-returns-value]  # `and` only sequences kill
        self.until(lambda: 'control-mode' in self.tmux('list-clients', '-F', '#{client_flags}').stdout)
        self.state()
        self.assertEqual(self.claim(), '')
        process.communicate(b'detach-client\n', timeout=3)

    def test_invalid_target_and_missing_server_fail_without_delivery(self):
        for pane, env in [('%999999', self.env), ('%0; bad', self.env),
                          (self.pane, dict(self.env, TMUX=''))]:
            result = subprocess.run(['python3', str(HELPER), pane], env=env,
                capture_output=True, text=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
