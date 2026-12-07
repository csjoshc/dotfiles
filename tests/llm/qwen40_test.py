"""llm/qwen40.py keeps qwen-40 pins and endpoint separate from qwen-38."""
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("qwen40", REPO / "llm/qwen40.py")  # link-ok: test reads its controller
assert spec and spec.loader
qwen40 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qwen40)

pytestmark = pytest.mark.pure


def test_pins_are_complete_and_distinct_from_qwen_38():
    assert (qwen40.ALIAS, qwen40.PORT, qwen40.CONTEXT) == ("qwen-40", 8090, 131072)
    assert qwen40.URL == "http://127.0.0.1:8090/v1"
    assert len(qwen40.MODEL["revision"]) == 40
    assert [s["name"] for s in qwen40.MODEL["shards"]] == [
        "Qwen4-35B-A3B-Uncensored-Heretic-v2-UD-Q2_K_XL-00001-of-00002.gguf",
        "Qwen4-35B-A3B-Uncensored-Heretic-v2-UD-Q2_K_XL-00002-of-00002.gguf",
    ]
    for shard in qwen40.MODEL["shards"]:
        assert shard["size"] > 0 and len(shard["sha256"]) == 64
    assert qwen40.ENGINE["tag"] == "v0.2.20-poly.11"
    assert len(qwen40.ENGINE["sha256"]) == 64
    assert len(qwen40.ENGINE["source_sha256"]) == 64
    old = json.loads((REPO / "llm/provider.json").read_text())
    assert old["settings"]["baseURL"] == "http://127.0.0.1:8089/v1"
    assert "qwen-38" in old["models"]


def test_shard_presence_needs_both_files_at_pinned_sizes_and_sha256(tmp_path, monkeypatch):
    contents = {"a.gguf": b"aaa", "b.gguf": b"bbbb"}
    monkeypatch.setitem(qwen40.MODEL, "shards", [
        {"name": name, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        for name, content in contents.items()])
    monkeypatch.setattr(qwen40, "model_dir", lambda: tmp_path)
    assert not qwen40.present()
    for name in contents:
        (tmp_path / name).write_bytes(b"x" * 4)
    assert not qwen40.present()
    for name, content in contents.items():
        # Right size, wrong content: size alone must not count as present.
        (tmp_path / name).write_bytes(b"x" * len(content))
    assert not qwen40.present()
    for name, content in contents.items():
        (tmp_path / name).write_bytes(content)
    assert qwen40.present()


def test_a_corrupt_partial_is_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(qwen40, "model_dir", lambda: tmp_path)

    def fake_curl(url, dest):
        dest.write_bytes(b"bad")

    monkeypatch.setattr(qwen40, "curl_resume", fake_curl)
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        qwen40.pull()
    assert not list(tmp_path.glob("*.part"))


def test_endpoint_and_usage_do_not_need_windows(capsys, monkeypatch):
    monkeypatch.setattr(qwen40.sys, "platform", "linux")
    monkeypatch.setitem(qwen40.os.environ, "WSL_INTEROP", "/run/WSL/1_interop")
    assert qwen40.main(["endpoint"]) == 0
    assert capsys.readouterr().out.strip() == "http://127.0.0.1:8090/v1"
    assert qwen40.main(["bogus"]) == 2
    assert "usage: qwen-40" in capsys.readouterr().err


def test_wsl_detection_uses_sockets_when_env_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(qwen40.sys, "platform", "linux")
    monkeypatch.setattr(qwen40, "Path", lambda value: tmp_path if value == "/run/WSL" else Path(value))
    monkeypatch.delenv("WSL_INTEROP", raising=False)
    assert not qwen40.is_windows_wsl()
    (tmp_path / "7_interop").touch()
    assert qwen40.is_windows_wsl()


def test_windows_command_uses_the_pinned_script(monkeypatch):
    seen = {}

    def fake_run(command, **kwargs):
        seen["command"] = command
        return type("Result", (), {"returncode": 0})()

    def fake_check_output(args, **kwargs):
        return "C:\\repo\\models" if "models" in args[-1] else "C:\\repo\\llm\\windows_qwen40.ps1"

    monkeypatch.setattr(qwen40.subprocess, "check_output", fake_check_output)
    monkeypatch.setattr(qwen40.subprocess, "run", fake_run)
    monkeypatch.setattr(qwen40, "windows_powershell", lambda: "pwsh.exe")
    monkeypatch.setattr(qwen40, "probe", lambda *_: None)
    assert qwen40.windows(["status"]) == 0
    assert seen["command"][0] == "pwsh.exe"
    assert seen["command"][-3:] == ["status", "-SourceDir", "C:\\repo\\models"]
