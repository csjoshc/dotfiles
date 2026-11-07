#!/usr/bin/env python3
"""Open an existing raster image with the registered Mac or Windows viewer."""
import base64
import os
import runpy
import subprocess
import sys
from pathlib import Path

EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.tif', '.tiff', '.ico'}


def ps_literal(value):
    data = base64.b64encode(value.encode('utf-8')).decode('ascii')
    return "([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + data + "')))"


def resolve_image(target, cwd):
    if not target or any(ord(char) < 32 or ord(char) == 127 for char in target):
        raise ValueError('invalid image target')
    base = Path(__file__).resolve().parent
    paths = runpy.run_path(str(base / 'open-file.py'))
    path = paths['local_path'](target, cwd)
    if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
        raise ValueError('expected an existing raster image file')
    return path


def open_image(target, cwd):
    path = resolve_image(target, cwd)
    if sys.platform == 'darwin':
        subprocess.run(['/usr/bin/open', str(path)], check=True, timeout=15)
        return
    base = Path(__file__).resolve().parent
    native_path = subprocess.check_output(['wslpath', '-w', str(path)], text=True).rstrip('\n')
    helper = subprocess.check_output(['wslpath', '-w', str(base.parent / 'windows/lib/media.ps1')],
                                     text=True).rstrip('\n')
    # Encode values as data: PowerShell treats smart apostrophes as quote tokens
    # even inside single-quoted source. EncodedCommand alone does not quote them.
    script = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); . "
              + ps_literal(helper) + '; Open-BootstrapImage -LiteralPath ' + ps_literal(native_path))
    encoded = base64.b64encode(script.encode('utf-16le')).decode()
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-EncodedCommand', encoded],
                   check=True, timeout=15)


if __name__ == '__main__':
    try:
        if len(sys.argv) not in (2, 3):
            raise ValueError('usage: python3 bootstrap-open-image <path> [cwd]')
        open_image(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else os.getcwd())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'open-image: {error}', file=sys.stderr)
        sys.exit(1)
