"""Shared skip guard for live tests that deliver real Windows toasts.

Real delivery needs the Start Menu notification identity the host bootstrap
creates (windows/lib/apps.ps1 runs Set-BootstrapNotificationIdentity in the
windows-host layer). Without it the toast cannot reach Windows history, so
these tests skip instead of failing on a machine that has not applied it.
"""
import json
import shutil
import subprocess
from pathlib import Path

IDENTITY_RELATIVE = Path('Microsoft') / 'Windows' / 'Start Menu' / 'Programs' / 'Bootstrap Terminal Notifications.lnk'


def notification_identity():
    """Return the WSL path of the notification identity, or None when absent."""
    if not shutil.which('powershell.exe') or not shutil.which('wslpath'):
        return None
    def probe(args):
        result = subprocess.run(args, capture_output=True, text=True, timeout=10)
        if result.returncode or not result.stdout.strip():
            raise RuntimeError(f'{args[0]} identity discovery failed ({result.returncode}): {result.stderr.strip()}')
        return result.stdout.strip()

    # Windows owns this prerequisite; its shortcut may not be visible through
    # the WSL mount even when the native notification identity exists.
    command = ("$ErrorActionPreference='Stop'; $path=Join-Path $env:APPDATA '"
               + IDENTITY_RELATIVE.as_posix() + "'; if (Test-Path -LiteralPath $path -PathType Leaf) "
               "{ ConvertTo-Json -Compress $path } else { 'null' }")
    native = json.loads(probe(['powershell.exe', '-NoProfile', '-Command', command]))
    if native is None:
        return None
    if not isinstance(native, str) or not native:
        raise RuntimeError('PowerShell returned an invalid notification identity path')
    return Path(probe(['wslpath', '-u', native]))
