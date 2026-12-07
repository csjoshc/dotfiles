"""Windows qwen-40 controller behavior without a GPU or downloaded model."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "llm/windows_qwen40.ps1"  # link-ok: test reads its controller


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
    script_dir = tmp_path / "controller"
    script_dir.mkdir()
    shutil.copy2(SCRIPT, script_dir / SCRIPT.name)
    pin = json.loads((SCRIPT.parent / "qwen40.json").read_text())
    (script_dir / "qwen40.json").write_text(json.dumps(pin))
    repo = pin["model"]["repo"].replace("/", "--")
    model_dir = tmp_path / "data/local-llm/qwen40/models" / f"{repo}@{pin['model']['revision'][:12]}"
    model_dir.mkdir(parents=True)
    for shard in pin["model"]["shards"]:
        with (model_dir / shard["name"]).open("wb") as handle:
            handle.truncate(shard["size"])
    root = tmp_path / f"data/local-llm/qwen40/polystrata/{pin['engine']['tag']}"
    for name in ("START-HERE.bat", "terminal/engine-poly/strata-poly.exe", "terminal/.venv/Scripts/python.exe",
                 "terminal/serve/server.py"):
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.touch()
    (root / "strata-qwen40.json").write_text(json.dumps(
        {"host": "127.0.0.1", "port": 8090, "context": 131072}))
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path / "data"))
    result = subprocess.run(["pwsh", "-NoProfile", "-File", str(script_dir / SCRIPT.name), "install"],
                            env=env, capture_output=True, text=True)
    assert (result.returncode, result.stdout.strip(), result.stderr) == (0, "qwen-40 installed", "")
