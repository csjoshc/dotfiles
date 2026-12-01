#!/usr/bin/env python3
"""Open an existing raster image with the registered Mac or Windows viewer."""
import os
import runpy
import subprocess
import sys
from pathlib import Path

# Run through a ~/.local/bin link and loaded by runpy elsewhere: find windows_interop beside this file.
if (_here := str(Path(__file__).resolve().parent)) not in sys.path:
    sys.path.insert(0, _here)
import windows_interop  # noqa: E402

EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.tif', '.tiff', '.ico'}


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
    windows_interop.open_media('Open-BootstrapImage', 'LiteralPath', windows_interop.windows_path(path))


if __name__ == '__main__':
    try:
        if len(sys.argv) not in (2, 3):
            raise ValueError('usage: python3 bootstrap-open-image <path> [cwd]')
        open_image(sys.argv[1], sys.argv[2] if len(sys.argv) == 3 else os.getcwd())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'open-image: {error}', file=sys.stderr)
        sys.exit(1)
