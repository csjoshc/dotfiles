"""Publish Codex lifecycle status only from a proven foreground non-daemon TUI."""
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "herdr"))
import procinfo  # noqa: E402 - isolated hook entry point
from program_clone_lease import CODEX_VALUE_OPTIONS, codex_arg_start, process  # noqa: E402

NONINTERACTIVE = {'agents', 'exec', 'e', 'review', 'login', 'logout', 'mcp', 'plugin',
                  'app-server', 'remote-control', 'completion', 'update', 'doctor',
                  'sandbox', 'debug', 'apply', 'a', 'queue', 'archive', 'delete',
                  'migrate-rollouts', 'unarchive', 'cloud', 'exec-server', 'features',
                  'help', 'app'}
STATES = {'UserPromptSubmit': 'processing', 'Interrupt': 'clear', 'Stop': 'done',
          'PermissionRequest': 'waiting'}


def local_mode(argv):
    index = codex_arg_start(argv)
    if index is None:
        return False
    local = False
    while index < len(argv):
        token = argv[index]
        if token == '--':
            return local
        if not token.startswith('-'):
            return local and token not in NONINTERACTIVE
        if token in CODEX_VALUE_OPTIONS:
            index += 2
        elif token == '--no-daemon':
            local = True
            index += 1
        else:
            index += 1
    return local


def snapshot(pane, env):
    identity = env['TMUX'].rsplit(',', 2)
    if len(identity) != 3:
        raise ValueError('missing tmux server identity')
    output = subprocess.check_output(['tmux', 'display-message', '-p', '-t', pane,
        '#{pid}:#{pane_pid}'], env=env, text=True, stderr=subprocess.DEVNULL, timeout=.5).strip()
    server, root = map(int, output.split(':'))
    if server != int(identity[1]):
        raise ValueError('stale tmux server')
    server_fields = process(server)
    source = process(root)
    foreground = source.tpgid
    if foreground <= 0 or int(source.tty) <= 0:
        raise ValueError('pane has no foreground terminal process')
    fields = process(foreground)
    if fields.tty != source.tty:
        raise ValueError('foreground terminal changed')
    argv = procinfo.argv(foreground)
    return {'server': (server, server_fields.start), 'root': (root, source.start),
            'pid': foreground, 'start': fields.start, 'tty': fields.tty, 'argv': argv}


def publish(event, env):
    if not isinstance(event, dict) or event.get('hook_event_name') not in STATES:
        return
    if event['hook_event_name'] == 'Stop':
        answer = event.get('last_assistant_message')
        if not isinstance(answer, str) or not answer.strip():
            return  # An absent answer does not establish successful completion.
    for field in ('session_id', 'turn_id'):
        value = event.get(field)
        try:
            valid = isinstance(value, str) and str(uuid.UUID(value)) == value
        except ValueError:
            valid = False
        if not valid:
            return
    pane = env.get('TMUX_PANE', '')
    if not env.get('TMUX') or not re.fullmatch(r'%\d+', pane):
        return
    owner = snapshot(pane, env)
    if not local_mode(owner['argv']):
        return  # A shared daemon's inherited target is not a client ownership proof.
    current, found = os.getpid(), False
    for _ in range(32):
        if current <= 1:
            break
        fields = process(current)
        if current == owner['pid'] and fields.start == owner['start']:
            found = True
            break
        current = fields.ppid
    if not found or snapshot(pane, env) != owner:
        return
    subprocess.run(['bash', str(ROOT.parent / 'bin' / 'notify-tmux.sh'), STATES[event['hook_event_name']]], env=env,  # link-ok: tmux backend moved beside its router in bin/
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, check=True, timeout=3)


def main():
    event = None
    try:
        payload = sys.stdin.buffer.read(4 * 1024 * 1024 + 1)
        if len(payload) <= 4 * 1024 * 1024:
            event = json.loads(payload)
            publish(event, dict(os.environ))
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        pass  # Optional status cannot block a prompt or inject developer context.
    if isinstance(event, dict) and event.get('hook_event_name') == 'Stop':
        print('{}')  # Explicit no-op Stop result: no decision/context override.


if __name__ == '__main__':
    main()
