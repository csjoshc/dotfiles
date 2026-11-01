"""Bounded repository metadata shared by terminal label transports."""
import os
import subprocess
import time
from pathlib import Path


def clean(value):
    return ''.join(char for char in value if ord(char) >= 32 and not 127 <= ord(char) <= 159)[:160]


def project_label(cwd=None, budget=2):
    cwd = Path(cwd) if cwd is not None else Path.cwd()
    title = cwd.name or str(cwd)
    deadline = time.monotonic() + budget

    def git_output(*args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(['git', *args], budget)
        return subprocess.check_output(['git', '-C', str(cwd), *args], text=True,
            stderr=subprocess.DEVNULL, timeout=remaining).rstrip('\n')

    try:
        root = git_output('rev-parse', '--show-toplevel')
        title = Path(root).name or root
        try:
            branch = git_output('symbolic-ref', '--quiet', '--short', 'HEAD')
        except subprocess.CalledProcessError:
            branch = git_output('rev-parse', '--short', 'HEAD')
        if branch:
            title += '@' + branch
    except (OSError, subprocess.SubprocessError):
        pass
    return title


def agent_title(state):
    """Bound and sanitize the same agent/project title for both native frontends."""
    title = project_label()
    agent = clean(os.environ.get('BOOTSTRAP_AGENT_NAME', ''))[:32]
    if agent:
        title = f'{agent} · {title}'
        task = clean(os.environ.get('BOOTSTRAP_AGENT_TASK', ''))[:96]
        if task:
            title += f' · {task}'
    return clean(title if state == 'clear' else f'[{state}] {title}')
