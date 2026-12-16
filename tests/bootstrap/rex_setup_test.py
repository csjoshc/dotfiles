"""bootstrap.sh --rex (rex/setup.sh): the config link, the check and reload of a running server, and
what a machine without the app is told. A throwaway HOME is never the login home, so the app's settings
and themes are not written here; check_test.py's rex cases read the settings through a stub.
"""

import sys
from pathlib import Path

import pytest

LIBS = ("lib/shell/common.sh", "utils/lib/status.sh", "rex/status.sh", "rex/setup.sh")  # link-ok: base package owns the shared shell library
CLI = "Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
SETUP = 'INCOMPLETE=0; rex_setup; echo "incomplete=$INCOMPLETE"'

pytestmark = pytest.mark.skipif(sys.platform != "darwin", reason="Rex is a Mac app")


@pytest.fixture
def box(phase):
    return phase("rex/init.lua", "rex/cli.sh", libs=LIBS)


def server(box, check: str = "exit 0") -> Path:
    """The CLI the app installs, as a stub that logs each call; `check` is what `config check` does."""
    cli, log = box.home / CLI, box.root / "calls"
    cli.parent.mkdir(parents=True)
    cli.write_text(f'#!/bin/sh\necho "$*" >> {log}\n[ "$1 $2" = "config check" ] && {{ {check}; }}\nexit 0\n')
    cli.chmod(0o755)
    return log


def test_a_machine_without_the_app_gets_the_link_and_is_told_to_open_it(box):
    result = box.run(SETUP)
    assert result.returncode == 0, result.stdout
    assert box.points_at(".config/rex/init.lua") == str(box.repo / "rex/init.lua")
    assert "install the app and open it once" in result.stdout and "incomplete=0" in result.stdout, result.stdout


def test_a_running_server_checks_the_config_and_then_reloads_it(box):
    log = server(box)
    result = box.run(SETUP)
    assert "ok       rex config reloaded" in result.stdout and "incomplete=0" in result.stdout, result.stdout
    assert log.read_text().splitlines() == ["config check", "config reload"]



def test_a_config_the_server_rejects_is_not_reloaded_and_marks_the_run_incomplete(box):
    log = server(box, check="echo 'init.lua:3: unexpected symbol' >&2; exit 1")
    result = box.run(SETUP)
    assert "incomplete=1" in result.stdout and "init.lua:3" in result.stdout, result.stdout
    assert log.read_text().splitlines() == ["config check"]



def test_a_dry_run_links_nothing_and_asks_the_server_nothing(box):
    log = server(box)
    result = box.run(SETUP, dry=True)
    assert result.returncode == 0 and "[dry-run]" in result.stdout, result.stdout
    assert box.points_at(".config/rex/init.lua") is None and not log.exists()

