#!/usr/bin/env python3
"""Deliver one validated notification through the native Bootstrap WinRT backend."""
import base64
import re
import subprocess
import sys
from pathlib import Path


def validate_text(value, limit):
    if not isinstance(value, str) or not value:
        raise ValueError('notification text must be nonempty')
    try:
        length = len(value.encode('utf-16le'))//2
    except UnicodeError as error:
        raise ValueError('notification text must be valid Unicode') from error
    if length > limit or any(ord(char) < 32 or 127 <= ord(char) <= 159 or ord(char) in (65534, 65535) for char in value):
        raise ValueError('notification text exceeds its limit or contains controls')


def send_toast(title, message, tag):
    validate_text(title, 256)
    validate_text(message, 1024)
    if not isinstance(tag, str) or not re.fullmatch(r'[a-f0-9]{16}', tag):
        raise ValueError('notification tag must be 16 lowercase hexadecimal characters')
    helper = Path(__file__).resolve().parents[1]/'windows/lib/notifications.ps1'
    native = subprocess.check_output(['wslpath', '-w', str(helper)], text=True, timeout=5).rstrip('\r\n')
    if not native:
        raise ValueError('cannot resolve the Windows notification backend')
    def literal(value):
        data = base64.b64encode(value.encode('utf-8')).decode('ascii')
        return "([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('"+data+"')))"
    script = ("$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
            "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); . "+literal(native)
            +'; Send-BootstrapTerminalToast -Title '+literal(title)+' -Message '+literal(message)+' -Tag '+literal(tag))
    encoded = base64.b64encode(script.encode('utf-16le')).decode()
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-EncodedCommand', encoded], check=True, timeout=15, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 4:
            raise ValueError('usage: python3 toast.py <title> <message> <tag>')
        send_toast(*sys.argv[1:])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'toast: {error}', file=sys.stderr)
        sys.exit(1)
