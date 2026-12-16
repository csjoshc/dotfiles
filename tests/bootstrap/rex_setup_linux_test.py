"""rex/setup.sh on Linux: the config link and the server check run, and the Mac app's settings and
themes are left alone (BOM.md, "Rex (opt-in, Windows client with a WSL server)").
"""

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LIBS = ("lib/shell/common.sh", "utils/lib/status.sh", "rex/status.sh", "rex/setup.sh")  # link-ok: base package owns the shared shell library
SETUP = 'INCOMPLETE=0; rex_setup; rex_status; echo "incomplete=$INCOMPLETE"'

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="the Linux server's setup")


@pytest.fixture
def box(phase):
    return phase("rex/init.lua", "rex/cli.sh", libs=LIBS)


def stub(box, name: str, body: str) -> None:
    path = box.root / "bin" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def test_a_linux_server_links_the_config_and_checks_rex_without_mac_settings(box):
    calls, defaults = box.root / "calls", box.root / "defaults-calls"
    stub(box, "rex", f'echo "$*" >> {calls}\nexit 0')
    # The Mac app's settings live in defaults; a Linux server has no app to read them.
    stub(box, "defaults", f'echo "$*" >> {defaults}\nexit 1')
    # login_home asks dscl, which Ubuntu does not ship; a throwaway HOME is never the login home.
    stub(box, "dscl", "exit 1")
    result = box.run(SETUP, env={"PATH": f"{box.root / 'bin'}:/usr/bin:/bin"})
    assert result.returncode == 0, result.stdout
    assert box.points_at(".config/rex/init.lua") == str(box.repo / "rex/init.lua")
    assert calls.read_text().splitlines() == ["config check", "config reload", "config check"]
    assert not defaults.exists() and "incomplete=0" in result.stdout, result.stdout


def test_dt_setup_offers_rex_on_both_linux_platforms():
    spec = importlib.util.spec_from_file_location("dt_setup", REPO / "utils/tools/dt_setup.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for platform in ("wsl", "linux"):
        assert "--rex" in module.SETUP_SCRIPTS[platform][2], platform
