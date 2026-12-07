"""The one seam between the open-* helpers and Windows: wslpath argv and the encoded powershell.exe call."""
import base64
import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.pure


@pytest.fixture
def interop(monkeypatch):
    spec = importlib.util.spec_from_file_location('windows_interop', ROOT / 'herdr/windows_interop.py')  # link-ok: windows_interop lives with the open-* helpers in herdr/
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.subprocess, 'run', Mock())
    monkeypatch.setattr(module.subprocess, 'check_output', Mock())
    return module


def test_paths_cross_through_wslpath(interop):
    convert = interop.subprocess.check_output
    convert.side_effect = ['C:\\Users\\me\\a b.png\n', '/mnt/c/Users/me/a b.png\n']
    assert interop.windows_path(Path('/home/me/a b.png')) == 'C:\\Users\\me\\a b.png'
    assert interop.linux_path('C:\\Users\\me\\a b.png') == '/mnt/c/Users/me/a b.png'
    assert [call.args[0] for call in convert.call_args_list] == [
        ['wslpath', '-w', '/home/me/a b.png'], ['wslpath', '-u', 'C:\\Users\\me\\a b.png']]


def test_media_command_runs_media_ps1_with_values_as_data(interop):
    native_helper = 'C:\\dotfiles\\herdr\\media.ps1'  # link-ok: media.ps1 lives beside windows_interop.py in herdr/
    interop.subprocess.check_output.return_value = native_helper + '\n'
    # PowerShell treats smart apostrophes as quote tokens even in single-quoted source.
    target = "https://example.com/漢字?q=a'b‘quoted’&literal=$();#section"

    interop.open_media('Open-BootstrapUrl', 'Url', target)

    assert interop.subprocess.check_output.call_args.args[0] == ['wslpath', '-w', str(ROOT / 'herdr/media.ps1')]
    command = interop.subprocess.run.call_args.args[0]
    assert command[:6] == ['powershell.exe', '-NoProfile', '-NonInteractive',
                          '-ExecutionPolicy', 'Bypass', '-EncodedCommand']
    script = base64.b64decode(command[6]).decode('utf-16le')
    literal = "([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{}')))".format
    data = [base64.b64encode(value.encode()).decode() for value in (native_helper, target)]
    assert script.endswith(f'. {literal(data[0])}; Open-BootstrapUrl -Url {literal(data[1])}')
    assert interop.subprocess.run.call_args.kwargs == {'check': True, 'timeout': 15}
