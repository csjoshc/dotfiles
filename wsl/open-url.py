#!/usr/bin/env python3
"""Open an HTTP(S) URL through the Mac or Windows browser association."""
import base64
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit


def validate_url(target):
    if not target or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in target):
        raise ValueError('expected a web URL without whitespace')
    parsed = urlsplit(target)
    if parsed.scheme not in {'http', 'https'} or not parsed.hostname:
        raise ValueError('expected an absolute HTTP or HTTPS URL')
    return target


def open_url(target):
    validate_url(target)
    if sys.platform == 'darwin':
        subprocess.run(['/usr/bin/open', target], check=True, timeout=15)
        return
    helper = Path(__file__).resolve().parents[1] / 'windows/lib/media.ps1'
    native_helper = subprocess.check_output(['wslpath', '-w', str(helper)], text=True).rstrip('\n')
    def literal(value):
        data = base64.b64encode(value.encode('utf-8')).decode('ascii')
        return "([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + data + "')))"
    script = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); . "
              + literal(native_helper) + '; Open-BootstrapUrl -Url ' + literal(target))
    encoded = base64.b64encode(script.encode('utf-16le')).decode()
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-EncodedCommand', encoded], check=True, timeout=15)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('usage: python3 open-url.py <url>')
        open_url(sys.argv[1])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'open-url: {error}', file=sys.stderr)
        sys.exit(1)
