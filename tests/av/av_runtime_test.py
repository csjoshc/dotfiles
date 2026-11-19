"""av/runtime.py: the ACP adapters checked and installed at their pins, with npm stood in for. Pure."""

import json
import re
from pathlib import Path

import pytest
import runtime

pytestmark = pytest.mark.pure

PINS = Path(__file__).resolve().parents[2] / "av" / "acp"
ADAPTERS = {"@agentclientprotocol/claude-agent-acp", "@agentclientprotocol/codex-acp"}


@pytest.fixture()
def npm(tmp_path, monkeypatch):
    """A runtime under tmp_path and an npm that installs each package of the lock at its locked version."""
    monkeypatch.setattr(runtime, "home", lambda: tmp_path / "acp")
    runs = []

    def ci(args, cwd):
        runs.append((args, cwd))
        lock = json.loads((cwd / "package-lock.json").read_text())
        for path, package in lock["packages"].items():
            if path:
                (cwd / path).mkdir(parents=True, exist_ok=True)
                (cwd / path / "package.json").write_text(json.dumps({"version": package["version"]}))
        return 0, ""

    monkeypatch.setattr(runtime, "_npm", ci)
    return runs


def test_the_adapters_are_checked_and_installed_at_their_pins(npm, tmp_path, capsys):
    assert runtime.main(["--check"]) == 1
    assert [line.split()[:2] for line in capsys.readouterr().out.splitlines()] == [["MISSING", name] for name in sorted(ADAPTERS)]

    assert runtime.main(["--install"]) == 0
    assert [line.split()[0] for line in capsys.readouterr().out.splitlines()] == ["ok", "ok"]
    [(args, cwd)] = npm
    assert args[0] == "ci" and "--ignore-scripts" in args and cwd == tmp_path / "acp"
    assert (cwd / "package-lock.json").read_bytes() == (PINS / "package-lock.json").read_bytes()

    codex = tmp_path / "acp" / "node_modules" / "@agentclientprotocol" / "codex-acp" / "package.json"
    codex.write_text(json.dumps({"version": "2.5.0"}))
    assert runtime.main(["--check"]) == 1
    assert "DRIFT @agentclientprotocol/codex-acp 2.5.0, pinned 2.6.0" in capsys.readouterr().out


def test_the_adapter_pins_are_exact_and_locked():
    pins = json.loads((PINS / "package.json").read_text())["dependencies"]
    lock = json.loads((PINS / "package-lock.json").read_text())

    assert set(pins) == ADAPTERS
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", version) for version in pins.values())
    assert lock["packages"][""]["dependencies"] == pins
    for name, version in pins.items():
        assert lock["packages"][f"node_modules/{name}"]["version"] == version
