"""Windows controller behavior without a GPU or installed model."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "llm/windows_local_llm.ps1"


# A real PowerShell start costs 1.3 s each; the installer behaviour runs in the strict tier.
@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_auto_up_without_a_model_is_silent(tmp_path):
    (tmp_path / ".wslconfig").write_text("[wsl2]\nnetworkingMode=mirrored\n")
    env = dict(os.environ, USERPROFILE=str(tmp_path), LOCALAPPDATA=str(tmp_path / "data"))
    cmd = f"function global:Get-NetTCPConnection {{ }}; & '{SCRIPT}' auto-up"
    result = subprocess.run(["pwsh", "-NoProfile", "-Command", cmd], env=env, capture_output=True, text=True)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.slow
@pytest.mark.skipif(not shutil.which("pwsh"), reason="PowerShell unavailable")
def test_install_reuses_complete_installation(tmp_path):
    script_dir = tmp_path / "controller"
    script_dir.mkdir()
    shutil.copy2(SCRIPT, script_dir / SCRIPT.name)
    shutil.copy2(SCRIPT.parent / "provider.json", script_dir / "provider.json")
    pin = json.loads((SCRIPT.parent / "models.json").read_text())
    pin["servers"]["polystrata"]["model_size"] = 1
    (script_dir / "models.json").write_text(json.dumps(pin))
    model = tmp_path / "local-llm/models/Qwen3.6-35B-A3B-UD-Q3_K_M.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"x")
    root = tmp_path / "local-llm/polystrata/v0.1.45-poly.8"
    (root / "engine-poly").mkdir(parents=True)
    (root / ".venv/Scripts").mkdir(parents=True)
    (root / ".venv/Lib/site-packages/nvidia/cu13/bin/x86_64").mkdir(parents=True)
    (root / "serve").mkdir()
    for name in ("START-HERE.bat", "engine-poly/strata-poly.exe",
                 ".venv/Scripts/python.exe", "serve/server.py"):
        (root / name).touch()
    config = root / "strata-qwen36-qwen3.6-35b-a3b-ud-q3_k_m.json"
    config.write_text(json.dumps({"host": "127.0.0.1", "port": 8089, "context": 131072,
                                  "env": {"STRATA_ROUTE_TAIL_SKIP": "0"},
                                  "lib_dirs": [str(root / ".venv/Lib/site-packages/nvidia/cu13/bin/x86_64")]}))
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path), USERPROFILE=str(tmp_path))
    result = subprocess.run(["pwsh", "-NoProfile", "-File", str(script_dir / SCRIPT.name), "install"],
                            env=env, capture_output=True, text=True)
    assert (result.returncode, result.stdout.strip(), result.stderr) == (0, "PolyStrata installed", "")
