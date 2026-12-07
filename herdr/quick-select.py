#!/usr/bin/env python3
"""Copy a path, URL, identifier or hash from the visible tmux pane using fzf."""
import os
import re
import runpy
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
from herdr_backend import Client, active, copy_text

PATTERNS = [
    r'''["']((?:[A-Za-z]:[\\/]|~?/|\./|\.\./)[^"'\r\n]+|[^"'\r\n]*\.[A-Za-z0-9]{1,8}(?::\d+(?::\d+)?)?)["']''',
    r'''https?://[^\s<>"']+''',
    r'\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b',
    r'\b[\w.-]+/[\w.-]+\#\d+\b',
    r'\b[A-Z][A-Z0-9]{1,9}-\d+\b',
    r'\b[\w.@+-]+\.[A-Za-z0-9]{1,8}:\d+(?::\d+)?\b',
    r'(?:[A-Za-z]:[\\/]|~?/|\./|\.\./)?(?:[\w.@+-]+[\\/])+[\w.@+-]+(?::\d+(?::\d+)?)?',
    r'(?<![\w./\\])[\w@+-][\w.@+-]*\.[A-Za-z0-9]{1,8}(?::\d+(?::\d+)?)?(?![\w.])',
    r'\b[0-9a-fA-F]{7,64}\b',
]


def candidates(text, *, files=False):
    matches = []
    patterns = PATTERNS
    if files:
        # File actions subsequently resolve every candidate against the pane cwd.
        # Broader names are useful there without filling copy/URL pickers with prose.
        patterns = [r'''["']([^"'\r\n]+)["']''', *PATTERNS[1:],
                    r'(?<!\S)[\w.@+-]+(?::\d+(?::\d+)?)?(?!\S)']
    for priority, pattern in enumerate(patterns):
        for match in re.finditer(pattern, text):
            value = match.group(1) if priority == 0 else match.group()
            if not any(ord(char) < 32 or ord(char) == 127 for char in value):
                matches.append((match.start(), priority, match.end(), value))
    result, seen, end = [], set(), -1
    for start, _, stop, value in sorted(matches):
        if start < end:
            continue
        end = stop
        if value not in seen:
            result.append(value)
            seen.add(value)
    return result


def _screen_text(pane):
    """The (client, current, screen text) for a pane, from Herdr when active, else tmux."""
    client = Client() if active(os.environ) else None
    if client:
        current = client.get(pane)
        screen = client.call("pane.read", pane_id=pane, source="visible")["read"]["text"]
        return client, current, screen
    if not re.fullmatch(r'%\d+', pane):
        raise ValueError('invalid originating pane')
    screen = subprocess.check_output(['tmux', 'capture-pane', '-p', '-t', pane], text=True)
    return client, None, screen


def _url_tokens(tokens):
    """Keep only tokens the URL opener accepts, with the opener for the chosen one."""
    opener = runpy.run_path(str(Path(__file__).resolve().parent / 'open-url.py'))
    valid = []
    for token in tokens:
        try:
            opener['validate_url'](token)
            valid.append(token)
        except ValueError:
            continue
    return opener, valid


def _file_tokens(pane, mode, client, current, tokens):
    """Keep only tokens that resolve to a file or image, with the opener and the pane cwd."""
    # The open-* helpers live beside this file in herdr/; load the chosen one by its literal name.
    if mode == 'image':
        opener = runpy.run_path(str(Path(__file__).resolve().parent / 'open-image.py'))
    else:
        opener = runpy.run_path(str(Path(__file__).resolve().parent / 'open-file.py'))
    resolve = opener['resolve_image' if mode == 'image' else 'resolve_target']
    cwd = ((current.get('foreground_cwd') or current['cwd']) if client else
           subprocess.check_output(['tmux', 'display-message', '-p', '-t', pane,
                                    '#{pane_current_path}'], text=True).rstrip('\n'))
    existing = []
    for token in tokens:
        try:
            resolve(token, cwd)
            existing.append(token)
        except (OSError, ValueError, subprocess.SubprocessError):
            continue
    return opener, cwd, existing


def _deliver(pane, mode, opener, selected, cwd, client, current):
    """Open or copy the picked token; a Herdr pane must still be the one that was read."""
    if client and client.get(pane)["terminal_id"] != current["terminal_id"]:
        raise ValueError('Herdr terminal changed while choosing')
    if mode == 'url':
        opener['open_url'](selected)
        return
    if mode in {'open', 'image'}:
        opener['open_image' if mode == 'image' else 'open_file'](selected, cwd)
        return
    # Ask tmux to copy using OSC 52 as well as keeping its own paste buffer.
    # The selected text is a literal argv value, never a command to execute.
    if client:
        copy_text(selected)
    else:
        subprocess.run(['tmux', 'set-buffer', '-w', '--', selected], check=True)


def choose(pane, mode='copy'):
    if mode not in {'copy', 'open', 'image', 'url'}:
        raise ValueError('unknown picker action')
    client, current, screen = _screen_text(pane)
    tokens = candidates(screen, files=mode in {'open', 'image'})
    opener = cwd = None
    if mode == 'url':
        opener, tokens = _url_tokens(tokens)
    if mode in {'open', 'image'}:
        opener, cwd, tokens = _file_tokens(pane, mode, client, current, tokens)
    if not tokens:
        return
    prompt = {'open': 'Open file> ', 'image': 'Open image> ', 'copy': 'Copy token> ', 'url': 'Open URL> '}[mode]
    result = subprocess.run(['fzf', '--no-multi', '--prompt', prompt, '--layout=reverse'],
                            input='\n'.join(tokens) + '\n', text=True, stdout=subprocess.PIPE)
    if result.returncode in {1, 130}:
        return
    result.check_returncode()
    selected = result.stdout.removesuffix('\n')
    if selected not in tokens:
        raise ValueError('picker returned an unknown token')
    _deliver(pane, mode, opener, selected, cwd, client, current)


if __name__ == '__main__':
    try:
        if len(sys.argv) in (4, 5) and sys.argv[1] == '--popup':
            client, pane = sys.argv[2:4]
            mode = sys.argv[4] if len(sys.argv) == 5 else 'copy'
            if mode not in {'copy', 'open', 'image', 'url'}:
                raise ValueError('unknown picker action')
            if not re.fullmatch(r'%\d+', pane):
                raise ValueError('invalid originating pane')
            command = shlex.join(['python3', str(Path(__file__).resolve()), pane, mode])
            subprocess.run(['tmux', 'display-popup', '-c', client, '-t', pane,
                            '-E', '-w', '80%', '-h', '70%', command], check=True)
        elif len(sys.argv) not in (2, 3):
            raise ValueError('usage: python3 bootstrap-quick-select <pane> [copy|open|image|url]')
        else:
            choose(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else 'copy')
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'quick-select: {error}', file=sys.stderr)
        sys.exit(1)
