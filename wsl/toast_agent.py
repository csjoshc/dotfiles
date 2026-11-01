#!/usr/bin/env python3
"""Dispatch eligible tmux notifications without waiting for Windows in a hook."""
import os
import subprocess
import sys
import uuid
from pathlib import Path

from project_label import clean
from toast import send_toast
from toast_policy import claim, eligible, tmux, validate_pane


def record_failure(pane, error):
    # Diagnostics stay on the originating pane, without exposing payloads or
    # native stderr in hook output. A failed token is consumed, never retried.
    try:
        validate_pane(pane)
        tmux('set-option', '-p', '-t', pane, '@bootstrap_toast_error', type(error).__name__)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass  # The pane/server may already have gone away.


def deliver(pane, token):
    if not os.environ.get('WT_SESSION') or not eligible(pane, token):
        return
    row = tmux('display-message', '-p', '-t', pane,
        '#{@bootstrap_agent_name}\t#{@bootstrap_repo_label}\t#{@bootstrap_agent_task}\t#{pane_current_path}')
    agent, repo, task, cwd = row.split('\t')
    parts = [clean(value.replace('##', '#')) for value in (agent, repo, task) if value]
    message = ' · '.join(parts) or clean(Path(cwd).name) or 'Terminal agent'
    state = token.split(':')[0]
    title = {'waiting': 'Agent is waiting', 'done': 'Agent finished'}[state]
    tag = uuid.uuid4().hex[:16]
    tmux('set-option', '-p', '-t', pane, '@bootstrap_toast_tag', tag)
    send_toast(title, message, tag)
    tmux('set-option', '-p', '-t', pane, '@bootstrap_toast_delivery', 'sent:' + token)
    tmux('set-option', '-pu', '-t', pane, '@bootstrap_toast_error')


def dispatch(pane):
    if not os.environ.get('WT_SESSION'):
        return
    token = claim(pane)
    if token:
        # Claim synchronously so focused observations cannot become late toasts.
        # Disconnect every inherited pipe and controlling terminal before the
        # bounded but potentially slow Windows bridge starts in this worker.
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--deliver', pane, token],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, close_fds=True)


if __name__ == '__main__':
    pane = ''
    try:
        if len(sys.argv) == 2:
            pane = sys.argv[1]
            dispatch(pane)
        elif len(sys.argv) == 4 and sys.argv[1] == '--deliver':
            pane = sys.argv[2]
            deliver(pane, sys.argv[3])
        else:
            raise ValueError('usage: python3 toast_agent.py <pane>')
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        record_failure(pane, error)
        sys.exit(1)
