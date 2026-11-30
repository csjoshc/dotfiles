#!/usr/bin/env python3
"""Open an existing WSL/Windows path in VS Code, preserving :line:column."""
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

# Run through a ~/.local/bin link and loaded by runpy elsewhere: find windows_interop beside this file.
if (_here := str(Path(__file__).resolve().parent)) not in sys.path:
    sys.path.insert(0, _here)
import windows_interop  # noqa: E402


def local_path(value, cwd):
    if re.match(r'^[A-Za-z]:[\\/]', value) or value.startswith('\\\\'):
        value = windows_interop.linux_path(value)
    path = Path(value).expanduser()
    return (path if path.is_absolute() else Path(cwd) / path).resolve()


def resolve_target(target, cwd):
    if not target or any(ord(char) < 32 or ord(char) == 127 for char in target):
        raise ValueError('invalid file target')
    # Prefer an existing literal filename (colons are legal on Linux).
    path, location = local_path(target, cwd), ''
    if not path.exists():
        match = re.fullmatch(r'(.+?):([0-9]+)(?::([0-9]+))?', target)
        if match:
            if any(int(number) < 1 for number in match.groups()[1:] if number is not None):
                raise ValueError('line and column must be positive')
            path = local_path(match[1], cwd)
            location = ':' + match[2] + (':' + match[3] if match[3] else '')
    if not path.exists() or (location and not path.is_file()):
        raise ValueError('no such file target')
    return path, location


def open_file(target, cwd):
    path, location = resolve_target(target, cwd)
    command = ['code']
    distro = os.environ.get('WSL_DISTRO_NAME')
    if distro:
        command += ['--remote', 'wsl+' + distro]
    if location:
        command += ['--goto', str(path) + location]
    else:
        uri = ('vscode-remote://wsl+' + quote(distro, safe='') + quote(str(path))
               if distro else path.as_uri())
        command += ['--folder-uri' if path.is_dir() else '--file-uri', uri]
    # Absolute paths cannot be mistaken for CLI flags. No shell interpretation.
    subprocess.run(command, check=True)


if __name__ == '__main__':
    try:
        if len(sys.argv) not in (2, 3):
            raise ValueError('usage: python3 bootstrap-open-file <path[:line[:column]]> [cwd]')
        open_file(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else os.getcwd())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'open-file: {error}', file=sys.stderr)
        sys.exit(1)
