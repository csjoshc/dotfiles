# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Private native Codex hook trust, foreground ownership and daemon rejection.

Only rejecting localhost model requests; no credentials or Windows UI automation.
"""
import fcntl
import json
import os
import pty
import select
import shlex
import signal
import struct
import subprocess
import sys
import termios
import time
import unittest
from pathlib import Path

import codex_fork_live as support

ROOT = Path(__file__).resolve().parents[2]


class CodexHookFixture(unittest.TestCase):
    git = support.CodexFork.git
    start_server = support.CodexFork.start_server
    rpc = support.CodexFork.rpc
    send = support.CodexFork.send
    stop = support.CodexFork.stop
    shared = False
    observer_events: tuple[str, ...] = ('UserPromptSubmit',)
    allowed_events = {'UserPromptSubmit', 'Interrupt', 'Stop', 'PermissionRequest'}
    # Set by the borrowed CodexFork.setUp.
    root: Path
    home: Path
    store: Path
    source: Path
    lease: Path
    binary: str
    env: dict[str, str]
    requests: list[tuple[str, str]]

    def setUp(self):
        support.CodexFork.setUp(self)
        self.configure_gateway()
        self.threads = []
        for cwd in (self.source, self.lease):
            thread = self.rpc('thread/start', {'cwd': str(cwd), 'historyMode': 'legacy',
                                               'sandbox': 'read-only', 'approvalPolicy': 'untrusted'})['thread']
            self.rpc('thread/name/set', {'threadId': thread['id'], 'name': 'Private hook ownership proof'})
            self.threads.append(thread)
        self.stop()
        self.proc = None
        self.addCleanup(self.cleanup_private)
        self.events = self.root / 'hook-events.jsonl'
        observer = self.root / 'observe-hook.py'
        observer.write_text('import os,sys,json\nfrom pathlib import Path\n'
            + f'p=Path({str(self.events)!r})\n'
            + 'event=json.load(sys.stdin)\n'
            + 'event["probe_pane"]=os.environ.get("TMUX_PANE")\n'
            + 'with p.open("a") as f:f.write(json.dumps(event)+"\\n")\n'
            + 'if event["hook_event_name"]=="Stop":print("{}")\n')
        self.settings = self.store / 'hooks.json'
        self.observer_command = 'python3 ' + shlex.quote(str(observer))
        self.managed_command = 'python3 ' + shlex.quote(str(ROOT / 'herdr/codex_notify.py'))  # link-ok: codex_notify lives in herdr beside program_clone_lease, which it imports
        self.settings.write_text(json.dumps({'description': 'Keep private observer', 'hooks': {
            event: [{'hooks': [{'type': 'command', 'command': self.observer_command,
                                'timeout': 3 if event == 'Interrupt' else 5}]}]
            for event in self.observer_events}}))
        script = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=codex; HOOKS=1; '
                  'source "$REPO/linux/wsl/agents.sh"; wsl_agent_hooks')
        result = subprocess.run(['bash', '-c', script, 'test', str(ROOT)], env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.allowed_commands = {self.observer_command, self.managed_command}
        self.mode = [] if self.shared else ['--no-daemon']
        self.tmux('-f', str(ROOT / 'lib/tmux/base.conf'), 'new-session', '-d', '-s', 'hooks',
                  '-x', '160', '-y', '60', '-c', str(self.source), self.binary,
                  *self.mode, '--no-alt-screen', 'resume', self.threads[0]['id'])
        self.first = self.tmux('display-message', '-p', '#{pane_id}').strip()
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 160, 1600, 960))
        self.client = subprocess.Popen(['tmux', '-S', str(self.root / 'hooks.sock'),
            'attach-session', '-t', 'hooks'], env=self.env, stdin=slave, stdout=slave,
            stderr=slave, start_new_session=True)
        os.close(slave)
        self.addCleanup(self.close_client)
        self.ready(self.first, self.source)

    def configure_gateway(self):
        pass

    def tmux(self, *args):
        return subprocess.run(['tmux', '-S', str(self.root / 'hooks.sock'), *args],
            env=self.env, check=True, capture_output=True, text=True, timeout=5).stdout

    def pump(self, seconds=.3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if select.select([self.master], [], [], .02)[0]:
                try:
                    os.read(self.master, 65536)
                except OSError:
                    break

    def close_client(self):
        if self.client.poll() is None:
            self.client.terminate()
        try:
            self.client.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.client.kill()
            self.client.wait(timeout=3)

    def cleanup_private(self):
        # The default daemon outlives its TUI. Pin and stop only processes with
        # this fixture's exact private HOME/store, then wait before temp cleanup.
        deadline, quiet_since = time.monotonic() + 6, None
        while time.monotonic() < deadline:
            found = False
            for entry in Path('/proc').iterdir():
                if not entry.name.isdigit():
                    continue
                descriptor = None
                try:
                    descriptor = os.pidfd_open(int(entry.name))  # type: ignore[attr-defined]  # Linux only
                    values = (entry / 'environ').read_bytes().split(b'\0')
                    if (('CODEX_HOME=' + str(self.store)).encode() in values
                            and ('HOME=' + str(self.home)).encode() in values):
                        found = True
                        signal.pidfd_send_signal(descriptor, signal.SIGTERM)  # type: ignore[attr-defined]  # Linux only
                except (OSError, PermissionError):
                    pass
                finally:
                    if descriptor is not None:
                        os.close(descriptor)
            if found:
                quiet_since = None
            elif quiet_since is None:
                quiet_since = time.monotonic()
            elif time.monotonic() - quiet_since > .3:
                return
            time.sleep(.05)
        self.fail('private Codex processes did not exit before temporary-store cleanup')

    def trust_hooks(self, pane):
        order = ['PreToolUse', 'PermissionRequest', 'PostToolUse', 'PreCompact', 'PostCompact',
                 'SessionStart', 'SessionEnd', 'UserPromptSubmit', 'SubagentStart',
                 'SubagentStop', 'Stop', 'Interrupt']
        hooks = json.loads(self.settings.read_text())['hooks']
        self.assertTrue(set(hooks) <= self.allowed_events)
        for event in sorted(hooks, key=order.index):
            for _ in range(2 * len(order)):
                # Escape can leave the previous command-detail frame visible.
                # Its selected checkbox is not an event and must not drive keys.
                screen = ''
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    screen = self.tmux('capture-pane', '-p', '-t', pane)
                    selected = next((line.strip().lstrip('›').strip().split()[0]
                                     for line in screen.splitlines() if line.strip().startswith('›')
                                     and line.strip().lstrip('›').strip()), None)
                    header = ['Event', 'Installed', 'Active', 'Review', 'Description']
                    if selected in order and any(line.split() == header for line in screen.splitlines()):
                        break
                    self.pump(.05)
                else:
                    self.fail('native hook event list not ready: ' + screen)
                if selected == event:
                    break
                key = b'\x1b[B' if order.index(selected) < order.index(event) else b'\x1b[A'
                os.write(self.master, key)
                self.pump(.3)
            else:
                self.fail('native hook event not selected: ' + event)
            os.write(self.master, b'\r')
            self.pump(.4)
            commands = {h['command'] for group in hooks[event] for h in group['hooks']}
            self.assertTrue(commands <= self.allowed_commands)
            trusted = set()
            for _ in range(2 * len(commands) + 2):
                review = self.tmux('capture-pane', '-p', '-t', pane)
                self.assertIn(event + ' hooks', review)
                self.assertIn('User config - ~/.codex/hooks.json', review)
                command = next(line.strip()[len('Command'):].strip() for line in review.splitlines()
                               if line.strip().startswith('Command '))
                self.assertIn(command, commands)
                if 'New hook - review required' in review:
                    self.assertIn('t trust', review)
                    os.write(self.master, b't')  # Only this exact vetted private definition.
                    self.pump(.4)
                    review = self.tmux('capture-pane', '-p', '-t', pane)
                self.assertIn('Trust     Trusted', review)
                trusted.add(command)
                if trusted == commands:
                    break
                os.write(self.master, b'\x1b[B')
                self.pump(.4)
            self.assertEqual(trusted, commands)
            os.write(self.master, b'\x1b')
            self.pump(.5)

    def ready(self, pane, cwd):
        deadline, project_trusted, reviewed = time.monotonic() + 25, False, False
        while time.monotonic() < deadline:
            self.pump(.1)
            screen = self.tmux('capture-pane', '-p', '-t', pane)
            if 'Hooks need review' in screen and '1. Review hooks' in screen and not reviewed:
                self.pump(.3)
                os.write(self.master, b'\r')
                self.pump(.4)
                self.trust_hooks(pane)
                reviewed = True
            elif reviewed and ('esc back' in screen or 'esc close' in screen) and (
                    'Hooks' in screen or 'UserPromptSubmit hooks' in screen):
                os.write(self.master, b'\x1b')
                self.pump(.5)
            elif ('Trust this folder?' in screen and '1. Trust and continue' in screen
                  and str(cwd) in screen and not project_trusted):
                self.pump(.3)
                os.write(self.master, b'\r')
                project_trusted = True
            elif 'gpt-5.2' in screen and '›' in screen and 'Trust this folder?' not in screen and 'Hooks' not in screen:
                return
        self.fail('native Codex readiness: ' + screen[-2500:])

    def state(self, pane, field='@bootstrap_agent'):
        # display-message keeps a missing option empty while still rejecting a
        # missing pane; show-option exits nonzero when clear unsets the option.
        return self.tmux('display-message', '-p', '-t', pane, '#{' + field + '}').strip()

    def seed_state(self, pane):
        self.tmux('set-option', '-p', '-t', pane, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', pane, '@bootstrap_agent_since', '123')

    def submit(self, pane, prompt, count):
        os.write(self.master, prompt.encode())
        self.pump(.3)
        os.write(self.master, b'\r')
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.pump(.1)
            if self.events.exists() and len(self.events.read_text().splitlines()) >= count:
                if self.shared or self.state(pane) == 'processing':
                    return
        self.fail('actual prompt did not publish its own state: ' + self.state(pane))

    def check_prompts(self, spoof=True):
        neighbor = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 90').strip()
        self.seed_state(neighbor)
        self.seed_state(self.first)
        self.submit(self.first, 'private first hook routing proof', 1)
        expected = 'idle' if self.shared else 'processing'
        self.assertEqual(self.state(self.first), expected)
        first_since = self.state(self.first, '@bootstrap_agent_since')
        self.assertEqual(self.state(neighbor), 'idle')
        self.assertEqual(self.state(neighbor, '@bootstrap_agent_since'), '123')
        second = self.tmux('new-window', '-P', '-F', '#{pane_id}', '-n', 'second', '-c', str(self.lease),
            self.binary, *self.mode, '--no-alt-screen', 'resume', self.threads[1]['id']).strip()
        self.ready(second, self.lease)
        self.seed_state(second)
        self.submit(second, 'private second hook routing proof', 2)
        self.pump(.3)
        events = [json.loads(line) for line in self.events.read_text().splitlines()]
        self.assertEqual([e['session_id'] for e in events], [t['id'] for t in self.threads])
        self.assertEqual([e['hook_event_name'] for e in events], ['UserPromptSubmit'] * 2)
        self.assertEqual([e['prompt'] for e in events],
                         ['private first hook routing proof', 'private second hook routing proof'])
        self.assertTrue(any('responses' in path for _method, path in self.requests), self.requests)
        self.assertEqual(self.state(second), expected)
        self.assertEqual(self.state(self.first), expected)
        self.assertEqual(self.state(self.first, '@bootstrap_agent_since'), first_since)
        self.assertEqual(self.state(neighbor), 'idle')
        self.assertEqual(self.state(neighbor, '@bootstrap_agent_since'), '123')
        if self.shared:
            self.assertEqual(self.state(second, '@bootstrap_agent_since'), '123')
        else:
            self.assertNotEqual(first_since, '123')
            self.assertNotEqual(self.state(second, '@bootstrap_agent_since'), '123')
            if spoof:
                # A process outside the TUI cannot borrow its valid pane environment.
                self.seed_state(second)
                env = dict(self.env, TMUX=self.tmux('display-message', '-p', '-t', second,
                    '#{socket_path},#{pid},0').strip(), TMUX_PANE=second)
                result = subprocess.run([sys.executable, str(ROOT / 'herdr/codex_notify.py')],  # link-ok: codex_notify lives in herdr beside program_clone_lease, which it imports
                    input=json.dumps(events[1]), env=env, capture_output=True, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, '')
                self.assertEqual(result.stderr, '')
                self.assertEqual(self.state(second), 'idle')
                self.assertEqual(self.state(second, '@bootstrap_agent_since'), '123')
                self.assertEqual(self.state(self.first), 'processing')
                self.assertEqual(self.state(self.first, '@bootstrap_agent_since'), first_since)
        return second, events, neighbor


class CodexPromptHooks(CodexHookFixture):
    def test_native_trusted_prompt_marks_only_its_own_verified_foreground_tui_processing(self):
        self.check_prompts()


class CodexSharedDaemonHooks(CodexHookFixture):
    shared = True

    def test_native_shared_daemon_hooks_preserve_both_panes_and_neighbor(self):
        self.check_prompts()


class CodexInterruptHooks(CodexHookFixture):
    observer_events = ('UserPromptSubmit', 'Interrupt')

    def test_native_escape_interrupt_clears_only_its_own_active_turn(self):
        second, events, neighbor = self.check_prompts(spoof=False)
        first_since = self.state(self.first, '@bootstrap_agent_since')
        os.write(self.master, b'\x1b')
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.pump(.1)
            records = [json.loads(line) for line in self.events.read_text().splitlines()]
            interrupted = [e for e in records if e['hook_event_name'] == 'Interrupt']
            if interrupted:
                break
        else:
            self.fail('native Interrupt event absent: ' + self.tmux('capture-pane', '-p', '-t', second)[-2000:])
        self.assertEqual(len(interrupted), 1)
        self.assertEqual(interrupted[0]['session_id'], events[1]['session_id'])
        self.assertEqual(interrupted[0]['turn_id'], events[1]['turn_id'])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.state(second) != '':
            self.pump(.1)
        self.assertEqual(self.state(second), '', 'observed native Interrupt must clear source processing')
        self.assertEqual(self.state(second, '@bootstrap_agent_since'), '')
        self.pump(.3)
        self.assertEqual(self.state(second), '')
        self.assertEqual(self.state(self.first), 'processing')
        self.assertEqual(self.state(self.first, '@bootstrap_agent_since'), first_since)
        self.assertEqual(self.state(neighbor), 'idle')
        self.assertEqual(self.state(neighbor, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
