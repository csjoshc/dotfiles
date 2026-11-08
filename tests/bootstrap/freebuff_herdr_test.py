"""The installer's --installed contract, which bootstrap and dt both trust."""
import hashlib
import os
import platform
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "freebuff/build-herdr.sh"
PATCH = REPO / "freebuff/patches/herdr-agent-state.patch"


def release() -> str:
    match = re.search(r"^RELEASE=(\S+)$", SCRIPT.read_text(), re.M)
    assert match
    return match[1]


def target() -> str:
    return "linux-x64" if platform.machine() == "x86_64" else "linux-arm64"


def installed(home: Path):
    env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"))
    return subprocess.run(
        ["bash", str(SCRIPT), "--installed"], env=env, capture_output=True, text=True
    )


def test_installed_requires_binary_metadata_and_stamp(tmp_path):
    version, arch = release(), target()
    config = tmp_path / ".config/manicode"
    assert installed(tmp_path).returncode == 1

    binary = config / "freebuff"
    config.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n# report-agent\nexit 0\n")
    binary.chmod(0o755)
    assert installed(tmp_path).returncode == 1

    (config / "freebuff-metadata.json").write_text(
        f'{{\n  "version": "{version}",\n  "target": "{arch}"\n}}\n'
    )
    assert installed(tmp_path).returncode == 1

    digest = hashlib.sha256(PATCH.read_bytes()).hexdigest()
    (config / "freebuff-herdr.stamp").write_text(f"{version} {arch} {digest}\n")
    result = installed(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "reports to Herdr" in result.stdout
