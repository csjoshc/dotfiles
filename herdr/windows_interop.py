"""The one place the open-* helpers call Windows through WSL interop: wslpath and Windows PowerShell.
Tests stub this module's functions instead of the Windows tools."""
import base64
import subprocess
from pathlib import Path

MEDIA = Path(__file__).resolve().with_name('media.ps1')


def windows_path(path):
    return subprocess.check_output(['wslpath', '-w', str(path)], text=True).rstrip('\n')


def linux_path(path):
    return subprocess.check_output(['wslpath', '-u', path], text=True).strip()


def ps_literal(value):
    # Values travel as data: PowerShell treats smart apostrophes as quote tokens even inside
    # single-quoted source, and -EncodedCommand alone does not quote them.
    data = base64.b64encode(value.encode('utf-8')).decode('ascii')
    return "([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + data + "')))"


def open_media(function, parameter, value):
    """Run one media.ps1 function on the Windows side with a single string argument."""
    script = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); . "
              + ps_literal(windows_path(MEDIA)) + f'; {function} -{parameter} ' + ps_literal(value))
    encoded = base64.b64encode(script.encode('utf-16le')).decode()
    subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-EncodedCommand', encoded], check=True, timeout=15)
