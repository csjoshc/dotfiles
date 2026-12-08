"""Windows qwen-40 controller behavior without a GPU or downloaded model."""
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "llm/windows_qwen40.ps1"  # link-ok: test reads its controller


def controller(tmp_path):
    """Copy the script and a pin rewritten to small synthetic shards."""
    script_dir = tmp_path / "controller"
    script_dir.mkdir()
    shutil.copy2(SCRIPT, script_dir / SCRIPT.name)
    pin = json.loads((SCRIPT.parent / "qwen40.json").read_text())
    contents = {}
    for shard in pin["model"]["shards"]:
        content = f"shard-{shard['name']}".encode()
        contents[shard["name"]] = content
        shard["size"] = len(content)
        shard["sha256"] = hashlib.sha256(content).hexdigest()
    (script_dir / "qwen40.json").write_text(json.dumps(pin))
    return script_dir / SCRIPT.name, pin, contents


def complete_install(tmp_path, shard_state="good"):
    """A complete installation whose shards are good, corrupt (right size), or missing."""
    script, pin, contents = controller(tmp_path)
    repo = pin["model"]["repo"].replace("/", "--")
    model_dir = tmp_path / "data/local-llm/qwen40/models" / f"{repo}@{pin['model']['revision'][:12]}"
    model_dir.mkdir(parents=True)
    if shard_state != "missing":
        for shard in pin["model"]["shards"]:
            content = contents[shard["name"]]
            if shard_state == "corrupt":
                content = b"x" * len(content)
            (model_dir / shard["name"]).write_bytes(content)
    root = tmp_path / f"data/local-llm/qwen40/polystrata/{pin['engine']['tag']}"
    for name in ("START-HERE.bat", "terminal/engine-poly/strata-poly.exe", "terminal/.venv/Scripts/python.exe",
                 "terminal/serve/server.py"):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    cuda_libs = root / "terminal/.venv/Lib/site-packages/nvidia/cu13/bin/x86_64"
    cuda_libs.mkdir(parents=True)
    (root / "strata-qwen40.json").write_text(json.dumps(
        {"host": "127.0.0.1", "port": 8090, "context": 131072, "lib_dirs": [str(cuda_libs)]}))
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path / "data"))
    return script, env


def run_pwsh(script, command, env):
    return subprocess.run(["pwsh", "-NoProfile", "-File", str(script), command],
                          env=env, capture_output=True, text=True)


def pwsh_has(cmdlet):
    """Whether the pwsh here holds `cmdlet`: Get-NetTCPConnection is Windows-only, so Linux pwsh
    answers "up" with its own error before the controller's."""
    if not shutil.which("pwsh"):
        return False
    return subprocess.run(["pwsh", "-NoProfile", "-Command", f"Get-Command {cmdlet}"],
                          capture_output=True, text=True).returncode == 0


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_plan_reports_the_pin(tmp_path):
    script_dir = tmp_path / "controller"
    script_dir.mkdir()
    shutil.copy2(SCRIPT, script_dir / SCRIPT.name)
    shutil.copy2(SCRIPT.parent / "qwen40.json", script_dir / "qwen40.json")
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path / "data"))
    result = subprocess.run(["pwsh", "-NoProfile", "-File", str(script_dir / SCRIPT.name), "plan"],
                            env=env, capture_output=True, text=True)
    assert result.returncode == 0
    assert "qwen-40" in result.stdout
    assert "http://127.0.0.1:8090/v1" in result.stdout
    assert "131072" in result.stdout
    assert "v0.2.20-poly.11" in result.stdout
    assert result.stderr == ""


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_install_reuses_a_complete_installation(tmp_path):
    script, env = complete_install(tmp_path)
    result = run_pwsh(script, "install", env)
    assert (result.returncode, result.stdout.strip(), result.stderr) == (0, "qwen-40 installed", "")


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_install_refuses_a_corrupt_shard(tmp_path):
    script, env = complete_install(tmp_path, shard_state="corrupt")
    result = run_pwsh(script, "install", env)
    assert result.returncode == 1
    assert "SHA-256 mismatch" in result.stderr


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_install_without_shards_refuses(tmp_path):
    script, _pin, _contents = controller(tmp_path)
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path / "data"))
    result = run_pwsh(script, "install", env)
    assert result.returncode == 1
    assert "run qwen-40 pull" in result.stderr


@pytest.mark.slow
@pytest.mark.skipif(not pwsh_has("Get-NetTCPConnection"), reason="missing: a Windows host's pwsh (Get-NetTCPConnection)")
def test_up_without_installation_refuses(tmp_path):
    script, _pin, _contents = controller(tmp_path)
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path / "data"))
    result = run_pwsh(script, "up", env)
    assert result.returncode == 1
    assert "run qwen-40 install" in result.stderr


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_check_without_shards_refuses(tmp_path):
    script, env = complete_install(tmp_path, shard_state="missing")
    result = run_pwsh(script, "check", env)
    assert result.returncode == 1
    assert "run qwen-40 pull" in result.stderr
