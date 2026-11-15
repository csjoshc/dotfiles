"""Bounded repository metadata shared by terminal label transports."""
import os
import re
import subprocess
import time
from pathlib import Path


def clean(value):
    return ''.join(char for char in value if ord(char) >= 32 and not 127 <= ord(char) <= 159)[:160]


def head_label(cwd):
    """repo@branch read from .git files, '' outside a repository, None for a layout git must read."""
    for root in (cwd, *cwd.parents):
        dotgit = root / '.git'
        try:
            if dotgit.is_file():
                line = dotgit.read_text().strip()
                if not line.startswith('gitdir: '):
                    return None
                dotgit = root / line[len('gitdir: '):]  # a relative gitdir is relative to the worktree
            elif not dotgit.is_dir():
                continue
            head = (dotgit / 'HEAD').read_text().strip()
        except OSError:
            return None
        title = root.name or str(root)
        if head.startswith('ref: refs/heads/') and head != 'ref: refs/heads/.invalid':  # .invalid: reftable
            return f'{title}@{head[len("ref: refs/heads/"):]}'
        if re.fullmatch(r'[0-9a-f]{40}|[0-9a-f]{64}', head):
            return f'{title}@{head[:7]}'
        return None
    return ''


def repo_label(cwd, deadline):
    """repo@branch, or the folder name outside a repository; TimeoutExpired once deadline passes."""
    cwd = Path(cwd)
    title = cwd.name or str(cwd)
    found = head_label(cwd)
    if found is not None:
        return found or title

    def git_output(*args):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(['git', *args], 0)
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
    except subprocess.TimeoutExpired:
        raise
    except (OSError, subprocess.SubprocessError):
        pass
    return title


def project_label(cwd=None, budget=2):
    cwd = Path(cwd) if cwd is not None else Path.cwd()
    try:
        return repo_label(cwd, time.monotonic() + budget)
    except subprocess.TimeoutExpired:
        return cwd.name or str(cwd)


def agent_title(state):
    """Bound and sanitize the agent/project title the WezTerm bridge sets on its tab."""
    title = project_label()
    agent = clean(os.environ.get('BOOTSTRAP_AGENT_NAME', ''))[:32]
    if agent:
        title = f'{agent} · {title}'
        task = clean(os.environ.get('BOOTSTRAP_AGENT_TASK', ''))[:96]
        if task:
            title += f' · {task}'
    return clean(title if state == 'clear' else f'[{state}] {title}')
