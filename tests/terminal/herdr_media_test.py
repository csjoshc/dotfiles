"""Media subprocess contracts, without opening a desktop app or touching a live mux."""
import base64
import importlib.util
import os
import runpy
import subprocess
import termios
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.pure


def load_helper(name):
    spec = importlib.util.spec_from_file_location(name.replace('-', '_'), ROOT / 'wsl' / f'{name}.py')
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def launch(monkeypatch):
    run = Mock()
    monkeypatch.setattr('subprocess.run', run)
    monkeypatch.setattr('subprocess.check_output', Mock(side_effect=AssertionError('unexpected WSL/tmux call')))
    return run


def test_mac_image_uses_native_association_with_literal_path(tmp_path, monkeypatch, launch):
    helper = load_helper('open-image')
    monkeypatch.setattr(helper.sys, 'platform', 'darwin')
    image = tmp_path / "-漢字 'quote’ $(touch bad).PNG"
    image.write_bytes(b'image fixture')

    helper.open_image(image.name, str(tmp_path))

    launch.assert_called_once_with(['/usr/bin/open', str(image)], check=True, timeout=15)


def test_mac_url_uses_native_association_without_shell(monkeypatch, launch):
    helper = load_helper('open-url')
    monkeypatch.setattr(helper.sys, 'platform', 'darwin')
    target = "https://example.com/漢字?q=a'b‘quoted’&literal=$();#section"

    helper.open_url(target)

    launch.assert_called_once_with(['/usr/bin/open', target], check=True, timeout=15)


@pytest.fixture
def renderer(monkeypatch):
    helper = load_helper('inline-image')
    for key in ('HERDR_ENV', 'HERDR_SOCKET_PATH', 'TERM_PROGRAM', 'DOTFILES_HERDR_HOST', 'TMUX', 'TMUX_PANE'):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(helper.os, 'get_terminal_size', Mock(return_value=os.terminal_size((80, 24))))
    monkeypatch.setattr('termios.tcgetattr', Mock(return_value=['cooked']))
    monkeypatch.setattr('termios.tcsetattr', Mock())
    monkeypatch.setattr(helper, 'sys', SimpleNamespace(stdout=Mock(), stdin=Mock()))
    return helper


@pytest.mark.parametrize('marker,value', [
    ('HERDR_ENV', '1'), ('HERDR_SOCKET_PATH', '/private/herdr.sock'), ('TERM_PROGRAM', 'herdr'),
])
def test_herdr_kitty_never_uses_inherited_tmux(renderer, monkeypatch, launch, marker, value):
    monkeypatch.setenv(marker, value)
    monkeypatch.setenv('DOTFILES_HERDR_HOST', 'wezterm')
    monkeypatch.setenv('TMUX', '/outer/tmux,123,0')
    monkeypatch.setenv('TMUX_PANE', '%42')

    with renderer.image_transport() as passthrough:
        assert passthrough == 'none'
        renderer.encode_image(Path('/image.png'), passthrough)

    launch.assert_called_once_with(
        ['chafa', '--format=kitty', '--passthrough=none', '--animate=off',
         '--scale=max', '--size', '80x22', '--', '/image.png'], check=True, timeout=15)


def test_herdr_one_shot_does_not_emit_sixel_or_tmux_wrapping(renderer, monkeypatch, launch, tmp_path):
    monkeypatch.setenv('HERDR_ENV', '1')
    monkeypatch.setenv('DOTFILES_HERDR_HOST', 'wezterm')
    monkeypatch.setenv('TMUX', '/outer/tmux,123,0')
    image = tmp_path / 'image.png'
    image.write_bytes(b'image fixture')

    renderer.render_image(image.name, str(tmp_path))

    assert launch.call_args.args[0][1:3] == ['--format=kitty', '--passthrough=none']


@pytest.mark.parametrize('host', ['', 'windows-terminal'])
@pytest.mark.parametrize('watch', [False, True])
def test_herdr_unverified_host_fails_with_external_viewer_guidance(
        renderer, monkeypatch, launch, host, watch, tmp_path):
    monkeypatch.setenv('HERDR_ENV', '1')
    monkeypatch.setenv('DOTFILES_HERDR_HOST', host)
    monkeypatch.setenv('TMUX', '/outer/tmux,123,0')
    monkeypatch.setenv('TMUX_PANE', '%42')
    monkeypatch.setenv('WT_SESSION', 'windows-terminal-session')
    monkeypatch.setenv('WEZTERM_PANE', '0')
    monkeypatch.setattr(renderer.sys, 'stdin', Mock())
    monkeypatch.setattr(renderer.os, 'ttyname', Mock(return_value='/dev/fixture'))
    image = tmp_path / 'image.png'
    image.write_bytes(b'image fixture')

    with pytest.raises(ValueError, match='bootstrap-open-image'):
        renderer.render_image(image.name, str(tmp_path), watch=watch)

    launch.assert_not_called()
    renderer.sys.stdout.write.assert_not_called()


def test_ctrl_c_mid_render_exits_130_without_traceback(renderer, monkeypatch, launch, tmp_path, capsys):
    image = tmp_path / 'image.png'
    image.write_bytes(b'image fixture')
    monkeypatch.setattr('sys.argv', ['inline-image', image.name, str(tmp_path)])
    monkeypatch.setattr('sys.stdout', Mock(fileno=Mock(return_value=7)))
    launch.side_effect = KeyboardInterrupt

    with pytest.raises(SystemExit) as exited:
        try:
            runpy.run_path(str(ROOT / 'wsl/inline-image.py'), run_name='__main__')
        except KeyboardInterrupt:
            pytest.fail('Ctrl-C escaped the CLI handler as a traceback')

    assert exited.value.code == 130
    assert capsys.readouterr().err == ''
    # Chafa exits on SIGINT mid-probe with the tty still raw, so the renderer restores it.
    termios.tcsetattr.assert_called_once_with(7, termios.TCSADRAIN, ['cooked'])  # type: ignore[attr-defined]  # a Mock here


@pytest.mark.parametrize('passthrough', ['none', 'tmux'])
def test_non_herdr_sixel_transport_is_preserved(renderer, launch, passthrough):
    renderer.encode_image(Path('/image.png'), passthrough)
    assert launch.call_args.args[0][1:3] == ['--format=sixels', f'--passthrough={passthrough}']


@pytest.mark.parametrize('platform', ['darwin', 'linux'])
@pytest.mark.parametrize('target', ['', 'file:///tmp/a', 'javascript:alert(1)', 'https:///missing',
                                    'https://example.com/a b', 'https://example.com/\nnext'])
def test_invalid_url_never_launches(platform, target, monkeypatch, launch):
    helper = load_helper('open-url')
    monkeypatch.setattr(helper.sys, 'platform', platform)
    with pytest.raises(ValueError):
        helper.open_url(target)
    launch.assert_not_called()


@pytest.mark.parametrize('platform', ['darwin', 'linux'])
@pytest.mark.parametrize('target', ['missing.png', '.', 'text.txt', 'bad\n.png', '-a', 'image.png:12'])
def test_invalid_image_never_launches(platform, target, tmp_path, monkeypatch, launch):
    helper = load_helper('open-image')
    monkeypatch.setattr(helper.sys, 'platform', platform)
    (tmp_path / 'text.txt').write_text('not an image')
    (tmp_path / 'image.png').write_bytes(b'image fixture')
    with pytest.raises(ValueError):
        helper.open_image(target, str(tmp_path))
    launch.assert_not_called()


@pytest.mark.parametrize('name', ['open-image', 'open-url'])
def test_wsl_keeps_encoded_powershell_bridge(name, tmp_path, monkeypatch, launch):
    helper = load_helper(name)
    monkeypatch.setattr(helper.sys, 'platform', 'linux')
    native_helper = r'C:\dotfiles\windows\lib\media.ps1'
    target = "https://example.com/漢字?q=a'b‘quoted’&literal=$();#section"
    outputs = [native_helper + '\n']
    if name == 'open-image':
        image = tmp_path / "漢字 'quote’.png"
        image.write_bytes(b'image fixture')
        target = str(image)
        outputs.insert(0, r'C:\images\漢字 quote.png' + '\n')
    convert = Mock(side_effect=outputs)
    monkeypatch.setattr(helper.subprocess, 'check_output', convert)

    if name == 'open-image':
        helper.open_image(target, str(tmp_path))
    else:
        helper.open_url(target)

    command = launch.call_args.args[0]
    assert command[:6] == ['powershell.exe', '-NoProfile', '-NonInteractive',
                          '-ExecutionPolicy', 'Bypass', '-EncodedCommand']
    script = base64.b64decode(command[6]).decode('utf-16le')
    verb = 'Open-BootstrapImage -LiteralPath' if name == 'open-image' else 'Open-BootstrapUrl -Url'
    assert verb in script
    assert base64.b64encode(native_helper.encode()).decode() in script
    expected_target = r'C:\images\漢字 quote.png' if name == 'open-image' else target
    assert base64.b64encode(expected_target.encode()).decode() in script
    expected_paths = [str(ROOT / 'windows/lib/media.ps1')]
    if name == 'open-image':
        expected_paths.insert(0, target)
    assert [call.args[0] for call in convert.call_args_list] == [
        ['wslpath', '-w', path] for path in expected_paths]
    assert launch.call_args.kwargs == {'check': True, 'timeout': 15}


def test_mac_native_failure_propagates(monkeypatch, launch):
    helper = load_helper('open-url')
    monkeypatch.setattr(helper.sys, 'platform', 'darwin')
    launch.side_effect = subprocess.CalledProcessError(1, '/usr/bin/open')
    with pytest.raises(subprocess.CalledProcessError):
        helper.open_url('https://example.com')
