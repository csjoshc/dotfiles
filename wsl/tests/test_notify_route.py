"""Which frontend the shared agent hook reaches outside tmux."""
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def hook(tmp_path):
    """Run notify.sh with a python3 on PATH that records its argv instead of running anything."""
    tools = tmp_path / 'bin'
    tools.mkdir()
    calls = tmp_path / 'calls'
    (tools / 'python3').write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$PYTHON_CALLS"\n')
    (tools / 'python3').chmod(0o755)
    base = {'HOME': str(tmp_path), 'PATH': f'{tools}:/usr/bin:/bin', 'PYTHON_CALLS': str(calls)}

    def run(state, **env):
        result = subprocess.run(['bash', str(ROOT / 'wsl/notify.sh'), state], env={**base, **env},
                                capture_output=True, text=True, timeout=10)
        return result, calls.read_text().splitlines() if calls.exists() else []
    return run


def test_wezterm_wsl_pane_reaches_the_bridge(hook, tmp_path):
    # red-first: exempt preservation; the bridge route sits next to the deleted native branch
    result, calls = hook('waiting', WEZTERM_PANE='42', WEZTERM_WSL_BRIDGE='/bridge',
                         WEZTERM_AGENT_STATUS_DIR=str(tmp_path / 'status'))
    assert result.returncode == 0, result.stderr
    bridge = os.path.realpath(ROOT / 'wsl') + '/../wezterm/wsl_bridge.py'
    assert calls == [f'{bridge} notify waiting 42']


def test_windows_terminal_shell_without_tmux_runs_nothing(hook):
    for state in ('waiting', 'done', 'clear'):
        result, calls = hook(state, WT_SESSION='00000000-0000-0000-0000-000000000000')
        assert (result.returncode, result.stdout, result.stderr) == (0, '', '')
        assert calls == []
