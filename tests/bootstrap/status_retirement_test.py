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


def test_secret_advice_reads_names_without_running_env_file_code(sandbox):
    home = sandbox.home('advisory')
    store = home / '.config/secrets'
    overlays = store / 'templates.d'
    overlays.mkdir(parents=True)
    (overlays / 'work.env.example').write_text('EXAMPLE_TOKEN=\n')
    missing = sandbox.check(home, 'secrets')
    assert missing.returncode == 0, missing.stderr
    assert 'work.env is missing' in missing.stdout
    secret_file = store / 'work.env'
    marker = home / 'env-file-ran'
    secret_file.write_text(f'EXAMPLE_TOKEN=\ntouch "{marker}"\n')
    before = secret_file.read_bytes()
    empty = sandbox.check(home, 'secrets')
    assert empty.returncode == 0, empty.stderr
    assert 'empty in work.env: EXAMPLE_TOKEN' in empty.stdout
    assert not marker.exists()
    assert secret_file.read_bytes() == before
    secret_file.write_text('EXAMPLE_TOKEN="$(printf private-fixture)"\n')
    expression = sandbox.check(home, 'secrets')
    assert expression.returncode == 0, expression.stderr
    assert 'unverified in work.env: EXAMPLE_TOKEN' in expression.stdout
    assert 'private-fixture' not in expression.stdout + expression.stderr
