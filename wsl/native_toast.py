"""Deliver native OMP observations after owner-scoped, first-observed claims."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from native_toast_policy import observe, resolve_owner, result, take
from toast import send_toast


def dispatch(state, message):
    agent = os.environ.get('BOOTSTRAP_AGENT_NAME', '')
    observation = os.environ.get('BOOTSTRAP_AGENT_OBSERVATION', '')
    if (os.environ.get('TMUX') or not os.environ.get('WT_SESSION') or not observation or
            (agent != 'OMP' and not (state == 'clear' and agent == ''))):
        return
    # Native title delivery can support an explicitly routed service. Automatic
    # toasts additionally require this hook's own real controlling terminal.
    fd = os.open('/dev/tty', os.O_WRONLY|os.O_NOCTTY)
    try:
        owner = resolve_owner(fd)
        claimed = observe(owner, state, observation, os.environ.get('BOOTSTRAP_TERMINAL_FOCUS', 'unknown'), fd)
    finally:
        os.close(fd)
    if claimed:
        try:
            subprocess.Popen([sys.executable, str(Path(__file__).resolve()), owner, observation, message],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True, close_fds=True)
        except OSError as error:
            result(owner, observation, type(error).__name__)


def deliver(owner, observation, message):
    if not take(owner, observation):
        return
    state = observation.split(':')[1]
    title = {'waiting': 'Agent is waiting', 'done': 'Agent finished'}[state]
    send_toast(title, message, observation.split(':')[-1])
    result(owner, observation, 'sent')


if __name__ == '__main__':
    if len(sys.argv) != 4:
        sys.exit('usage: native_toast.py <owner> <observation> <message>')
    owner, observation, message = sys.argv[1:]
    try:
        deliver(owner, observation, message)
    except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as error:
        try: result(owner, observation, type(error).__name__)
        except (OSError, ValueError, sqlite3.Error): pass
        sys.exit(1)
