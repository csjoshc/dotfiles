"""Setup entry points must reject retired status flags before loading setup modules."""
import os
import subprocess


def test_mac_setup_rejects_status_without_touching_the_home(sandbox):
    home = sandbox.home('retired-status')
    before = sorted(p.relative_to(home) for p in home.rglob('*'))
    result = sandbox.result(home, '--status')
    assert result.returncode == 2, result.stdout
    assert 'dt' in result.stdout
    assert sorted(p.relative_to(home) for p in home.rglob('*')) == before


def test_wsl_setup_rejects_status_before_loading_configuration(sandbox):
    result = subprocess.run(['bash', str(sandbox.repo / 'bootstrap-wsl.sh'), '--status'],
                            env={**os.environ, 'HOME': str(sandbox.home('retired-wsl'))},
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 2, result.stdout + result.stderr
    assert 'dt' in result.stderr
