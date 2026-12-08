"""The installer's --installed and --check contract, which bootstrap and dt both trust, and how
bootstrap.sh uses it."""
import datetime
import os
import subprocess
import sys
from pathlib import Path

import freebuff_stub
import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "freebuff/build-herdr.sh"
DRY_LINE = "[dry-run] build Freebuff with the Herdr reporter"
RELEASE = freebuff_stub.RELEASE


def stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def host(home: Path, system: str, machine: str, path: str | None = None) -> dict[str, str]:
    """An environment under a throwaway HOME whose uname reports `system` and `machine`."""
    stub(home / "bin/uname", f'case "$1" in -s) echo {system} ;; -m) echo {machine} ;; esac')
    return dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / ".config"),
                PATH=f"{home / 'bin'}{os.pathsep}{path or os.environ['PATH']}")


def installed(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), "--installed"], env=env, capture_output=True, text=True, timeout=60)


def check(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), "--check"], env=env, capture_output=True, text=True, timeout=60)


def stamp(home: Path, target: str, digest: str | None = None) -> None:
    digest = digest or freebuff_stub.patches_digest()
    (home / ".config/manicode/freebuff-herdr.stamp").write_text(f"{RELEASE} {target} {digest}\n")


def test_installed_requires_binary_metadata_and_stamp(tmp_path):
    # red-first: exempt the Linux contract is unchanged; only the host is now pinned
    env = host(tmp_path, "Linux", "x86_64")
    config = tmp_path / ".config/manicode"
    assert installed(env).returncode == 1

    binary = config / "freebuff"
    config.mkdir(parents=True)
    binary.write_text("#!/bin/sh\n# report-agent 7501;\nexit 0\n")
    binary.chmod(0o755)
    assert installed(env).returncode == 1

    (config / "freebuff-metadata.json").write_text(
        f'{{\n  "version": "{RELEASE}",\n  "target": "linux-x64"\n}}\n'
    )
    assert installed(env).returncode == 1

    stamp(tmp_path, "linux-x64")
    result = installed(env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "reports to Herdr" in result.stdout

    # A build from before the Rex reporter has the Herdr one only, and must be rebuilt.
    binary.write_text("#!/bin/sh\n# report-agent\nexit 0\n")
    assert installed(env).returncode == 1


def test_a_release_is_taken_only_once_it_has_been_out_a_week(tmp_path):
    # A release pulled or fixed inside its first week never reaches the build, and --installed stays
    # network-free, so only dt's --check looks upstream.
    env = host(tmp_path, "Linux", "x86_64")
    config = tmp_path / ".config/manicode"
    config.mkdir(parents=True)
    stub(config / "freebuff", "# report-agent 7501;\nexit 0")
    (config / "freebuff-metadata.json").write_text(
        f'{{\n  "version": "{RELEASE}",\n  "target": "linux-x64"\n}}\n'
    )
    stamp(tmp_path, "linux-x64")
    assert installed(env).returncode == 0

    def upstream(days: int) -> None:
        when = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)
        stub(tmp_path / "bin/npm", "cat <<'JSON'\n"
             f'{{"created": "{when.isoformat()}", "modified": "{when.isoformat()}",'
             f' "0.0.1": "{when.isoformat()}", "1.0.0": "{when.isoformat()}"}}\nJSON')

    upstream(2)
    assert check(env).returncode == 0

    upstream(9)
    result = check(env)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "stale" in result.stdout and "1.0.0" in result.stdout


@pytest.mark.parametrize(("system", "machine", "target", "other"), [
    ("Linux", "x86_64", "linux-x64", "darwin-x64"),
    ("Linux", "aarch64", "linux-arm64", "darwin-arm64"),
    ("Darwin", "x86_64", "darwin-x64", "linux-x64"),
    ("Darwin", "arm64", "darwin-arm64", "linux-arm64"),
])
def test_a_host_accepts_only_the_build_for_its_own_target(tmp_path, system, machine, target, other):
    env = host(tmp_path, system, machine)
    config = tmp_path / ".config/manicode"
    stub(config / "freebuff", "# report-agent 7501;\nexit 0")
    (config / "freebuff-metadata.json").write_text(f'{{\n  "version": "{RELEASE}",\n  "target": "{target}"\n}}\n')
#
    stamp(tmp_path, other)
    assert installed(env).returncode == 1
#
    stamp(tmp_path, target)
    result = installed(env)
    assert result.returncode == 0, result.stdout + result.stderr


def test_a_build_made_before_a_patch_was_added_is_not_installed(tmp_path):
    env = host(tmp_path, "Darwin", "arm64")
    config = tmp_path / ".config/manicode"
    stub(config / "freebuff", "# report-agent 7501;\nexit 0")
    (config / "freebuff-metadata.json").write_text(f'{{\n  "version": "{RELEASE}",\n  "target": "darwin-arm64"\n}}\n')
    stamp(tmp_path, "darwin-arm64", "0" * 64)
    assert installed(env).returncode == 1


def test_an_unsupported_host_is_named(tmp_path):
    result = installed(host(tmp_path, "FreeBSD", "amd64"))
    assert result.returncode == 1
    assert "unsupported" in result.stderr and "FreeBSD" in result.stderr, result.stderr


def test_a_mac_without_bun_is_sent_to_the_brewfile_and_downloads_nothing(tmp_path):
    # No Homebrew bin on PATH, so no bun is found; npm, curl and git are stubs, so nothing reaches the network.
    env = host(tmp_path, "Darwin", "arm64", path="/usr/bin:/bin")
    (tmp_path / "bin/python3").symlink_to(sys.executable)
    (tmp_path / ".config/manicode").mkdir(parents=True)
    # The build only runs for an installed Freebuff; the machine's own binary is that evidence.
    stub(tmp_path / ".config/manicode/freebuff", "# report-agent 7501;\nexit 0")
    stamp(tmp_path, "darwin-arm64")
    stub(tmp_path / "bin/npm", "exit 0")
    stub(tmp_path / "bin/curl", f"touch '{tmp_path}/downloaded'")
    stub(tmp_path / "bin/git", "exit 1")
    # boundary reason: verify the installer refuses before trying a download
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "bun is missing" in result.stderr and "Brewfile" in result.stderr, result.stderr
    assert not (tmp_path / "downloaded").exists() and not (tmp_path / ".bun").exists()


def test_a_launcher_with_no_build_yet_still_says_what_is_missing(tmp_path):
    # A fresh Mac has the npm launcher and no stamp: reading it must not end the run under
    # `set -e` before it names the one thing that is missing.
    env = host(tmp_path, "Darwin", "arm64", path="/usr/bin:/bin")
    env["FREEBUFF_RELEASE"] = "1.0.0"
    (tmp_path / "bin/python3").symlink_to(sys.executable)
    stub(tmp_path / "bin/freebuff", "exit 0")
    stub(tmp_path / "bin/npm", "exit 0")
    stub(tmp_path / "bin/curl", f"touch '{tmp_path}/downloaded'")
    stub(tmp_path / "bin/git", "exit 1")
    result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "bun is missing" in result.stderr, result.stdout + result.stderr
    assert not (tmp_path / "downloaded").exists()


def test_bootstrap_builds_only_when_the_reporter_is_missing(sandbox):
    home = sandbox.home("home")
    assert DRY_LINE not in sandbox.run(home, "--dry-run")
    (home / ".config/manicode/freebuff-herdr.stamp").unlink()
    assert DRY_LINE in sandbox.run(home, "--dry-run")

