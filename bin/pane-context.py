#!/usr/bin/env python3
"""Cache the originating tmux pane's project label when agent state changes."""
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'lib'))
from project_label import clean, project_label


def update(pane):
    if not os.environ.get('TMUX') or not re.fullmatch(r'%\d+', pane):
        raise ValueError('expected an explicit tmux pane and server')
    cwd = subprocess.check_output(['tmux', 'display-message', '-p', '-t', pane,
                                   '#{pane_current_path}'], text=True, timeout=.5).rstrip('\n')
    label = clean(project_label(cwd, budget=1)).replace('#', '##')
    subprocess.run(['tmux', 'set-option', '-p', '-t', pane, '@bootstrap_repo_label', label],
                   check=True, timeout=.5)
    agent = clean(os.environ.get('BOOTSTRAP_AGENT_NAME', ''))[:32].replace('#', '##')
    command = ['tmux', 'set-option', '-p', '-t', pane]
    command += ['@bootstrap_agent_name', agent] if agent else ['-u', '@bootstrap_agent_name']
    subprocess.run(command, check=True, timeout=.5)
    task = clean(os.environ.get('BOOTSTRAP_AGENT_TASK', ''))[:96].replace('#', '##') if agent else ''
    command = ['tmux', 'set-option', '-p', '-t', pane]
    command += ['@bootstrap_agent_task', task] if task else ['-u', '@bootstrap_agent_task']
    subprocess.run(command, check=True, timeout=.5)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('usage: pane-context.py <pane>')
        update(sys.argv[1])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'pane-context: {error}', file=sys.stderr)
        sys.exit(1)
