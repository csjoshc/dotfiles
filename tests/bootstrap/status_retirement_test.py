import os
import subprocess

"""Setup entry points must reject retired status flags before loading setup modules."""


def test_mac_setup_rejects_status_without_touching_the_home(sandbox):
    home = sandbox.home('retired-status')
    before = sorted(p.relative_to(home) for p in home.rglob('*'))
    result = sandbox.result(home, '--status')
    assert result.returncode == 2, result.stdout
    assert 'dt' in result.stdout
    assert sorted(p.relative_to(home) for p in home.rglob('*')) == before


def test_mac_setup_rejects_the_admin_flags_dt_took_over_without_touching_the_home(sandbox):
    home = sandbox.home('retired-admin')
    before = sorted(p.relative_to(home) for p in home.rglob('*'))
    for args in (['--add-pack', 'x'], ['--remove-pack', 'x'], ['--order', '07'], ['--add-repo', 'x'],
                 ['--remove-repo', 'x'], ['--add-vault', 'x'], ['--capture-vault', 'x'], ['--remove-vault', 'x'],
                 ['--update'], ['--git-hooks'], ['--fix-links']):
        result = sandbox.result(home, *args)
        assert result.returncode == 2, (args, result.stdout)
        assert 'dt pack' in result.stdout, (args, result.stdout)
    assert sorted(p.relative_to(home) for p in home.rglob('*')) == before



def test_wsl_setup_rejects_status_before_loading_configuration(sandbox):
    # boundary reason: bootstrap-wsl.sh itself is the thing under test (a retired entry point)
    result = subprocess.run(['bash', str(sandbox.repo / 'bootstrap-wsl.sh'), '--status'],
                            env={**os.environ, 'HOME': str(sandbox.home('retired-wsl'))},
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 2, result.stdout + result.stderr
    assert 'dt' in result.stderr



def test_secrets_check_reports_problems_without_running_env_file_code(sandbox):
    home = sandbox.home('advisory')
    store = home / '.config/secrets'
    store.mkdir(parents=True)
    store.chmod(0o700)
    secret_file = store / 'work.env'
    marker = home / 'env-file-ran'
    secret_file.write_text(f'EXAMPLE_TOKEN=\ntouch "{marker}"\n')
    secret_file.chmod(0o644)
    before = secret_file.read_bytes()
    result = sandbox.check(home, 'secrets')
    assert result.returncode == 0, result.stderr
    assert 'is mode 644' in result.stdout and 'secrets encrypt work' in result.stdout
    assert not marker.exists()
    assert secret_file.read_bytes() == before

