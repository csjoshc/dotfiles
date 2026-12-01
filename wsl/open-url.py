#!/usr/bin/env python3
"""Open an HTTP(S) URL through the Mac or Windows browser association."""
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

# Run through a ~/.local/bin link and loaded by runpy elsewhere: find windows_interop beside this file.
if (_here := str(Path(__file__).resolve().parent)) not in sys.path:
    sys.path.insert(0, _here)
import windows_interop  # noqa: E402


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
    windows_interop.open_media('Open-BootstrapUrl', 'Url', target)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('usage: python3 open-url.py <url>')
        open_url(sys.argv[1])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'open-url: {error}', file=sys.stderr)
        sys.exit(1)
