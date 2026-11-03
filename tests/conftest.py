"""Shared fixtures for tests that run bootstrap.sh against a throwaway HOME.

Ports fixture_init from tests/lib/fixture.sh; delete that file with the last *_test.sh that sources it.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
# A real run takes seconds; this only keeps a hung bootstrap from stalling the suite.
TIMEOUT = 300


class Sandbox:
    """A temp dir whose bin/ shadows each external command bootstrap.sh runs, plus homes to run it in."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.bin = root / "bin"
        self.apps = root / "apps"
        self.bin.mkdir()
        self.apps.mkdir()
        python = shutil.which("python3.12") or shutil.which("python3")
        assert python, "no python3 on PATH"
        (self.bin / "python3").symlink_to(python)
        self.stub("brew", "exit 0")
        # The real code CLI writes logs under the throwaway HOME and breaks the idempotence diff.
        self.stub("code", "exit 0")
        # Any version passes the status check; config get/set go to a fake that writes config.yml.
        self.stub("omp", f'[ "$1" = --version ] && {{ echo omp/0.0.0; exit 0; }}\n'
                         f"exec python3 '{REPO}/harness/tests/fake_omp.py' \"$@\"")
        # cc-safety-net laid out as npm installs it (harness/ resolves the package from the bin link);
        # it denies everything, which is all the status probe asks. npm is stubbed so nothing downloads.
        guard = root / "guard/lib/node_modules/cc-safety-net"
        (guard / "dist/bin").mkdir(parents=True)
        (guard / "dist/pi").mkdir()
        (guard / "package.json").write_text('{"name": "cc-safety-net"}\n')
        (guard / "dist/index.js").touch()
        (guard / "dist/pi/index.js").touch()
        cli = guard / "dist/bin/cc-safety-net.js"
        cli.write_text("#!/bin/sh\necho '{\"hookSpecificOutput\":{\"permissionDecision\":\"deny\"}}'\n")
        cli.chmod(0o755)
        (self.bin / "cc-safety-net").symlink_to(cli)
        self.stub("npm", "exit 0")

    def stub(self, name: str, body: str) -> None:
        """Puts a /bin/sh script called `name` first on bootstrap.sh's PATH."""
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)

    def home(self, name: str) -> Path:
        """A HOME holding what bootstrap.sh expects to find already: ~/.local/bin and ~/AGENTS.md."""
        home = self.root / name
        (home / ".local/bin").mkdir(parents=True)
        (home / "AGENTS.md").touch()
        return home

    def result(self, home: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        """Runs bootstrap.sh as `home`'s user; stdout holds stdout and stderr interleaved."""
        return subprocess.run(
            [str(REPO / "bootstrap.sh"), *args],
            # No installed apps: the iTerm2 and Warp checks would otherwise judge this machine.
            env={**os.environ, "HOME": str(home), "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                 "BOOTSTRAP_APPS_DIR": str(self.apps), **(env or {})},
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=TIMEOUT, check=False,
        )

    def run(self, home: Path, *args: str, env: dict[str, str] | None = None) -> str:
        """Runs bootstrap.sh as `home`'s user and returns stdout and stderr interleaved."""
        return self.result(home, *args, env=env).stdout


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    return Sandbox(tmp_path)
